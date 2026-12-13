"""Synthetic LAB: fit a four-model 1X2 ensemble, calibrate, and score a later holdout."""
import argparse
import json
from datetime import timedelta
from itertools import product
from math import exp, fsum, log
from pathlib import Path

from research.prediction_edge_v3.benchmark import proper_scores, simplex
from research.prediction_edge_v3.calibration import TEMPERATURES
from sefirot.contracts import digest, strict, text, time

MODELS = ("BASELINE_V1", "ELO_DAVIDSON_RECEIPT_V1", "DC_DYNAMIC_V1", "SOS_LITE_V1")
OUTCOMES = ("HOME", "DRAW", "AWAY")
SPLITS = ("TRAIN", "CALIBRATION", "HOLDOUT")
MIN_COUNTS = (12, 6, 6)
GRID = 10


def _sha(value):
    if not isinstance(value, str) or len(value) != 64 or any(c not in "0123456789abcdef" for c in value):
        raise ValueError("cohort digest must be SHA-256")


def _candidate_rows(rows):
    if not isinstance(rows, list):
        raise ValueError("rows must be a list")
    partitions = {stage: [] for stage in SPLITS}
    ids = set()
    for r in rows:
        strict(r, ("id", "split", "synthetic", "kickoff", "finished_at", "received_at",
                   "outcome", "cohort_digest", "vectors"))
        text(r["id"], "fixture id")
        if r["id"] in ids:
            raise ValueError("duplicate fixture id across or within splits")
        ids.add(r["id"])
        if r["synthetic"] is not True:
            raise ValueError("every fixture must explicitly be synthetic in this LAB")
        if r["split"] not in SPLITS or r["outcome"] not in OUTCOMES:
            raise ValueError("invalid split or outcome")
        kickoff, finished, received = (time(r[k]) for k in ("kickoff", "finished_at", "received_at"))
        if not kickoff + timedelta(minutes=90) <= finished <= received:
            raise ValueError("invalid result chronology")
        _sha(r["cohort_digest"])
        strict(r["vectors"], MODELS)
        common_as_of = None
        for model in MODELS:
            entry = r["vectors"][model]
            strict(entry, ("p", "as_of", "available_at", "cohort_digest"))
            if entry["cohort_digest"] != r["cohort_digest"]:
                raise ValueError("candidate model cohort mismatch")
            as_of, available = time(entry["as_of"]), time(entry["available_at"])
            if not as_of <= available < kickoff:
                raise ValueError("prediction unavailable before kickoff")
            if common_as_of is not None and common_as_of != as_of:
                raise ValueError("candidate model as_of mismatch")
            common_as_of = as_of
            p = entry["p"]
            if not isinstance(p, list) or any(type(v) not in (int, float) for v in p):
                raise ValueError("probability vector must contain numeric values")
            simplex(p, 3)
        partitions[r["split"]].append(r)
    for stage in SPLITS:
        partitions[stage].sort(key=lambda r: (time(r["kickoff"]), r["id"]))
    nonempty = [stage for stage in SPLITS if partitions[stage]]
    for earlier, later in zip(nonempty, nonempty[1:]):
        if max(time(r["received_at"]) for r in partitions[earlier]) >= min(
                time(r["vectors"][MODELS[0]]["as_of"]) for r in partitions[later]):
            raise ValueError(f"{earlier} results not closed strictly before {later} predictions")
    return partitions


def _blend(row, weights):
    return [fsum(weight * row["vectors"][model]["p"][i] for model, weight in zip(MODELS, weights))
            for i in range(3)]


def _temperature(p, t):
    # 1X2-only temperature: do not claim score-mass or football event coherence.
    r = [log(v) / t if v else float("-inf") for v in p]
    peak = max(r)
    probs = [exp(x-peak) for x in r]
    norm = fsum(probs)
    return [v/norm for v in probs]


def _scores(rows, predictor):
    return [proper_scores(predictor(r), OUTCOMES.index(r["outcome"])) for r in rows]


