"""Paper-workflow CLI tests; scores here are explicitly synthetic."""
import copy
from contextlib import closing
from datetime import timedelta
import json
from pathlib import Path
import sqlite3
import subprocess
import sys
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from research.genesis import forward as f
from test_genesis_forecast import fixture


class ForwardTests(unittest.TestCase):
    def setUp(self):
        self.tmp = TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        self.ledger = self.root / "ledger.sqlite"
        self.sports = fixture()

    def path(self, name, obj):
        p = self.root / name
        p.write_text(json.dumps(obj))
        return p

    def proof(self, kind, seen):
        return {"url": f"https://{kind}.example/fixture", "observed_at": seen, "sha256": "a" * 64}

    def schedule(self, sports):
        return dict(synthetic=True, match=sports["match"],
                    **{k: self.proof(k, sports["as_of"]) for k in ("provider", "dfl")})

    def cli(self, *args, error=None):
        p = subprocess.run([sys.executable, "-m", "research.genesis.forward", *map(str, args)],
                           text=True, capture_output=True)
        if error is not None:
            self.assertEqual((p.returncode, p.stdout), (2, ""))
            self.assertIn(error, p.stderr)
            return
        self.assertEqual(p.returncode, 0, p.stderr)
        return json.loads(p.stdout)

    def test_cli_seal_then_verify_and_alias_rejection(self):
        sports = self.sports
        sports["as_of"] = f.z(f.clock() - timedelta(minutes=1))
        sports["match"]["kickoff"] = f.z(f.clock() + timedelta(hours=2))
        h = sports["history"][0]
        h["kickoff"] = f.z(f.clock() - timedelta(days=2, hours=3))
        h["finished_at"] = f.z(f.clock() - timedelta(days=2, hours=1))
        h["received_at"] = f.z(f.clock() - timedelta(days=2))
        cmd = ["seal", "--ledger", self.ledger]
        for i in range(2):
            if i:
                sports["match"]["id"] = "dup-alias"
                sports["match"]["home"], sports["match"]["away"] = sports["match"]["away"], sports["match"]["home"]
            argv = [*cmd, "--sports", self.path("sport", sports),
                    "--schedule", self.path("schedule", self.schedule(sports))]
            if i:
                self.cli(*argv, error="duplicate seal")
            else:
                result = self.cli(*argv)
        verify = self.cli("verify", "--ledger", self.ledger, "--seal", self.path("seal", result))
        self.assertEqual(verify["status"], "VERIFIED_LOCAL_SEAL")
        self.assertIs(verify["synthetic"], True)
        self.assertIs(verify["externally_authenticated"], False)

    def test_cli_stale_does_not_make_seal_or_ledger(self):
        self.cli("seal", "--ledger", self.ledger, "--sports", self.path("sport", self.sports),
                 "--schedule", self.path("schedule", self.schedule(self.sports)), error="actual pre-kickoff")
        self.assertFalse(self.ledger.exists())

    def old_seal(self):
        # Simulated historical seal, seeded only inside this test so CLI score cannot see the future.
        s = f.build_seal(f.dump(self.sports).encode(), f.dump(self.schedule(self.sports)).encode(),
                         f.timestamp("2000-01-01T12:05:00Z"))
        db = f.open_ledger(self.ledger)
        with db:
            f.register(db, "seal", self.sports["match"], True, s)
        db.close()
        return s

    def ft(self):
        return {"synthetic": True, "match": self.sports["match"], "status": "FINAL_REGULATION_90",
                **{k: dict(self.proof(k, "2000-01-02T13:30:00Z"), score=[1, 0])
                   for k in ("provider", "dfl")}}

    def test_cli_score_and_reject_duplicate(self):
        cmd = ["score", "--seal", self.path("seal", self.old_seal()), "--ledger", self.ledger,
               "--ft", self.path("ft", self.ft())]
        result = self.cli(*cmd)
        self.assertTrue(result["synthetic"])
        self.assertTrue(result["single_sample_only"])
        self.assertEqual(result["outcome"], "HOME")
        self.assertAlmostEqual(result["brier_sum_1x2"], sum(
            (p - (k == "HOME")) ** 2 for k, p in result["probabilities"].items()))
        self.cli(*cmd, error="duplicate score")

    def test_cli_bad_ft_never_registers_a_score(self):
        base = ["score", "--seal", self.path("seal", self.old_seal()), "--ledger", self.ledger]
        for label, key, value, error in (
            ("early", "provider.observed_at", "2000-01-02T13:29:59Z", "outside admissible window"),
            ("future", "dfl.observed_at", "9999-01-02T13:30:00Z", "outside admissible window"),
            ("disagree", "dfl.score", [2, 0], "distinct and agree"),
            ("bool", "provider.score", [True, 0], "invalid provider regulation score"),
            ("wrong_fixture", "match.id", "OTHER", "fixture or provenance differs"),
            ("wrong_provenance", "synthetic", False, "fixture or provenance differs"),
            ("url", "dfl.url", "http://dfl.example/fixture", "clean HTTPS"),
            ("hash", "provider.sha256", "abc", "evidence SHA-256"),
        ):
            with self.subTest(label=label):
                ft = copy.deepcopy(self.ft())
                if "." in key:
                    a, b = key.split(".")
                    ft[a][b] = value
                else:
                    ft[key] = value
                self.cli(*base, "--ft", self.path("ft", ft), error=error)
        with closing(sqlite3.connect(self.ledger)) as db, db:
            self.assertEqual(db.execute("SELECT count(*) FROM records WHERE stage='score'").fetchone(), (0,))

    def test_cli_corrupt_or_unregistered_seal(self):
        s = self.old_seal()
        verify = ["verify", "--ledger", self.ledger]
        changed = copy.deepcopy(s)
        changed["output"]["r0"]["forecast"]["outcomes"]["HOME"] = 0.99
        self.cli(*verify, "--seal", self.path("seal", changed), error="seal digest mismatch")
        changed["output_digest"] = f.digest(changed["output"])
        self.cli(*verify, "--seal", self.path("seal", changed), error="does not reproduce")
        s["input_bytes_sha256"] = "0" * 64
        self.cli(*verify, "--seal", self.path("seal", s), error="absent or changed")
        dup = self.root / "duplicate.json"
        dup.write_text('{"synthetic":false,"synthetic":true}')
        self.cli(*verify, "--seal", dup, error="duplicate JSON key")

    def test_deadline_sampled_under_write_lock_and_crossing_rolls_back(self):
        seal = self.old_seal()
        db = f.open_ledger(self.ledger)
        self.addCleanup(db.close)
        with db:
            db.execute("DELETE FROM records")
        kickoff = f.timestamp(seal["sports"]["match"]["kickoff"])
        for samples in ([kickoff], [kickoff - timedelta(microseconds=1), kickoff]):
            with self.subTest(samples=samples):
                def read_clock():
                    self.assertTrue(db.in_transaction)
                    return next(clock_values)
                clock_values = iter(samples)
                with patch.object(f, "clock", side_effect=read_clock):
                    with self.assertRaisesRegex(ValueError, "kickoff passed"):
                        f.register(db, "seal", self.sports["match"], True, seal, kickoff=kickoff)
                self.assertEqual(db.execute("SELECT count(*) FROM records").fetchone(), (0,))

    def test_ledger_verification_checks_body_not_just_digest(self):
        path = self.path("seal", self.old_seal())
        with closing(sqlite3.connect(self.ledger)) as db, db:
            db.execute("UPDATE records SET record = '{}' WHERE stage = 'seal'")
        argv = ["--seal", path, "--ledger", self.ledger]
        self.cli("verify", *argv, error="absent or changed")
        self.cli("score", *argv, "--ft", self.path("ft", self.ft()), error="absent or changed")
        with closing(sqlite3.connect(self.ledger)) as db, db:
            self.assertEqual(db.execute("SELECT count(*) FROM records WHERE stage='score'").fetchone(), (0,))
