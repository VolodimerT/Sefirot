"""GENESIS R0 contract regression (synthetic offline fixtures only)."""
import copy
import json
import subprocess
import sys
from pathlib import Path
from tempfile import TemporaryDirectory
from datetime import datetime, timedelta, timezone
from hashlib import sha256
import unittest
from unittest.mock import patch

from sefirot.contracts import digest
from research.genesis.forecast import forecast
from research.prediction_edge_v3.models import Config, fit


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


def cohort():
    sports = fixture()
    sports["history"] = []
    start = datetime(1999, 12, 1, 12, tzinfo=timezone.utc)
    for day in range(18):
        home, away = (("H", "A"), ("B", "C"), ("A", "B"), ("C", "H"),
                      ("H", "B"), ("C", "A"))[day % 6]
        kickoff = start + timedelta(days=day)
        identifier = f"TEST-{day}"
        sports["history"].append({
            "id": identifier, "home": home, "away": away,
            "league": "L", "competition_profile": "MEN",
            "kickoff": kickoff.isoformat(),
            "finished_at": (kickoff + timedelta(hours=2)).isoformat(),
            "received_at": (kickoff + timedelta(hours=3)).isoformat(),
            "home_goals": 1 + day % 3, "away_goals": day % 2,
            "source_id": "test",
        })
    return sports


def fits(sports, *, empty=False, alter=None):
    rows = [{**row, "receipt_sha": sha256(row["id"].encode()).hexdigest(),
             "season": 1999, "synthetic": True} for row in sports["history"]]
    if alter is not None:
        alter(rows)
    return [fit(name, rows if not empty else [], cutoff=sports["as_of"], league="L",
                profile="MEN", season=1999, config=Config(min_matches=10, min_team_matches=4))
            for name in ("DC_DYNAMIC_V1", "SOS_LITE_V1")]


