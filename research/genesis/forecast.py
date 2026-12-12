"""GENESIS R0: offline football-only forecast, isolated from monetary admission.

Existing sporting model and evidence validation are reused unchanged.
This is a provisional research interface, not a model promotion or source
rights approval. No network, ledger writes, quotes or external LLM.
"""
import argparse
import json
from math import fsum
from pathlib import Path

from sefirot.contracts import Policy, digest, time
from sefirot.evidence import eligible_history, inspect, profile_of
from sefirot.identity import model_code_hash
from sefirot.probability import estimate
from research.prediction_edge_v3.benchmark import project
from research.prediction_edge_v3.models import predict
from research.genesis.comparison import compare


def _summary(mass):
    p = project(mass)
    return {
        "outcomes": dict(zip(("HOME", "DRAW", "AWAY"), p["1X2"])),
        "over_2_5": p["TOTAL:OVER:2.5"][0],
        "both_teams_score": p["BTTS:YES"][0],
        "expected_goals": {
            "home": fsum(h * v for (h, a), v in mass.items()),
            "away": fsum(a * v for (h, a), v in mass.items()),
        },
        "score_scenarios": [
            {"home": h, "away": a, "probability": v}
            for (h, a), v in sorted(mass.items(), key=lambda x: (-x[1], x[0]))[:5]
        ],
    }


def _physical_match_key(row):
    return (row["league"], profile_of(row), time(row["kickoff"]),
            frozenset((row["home"], row["away"])))


def _check_history_identities(history, match):
    target = _physical_match_key(match)
    seen = set()
    for row in history:
        key = _physical_match_key(row)
        if row["id"] == match["id"] or key == target:
            raise ValueError("target fixture alias must never be provided as history")
        if key in seen:
            raise ValueError("duplicate physical fixture in history")
        seen.add(key)


