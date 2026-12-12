"""GENESIS R0 contract regression (synthetic offline fixtures only)."""
import copy
import unittest

from research.genesis.forecast import forecast


def fixture():
    return {
        "synthetic": True,
        "as_of": "2000-01-01T12:00:00Z",
        "match": {
            "id": "TEST-FUTURE", "home": "H", "away": "A", "league": "L",
            "kickoff": "2000-01-02T12:00:00Z", "sport": "football",
            "format": "REGULATION_90", "competition_profile": "MEN",
        },
        "sources": [{"id": "test", "independence_group": "test",
                     "reliability": 1, "enabled": True}],
        "evidence": [],
        "history": [{
            "id": "TEST-HISTORY", "home": "H", "away": "A", "league": "L",
            "competition_profile": "MEN", "kickoff": "1999-12-01T12:00:00Z",
            "finished_at": "1999-12-01T14:00:00Z",
            "received_at": "1999-12-01T14:01:00Z",
            "home_goals": 2, "away_goals": 1, "source_id": "test",
        }],
    }


class GenesisForecastTests(unittest.TestCase):
    def test_sports_only_and_deterministic(self):
        sports = fixture()
        report = forecast(sports)
        self.assertEqual(report, forecast(copy.deepcopy(sports)))
        self.assertEqual(report["status"], "PROVISIONAL")
        self.assertEqual(report["calibration"], "UNCALIBRATED")
        self.assertIn("INSUFFICIENT_HISTORY", report["issues"])
        self.assertIn("MISSING_LINEUP", report["issues"])
        self.assertFalse(report["monetary_permission"])
        self.assertFalse(report["source_rights_verified"])
        self.assertTrue(report["synthetic"])
        p = report["forecast"]["outcomes"]
        self.assertEqual(set(p), {"HOME", "DRAW", "AWAY"})
        self.assertAlmostEqual(sum(p.values()), 1)
        for k, v in p.items():
            low, high = report["sensitivity"]["outcomes"][k]
            self.assertLessEqual(low, v)
            self.assertLessEqual(v, high)
        self.assertEqual(len(report["forecast"]["score_scenarios"]), 5)

    def test_no_history(self):
        sports = fixture()
        sports["history"] = []
        report = forecast(sports)
        self.assertEqual(report["status"], "UNKNOWN")
        self.assertIsNone(report["forecast"])

    def test_postkickoff(self):
        sports = fixture()
        sports["as_of"] = sports["match"]["kickoff"]
        report = forecast(sports)
        self.assertEqual(report["status"], "UNKNOWN")
        self.assertIn("LIVE_FORBIDDEN", report["issues"])

    def test_future_receipt(self):
        sports = fixture()
        sports["history"][0]["received_at"] = "2000-01-03T12:00:00Z"
        report = forecast(sports)
        self.assertEqual(report["status"], "UNKNOWN")
        self.assertIn("TEST-HISTORY", report["excluded_history"])

    def test_target_leakage(self):
        sports = fixture()
        sports["history"][0]["id"] = sports["match"]["id"]
        with self.assertRaises(ValueError):
            forecast(sports)

    def test_market_evidence_rejected(self):
        sports = fixture()
        sports["evidence"] = [{"key": "market_news"}]
        with self.assertRaises(ValueError):
            forecast(sports)

    def test_disabled_source(self):
        sports = fixture()
        sports["sources"][0]["enabled"] = False
        self.assertEqual(forecast(sports)["status"], "UNKNOWN")

    def test_unknown_profile(self):
        sports = fixture()
        sports["match"]["competition_profile"] = "UNKNOWN"
        self.assertEqual(forecast(sports)["status"], "UNKNOWN")


if __name__ == "__main__":
    unittest.main()
