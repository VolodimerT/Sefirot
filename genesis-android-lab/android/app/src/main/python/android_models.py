"""Read-only four-model pre-match cards for GENESIS Native.

This view does not admit sources, calibrate, persist, seal, or promote models.
It never refits Dixon–Coles/SOS inside an interactive phone request.
"""
from genesis_strategic import model_disagreement
from research.genesis import forward as f
from research.genesis.comparison import _elo
from research.genesis.forecast import forecast
from sefirot.contracts import Policy
from sefirot.evidence import eligible_history

MODELS = ("BASELINE_V1", "ELO_DAVIDSON_RECEIPT_V1", "DC_DYNAMIC_V1", "SOS_LITE_V1")


def compare(sports, *, artifacts=(), season=None):
    match, synthetic, kickoff, cutoff = f.identity(sports)
    f.check(cutoff < kickoff and cutoff <= f.clock(),
            "model cards require a nonfuture pre-match input cutoff")
    fits = list(artifacts)
    f.check(bool(fits) == (season is not None),
            "paired model cards require a season and both frozen fits")
    if fits:
        f.check(type(season) is int and 1 <= season <= 9999, "invalid fit season")
        if not synthetic:
            f.check(season == int(match["id"].split(":")[2]),
                    "fit season differs from target fixture")
    r0 = forecast(sports, artifacts=fits, season=season, compare_models=bool(fits))
    rows, _ = eligible_history(sports, Policy())
    paired = r0.get("comparison")
    models = {row["model"]: row for row in paired["models"]} if paired else {}
    if not paired and r0["forecast"] is not None:
        models["BASELINE_V1"] = {"model": "BASELINE_V1", "status": "RAW",
                                 "outcomes": r0["forecast"]["outcomes"]}
        models["ELO_DAVIDSON_RECEIPT_V1"] = _elo(rows, match, Policy().min_team_games)

    for model in MODELS:
        if model not in models:
            if r0["forecast"] is None:
                status = "BASELINE_UNAVAILABLE"
            else:
                status = "NO_FROZEN_FIT"
            models[model] = {"model": model, "status": status, "outcomes": None}

    card = {
        "schema": "genesis-native-model-cards-v1",
        "scope": "OFFLINE_RESEARCH_ONLY",
        "status": paired["status"] if paired else
                  ("RAW_INCOMPLETE" if r0["forecast"] is not None else "BASELINE_UNAVAILABLE"),
        "match": match, "as_of": r0["as_of"], "synthetic": synthetic,
        "team_games": r0.get("team_games"), "cohort_size": len(rows),
        "cohort_digest": paired["cohort_digest"] if paired else None,
        "calibration": "UNCALIBRATED", "performance_claim": False,
        "source_rights_verified": False, "model_update_permitted": False,
        "r0_report_hash": r0["report_hash"], "models": [models[m] for m in MODELS],
    }
    card["strategy"] = model_disagreement(card["models"], comparable=True)
    card["report_hash"] = f.digest(card)
    return card
