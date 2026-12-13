"""Focused native model card tests. Fixtures are fabricated, not live data."""
from copy import deepcopy
from datetime import datetime, timedelta, timezone
import json
from pathlib import Path
import sys
import unittest

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "android/app/src/main/python"))
import android_models as native
from research.genesis import forward as f
from research.genesis.forecast import forecast
from research.prediction_edge_v3.models import fit


class ModelCardsTest(unittest.TestCase):
    def setUp(self):
        self.sports = json.loads((ROOT / "demo-synthetic-sports.json").read_text())
        self.cutoff = datetime(2000, 1, 1, 12, tzinfo=timezone.utc)

    def with_history(self):
        source = self.sports["history"][0]
        for i in range(1, 81):
            start = self.cutoff - timedelta(days=i, hours=4)
            h, a = (("H", "A"), ("H", "C"), ("D", "A"), ("D", "C"))[i % 4]
            self.sports["history"].append(dict(
                source, id=f"history-{i}", home=h, away=a, kickoff=f.z(start),
                finished_at=f.z(start + timedelta(hours=2)),
                received_at=f.z(start + timedelta(hours=3)),
                home_goals=i % 4, away_goals=i % 3))

    def fits(self):
        rows = [dict(x, season=1999, synthetic=True, receipt_sha="b" * 64)
                for x in self.sports["history"]]
        return [fit(m, rows, cutoff=self.sports["as_of"], league="L", profile="MEN",
                    season=1999) for m in ("DC_DYNAMIC_V1", "SOS_LITE_V1")]

    def test_empty_fit_explicit_and_baseline_unchanged(self):
        before = deepcopy(self.sports)
        card = native.compare(self.sports)
        self.assertEqual(card["models"][0]["outcomes"],
                         forecast(self.sports)["forecast"]["outcomes"])
        self.assertEqual([r["status"] for r in card["models"]],
                         ["RAW", "INSUFFICIENT_HISTORY", "NO_FROZEN_FIT", "NO_FROZEN_FIT"])
        self.assertTrue(card["synthetic"])
        self.assertFalse(card["performance_claim"])
        self.assertFalse(card["model_update_permitted"])
        self.assertEqual(self.sports, before)

    def test_late_result_cannot_steer_any_available_model(self):
        self.with_history()
        before = native.compare(self.sports)
        hidden = dict(self.sports["history"][0], id="late-receipt", kickoff="1999-12-31T08:00:00Z",
                      finished_at="1999-12-31T10:00:00Z", received_at="2000-01-01T12:00:01Z",
                      home_goals=48)
        self.sports["history"].append(hidden)
        after = native.compare(self.sports)
        self.assertEqual(before["models"], after["models"])
        self.assertEqual(before["cohort_size"], after["cohort_size"])
        self.assertEqual(after["models"][1]["status"], "RAW")
        self.sports["history"][-1].update(kickoff=self.sports["match"]["kickoff"])
        self.sports["history"][-1].update(finished_at="2000-01-02T14:00:00Z",
                                           received_at="2000-01-02T14:01:00Z")
        with self.assertRaisesRegex(ValueError, "target fixture alias"):
            native.compare(self.sports)

    def test_frozen_same_cohort_cards_and_mixed_data_rejected(self):
        self.with_history()
        fits = self.fits()
        card = native.compare(self.sports, artifacts=fits, season=1999)
        actual = forecast(self.sports, artifacts=fits, season=1999, compare_models=True)["comparison"]
        self.assertEqual(card["models"], actual["models"])
        self.assertEqual(card["cohort_digest"], actual["cohort_digest"])
        self.assertEqual(card["cohort_size"], 81)
        self.assertEqual(card["status"], "RAW_ALL_MODELS")
        self.assertEqual([r["status"] for r in card["models"]],
                         ["RAW", "RAW", "SHADOW_ONLY", "SHADOW_ONLY"])
        for row in card["models"]:
            self.assertAlmostEqual(sum(row["outcomes"].values()), 1.0)
        other = deepcopy(self.sports)
        other["history"][0]["home_goals"] += 1
        with self.assertRaisesRegex(ValueError, "cohort/results/provenance mismatch"):
            native.compare(other, artifacts=fits, season=1999)
        with self.assertRaises(ValueError):
            native.compare(self.sports, artifacts=fits[:1], season=1999)
        forged = deepcopy(fits)
        forged[0]["synthetic"] = False
        with self.assertRaisesRegex(ValueError, "provenance"):
            native.compare(self.sports, artifacts=forged, season=1999)

    def test_post_kickoff_input_rejected(self):
        self.sports["as_of"] = self.sports["match"]["kickoff"]
        with self.assertRaisesRegex(ValueError, "pre-match input cutoff"):
            native.compare(self.sports)


if __name__ == "__main__":
    unittest.main()
