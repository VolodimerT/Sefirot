"""Black-box tests for cycle CLI, using only synthetic input artifacts."""
from contextlib import closing
from datetime import timedelta
import json
from pathlib import Path
import sqlite3
import subprocess
import sys
from tempfile import TemporaryDirectory
import unittest

from research.genesis import forward as f
from test_genesis_forecast import fixture


class CycleCliTests(unittest.TestCase):
    def setUp(self):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.inbox = self.root / "inbox"
        self.job = self.inbox / "job"
        self.job.mkdir(parents=True)
        self.ledger = self.root / "cycle.sqlite3"

    def put(self, name, obj):
        (self.job / name).write_bytes(f.dump(obj).encode())

    def proof(self, kind, observed):
        return {"url": f"https://{kind}.example/fixture", "observed_at": observed, "sha256": "a" * 64}

    def prepare(self, historical=False):
        sport = fixture()
        now = f.clock()
        if not historical:
            sport["as_of"] = f.z(now - timedelta(minutes=1))
            sport["match"]["kickoff"] = f.z(now + timedelta(hours=2))
            sport["history"][0].update(kickoff=f.z(now - timedelta(days=2, hours=3)),
                                       finished_at=f.z(now - timedelta(days=2, hours=1)),
                                       received_at=f.z(now - timedelta(days=2)))
        schedule = dict(synthetic=True, match=sport["match"], **{
            kind: self.proof(kind, sport["as_of"]) for kind in ("provider", "dfl")})
        self.put("sports.json", sport)
        self.put("schedule.json", schedule)
        return sport

    def invoke(self, synthetic=True, rc=0):
        args = [sys.executable, "-m", "research.genesis.cycle", "--inbox", str(self.inbox),
                "--ledger", str(self.ledger)]
        if synthetic:
            args.append("--allow-synthetic")
        p = subprocess.run(args, text=True, capture_output=True)
        self.assertEqual(p.returncode, rc, (p.stderr, p.stdout))
        return json.loads(p.stdout)["results"]

    def counts(self):
        with closing(sqlite3.connect(self.ledger)) as db:
            return (db.execute("SELECT stage, count(*) FROM records GROUP BY stage").fetchall(),
                    db.execute("SELECT count(*) FROM cycle_artifacts").fetchone()[0])

    def test_new_seal_survives_fresh_process_and_keeps_exact_raw_inputs(self):
        self.assertEqual(self.invoke()[0]["status"], "WAITING_INPUT")
        self.prepare()
        self.assertEqual(self.invoke(synthetic=False, rc=1)[0]["status"], "SYNTHETIC_DISABLED")
        result = self.invoke()[0]
        self.assertEqual(result["status"], "SEALED")
        again = self.invoke()[0]
        self.assertEqual((again["status"], again["seal_digest"]), ("AWAITING_FT", result["seal_digest"]))
        self.assertEqual(self.counts(), ([("seal", 1)], 2))
        path = self.job / "sports.json"
        path.write_bytes(path.read_bytes() + b"\n")
        self.assertEqual(self.invoke(rc=1)[0]["status"], "NEEDS_CORRECTION")
        self.assertEqual(self.counts(), ([("seal", 1)], 2))

    def test_past_fixture_never_sealed_even_with_ft(self):
        sport = self.prepare(historical=True)
        self.put("ft.json", {"match": sport["match"]})
        self.assertEqual(self.invoke(rc=1)[0]["status"], "MISSED_CUTOFF")
        self.assertEqual(self.counts(), ([], 0))

    def test_result_retry_after_disagreement_then_no_recalc_after_restart(self):
        sport = self.prepare(historical=True)
        # Only seed an explicitly synthetic historical fixture in the test.
        # The live command has no override and does not permit backdating.
        self.assertEqual(self.invoke(rc=1)[0]["status"], "MISSED_CUTOFF")
        raw = [(self.job / x).read_bytes() for x in ("sports.json", "schedule.json")]
        seal = f.build_seal(*raw, f.timestamp("2000-01-01T12:05:00Z"))
        with closing(f.open_ledger(self.ledger)) as db:
            with db:
                db.executemany("INSERT INTO cycle_artifacts VALUES (?, ?)", [(f.sha(x), x) for x in raw])
            f.register(db, "seal", sport["match"], True, seal)

        ft = {"match": sport["match"], "synthetic": True, "status": "FINAL_REGULATION_90",
              **{kind: dict(self.proof(kind, "2000-01-02T13:35:00Z"), score=[1, 0])
                 for kind in ("provider", "dfl")}}
        ft["provider"]["score"] = [2, 0]
        self.put("ft.json", ft)
        self.assertEqual(self.invoke(rc=1)[0]["status"], "NEEDS_CORRECTION")
        self.assertEqual(self.counts(), ([("seal", 1)], 2))
        ft["provider"]["score"] = [1, 0]
        self.put("ft.json", ft)
        result = self.invoke()[0]
        self.assertEqual((result["status"], result["score"]["outcome"]), ("SCORED", "HOME"))
        again = self.invoke()[0]
        self.assertEqual((again["status"], again["score"]), ("ALREADY_SCORED", result["score"]))
        ft["provider"]["score"] = ft["dfl"]["score"] = [0, 1]
        self.put("ft.json", ft)
        changed = self.invoke(rc=1)[0]
        self.assertEqual((changed["status"], changed["score"]), ("COMPLETED_INPUT_CHANGED", result["score"]))
        self.assertEqual(self.counts(), ([("score", 1), ("seal", 1)], 3))

    def test_overlapping_polls_do_not_process_the_same_ledger(self):
        self.prepare()
        with closing(sqlite3.connect(str(self.ledger.resolve()) + ".poll-lock")) as guard:
            guard.execute("BEGIN IMMEDIATE")
            p = subprocess.run([sys.executable, "-m", "research.genesis.cycle",
                                "--inbox", str(self.inbox), "--ledger", str(self.ledger),
                                "--allow-synthetic"], text=True, capture_output=True)
            self.assertEqual((p.returncode, p.stdout), (2, ""))
            self.assertIn("another cycle is already running", p.stderr)
            self.assertFalse(self.ledger.exists())
        self.assertEqual(self.invoke()[0]["status"], "SEALED")