def conflict_facts(key, first, second):
    at = "2000-01-01T11:00:00Z"
    return [{"id": identifier, "key": key, "value": value, "kind": "FACT",
             "source_id": "test", "observed_at": at, "published_at": at,
             "received_at": at, "critical": False, "supports": []}
            for identifier, value in (("FACT-A", first), ("FACT-B", second))]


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

    def test_target_alias_rejected(self):
        sports = fixture()
        match = sports["match"]
        row = sports["history"][0]
        row["kickoff"] = match["kickoff"]
        row["home"], row["away"] = row["away"], row["home"]
        with self.assertRaisesRegex(ValueError, "target fixture alias"):
            forecast(sports)

    def test_duplicate_physical_fixture_rejected_despite_ids_roles_offsets(self):
        sports = fixture()
        first = sports["history"][0]
        alias = {**first, "id": "ANOTHER-PROVIDER-ID", "home": "A", "away": "H",
                 "kickoff": "1999-12-01T14:00:00+02:00", "home_goals": 1, "away_goals": 2}
        sports["history"].append(alias)
        with self.assertRaisesRegex(ValueError, "duplicate physical fixture"):
            forecast(sports)

    def test_legitimate_rematch_or_other_competition_not_a_duplicate(self):
        sports = fixture()
        first = sports["history"][0]
        sports["history"] += [
            {**first, "id": "REMATCH", "kickoff": "1999-12-02T12:00:00Z",
             "finished_at": "1999-12-02T14:00:00Z", "received_at": "1999-12-02T14:01:00Z"},
            {**first, "id": "OTHER-COMPETITION", "league": "L2"},
        ]
        report = forecast(sports)
        self.assertEqual(report["status"], "PROVISIONAL")
        self.assertEqual(report["team_games"], [2, 2])
        self.assertIn("OTHER-COMPETITION", report["excluded_history"])

    def test_challenger_duplicate_fixture_fails_closed_without_compare(self):
        sports = cohort()
        def duplicate(rows):
            rows.append({**rows[0], "id": "CHALLENGER-ALIAS"})
        with self.assertRaisesRegex(ValueError, "duplicate physical fixture"):
            forecast(sports, artifacts=fits(sports, alter=duplicate), season=1999)

    def test_unresolved_identity_facts_abstain_for_all_identity_keys(self):
        baseline = {"home_team": "H", "away_team": "A", "format": "REGULATION_90"}
        for key, precise in baseline.items():
            with self.subTest(key=key):
                sports = fixture()
                sports["evidence"] = conflict_facts(key, precise, "NOT-THE-SAME")
                report = forecast(sports)
                self.assertEqual(report["status"], "UNKNOWN")
                self.assertIsNone(report["forecast"])
                self.assertIn("UNRESOLVED_CONFLICT", report["issues"])
                self.assertIn("FIXTURE_IDENTITY_CONFLICT", report["issues"])

    def test_non_identity_conflict_remains_provisional(self):
        sports = fixture()
        sports["evidence"] = conflict_facts("context", "no rain", "rain")
        report = forecast(sports)
        self.assertEqual(report["status"], "PROVISIONAL")
        self.assertIn("UNRESOLVED_CONFLICT", report["issues"])
        self.assertNotIn("FIXTURE_IDENTITY_CONFLICT", report["issues"])

    def test_resolved_identity_supersession_remains_provisional(self):
        sports = fixture()
        sports["evidence"] = conflict_facts("home_team", "OLD-TEAM", "H")
        sports["evidence"][1].update(received_at="2000-01-01T11:15:00Z", supersedes=["FACT-A"])
        report = forecast(sports)
        self.assertEqual(report["status"], "PROVISIONAL")
        self.assertNotIn("UNRESOLVED_CONFLICT", report["issues"])

    def test_four_models_use_same_history(self):
        sports = cohort()
        artifacts = fits(sports)
        report = forecast(sports, artifacts=artifacts, season=1999, compare_models=True)
        compared = report["comparison"]
        self.assertEqual(compared["status"], "RAW_ALL_MODELS")
        self.assertEqual(compared["cohort_size"], 18)
        self.assertFalse(compared["performance_claim"])
        self.assertEqual(compared["calibration"], "UNCALIBRATED")
        self.assertEqual({m["model"] for m in compared["models"]},
                         {"BASELINE_V1", "ELO_DAVIDSON_RECEIPT_V1", "DC_DYNAMIC_V1", "SOS_LITE_V1"})
        for model in compared["models"]:
            self.assertAlmostEqual(sum(model["outcomes"].values()), 1)
        self.assertEqual(report, forecast(sports, artifacts=artifacts, season=1999, compare_models=True))

    def test_challenger_result_mismatch(self):
        sports = cohort()
        a, b = fits(sports, alter=lambda rows: rows[0].update(home_goals=5))
        with self.assertRaisesRegex(ValueError, "cohort/results/provenance"):
            forecast(sports, artifacts=[a, b], season=1999, compare_models=True)

    def test_challenger_receipt_binding_mismatch(self):
        sports = cohort()
        a, _ = fits(sports)
        _, b = fits(sports, alter=lambda rows: rows[0].update(receipt_sha="0"*64))
        with self.assertRaisesRegex(ValueError, "receipt/season"):
            forecast(sports, artifacts=[a, b], season=1999, compare_models=True)

    def test_future_row_in_challenger_fit_rejected(self):
        sports = cohort()
        with self.assertRaisesRegex(ValueError, "future result/receipt"):
            fits(sports, alter=lambda rows: rows[0].update(received_at="2000-01-03T12:00:00Z"))

    def test_synthetic_challengers_not_evaluated_in_non_synthetic_envelope(self):
        sports = cohort()
        artifacts = fits(sports)
        for flag in (False, None):
            with self.subTest(flag=flag):
                if flag is None:
                    sports.pop("synthetic", None)
                else:
                    sports["synthetic"] = flag
                with patch("research.genesis.forecast.predict") as predict:
                    report = forecast(sports, artifacts=artifacts, season=1999)
                predict.assert_not_called()
                self.assertEqual(report["status"], "PROVISIONAL")
                self.assertIsNotNone(report["forecast"])
                self.assertFalse(report["synthetic"])
                for challenger in report["challengers"]:
                    self.assertTrue(challenger["synthetic"])
                    self.assertEqual(challenger["status"], "SYNTHETIC_FIT")
                    self.assertIsNone(challenger["forecast"])

    def test_matched_synthetic_challengers_refused_for_explicit_real_fixture(self):
        sports = cohort()
        artifacts = fits(sports)
        sports["synthetic"] = False
        with patch("research.genesis.forecast.predict") as predict:
            with self.assertRaisesRegex(ValueError, "provenance mismatch"):
                forecast(sports, artifacts=artifacts, season=1999, compare_models=True)
        predict.assert_not_called()

    def test_input_history_order_records_provenance_not_model_instability(self):
        sports = cohort()
        report = forecast(sports)
        sports["history"].reverse()
        reordered = forecast(sports)
        self.assertEqual(report["forecast"], reordered["forecast"])
        self.assertEqual(report["used_history"], reordered["used_history"])
        self.assertNotEqual(report["sports_digest"], reordered["sports_digest"])
        self.assertNotEqual(report["report_hash"], reordered["report_hash"])

    def test_artifact_provenance_boundary_rejects_malformed_or_inconsistent(self):
        sports = cohort()
        base = fits(sports)
        for index, original in enumerate(base):
            for mutation in ("false_header_true_rows", "true_header_false_rows", "mixture",
                             "malformed_row", "missing_row", "malformed_header", "missing_header"):
                for compared in (False, True):
                    with self.subTest(model=original["model"], mutation=mutation, compared=compared):
                        a = copy.deepcopy(original)
                        if mutation == "false_header_true_rows":
                            a["synthetic"] = False
                        elif mutation == "true_header_false_rows":
                            for row in a["rows"]:
                                row["synthetic"] = False
                        elif mutation == "mixture":
                            a["rows"][0]["synthetic"] = False
                        elif mutation == "malformed_row":
                            a["rows"][0]["synthetic"] = 1
                        elif mutation == "missing_row":
                            del a["rows"][0]["synthetic"]
                        elif mutation == "malformed_header":
                            a["synthetic"] = 1
                        else:
                            del a["synthetic"]
                        a["hash"] = digest({key: value for key, value in a.items() if key != "hash"})
                        supplied = base.copy() if compared else [a]
                        if compared:
                            supplied[index] = a
                        with (patch("research.genesis.forecast.predict") as predict,
                              patch("research.genesis.forecast.estimate") as estimate):
                            with self.assertRaisesRegex(ValueError, "artifact.*provenance"):
                                forecast(sports, artifacts=supplied, season=1999, compare_models=compared)
                        predict.assert_not_called()
                        estimate.assert_not_called()

    def test_cli_rejects_synthetic_rows_behind_real_header_in_both_modes(self):
        sports = cohort()
        sports["synthetic"] = False
        artifacts = fits(sports)
        with TemporaryDirectory() as temp:
            root = Path(temp)
            fixture_path = root / "fixture.json"
            fixture_path.write_text(json.dumps(sports), encoding="utf-8")
            cmd = [sys.executable, "-m", "research.genesis.forecast", str(fixture_path), "--season", "1999"]
            for index, a in enumerate(artifacts):
                a["synthetic"] = False
                a["hash"] = digest({key: value for key, value in a.items() if key != "hash"})
                artifact_path = root / f"artifact-{index}.json"
                artifact_path.write_text(json.dumps(a), encoding="utf-8")
                cmd.extend(["--artifact", str(artifact_path)])
            for suffix in ([], ["--compare"]):
                with self.subTest(compare=bool(suffix)):
                    result = subprocess.run(cmd + suffix, capture_output=True, text=True)
                    self.assertNotEqual(result.returncode, 0)
                    self.assertEqual(result.stdout, "")
                    self.assertIn("artifact row provenance contradicts", result.stderr)

    def test_consistent_nonsynthetic_payload_remains_compute_eligible(self):
        sports = cohort()
        sports["synthetic"] = False
        artifacts = fits(sports, alter=lambda rows: [row.update(synthetic=False) for row in rows])
        for compare in (False, True):
            with self.subTest(compare=compare):
                report = forecast(sports, artifacts=artifacts, season=1999, compare_models=compare)
                self.assertFalse(report["synthetic"])
                self.assertFalse(report["source_rights_verified"])
                self.assertTrue(all(a["forecast"] for a in report["challengers"]))
                if compare:
                    self.assertEqual(report["comparison"]["status"], "RAW_ALL_MODELS")

    def test_compare_provenance_is_explicit(self):
        sports = cohort()
        artifacts = fits(sports)
        del sports["synthetic"]
        with self.assertRaisesRegex(ValueError, "explicit cohort provenance"):
            forecast(sports, artifacts=artifacts, season=1999, compare_models=True)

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