def forecast(sports, *, artifacts=(), season=None, compare_models=False):
    """Return raw coherent sports distributions with explicit uncertainty.

    The BASELINE_V1 remains the primary comparison, not a certified winner.
    Optional frozen DC/SOS fits are displayed separately; no unvalidated blend.
    The caller is responsible for authorized data and original receipts.
    """
    policy = Policy()
    if any(e.get("key") == "market_news" for e in sports.get("evidence", [])):
        raise ValueError("market evidence is excluded from football intelligence")
    witness = inspect(sports, policy)
    match = sports["match"]
    issues = {i["code"] for i in witness["issues"]}
    if any(c["key"] in {"home_team", "away_team", "format"} for c in witness["conflicts"]):
        issues.add("FIXTURE_IDENTITY_CONFLICT")
    issues = sorted(issues)
    if "synthetic" in sports and type(sports["synthetic"]) is not bool:
        raise ValueError("synthetic marker must be boolean")
    _check_history_identities(sports["history"], match)
    artifacts = list(artifacts)
    # Validate all artifact tags together before evaluating any challenger.
    for artifact in artifacts:
        tag = artifact.get("synthetic")
        if type(tag) is not bool:
            raise ValueError("explicit boolean artifact provenance required")
        rows = artifact.get("rows")
        if not isinstance(rows, list):
            raise ValueError("explicit artifact row provenance required")
        for row in rows:
            if not isinstance(row, dict) or type(row.get("synthetic")) is not bool:
                raise ValueError("explicit boolean artifact row provenance required")
            if row["synthetic"] is not tag:
                raise ValueError("artifact row provenance contradicts artifact header")
    result = {
        "schema": "genesis-r0-football-v1",
        "scope": "OFFLINE_RESEARCH_ONLY",
        "match": match,
        "as_of": sports["as_of"],
        # This digest binds the submitted payload, including array order.
        # The model consumes independently sorted eligible history.
        "sports_digest": digest(sports),
        "model_code_hash": model_code_hash(),
        "policy_hash": policy.fingerprint,
        "synthetic": bool(sports.get("synthetic", False)),
        "calibration": "UNCALIBRATED",
        "source_rights_verified": False,
        "monetary_permission": False,
        "issues": issues,
        "forecast": None,
        "challengers": [],
    }
    def finish():
        result["report_hash"] = digest(result)
        return result
    hard = {"LIVE_FORBIDDEN", "UNSUPPORTED_FORMAT", "FIXTURE_IDENTITY_CONFLICT"}
    if hard.intersection(issues) or profile_of(match) == "UNKNOWN":
        result["status"] = "UNKNOWN"
        return finish()
    mass, variants, model = estimate(sports, policy)
    result["team_games"] = model["team_games"]
    result["used_history"] = model["used_history"]
    result["excluded_history"] = model["excluded_history"]
    if min(model["team_games"]) == 0 or model["tail_bound"] > policy.max_tail:
        result["status"] = "UNKNOWN"
        result["issues"] = sorted(set(issues + [
            "NO_TEAM_HISTORY" if min(model["team_games"]) == 0 else "SCORE_TAIL_TOO_LARGE"
        ]))
        return finish()
    if min(model["team_games"]) < policy.min_team_games:
        result["issues"] = sorted(set(issues + ["INSUFFICIENT_HISTORY"]))
    result["status"] = "PROVISIONAL"
    result["forecast"] = {"model": "BASELINE_V1", **_summary(mass)}
    vectors = [project(v)["1X2"] for v in [mass, *variants]]
    result["sensitivity"] = {
        "method": "RATE_STRESS_NOT_CONFIDENCE_INTERVAL",
        "outcomes": {k: [min(v[i] for v in vectors), max(v[i] for v in vectors)]
                     for i, k in enumerate(("HOME", "DRAW", "AWAY"))},
    }
    if compare_models and (len(artifacts) != 2 or {a["model"] for a in artifacts} != {"DC_DYNAMIC_V1", "SOS_LITE_V1"}):
        raise ValueError("matched comparison requires exactly one frozen DC fit and one frozen SOS fit")
    if artifacts and season is None:
        raise ValueError("explicit season required for frozen challenger fits")
    if compare_models and "synthetic" not in sports:
        raise ValueError("matched comparison needs explicit cohort provenance")
    if compare_models and any(a["synthetic"] != result["synthetic"] for a in artifacts):
        raise ValueError("matched comparison cohort provenance mismatch")
    for artifact in artifacts:
        if artifact["synthetic"] and not result["synthetic"]:
            # Keep this hypothesis visible as suppressed metadata, but do not
            # compute or publish its probabilities in the nonsynthetic envelope.
            result["challengers"].append({
                "model": artifact["model"], "artifact_hash": artifact["hash"],
                "synthetic": True, "status": "SYNTHETIC_FIT", "forecast": None,
            })
            continue
        _check_history_identities(artifact["rows"], match)
        candidate = predict(
            artifact, match_id=match["id"], home=match["home"], away=match["away"],
            league=match["league"], profile=profile_of(match), season=season,
            as_of=sports["as_of"], kickoff=match["kickoff"],
        )
        entry = {
            "model": artifact["model"], "artifact_hash": artifact["hash"],
            "synthetic": artifact["synthetic"], "status": candidate["status"],
            "forecast": None,
        }
        if candidate["mass"] is not None:
            entry["forecast"] = _summary(candidate["mass"])
        result["challengers"].append(entry)
    if compare_models:
        rows, _ = eligible_history(sports, policy)
        result["comparison"] = compare(
            rows, artifacts, result["challengers"], result["forecast"]["outcomes"],
            match, sports["as_of"], synthetic=sports.get("synthetic"), min_team_games=policy.min_team_games,
        )
    return finish()


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("sports", type=Path)
    parser.add_argument("--artifact", type=Path, action="append", default=[])
    parser.add_argument("--season", type=int)
    parser.add_argument("--compare", action="store_true",
                        help="compare on identical history rows using frozen DC and SOS fits")
    args = parser.parse_args(argv)
    def load(path):
        return json.loads(path.read_text(encoding="utf-8"))
    report = forecast(load(args.sports), artifacts=[load(p) for p in args.artifact],
                      season=args.season, compare_models=args.compare)
    print(json.dumps(report, ensure_ascii=False, indent=2, allow_nan=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
