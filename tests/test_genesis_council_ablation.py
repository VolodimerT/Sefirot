import copy
import json
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory
import unittest

from research.genesis.council import build_council
from research.genesis.council_ablation import evaluate
from test_genesis_forecast import cohort, fixture


def diagnostic_cohort():
    sparse = fixture()
    sparse["match"]["id"] = "TOY-SPARSE"
    sparse["history"][0].update(home_goals=1, away_goals=1)
    control = cohort()
    control["match"]["id"] = "TOY-CONTROL"
    hard = fixture()
    hard["match"]["id"] = "TOY-REFUSED"
    hard["history"].clear()
    return dict(schema="genesis-r2-ablation-input-v1", synthetic=True,
                annotation_method="Toy control, sparse-history and hard-failure scenarios fixed in advance.",
                cases=[dict(sports=sparse, review_expected=True),
                       dict(sports=control, review_expected=False), dict(sports=hard)])


class CouncilAblationTests(unittest.TestCase):
    def test_historian_changes_review_but_not_baseline(self):
        d = diagnostic_cohort()
        report = evaluate(d)
        case = next(c for c in report["cases"] if c["match_id"] == "TOY-SPARSE")
        self.assertEqual((case["full"], case["without"]["historian"]), ("REVIEW", "NO_REVIEW_SIGNAL"))
        self.assertEqual(case["baseline_forecast"], build_council(d["cases"][0]["sports"])["forecast"])
        self.assertEqual(report["all_roles_annotated_metrics"]["tp"], 1)
        self.assertEqual(report["roles"]["historian"]["without_role_annotated_metrics"]["fn"], 1)
        self.assertEqual(report["roles"]["scout"]["changes_decision"], 0)
        self.assertEqual(report["roles"]["scout"]["abstained"], 3)

    def test_ablation_never_weakens_baseline_refusal(self):
        r = evaluate(diagnostic_cohort())
        case = next(c for c in r["cases"] if c["match_id"] == "TOY-REFUSED")
        self.assertEqual(case["full"], "BASELINE_UNAVAILABLE")
        self.assertEqual(set(case["without"].values()), {"BASELINE_UNAVAILABLE"})
        self.assertIsNone(case["baseline_forecast"])

    def test_missing_annotations_never_get_metrics(self):
        d = diagnostic_cohort()
        for c in d["cases"]:
            c.pop("review_expected", None)
        r = evaluate(d)
        self.assertIsNone(r["all_roles_annotated_metrics"])
        self.assertTrue(all(x["without_role_annotated_metrics"] is None for x in r["roles"].values()))

    def test_bad_provenance_duplicate_and_undocumented_label(self):
        d = diagnostic_cohort()
        for mutation, msg in [
            (lambda d: d["cases"][0]["sports"].update(synthetic=False), "provenance"),
            (lambda d: d["cases"].append(copy.deepcopy(d["cases"][0])), "duplicate"),
            (lambda d: d.pop("annotation_method"), "explicit annotation"),
            (lambda d: d["cases"][0].update(review_expected=1), "boolean"),
        ]:
            with self.subTest(msg=msg):
                x = copy.deepcopy(d)
                mutation(x)
                with self.assertRaisesRegex(ValueError, msg):
                    evaluate(x)

    def test_cli_stable_results(self):
        with TemporaryDirectory() as tmp:
            p = Path(tmp) / 'cohort.json'
            p.write_text(json.dumps(diagnostic_cohort()))
            args = [sys.executable, '-m', 'research.genesis.council_ablation', str(p)]
            a = subprocess.check_output(args)
            self.assertEqual(a, subprocess.check_output(args))
            self.assertEqual(json.loads(a)["forecast_delta"], "NONE_BY_DESIGN_NO_OUTCOME_WEIGHTS")
