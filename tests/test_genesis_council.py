"""Regression checks of R2's executable football-only arbitration."""
import copy
import json
import subprocess
import sys
import unittest

from research.genesis.council import _council, build_council
from research.genesis.forecast import forecast
from test_genesis_forecast import cohort, conflict_facts, fits, fixture


class CouncilTests(unittest.TestCase):
    def test_report_is_deterministic_and_keeps_r0(self):
        sports = fixture()
        r0 = forecast(sports)
        report = build_council(sports)
        self.assertEqual(report, build_council(copy.deepcopy(sports)))
        self.assertEqual(report["r0_report_hash"], r0["report_hash"])
        self.assertEqual(report["forecast"]["outcomes"], r0["forecast"]["outcomes"])
        self.assertEqual(report["status"], "PROVISIONAL")
        self.assertEqual(len(report["roles"]), 12)
        self.assertFalse(report["source_rights_verified"])
        self.assertTrue(report["synthetic"])
        self.assertGreater(report["roles"]["statistician"]["metrics"]["entropy_bits"], 0)

    def test_unknown_at_kickoff(self):
        sports = fixture()
        sports["as_of"] = sports["match"]["kickoff"]
        report = build_council(sports)
        self.assertEqual(report["status"], "UNKNOWN")
        self.assertIsNone(report["forecast"])
        self.assertEqual(report["roles"]["chief_analyst"]["status"], "ABSTAIN")

    def test_temporal_history_exclusion(self):
        sports = fixture()
        sports["history"][0]["received_at"] = "2000-01-03T12:00:00Z"
        report = build_council(sports)
        self.assertEqual(report["status"], "UNKNOWN")
        self.assertEqual(report["roles"]["historian"]["metrics"]["excluded"], 1)

    def test_market_evidence_rejected_by_entry_point(self):
        sports = fixture()
        sports["evidence"] = [{"key": "market_news"}]
        with self.assertRaisesRegex(ValueError, "market evidence"):
            build_council(sports)

    def test_abstains_on_missing_specialist_evidence(self):
        roles = build_council(fixture())["roles"]
        for role in ("tactician", "scout", "context_analyst", "researcher"):
            self.assertEqual(roles[role]["status"], "ABSTAIN")
        self.assertEqual(roles["simulator"]["metrics"]["method"], "SCORE_SCENARIOS_FROM_R0_NOT_SIMULATION")

    def test_model_disagreement_does_not_override_baseline(self):
        # Isolated test of arbitration, not a trained challenger artifact.
        r0 = forecast(fixture())
        r0["challengers"] = [{"model": "DC", "artifact_hash": "test-id", "synthetic": True,
                              "status": "TEST_ONLY", "forecast": {
                                  "outcomes": {"HOME": 0.01, "DRAW": 0.01, "AWAY": 0.98}}}]
        report = _council(r0)
        self.assertTrue(report["roles"]["chief_analyst"]["metrics"]["disagreement"])
        self.assertEqual(report["forecast"]["outcomes"], r0["forecast"]["outcomes"])
        self.assertEqual(report["roles"]["researcher"]["metrics"]["comparisons"][0]["model"], "DC")

    def test_distinguishes_eligible_from_same_cohort_challengers(self):
        sports = cohort()
        artifacts = fits(sports)
        for matched, expected_count in ((False, 2), (True, 3)):
            with self.subTest(matched=matched):
                report = build_council(sports, artifacts=artifacts, season=1999, compare_models=matched)
                metrics = report["roles"]["researcher"]["metrics"]
                self.assertIs(metrics["same_cohort"], matched)
                self.assertIn("MATCHED_MODELS" if matched else "ELIGIBLE_CHALLENGERS", metrics["hypothesis"])
                self.assertEqual(len(metrics["comparisons"]), expected_count)
                self.assertTrue(all(row["same_cohort"] is matched for row in metrics["comparisons"]))

    def test_identity_conflict_propagates_through_entry_point(self):
        sports = fixture()
        sports["evidence"] = conflict_facts("home_team", "H", "OTHER")
        report = build_council(sports)
        self.assertEqual(report["status"], "UNKNOWN")
        self.assertIsNone(report["forecast"])
        self.assertIn("FIXTURE_IDENTITY_CONFLICT", report["roles"]["data_inspector"]["metrics"]["issues"])

    def test_synthetic_challenger_is_excluded_from_real_report(self):
        r0 = forecast(fixture())
        r0["synthetic"] = False
        r0["challengers"] = [{"model": "DC", "artifact_hash": "test-id", "synthetic": True,
                              "status": "TEST_ONLY", "forecast": {}}]
        roles = _council(r0)["roles"]
        self.assertEqual(roles["researcher"]["status"], "ABSTAIN")
        self.assertEqual(roles["critic"]["metrics"]["ignored_challengers"][0]["reason"], "SYNTHETIC_FIT")

    def test_cli(self):
        completed = subprocess.run(
            [sys.executable, "-m", "research.genesis.council", "/dev/stdin"],
            input=json.dumps(fixture()), check=True, capture_output=True, text=True)
        self.assertEqual(json.loads(completed.stdout), build_council(fixture()))


if __name__ == "__main__":
    unittest.main()
