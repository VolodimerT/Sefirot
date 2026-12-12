import copy
from datetime import timedelta
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory
import unittest

from research.genesis import error_review as review
from research.genesis import ensemble as ens
import test_genesis_prospective_scorecard as paired


class ErrorReviewTests(unittest.TestCase):
    def setUp(self):
        self.fixtures = paired.ScorecardTests()

    def _full_rows(self):
        # Synthetic unit fixtures for policy branch coverage, not source evidence.
        start = self.fixtures.now - timedelta(days=100)
        return [
            self.fixtures.validate(self.fixtures.fixture(start+timedelta(days=i), i, split, y=i%3))
            for i, split in enumerate(["TRAIN"]*30 + ["CALIBRATION"]*20 + ["HOLDOUT"]*30)
        ]

    def test_pilot_error_not_an_experiment_or_performance_claim(self):
        args = self.fixtures.fixture(self.fixtures.now - timedelta(hours=3), 1, y=1)
        row = self.fixtures.validate(args)
        row["synthetic"] = False
        out = review.review_pairs([row])
        self.assertEqual(out["status"], "WAIT_COHORT")
        self.assertIsNotNone(out["scorecard_hash"])
        self.assertIsNone(out["signal"])
        self.assertIsNone(out["experiment_proposal"])
        self.assertFalse(out["performance_claim"])
        item, = out["errors"]
        self.assertEqual(item["forecast_sha256"], row["forecast_sha256"])
        self.assertEqual(item["ft_sha256"], row["ft_sha256"])
        self.assertEqual(item["outcome"], "DRAW")
        self.assertEqual(set(item["models"]), set(ens.MODELS))
        self.assertTrue(all(x["top_miss"] for x in item["models"].values()))

    def test_full_synthetic_remains_lab_only(self):
        out = review.review_pairs(self._full_rows(), synthetic=True)
        self.assertEqual(out["status"], "LAB_ONLY")
        self.assertEqual(out["gates_remaining"], [])
        self.assertIsNone(out["signal"])
        self.assertIsNone(out["experiment_proposal"])
        self.assertFalse(out["model_update_permitted"])

    def test_fresh_holdout_required_and_old_holdout_cannot_choose_hypothesis(self):
        rows = self._full_rows()
        for row in rows:
            row["synthetic"] = False
        original = review.review_pairs(rows)
        self.assertEqual(original["status"], "PROPOSAL_REVIEW_REQUIRED")
        self.assertEqual(original["signal"]["hypothesis"], "DRAW_UNDERPREDICTION")
        self.assertEqual(original["experiment_proposal"]["next_gate"],
                         "INDEPENDENT_REVIEW_AND_EXPLICIT_APPROVAL_REQUIRED")
        self.assertFalse(original["model_update_permitted"])
        self.assertTrue(original["independent_review_required"])
        mutated = copy.deepcopy(rows)
        for row in mutated:
            if row["split"] == "HOLDOUT":
                row["outcome"] = {"HOME": "DRAW", "DRAW": "AWAY", "AWAY": "HOME"}[row["outcome"]]
        changed = review.review_pairs(mutated)
        self.assertEqual(original["signal"], changed["signal"])
        self.assertEqual(original["experiment_proposal"], changed["experiment_proposal"])
        self.assertNotEqual(original["scorecard_hash"], changed["scorecard_hash"])

    def test_same_evidence_cannot_count_twice(self):
        row = self.fixtures.validate(self.fixtures.sample())
        with self.assertRaisesRegex(ValueError, "duplicate fixture"):
            review.review_pairs([row, row], synthetic=True)

    def test_cli_waits_empty_and_rejects_bad_batch_without_writes(self):
        with TemporaryDirectory() as dirpath:
            path = Path(dirpath)/"manifest.json"
            cmd = [sys.executable, "-m", "research.genesis.error_review", str(path)]
            path.write_text('{"entries":[]}')
            run = subprocess.run(cmd, capture_output=True, check=True)
            self.assertIn(b"WAIT_COHORT", run.stdout)
            self.assertFalse(run.stderr)
            bad = b'{"entries":[{"forecast":"../escape","ft":"ft","provider_capture":"p","official_extract":"d"}]}'
            path.write_bytes(bad)
            failed = subprocess.run(cmd, capture_output=True)
            self.assertEqual((failed.returncode, failed.stdout), (2, b""))
            self.assertIn(b"inside batch directory", failed.stderr)
            self.assertEqual(path.read_bytes(), bad)
            self.assertEqual(list(Path(dirpath).iterdir()), [path])
