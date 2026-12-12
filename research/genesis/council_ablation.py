"""Offline ablation of Council review diagnostics; 1X2 forecasts stay frozen."""
import argparse
import json
from pathlib import Path

from research.genesis.council import MATERIAL_TV, build_council
from research.genesis.forward import read
from sefirot.contracts import digest, strict

RULES_VERSION = "GENESIS_REVIEW_DIAGNOSTICS_V1"
ROLE_RULES = {
    "historian": "FEWER_THAN_FOUR_GAMES_FOR_AT_LEAST_ONE_TEAM",
    "statistician": "TOP_TWO_PROBABILITIES_LESS_THAN_0_05_APART",
    "critic": "STRESS_WIDTH_ABOVE_0_18",
    "researcher": "MATCHED_CHALLENGER_MATERIAL_SHIFT_OR_LEADER_FLIP",
}


def signal(role, value):
    """Return independent review reasons, never a voting weight."""
    if value["status"] != "COMPUTED" or role not in ROLE_RULES:
        return None
    m = value["metrics"]
    triggered = False
    if role == "historian":
        g = m["team_games"]
        triggered = g is not None and min(g) < 4
    elif role == "statistician":
        triggered = m["leader_gap"] < 0.05
    elif role == "critic":
        triggered = max(m["stress_width"].values()) > 0.18
    elif role == "researcher":
        triggered = any(c["same_cohort"] and (
            c["total_variation"] >= MATERIAL_TV or c["leader_changed"]
        ) for c in m["comparisons"])
    return ROLE_RULES[role] if triggered else None


def _effective(status, signals, omit=None):
    if status != "PROVISIONAL":
        return "BASELINE_UNAVAILABLE"
    return "REVIEW" if any(role != omit for role in signals) else "NO_REVIEW_SIGNAL"


def _stats(pairs):
    # Refusing a football result is a hard gate and outside this binary task.
    rows = [(decision == "REVIEW", label) for decision, label in pairs
            if label is not None and decision != "BASELINE_UNAVAILABLE"]
    if not rows:
        return None
    tp = sum(pred and label for pred, label in rows)
    fp = sum(pred and not label for pred, label in rows)
    fn = sum(not pred and label for pred, label in rows)
    tn = sum(not pred and not label for pred, label in rows)
    return dict(annotated=len(rows), tp=tp, fp=fp, fn=fn, tn=tn,
                precision=tp/(tp+fp) if tp+fp else None, recall=tp/(tp+fn) if tp+fn else None)


def evaluate(cohort):
    strict(cohort, ("schema", "synthetic", "cases"), ("annotation_method",))
    if cohort["schema"] != "genesis-r2-ablation-input-v1" or type(cohort["synthetic"]) is not bool:
        raise ValueError("recognized schema and explicit boolean synthetic required")
    cases = cohort["cases"]
    if not isinstance(cases, list) or not cases:
        raise ValueError("at least one case required")
    seen = set()
    runs = []
    roles = {}
    for case in cases:
        strict(case, ("sports",), ("artifacts", "season", "review_expected"))
        sports, label = case["sports"], case.get("review_expected")
        if not isinstance(sports, dict) or sports.get("synthetic") is not cohort["synthetic"]:
            raise ValueError("mixed or undeclared case provenance")
        if label is not None and (type(label) is not bool
                or not isinstance(cohort.get("annotation_method"), str)
                or not cohort["annotation_method"].strip()):
            raise ValueError("review labels require a boolean and an explicit annotation method")
        artifacts, season = case.get("artifacts", []), case.get("season")
        if (not isinstance(artifacts, list) or bool(artifacts) != (season is not None)
                or (season is not None and type(season) is not int)):
            raise ValueError("matched comparison requires artifacts and integer season together")
        c = build_council(sports, artifacts=artifacts, season=season, compare_models=bool(artifacts))
        key = c["match_id"]
        if key in seen:
            raise ValueError("duplicate target match in cohort")
        seen.add(key)
        role_outputs = c["roles"]
        found = {k: s for k, v in role_outputs.items() if (s := signal(k, v)) is not None}
        for key_role, out in role_outputs.items():
            rec = roles.setdefault(key_role, {"computed": 0, "abstained": 0,
                                             "triggered": 0, "changes_decision": 0})
            rec["computed"] += out["status"] == "COMPUTED"
            rec["abstained"] += out["status"] == "ABSTAIN"
            rec["triggered"] += key_role in found
        out = {
            "match_id": key, "council_hash": c["council_hash"], "r0_report_hash": c["r0_report_hash"],
            "baseline_forecast": c["forecast"], "baseline_forecast_sha256": digest(c["forecast"]),
            "active_signals": found, "role_status": {k: v["status"] for k, v in role_outputs.items()},
            "abstain_reasons": {k: v["reason"] for k, v in role_outputs.items() if v["status"] == "ABSTAIN"},
            "review_expected": label, "full": _effective(c["status"], found), "without": {},
        }
        for k in sorted(role_outputs):
            decision = _effective(c["status"], found, omit=k)
            out["without"][k] = decision
            roles[k]["changes_decision"] += decision != out["full"]
        runs.append(out)

    runs.sort(key=lambda r: r["match_id"])
    full = _stats((r["full"], r["review_expected"]) for r in runs)
    for key, row in roles.items():
        row["function"] = RULES_VERSION if key in ROLE_RULES else "INFORMATION_ONLY_NO_REVIEW_VOTE"
        row["without_role_annotated_metrics"] = _stats(
            (r["without"][key], r["review_expected"]) for r in runs)
    report = {
        "schema": "genesis-r2-review-ablation-report-v1", "synthetic": cohort["synthetic"],
        "rules": RULES_VERSION, "annotation_method": cohort.get("annotation_method"),
        "annotation_independence_verified": False, "scope": "DIAGNOSTIC_REVIEW_ONLY",
        "forecast_delta": "NONE_BY_DESIGN_NO_OUTCOME_WEIGHTS",
        "limitations": [
            "Review-signal changes are not changes to probabilities.",
            "Hard baseline refusal is not ablated. No source clearance or match outcome accuracy claim.",
            "Counts without independent review labels are descriptive; synthetic labels only test mechanics.",
        ],
        "cases": runs, "roles": roles, "all_roles_annotated_metrics": full,
    }
    report["report_sha256"] = digest(report)
    return report


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("cohort", type=Path)
    args = parser.parse_args(argv)
    try:
        report = evaluate(read(args.cohort.read_bytes()))
        print(json.dumps(report, ensure_ascii=False, sort_keys=True, indent=2, allow_nan=False))
    except (OSError, ValueError, KeyError, TypeError) as exc:
        parser.error(str(exc))


if __name__ == "__main__":
    main()
