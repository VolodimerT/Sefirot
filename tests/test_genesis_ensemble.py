import copy
import json
import subprocess
import sys
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path
from tempfile import TemporaryDirectory

from research.genesis.ensemble import MODELS, OUTCOMES, SPLITS, evaluate
from sefirot.contracts import digest


def fixture():
    start = datetime(2001, 1, 1, 12, tzinfo=timezone.utc)
    rows = []
    for index, count in enumerate((12, 6, 6)):
        for offset in range(count):
            ident = f"{SPLITS[index]}-{offset}"
            kickoff = start + timedelta(days=index*20 + offset)
            as_of = kickoff - timedelta(hours=4)
            winner = offset % 3
            cohort = digest({"id": ident, "as_of": as_of.isoformat()})
            vectors = {}
            for model, strongest in zip(MODELS, (.6, .55, .8, .65)):
                p = [(1-strongest)/2] * 3
                p[winner] = strongest
                vectors[model] = {"p": p, "as_of": as_of.isoformat(), "cohort_digest": cohort,
                                  "available_at": (kickoff - timedelta(hours=3)).isoformat()}
            rows.append({
                "id": ident, "split": SPLITS[index], "synthetic": True, "vectors": vectors,
                "kickoff": kickoff.isoformat(), "finished_at": (kickoff+timedelta(hours=2)).isoformat(),
                "received_at": (kickoff+timedelta(hours=3)).isoformat(),
                "cohort_digest": cohort, "outcome": OUTCOMES[winner],
            })
    return {"schema": "genesis-ensemble-input-v1", "synthetic": True, "rows": rows}


class EnsembleTests(unittest.TestCase):
    def test_fit_calibration_and_paired_metrics_are_separate(self):
        payload = fixture()
        report = evaluate(payload)
        self.assertEqual(report["status"], "EVALUATED_SYNTHETIC_ONLY")
        self.assertEqual(report["counts"], dict(zip(SPLITS, (12, 6, 6))))
        self.assertFalse(report["performance_claim"])
        self.assertEqual(sum(report["raw_fit"]["weights"].values()), 1)
        self.assertEqual(report["raw_fit"]["weights"]["DC_DYNAMIC_V1"], 1)
        self.assertEqual(report["calibration"]["temperature"], .8)
        self.assertEqual(report["holdout"]["n"], 6)
        self.assertAlmostEqual(report["holdout"]["baseline"]["brier"], .24)
        self.assertAlmostEqual(report["holdout"]["ensemble_raw"]["paired_delta_vs_baseline"]["brier"], -.18)
        payload["rows"].reverse()
        self.assertEqual(evaluate(payload), report)

    def test_holdout_outcomes_do_not_change_weights_or_temperature(self):
        payload = fixture()
        a = evaluate(payload)
        for row in payload["rows"]:
            if row["split"] == "HOLDOUT":
                row["outcome"] = OUTCOMES[(OUTCOMES.index(row["outcome"]) + 1) % 3]
        b = evaluate(payload)
        self.assertEqual(a["raw_fit"], b["raw_fit"])
        self.assertEqual(a["calibration"], b["calibration"])
        self.assertGreater(b["holdout"]["ensemble_calibrated"]["paired_delta_vs_baseline"]["log_loss"], 0)

    def test_calibration_results_do_not_change_weights(self):
        payload = fixture()
        a = evaluate(payload)
        for row in payload["rows"]:
            if row["split"] == "CALIBRATION":
                row["outcome"] = OUTCOMES[(OUTCOMES.index(row["outcome"]) + 1) % 3]
        b = evaluate(payload)
        self.assertEqual(a["raw_fit"], b["raw_fit"])
        self.assertNotEqual(a["calibration"]["temperature"], b["calibration"]["temperature"])

    def test_duplicate_and_time_overlap_fail_closed(self):
        data = fixture()
        data["rows"][-1]["id"] = data["rows"][0]["id"]
        with self.assertRaisesRegex(ValueError, "duplicate fixture"):
            evaluate(data)
        for early, late in ((11, 12), (17, 18)):
            data = fixture()
            late_cutoff = data["rows"][late]["vectors"][MODELS[0]]["as_of"]
            data["rows"][early]["received_at"] = late_cutoff
            with self.assertRaisesRegex(ValueError, "strictly before"):
                evaluate(data)

    def test_invalid_vectors_and_unavailable_prediction(self):
        for p in ([-.1, .6, .5], [.2, .2, .2], [.6, .4, True], [float("nan"), .5, .5], [.5, .5]):
            with self.subTest(p=p):
                data = fixture()
                data["rows"][0]["vectors"][MODELS[0]]["p"] = p
                with self.assertRaises(ValueError):
                    evaluate(data)
        data = fixture()
        data["rows"][0]["vectors"][MODELS[0]]["available_at"] = data["rows"][0]["kickoff"]
        with self.assertRaisesRegex(ValueError, "unavailable before kickoff"):
            evaluate(data)

    def test_requires_same_cohort_and_pre_match_as_of(self):
        data = fixture()
        data["rows"][0]["vectors"][MODELS[0]]["cohort_digest"] = "0"*64
        with self.assertRaisesRegex(ValueError, "cohort mismatch"):
            evaluate(data)
        data = fixture()
        entry = data["rows"][0]["vectors"][MODELS[0]]
        entry["as_of"] = entry["available_at"]
        with self.assertRaisesRegex(ValueError, "as_of mismatch"):
            evaluate(data)

    def test_no_holdout_or_unadmitted_input_is_never_evaluated(self):
        data = fixture()
        data["rows"] = [r for r in data["rows"] if r["split"] != "HOLDOUT"]
        report = evaluate(data)
        self.assertEqual(report["status"], "INSUFFICIENT_DATA")
        self.assertEqual(report["missing"], ["HOLDOUT"])
        self.assertIsNone(report["holdout"])
        data["synthetic"] = False
        with self.assertRaisesRegex(ValueError, "only explicitly synthetic"):
            evaluate(data)
        data["synthetic"] = True
        data["rows"][0]["synthetic"] = 1
        with self.assertRaisesRegex(ValueError, "explicitly be synthetic"):
            evaluate(data)

    def test_actual_cli_success_and_fail_closed(self):
        with TemporaryDirectory() as work:
            path = Path(work)/"cohort.json"
            data = fixture()
            path.write_text(json.dumps(data), encoding="utf-8")
            command = [sys.executable, "-m", "research.genesis.ensemble", str(path)]
            run = subprocess.run(command, capture_output=True, text=True, check=True)
            self.assertEqual(json.loads(run.stdout), evaluate(data))
            duplicate = copy.deepcopy(data["rows"][0])
            data["rows"].append(duplicate)
            path.write_text(json.dumps(data), encoding="utf-8")
            run = subprocess.run(command, capture_output=True, text=True)
            self.assertEqual(run.returncode, 2)
            self.assertEqual(run.stdout, "")
            self.assertIn("duplicate fixture", run.stderr)


if __name__ == "__main__":
    unittest.main()
