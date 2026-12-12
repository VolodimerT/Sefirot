"""R0 raw pre-match comparison, never an evaluation or calibration claim."""
from collections import Counter
from itertools import groupby
from math import sqrt

from sefirot.contracts import digest, time
from sefirot.evidence import profile_of


def _davidson(home, away):
    strength = 10 ** (max(-1600., min(1600., home + 55. - away)) / 400.)
    tie = .8 * sqrt(strength)
    total = strength + tie + 1.
    return {"HOME": strength / total, "DRAW": tie / total, "AWAY": 1. / total}


def _elo(rows, match, min_team_games):
    counts = Counter(t for row in rows for t in (row["home"], row["away"]))
    if min(counts[match["home"]], counts[match["away"]]) < min_team_games:
        return {"model": "ELO_DAVIDSON_RECEIPT_V1", "status": "INSUFFICIENT_HISTORY", "outcomes": None}
    rating = {}
    for _, batch in groupby(sorted(rows, key=lambda r: (time(r["received_at"]), r["id"])),
                            key=lambda r: time(r["received_at"])):
        # Jointly apply equal-receipt updates so IDs cannot decide their order.
        changes = Counter()
        for r in batch:
            home, away = r["home"], r["away"]
            p = _davidson(rating.get(home, 1500.), rating.get(away, 1500.))
            h, a = r["home_goals"], r["away_goals"]
            outcome = 1. if h > a else .5 if h == a else 0.
            delta = 20. * (outcome - (p["HOME"] + .5 * p["DRAW"]))
            changes[home] += delta
            changes[away] -= delta
        for team, delta in changes.items():
            rating[team] = rating.get(team, 1500.) + delta
    p = _davidson(rating[match["home"]], rating[match["away"]])
    return {"model": "ELO_DAVIDSON_RECEIPT_V1", "status": "RAW", "outcomes": p}


def compare(rows, artifacts, challengers, baseline, match, as_of, *, synthetic, min_team_games):
    """Verify equality of the cohort, including results, dates, and source IDs.

    Receipt hashes are declarations checked by the existing fit contract, not
    independently authenticated here. Keep the comparison purely descriptive.
    """
    if type(synthetic) is not bool:
        raise ValueError("matched comparison needs explicit cohort provenance")
    canonical = [{**r, "competition_profile": profile_of(r)} for r in rows]
    pinned = None
    for artifact in artifacts:
        if time(artifact["cutoff"]) != time(as_of):
            raise ValueError("matched comparison needs fits frozen at the forecast cutoff")
        detailed = sorted(artifact["rows"], key=lambda r: (time(r["kickoff"]), r["id"]))
        projected = [{k: v for k, v in r.items() if k not in {"season", "receipt_sha", "synthetic"}}
                     for r in detailed]
        if (projected != canonical or artifact["synthetic"] != synthetic
                or any(r["synthetic"] != synthetic for r in detailed)):
            raise ValueError("matched comparison cohort/results/provenance mismatch")
        if pinned is not None and pinned != detailed:
            raise ValueError("matched comparison receipt/season bindings differ")
        pinned = detailed
    models = [
        {"model": "BASELINE_V1", "status": "RAW", "outcomes": baseline},
        _elo(rows, match, min_team_games),
    ]
    models.extend({"model": c["model"], "status": c["status"],
                   "outcomes": c["forecast"]["outcomes"] if c["forecast"] else None}
                  for c in sorted(challengers, key=lambda c: c["model"]))
    return {
        "status": "RAW_ALL_MODELS" if all(m["outcomes"] is not None for m in models) else "RAW_INCOMPLETE",
        "cutoff": as_of,
        "cohort_size": len(rows),
        "cohort_digest": digest(pinned),
        "models": models,
        "calibration": "UNCALIBRATED",
        "performance_claim": False,
    }
