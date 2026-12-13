"""R3 research-only, shot-location xG with frozen temporal holdout."""
from __future__ import annotations

import argparse
from collections import Counter
from datetime import timedelta
import json
import math
from pathlib import Path
import re

from sefirot.contracts import digest, number, strict, time

MODEL = "SHOT_GEOMETRY_BUCKET_XG_V1"
PITCH_LENGTH = 105.0
PITCH_WIDTH = 68.0
HALF_GOAL = 3.66
PRIOR_STRENGTH = 20
MIN_TRAIN_SHOTS = 20
MIN_TRAIN_MATCHES = 3
MIN_HOLDOUT_MATCHES = 2
CLAIMS = "Retrospective shot-conditional research; not pre-match team xG or source authentication."
HEX = re.compile(r"[0-9a-f]{64}")


def geometry_bucket(x, y):
    """Coordinates in metres on 105×68 pitch, every shot oriented to x=105."""
    x = number(x, "x", 0, PITCH_LENGTH)
    y = number(y, "y", 0, PITCH_WIDTH)
    g = PITCH_LENGTH - x
    near, far = PITCH_WIDTH / 2 - HALF_GOAL - y, PITCH_WIDTH / 2 + HALF_GOAL - y
    if g == 0:
        raise ValueError("shot location must precede the goal line")
    distance = math.hypot(g, (near + far) / 2)
    angle = math.degrees(math.atan2(g * (far - near), g * g + near * far))
    db = "0-10m" if distance < 10 else "10-20m" if distance < 20 else "20m+"
    ab = "0-15deg" if angle < 15 else "15-35deg" if angle < 35 else "35deg+"
    return f"{db}/{ab}"


def _validate(doc):
    strict(doc, ("schema", "synthetic", "source", "training_cutoff", "evaluation_cutoff", "shots"))
    if doc["schema"] != "genesis-r3-shot-cohort-v1" or type(doc["synthetic"]) is not bool:
        raise ValueError("recognized schema and explicit boolean synthetic required")
    src = doc["source"]
    strict(src, ("name", "terms_url", "evidence_sha256", "declared_use"))
    if (not all(isinstance(src[k], str) and src[k].strip() for k in src)
            or not src["terms_url"].startswith("https://")
            or not HEX.fullmatch(src["evidence_sha256"])
            or src["declared_use"] != "RESEARCH_MODEL_FIT_AND_EVALUATION"):
        raise ValueError("source evidence and declared research permission required")
    training, evaluation = (time(doc[k]) for k in ("training_cutoff", "evaluation_cutoff"))
    if training >= evaluation:
        raise ValueError("training cutoff must precede evaluation cutoff")
    if not isinstance(doc["shots"], list):
        raise ValueError("shots must be an array")

    grouped = {}
    seen = set()
    train, hold = [], []
    excluded = Counter()
    for row in doc["shots"]:
        strict(row, ("match_id", "shot_id", "kickoff", "shot_at", "features_observed_at",
                     "label_observed_at", "x", "y", "goal", "synthetic", "kind"))
        if not all(isinstance(row[k], str) and row[k].strip() and row[k] == row[k].strip()
                   for k in ("shot_id", "match_id")):
            raise ValueError("match_id and shot_id must be nonempty canonical strings")
        if row["synthetic"] is not doc["synthetic"]:
            raise ValueError("mixed or undeclared provenance")
        if type(row["goal"]) is not bool or row["kind"] not in ("OPEN_PLAY", "PENALTY", "OTHER"):
            raise ValueError("goal must be boolean; shot kind must be recognized")
        match, shot = row["match_id"], row["shot_id"]
        key = (match, shot)
        if key in seen:
            raise ValueError("duplicate shot within a match")
        seen.add(key)
        kickoff, event, feat, label = (time(row[k]) for k in (
            "kickoff", "shot_at", "features_observed_at", "label_observed_at"))
        if not kickoff <= event <= feat or event > label or event - kickoff > timedelta(hours=3):
            raise ValueError("invalid event/receipt chronology")
        if grouped.setdefault(match, kickoff) != kickoff:
            raise ValueError("match has inconsistent kickoff")
        bucket = geometry_bucket(row["x"], row["y"])
        if row["kind"] != "OPEN_PLAY":
            excluded["NOT_OPEN_PLAY"] += 1
            continue
        admitted = (row, bucket)
        if kickoff < training:
            if max(feat, label) >= training:
                excluded["LATE_TRAINING_RECEIPT"] += 1
            else:
                train.append(admitted)
        elif kickoff < evaluation and max(feat, label) < evaluation:
            hold.append(admitted)
        else:
            excluded["OUTSIDE_EVALUATION_WINDOW"] += 1

    def sorted_rows(rows):
        return sorted(rows, key=lambda pair: (pair[0]["match_id"], pair[0]["shot_id"]))

    return sorted_rows(train), sorted_rows(hold), dict(sorted(excluded.items()))


