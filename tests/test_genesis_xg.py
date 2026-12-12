import copy
from pathlib import Path
import subprocess
import sys
import unittest

from research.genesis.forward import read
from research.genesis.xg import benchmark, geometry_bucket


FIXTURE = Path(__file__).parent / "fixtures" / "genesis-xg-synthetic.json"


class XGTests(unittest.TestCase):
    def setUp(self):
        self.doc = read(FIXTURE.read_bytes())

    def test_cli_is_deterministic_and_scores_later_matches(self):
        cmd = [sys.executable, "-m", "research.genesis.xg", str(FIXTURE)]
        first = subprocess.check_output(cmd)
        self.assertEqual(first, subprocess.check_output(cmd))
        report = read(first)
        self.assertEqual(report["status"], "EVALUATED")
        self.assertEqual(report["scope"], "SYNTHETIC_LAB")
        self.assertEqual((report["training_shots"], report["holdout_shots"]), (50, 30))
        self.assertEqual((report["training_matches"], report["holdout_matches"]), (5, 3))
        self.assertLess(report["metrics"]["geometry_xg"]["brier"],
                        report["metrics"]["training_global_rate"]["brier"])

    def test_holdout_labels_cannot_change_fit_or_predictions(self):
        before = benchmark(self.doc)
        for row in self.doc["shots"]:
            if row["kickoff"] >= self.doc["training_cutoff"]:
                row["goal"] = not row["goal"]
        after = benchmark(self.doc)
        self.assertEqual(before["fit_sha256"], after["fit_sha256"])
        self.assertEqual(before["predictions"], after["predictions"])
        self.assertNotEqual(before["metrics"], after["metrics"])

    def test_late_training_receipt_excluded_never_moved_to_holdout(self):
        row = self.doc["shots"][0]
        row["label_observed_at"] = self.doc["training_cutoff"]
        result = benchmark(self.doc)
        self.assertEqual(result["training_shots"], 49)
        self.assertEqual(result["holdout_shots"], 30)
        self.assertEqual(result["excluded"], {"LATE_TRAINING_RECEIPT": 1})

    def test_no_holdout_receipt_at_evaluation_cutoff(self):
        self.doc["shots"][-1]["features_observed_at"] = self.doc["evaluation_cutoff"]
        result = benchmark(self.doc)
        self.assertEqual(result["holdout_shots"], 29)
        self.assertEqual(result["excluded"], {"OUTSIDE_EVALUATION_WINDOW": 1})

    def test_unseen_bucket_falls_back_and_penalties_excluded(self):
        self.doc["shots"][0]["kind"] = "PENALTY"
        self.doc["shots"][-1].update(x=95, y=43)
        r = benchmark(self.doc)
        self.assertEqual(r["excluded"], {"NOT_OPEN_PLAY": 1})
        row = next(p for p in r["predictions"] if (p["match_id"], p["shot_id"]) ==
                   ("synthetic-8", "shot-10"))
        self.assertTrue(row["fallback_global_rate"])
        self.assertEqual(row["xg"], r["fit"]["global_rate"])

    def test_data_fail_closed(self):
        for key, value, msg in (
            ("synthetic", False, "provenance"),
            ("x", float("nan"), "finite number"),
            ("features_observed_at", "2024-01-01T00:00:00Z", "chronology"),
            ("goal", 1, "boolean"),
            ("shot_id", "shot-02", "duplicate"),
            ("kickoff", "2024-12-31T23:59:00Z", "inconsistent kickoff"),
        ):
            with self.subTest(key=key):
                doc = copy.deepcopy(self.doc)
                doc["shots"][0][key] = value
                with self.assertRaisesRegex(ValueError, msg):
                    benchmark(doc)

    def test_small_training_cohort_has_no_fit(self):
        self.doc["shots"] = self.doc["shots"][40:]
        r = benchmark(self.doc)
        self.assertEqual(r["status"], "INSUFFICIENT_SAMPLE")
        self.assertIsNone(r["metrics"])
        self.assertEqual(r["predictions"], [])

    def test_pitch_symmetry_and_goal_line_guard(self):
        self.assertEqual(geometry_bucket(93, 18), geometry_bucket(93, 50))
        self.assertNotEqual(geometry_bucket(98, 34), geometry_bucket(78, 48))
        with self.assertRaisesRegex(ValueError, "goal line"):
            geometry_bucket(105, 34)
