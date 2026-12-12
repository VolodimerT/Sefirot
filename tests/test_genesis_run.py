"""One-entry-point integration tests on synthetic GENESIS inputs."""
import json
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from research.genesis.run import run
from test_genesis_forecast import cohort, fits, fixture
from test_genesis_world import cohort as world_cohort


class RunTests(unittest.TestCase):
    def test_quick_invokes_r0_only(self):
        with patch("research.genesis.run.build_world") as world:
            with patch("research.genesis.run._council") as council:
                report = run(fixture(), mode="quick")
        self.assertEqual(report["status"], "PROVISIONAL")
        self.assertIsNone(report["council"])
        self.assertIsNone(report["world"])
        world.assert_not_called()
        council.assert_not_called()

    def test_standard_shares_r0_report_with_council(self):
        quick = run(fixture(), mode="quick")
        report = run(fixture())
        self.assertEqual(report["r0"], quick["r0"])
        self.assertEqual(report["council"]["r0_report_hash"], report["r0"]["report_hash"])
        self.assertIsNone(report["world"])
        self.assertFalse(report["source_rights_verified"])

    def test_deep_uses_standard_bounded_world_defaults(self):
        report = run(world_cohort(), mode="deep")
        self.assertEqual(report["world"]["simulation"]["draws"], 1000)
        self.assertEqual(report["world"]["simulation"]["seed"], 0)
        self.assertEqual(report["world_provenance"]["relation"], "SAME_R0_REPORT")

    def test_research_can_run_world_without_claiming_comparison(self):
        report = run(world_cohort(), mode="research", seed=23, draws=45)
        self.assertEqual(report["world"]["simulation"]["draws"], 45)
        self.assertEqual(report["world"]["simulation"]["seed"], 23)
        self.assertEqual(report["matched_comparison"],
                         {"status": "INCOMPLETE", "reason": "NO_MATCHED_FROZEN_FITS"})

    def test_matched_research_keeps_distinct_world_provenance(self):
        sports = cohort()
        artifacts = fits(sports)
        report = run(sports, mode="research", artifacts=artifacts, season=1999)
        self.assertEqual(report, run(sports, mode="research", artifacts=artifacts[::-1], season=1999))
        self.assertEqual(report["matched_comparison"], report["r0"]["comparison"])
        self.assertEqual(report["council"]["r0_report_hash"], report["r0"]["report_hash"])
        deep = run(sports, mode="deep")
        self.assertEqual(report["world"], deep["world"])
        self.assertNotEqual(report["world"]["r0_report_hash"], report["r0"]["report_hash"])
        self.assertEqual(report["world_provenance"], {
            "relation": "BASELINE_VIEW_WITHOUT_CHALLENGERS",
            "world_r0_report_hash": deep["r0"]["report_hash"],
        })

    def test_unknown_stays_unknown_and_no_false_research_completion(self):
        sports = cohort()
        artifacts = fits(sports)
        sports["as_of"] = sports["match"]["kickoff"]
        report = run(sports, mode="research", artifacts=artifacts, season=1999)
        self.assertEqual(report["status"], "UNKNOWN")
        self.assertIsNone(report["world"]["simulation"])
        self.assertEqual(report["matched_comparison"],
                         {"status": "INCOMPLETE", "reason": "R0_BASELINE_UNAVAILABLE"})

    def test_options_are_rejected_outside_their_mode_and_fits_must_be_matched(self):
        with self.assertRaisesRegex(ValueError, "require research mode"):
            run(fixture(), mode="deep", draws=1)
        with self.assertRaisesRegex(ValueError, "both frozen artifacts and a season"):
            run(fixture(), mode="research", season=1999)
        with self.assertRaisesRegex(ValueError, "one frozen DC and one frozen SOS"):
            run(fixture(), mode="research", artifacts=[{"model": "DC_DYNAMIC_V1"}], season=1999)

    def test_cli_stable_output_in_all_modes(self):
        sports = world_cohort()
        with TemporaryDirectory() as tmp:
            path = Path(tmp, "sports.json")
            path.write_text(json.dumps(sports), encoding="utf-8")
            for mode in ("quick", "standard", "deep", "research"):
                with self.subTest(mode=mode):
                    args = [sys.executable, "-m", "research.genesis.run", str(path), "--mode", mode]
                    first = subprocess.check_output(args, text=True)
                    self.assertEqual(first, subprocess.check_output(args, text=True))
                    self.assertEqual(json.loads(first), run(sports, mode=mode))

    def test_cli_requires_explicit_boolean_provenance_in_all_modes(self):
        for mode in ("quick", "standard", "deep", "research"):
            for invalid in ("missing", "false", 0, None):
                with self.subTest(mode=mode, invalid=invalid):
                    sports = fixture()
                    if invalid == "missing":
                        del sports["synthetic"]
                    else:
                        sports["synthetic"] = invalid
                    proc = subprocess.run([sys.executable, "-m", "research.genesis.run",
                                           "/dev/stdin", "--mode", mode],
                                          input=json.dumps(sports), capture_output=True, text=True)
                    self.assertEqual(proc.returncode, 2)
                    self.assertEqual(proc.stdout, "")
                    self.assertIn("requires explicit boolean provenance", proc.stderr)

    def test_cli_rejects_inapplicable_option_without_false_result(self):
        proc = subprocess.run([sys.executable, "-m", "research.genesis.run", "/dev/stdin",
                               "--mode", "quick", "--draws", "5"], input=json.dumps(fixture()),
                              capture_output=True, text=True)
        self.assertEqual(proc.returncode, 2)
        self.assertEqual(proc.stdout, "")
        self.assertIn("require research mode", proc.stderr)


if __name__ == "__main__":
    unittest.main()