def _metrics(labels, p):
    return {
        "brier": math.fsum((prob - label)**2 for label, prob in zip(labels, p)) / len(labels),
        "log_loss": -math.fsum(math.log(prob if label else 1-prob)
                               for label, prob in zip(labels, p)) / len(labels),
    }


def fit_partition(train, hold):
    """Shared estimator for separately validated retrospective/chronological splits.

    The calling protocol owns eligibility and chronology claims. Inputs are
    ordered pairs of (normalized shot row, geometry bucket).
    """
    n_train_matches = len({r["match_id"] for r, _ in train})
    n_hold_matches = len({r["match_id"] for r, _ in hold})
    result = {}
    if (len(train) < MIN_TRAIN_SHOTS or n_train_matches < MIN_TRAIN_MATCHES
            or len({r["goal"] for r, _ in train}) != 2 or n_hold_matches < MIN_HOLDOUT_MATCHES):
        result.update(status="INSUFFICIENT_SAMPLE", fit=None, metrics=None, predictions=[])
    else:
        prior = (1 + sum(row["goal"] for row, _ in train)) / (2 + len(train))
        counts = Counter(bucket for _, bucket in train)
        goals = Counter(bucket for row, bucket in train if row["goal"])
        p = {k: (goals[k] + PRIOR_STRENGTH * prior) / (n + PRIOR_STRENGTH)
             for k, n in sorted(counts.items())}
        fit = {
            "global_rate": prior, "prior_strength": PRIOR_STRENGTH, "bucket_rates": p,
            "bucket_training_shots": dict(sorted(counts.items())),
            "train_rows_sha256": digest([row for row, _ in train]),
        }
        predictions = [
            {"match_id": row["match_id"], "shot_id": row["shot_id"], "bucket": bucket,
             "xg": p.get(bucket, prior), "fallback_global_rate": bucket not in p}
            for row, bucket in hold
        ]
        labels = [row["goal"] for row, _ in hold]
        scores = [row["xg"] for row in predictions]
        result.update(
            status="EVALUATED", fit=fit, fit_sha256=digest(fit),
            holdout_rows_sha256=digest([row for row, _ in hold]),
            predictions=predictions,
            metrics={"geometry_xg": _metrics(labels, scores),
                     "training_global_rate": _metrics(labels, [prior] * len(hold))},
        )
    return result


def benchmark(doc):
    """Train on eligible pre-cutoff receipts, score later matches with frozen weights."""
    train, hold, excluded = _validate(doc)
    n_train_matches = len({r["match_id"] for r, _ in train})
    n_hold_matches = len({r["match_id"] for r, _ in hold})
    result = {
        "schema": "genesis-r3-shot-xg-report-v1", "model": MODEL,
        "scope": "SYNTHETIC_LAB" if doc["synthetic"] else "DECLARED_REAL_RESEARCH_ONLY",
        "synthetic": doc["synthetic"], "limitations": CLAIMS,
        "source": doc["source"], "external_source_rights_verified_by_program": False,
        "training_cutoff": doc["training_cutoff"], "evaluation_cutoff": doc["evaluation_cutoff"],
        "training_shots": len(train), "training_matches": n_train_matches,
        "holdout_shots": len(hold), "holdout_matches": n_hold_matches, "excluded": excluded,
    }
    result.update(fit_partition(train, hold))
    result["report_sha256"] = digest(result)
    return result


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("cohort", type=Path, help="shot cohort JSON; see XG_RESEARCH.md")
    args = parser.parse_args(argv)
    try:
        from research.genesis.forward import read
        report = benchmark(read(args.cohort.read_bytes()))
        print(json.dumps(report, ensure_ascii=False, indent=2, sort_keys=True, allow_nan=False))
    except (ValueError, TypeError, OSError) as exc:
        parser.error(str(exc))


if __name__ == "__main__":
    main()
