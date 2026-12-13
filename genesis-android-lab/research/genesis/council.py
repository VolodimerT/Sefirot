"""R2 offline Council over the football-only R0 forecast contract."""

import argparse
import json
from math import fsum, isclose, isfinite, log2
from pathlib import Path

from sefirot.contracts import digest, time
from research.genesis.forecast import forecast

OUTCOMES = ("HOME", "DRAW", "AWAY")
MATERIAL_TV = 0.10


def _prob(p):
    return type(p) in (int, float) and isfinite(p) and 0 <= p <= 1


def _outcomes(entry):
    p = entry["outcomes"]
    if set(p) != set(OUTCOMES) or not all(map(_prob, p.values())):
        raise ValueError("invalid 1X2 probabilities")
    if not isclose(fsum(p.values()), 1, rel_tol=0, abs_tol=1e-9):
        raise ValueError("1X2 mass is not normalized")
    return {key: p[key] for key in OUTCOMES}


def _leader(p):
    maximum = max(p.values())
    return [key for key in OUTCOMES if isclose(p[key], maximum, rel_tol=0, abs_tol=1e-12)]


def _tv(a, b):
    return 0.5 * fsum(abs(a[k] - b[k]) for k in OUTCOMES)


def build_council(sports, *, artifacts=(), season=None, mode="standard", compare_models=False):
    """Generate a dated R0 snapshot, then derive traceable R2 findings.

    No performance or source-admission claim. Arbitration retains the baseline,
    and does not blend weights without validation. The R0 snapshots are generated
    locally, never accepted as untrusted precomputed probabilities.
    """
    if mode != "standard":
        raise ValueError("only the standard Council mode is implemented")
    return _council(forecast(sports, artifacts=artifacts, season=season, compare_models=compare_models))


def _council(report):
    roles = {}

    def add(role, **metrics):
        roles[role] = {"status": "COMPUTED", "metrics": metrics}

    def abstain(role, reason):
        roles[role] = {"status": "ABSTAIN", "reason": reason}

    abstain("tactician", "CUTOFF_VERIFIED_STYLE_FEATURES_UNAVAILABLE")
    abstain("scout", "CUTOFF_VERIFIED_PLAYER_PROFILES_UNAVAILABLE")
    abstain("context_analyst", "CUTOFF_VERIFIED_CONTEXT_FEATURES_UNAVAILABLE")
    add("data_inspector", issues=report["issues"], synthetic=report["synthetic"],
        source_rights_verified=report["source_rights_verified"])
    add("historian", used=len(report.get("used_history", [])),
        excluded=len(report.get("excluded_history", [])), team_games=report.get("team_games"))
    result = {
        "schema": "genesis-r2-council-v1", "as_of": report["as_of"],
        "match_id": report["match"]["id"], "r0_report_hash": report["report_hash"],
        "synthetic": report["synthetic"], "source_rights_verified": report["source_rights_verified"],
        "scope": "OFFLINE_RESEARCH_ONLY", "roles": roles, "forecast": None,
        "calibration": report["calibration"],
    }
    # Reaffirm the hard temporal cutoff even if the parent report format evolves.
    if (report["status"] != "PROVISIONAL" or report["forecast"] is None
            or time(report["as_of"]) >= time(report["match"]["kickoff"])):
        for role in ("chief_analyst", "mathematician", "statistician", "simulator",
                     "critic", "researcher", "football_events_expert"):
            abstain(role, "NO_ADMISSIBLE_BASELINE")
        result["status"] = "UNKNOWN"
    else:
        base = report["forecast"]
        p = _outcomes(base)
        add("mathematician", normalized_mass=fsum(p.values()),
            score_mean_difference=base["expected_goals"]["home"] - base["expected_goals"]["away"])
        add("statistician", entropy_bits=-fsum(value * log2(value) for value in p.values() if value),
            leader_gap=sorted(p.values())[-1] - sorted(p.values())[-2])
        scenarios = base["score_scenarios"]
        add("simulator", method="SCORE_SCENARIOS_FROM_R0_NOT_SIMULATION",
            highest_mass_scores=scenarios,
            covered_mass=fsum(score["probability"] for score in scenarios))
        over, btts = base["over_2_5"], base["both_teams_score"]
        if not _prob(over) or not _prob(btts):
            raise ValueError("invalid football event marginal")
        add("football_events_expert", goal_total_3_or_more=over, both_teams_score=btts,
            goal_total_0_to_2=1-over)
        shifts, ignored = [], []
        comparison = report.get("comparison")
        for rival in report["challengers"]:
            if rival["forecast"] is None or (rival["synthetic"] and not report["synthetic"]):
                ignored.append({"artifact_hash": rival["artifact_hash"], "model": rival["model"],
                                "reason": "SYNTHETIC_FIT" if rival["synthetic"] and not report["synthetic"]
                                else rival["status"]})
                continue
            q = _outcomes(rival["forecast"])
            shifts.append({"model": rival["model"], "artifact_hash": rival["artifact_hash"],
                           "same_cohort": comparison is not None, "total_variation": _tv(p, q), "leader_changed": _leader(p) != _leader(q)})
        if comparison:
            for row in comparison["models"]:
                if row["model"] != "ELO_DAVIDSON_RECEIPT_V1" or row["outcomes"] is None:
                    continue
                q = _outcomes({"outcomes": row["outcomes"]})
                shifts.append({"model": row["model"], "artifact_hash": None,
                               "same_cohort": True, "cohort_digest": comparison["cohort_digest"],
                               "total_variation": _tv(p, q), "leader_changed": _leader(p) != _leader(q)})
        shifts.sort(key=lambda row: (row["model"], row["artifact_hash"]))
        ignored.sort(key=lambda row: (row["model"], row["artifact_hash"]))
        add("critic", stress_width={key: hi-lo for key, (lo, hi) in
            report["sensitivity"]["outcomes"].items()}, ignored_challengers=ignored)
        if shifts:
            add("researcher", hypothesis=("LEADER_AND_MASS_STABILITY_ACROSS_MATCHED_MODELS"
                if comparison is not None else "LEADER_AND_MASS_STABILITY_ACROSS_ELIGIBLE_CHALLENGERS"),
                same_cohort=comparison is not None, maximum_total_variation=max(row["total_variation"] for row in shifts),
                comparisons=shifts)
        else:
            abstain("researcher", "NO_ELIGIBLE_FROZEN_CHALLENGERS")
        # Threshold is diagnostic, not learned or interpreted as confidence.
        disagreement = any(row["leader_changed"] or row["total_variation"] >= MATERIAL_TV
                           for row in shifts)
        add("chief_analyst", arbitration="RETAIN_BASELINE_NO_HOLDOUT_WEIGHTS",
            leader=_leader(p), disagreement=disagreement,
            challenger_comparison_available=bool(shifts), material_tv_threshold=MATERIAL_TV)
        result["status"] = "PROVISIONAL"
        result["forecast"] = {"model": base["model"], "outcomes": p}
    result["council_hash"] = digest(result)
    return result


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("sports", type=Path)
    parser.add_argument("--artifact", type=Path, action="append", default=[])
    parser.add_argument("--season", type=int)
    parser.add_argument("--compare", action="store_true")
    args = parser.parse_args(argv)

    def load(path):
        return json.loads(path.read_text(encoding="utf-8"))

    print(json.dumps(build_council(load(args.sports), artifacts=[load(p) for p in args.artifact],
                                   season=args.season, compare_models=args.compare), indent=2, sort_keys=True, allow_nan=False))


if __name__ == "__main__":
    main()