def _mean(scores):
    return {m: fsum(s[m] for s in scores)/len(scores) for m in ("brier", "log_loss")}


def _holdout(rows, weights, temperature):
    baseline = _scores(rows, lambda r: r["vectors"][MODELS[0]]["p"])
    raw = _scores(rows, lambda r: _blend(r, weights))
    calibrated = _scores(rows, lambda r: _temperature(_blend(r, weights), temperature))
    def compare(scores):
        return {
            "mean": _mean(scores),
            "paired_delta_vs_baseline": {m: fsum(a[m]-b[m] for a, b in zip(scores, baseline))/len(rows)
                                         for m in ("brier", "log_loss")},
        }
    return {
        "n": len(rows), "baseline_model": MODELS[0], "baseline": _mean(baseline),
        "ensemble_raw": compare(raw), "ensemble_calibrated": compare(calibrated),
    }


def evaluate(payload):
    strict(payload, ("schema", "synthetic", "rows"))
    if payload["schema"] != "genesis-ensemble-input-v1" or payload["synthetic"] is not True:
        raise ValueError("only explicitly synthetic GENESIS input is admitted in this LAB")
    parts = _candidate_rows(payload["rows"])
    counts = {stage: len(parts[stage]) for stage in SPLITS}
    report = {
        "schema": "genesis-ensemble-lab-v1", "models": list(MODELS), "synthetic": True,
        "scope": "SYNTHETIC_LAB_ONLY", "status": "INSUFFICIENT_DATA",
        "matching": "DECLARED_COHORT_DIGESTS_NOT_EXTERNAL_AUTHENTICATION",
        "counts": counts, "minimum_counts": dict(zip(SPLITS, MIN_COUNTS)),
        "missing": [name for name, minimum in zip(SPLITS, MIN_COUNTS) if counts[name] < minimum],
        "raw_fit": None, "calibration": None, "holdout": None, "performance_claim": False,
        "source_rights_verified": False, "monetary_permission": False,
    }
    if not report["missing"]:
        train, calibration, holdout = (parts[k] for k in SPLITS)
        vectors = (
            (a, b, c, GRID-a-b-c)
            for a,b,c in product(range(GRID+1), repeat=3) if a+b+c <= GRID
        )
        # Predeclared resolution and deterministic tie-break preferring baseline.
        weights_units = min(vectors, key=lambda w: (
            fsum(s["log_loss"] for s in _scores(train, lambda r: _blend(r, [v/GRID for v in w]))),
            tuple(-v for v in w),
        ))
        weights = [v/GRID for v in weights_units]
        temperature = min(TEMPERATURES, key=lambda t: (
            fsum(s["log_loss"] for s in _scores(calibration, lambda r: _temperature(_blend(r, weights), t))),
            abs(1.-t), t,
        ))
        report.update(
            status="EVALUATED_SYNTHETIC_ONLY",
            raw_fit={"method": "TRAIN_LOGLOSS_SIMPLEX_GRID_0.1", "cohort_digest": digest(train),
                     "fit_through": max(time(r["received_at"]) for r in train).isoformat(),
                     "weights": dict(zip(MODELS, weights))},
            calibration={"method": "LATER_DISJOINT_CALIBRATION_1X2_TEMPERATURE_LOGLOSS",
                         "cohort_digest": digest(calibration),
                         "fit_through": max(time(r["received_at"]) for r in calibration).isoformat(),
                         "temperature": temperature, "grid": list(TEMPERATURES)},
            holdout={**_holdout(holdout, weights, temperature), "cohort_digest": digest(holdout)},
        )
    report["report_hash"] = digest(report)
    return report


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("cohort", type=Path)
    args = parser.parse_args(argv)
    try:
        report = evaluate(json.loads(args.cohort.read_text(encoding="utf-8")))
    except (ValueError, OSError) as exc:
        parser.exit(2, f"GENESIS LAB ensemble rejected: {exc}\n")
    print(json.dumps(report, indent=2, sort_keys=True, allow_nan=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
