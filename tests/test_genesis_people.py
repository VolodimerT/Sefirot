from contextlib import closing
import json
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory
import unittest

from research.genesis import people
from research.genesis.forward import dump, sha, timestamp


class PersonnelTests(unittest.TestCase):
    def sample(self, **changes):
        return dict(dict(team="BL1:T1", entity="P1", kind="PLAYER", name="Demo Player",
                         status="AFFILIATED", source_url="https://example.test/roster",
                         source_sha256=sha(b"synthetic evidence"), observed_at="2025-01-01T12:00:00Z",
                         synthetic=True), **changes)

    def invoke(self, *args):
        return subprocess.run([sys.executable, "-m", "research.genesis.people", *map(str, args)],
                              capture_output=True, encoding="utf-8")

    def test_cli_real_synthetic_restart_and_explicit_unknown(self):
        with TemporaryDirectory() as temp:
            root = Path(temp)
            db = root / "football.sqlite3"
            observation, evidence = root / "observation.json", root / "source.txt"
            observation.write_text(dump(self.sample()), encoding="utf-8")
            evidence.write_bytes(b"synthetic evidence")
            params = ("record", "--db", db, "--observation", observation, "--source-file", evidence)
            write = self.invoke(*params)
            self.assertEqual(write.returncode, 0, write.stderr)
            accepted = json.loads(write.stdout)
            query = ("team", "--db", db, "--team", "BL1:T1", "--as-of", accepted["available_at"])
            reopened = self.invoke(*query, "--synthetic")
            self.assertEqual(reopened.returncode, 0, reopened.stderr)
            profile = json.loads(reopened.stdout)
            self.assertEqual(profile["people"][0]["name"], "Demo Player")
            self.assertEqual(profile["coverage"]["COACH"], "UNKNOWN")
            self.assertEqual(json.loads(self.invoke(*query).stdout)["people"], [])
            self.assertEqual(json.loads(self.invoke(*params).stdout)["status"], "ALREADY_RECORDED")

    def test_as_of_excludes_late_capture_and_conflict_never_guesses(self):
        t1 = timestamp("2025-01-01T12:01:00Z")
        t2 = timestamp("2025-01-01T12:02:00Z")
        t3 = timestamp("2025-01-01T12:03:00Z")
        with TemporaryDirectory() as temp, closing(people.open_db(Path(temp) / "db")) as db:
            for when, row in ((t1, self.sample()), (t2, self.sample(name="Another",
                              source_url="https://example.test/correction")),
                              (t3, self.sample(name=None, status="UNKNOWN", observed_at="2025-01-01T12:02:30Z"))):
                obj, namespace = people.validate(dump(row), b"synthetic evidence", [], when)
                people.append(db, obj, namespace, now=lambda: when)
            self.assertEqual(people.profile(db, "BL1:T1", t1, True)["people"][0]["name"], "Demo Player")
            self.assertEqual(people.profile(db, "BL1:T1", t2, True)["people"][0]["status"], "UNKNOWN_CONFLICT")
            self.assertEqual(people.profile(db, "BL1:T1", t3, True)["people"][0]["status"], "UNKNOWN")

    def test_verifies_bytes_and_gates_future_or_unadmitted_source(self):
        now = timestamp("2025-01-01T12:01:00Z")
        for row, blob, reason in ((self.sample(), b"wrong", "SHA-256"),
                                  (self.sample(synthetic=False), b"synthetic evidence", "operator admission"),
                                  (self.sample(observed_at="2025-01-02T12:00:00Z"), b"synthetic evidence", "future")):
            with self.subTest(reason=reason), self.assertRaisesRegex(ValueError, reason):
                people.validate(dump(row), blob, [], now)
        coach = self.sample(entity="C11", kind="COACH", name="Demo Coach")
        observed, partition = people.validate(dump(coach), b"synthetic evidence", [], now)
        self.assertEqual((observed["kind"], partition), ("COACH", "synthetic"))
