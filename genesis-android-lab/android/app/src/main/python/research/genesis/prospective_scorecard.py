"""Strict paired 1X2 scorecard for prospective GENESIS comparison archives."""
from argparse import ArgumentParser
from collections import Counter
from itertools import product
from math import fsum
from pathlib import Path
import re

from research.genesis import ensemble as ens
from research.genesis import forward as f
from research.genesis.observed_benchmark import LABEL, require
from research.prediction_edge_v3.benchmark import proper_scores, simplex
from sefirot.contracts import digest

# SHA-256 of exact unchanged reports archived before the 13 December matches.
# These two are a read-only pilot, not training/calibration/holdout for a claim.
PINS = {
    "aa0661b809f2cb27eb000e218bd275b5ae1e254aed7f0e494f612256941f9af0":
        ("oldb:bl1:2026:83267", "PILOT"),
    "320ce961aabda978b01129b789f76ecdb392c4444f69db10ade98cc26174ca34":
        ("oldb:bl1:2026:83266", "PILOT"),
}
SPLITS = ("PILOT", *ens.SPLITS)
MINIMUM = dict(TRAIN=30, CALIBRATION=20, HOLDOUT=30)
MIN_HOLDOUT_DAYS = 8
MIN_PER_OUTCOME = 3


def load_forecast(raw, *, pins=PINS, synthetic=False):
    sha = f.sha(raw)
    require(sha in pins, "forecast is not in the prospectively pinned registry")
    identity, split = pins[sha]
    require(split in SPLITS, "unrecognized predeclared split")
    report = f.read(raw)
    require(report.get("schema") == "genesis-observed-cohort-v1" and report.get("scope") == LABEL,
            "not an observed research comparison archive")
    body = dict(report)
    require(body.pop("report_hash") == f.digest(body), "forecast report digest differs")
    result = report["result"]
    compare = result["comparison"]
    match, provenance, kickoff, cutoff = f.identity(report["sports"])
    require(match["id"] == identity and provenance is synthetic and result["synthetic"] is synthetic
            and result["match"] == match and f.timestamp(result["as_of"]) == cutoff and cutoff < kickoff
            and f.timestamp(compare["cutoff"]) == cutoff, "forecast identity, provenance or chronology differs")
    require(compare["status"] == "RAW_ALL_MODELS" and compare["calibration"] == "UNCALIBRATED"
            and compare["performance_claim"] is False and type(compare["cohort_size"]) is int
            and compare["cohort_size"] == len(report["sports"]["history"]) > 0
            and f.HEX.fullmatch(compare["cohort_digest"]), "incomplete paired/common cohort")
    vectors = {}
    for row in compare["models"]:
        model, probs = row["model"], row["outcomes"]
        require(model in ens.MODELS and model not in vectors and row["status"] in ("RAW", "SHADOW_ONLY")
                and isinstance(probs, dict) and set(probs) == set(ens.OUTCOMES),
                "missing, duplicate, abstained or invalid model prediction")
        p = [probs[k] for k in ens.OUTCOMES]
        require(all(type(v) in (int, float) and 0 < v < 1 for v in p), "invalid model probability")
        vectors[model] = simplex(p, 3)
    require(set(vectors) == set(ens.MODELS), "all four frozen forecasts are mandatory")
    return dict(match=match, synthetic=synthetic, kickoff=kickoff, cutoff=cutoff, split=split,
                cohort_digest=compare["cohort_digest"], vectors=vectors, forecast_sha256=sha)


def verify_provider_capture(raw, match, score):
    raw_match_id = int(match["id"].split(":")[-1])
    rows = f.read(b'{"rows":' + raw + b'}')["rows"]
    matches = [m for m in rows if m.get("matchID") == raw_match_id]
    require(len(matches) == 1, "provider capture missing match or contains duplicate")
    m = matches[0]
    require(m["leagueShortcut"] == "bl1" and type(m["leagueSeason"]) is int
            and m["leagueSeason"] == int(match["id"].split(":")[-2])
            and f.timestamp(m["matchDateTimeUTC"]) == f.timestamp(match["kickoff"])
            and [str(m[k]["teamId"]) for k in ("team1", "team2")] == [match["home"], match["away"]]
            and m["matchIsFinished"] is True, "provider match does not establish completed pinned fixture")
    after90 = [x for x in m["matchResults"] if x.get("resultTypeKind") == "After90Minutes"]
    require(len(after90) == 1 and all(type(after90[0][k]) is int for k in ("pointsTeam1", "pointsTeam2"))
            and [after90[0]["pointsTeam1"], after90[0]["pointsTeam2"]] == score,
            "provider regulation score was not uniquely reproduced")


def pair(forecast_raw, ft_raw, provider_raw, official_raw, *, now, pins=PINS, synthetic=False):
    row = load_forecast(forecast_raw, pins=pins, synthetic=synthetic)
    ft = f.read(ft_raw)
    require(set(ft) == {"synthetic", "match", "status", "provider", "dfl"}
            and all(set(ft[k]) == {"url", "observed_at", "sha256", "score"} for k in ("provider", "dfl")),
            "exact two-source receipt schema required")
    require(bool(provider_raw.strip() and official_raw.strip()) and provider_raw != official_raw
            and f.sha(provider_raw) == ft["provider"]["sha256"] and f.sha(official_raw) == ft["dfl"]["sha256"],
            "missing, duplicated or mismatching two-source evidence bytes")
    match = row["match"]
    data = (match, synthetic, row["kickoff"], row["cutoff"],
            dict(zip(ens.OUTCOMES, row["vectors"][ens.MODELS[0]])))
    # Existing FT chronology, named source host, identity and unanimous regulation score gates.
    receipt = f.score(data, row["forecast_sha256"], ft_raw, now)
    if not synthetic:
        verify_provider_capture(provider_raw, match, receipt["regulation_score"])
        # Require a concise manually observed FT line from the league excerpt.
        # This matches its claim to the declaration; it is not page authentication.
        h, a = receipt["regulation_score"]
        claim = official_raw.decode("utf-8")
        require(re.search(
            rf"(?im)^\s*(?:FINAL|FULL[- ]TIME|ENDSTAND|ABPFIFF)\s*[:|]?\s+{h}\s*[:-]\s*{a}\s*$",
            claim) is not None, "official excerpt must explicitly state the same final score")
    label = receipt["outcome"]
    return dict(id=match["id"], match=match, synthetic=synthetic, split=row["split"],
                kickoff=f.z(row["kickoff"]), cutoff=f.z(row["cutoff"]),
                received_at=f.z(max(f.timestamp(ft[k]["observed_at"]) for k in ("provider", "dfl"))),
                vectors={m: {"p": row["vectors"][m]} for m in ens.MODELS}, outcome=label,
                forecast_sha256=row["forecast_sha256"], ft_sha256=receipt["ft_sha256"],
                cohort_digest=row["cohort_digest"], regulation_score=receipt["regulation_score"])


def evaluate_pairs(rows, *, synthetic=False):
    partitions = {split: [] for split in SPLITS}
    ids, fixtures = set(), set()
    for row in rows:
        match = row["match"]
        kickoff, cutoff, received = (f.timestamp(row[k]) for k in ("kickoff", "cutoff", "received_at"))
        fixture = (match["league"], kickoff, *sorted([match["home"], match["away"]]))
        require(row["id"] not in ids and fixture not in fixtures and row["synthetic"] is synthetic,
                "duplicate fixture or mixed provenance")
        require(row["split"] in SPLITS and row["outcome"] in ens.OUTCOMES
                and cutoff < kickoff and (received - kickoff).total_seconds() >= 5400
                and set(row["vectors"]) == set(ens.MODELS), "incomplete pair or invalid identity/chronology")
        for model in ens.MODELS:
            simplex(row["vectors"][model]["p"], 3)
        ids.add(row["id"])
        fixtures.add(fixture)
        partitions[row["split"]].append(row)
    for group in partitions.values():
        group.sort(key=lambda r: (f.timestamp(r["kickoff"]), r["id"]))
    nonempty = [partitions[split] for split in ens.SPLITS if partitions[split]]
    for prior, later in zip(nonempty, nonempty[1:]):
        require(max(f.timestamp(r["received_at"]) for r in prior) <
                min(f.timestamp(r["cutoff"]) for r in later),
                "earlier split receipts not closed before later forecast cutoffs")
    counts = {s: len(partitions[s]) for s in SPLITS}
    holdout = partitions["HOLDOUT"]
    outcome_counts = Counter(r["outcome"] for r in holdout)
    days = len({f.timestamp(r["kickoff"]).date() for r in holdout})
    gates = [f"MIN_{s}_{MINIMUM[s]}" for s in ens.SPLITS if counts[s] < MINIMUM[s]]
    if days < MIN_HOLDOUT_DAYS:
        gates.append(f"MIN_HOLDOUT_DAYS_{MIN_HOLDOUT_DAYS}")
    if any(outcome_counts[c] < MIN_PER_OUTCOME for c in ens.OUTCOMES):
        gates.append(f"MIN_HOLDOUT_PER_OUTCOME_{MIN_PER_OUTCOME}")
    per_fixture = [{**r, "scores": {m: proper_scores(r["vectors"][m]["p"], ens.OUTCOMES.index(r["outcome"]))
                                  for m in ens.MODELS}}
                   for split in SPLITS for r in partitions[split]]
    ret = dict(schema="genesis-prospective-scorecard-v1", synthetic=synthetic, counts=counts,
               gates_remaining=gates, status="PILOT_ONLY_INSUFFICIENT" if gates else "HOLDOUT_DIAGNOSTIC",
               holdout_days=days, per_fixture=per_fixture, aggregate=None, ensemble=None,
               evidence_scope="Pinned original local reports and source hashes; DFL extract manually attested, no independent timestamp/signature.",
               performance_claim=False)
    if not gates:
        train, calibration, holdout = (partitions[split] for split in ens.SPLITS)
        choices = ((a, b, c, ens.GRID-a-b-c) for a, b, c in product(range(ens.GRID+1), repeat=3)
                   if a+b+c <= ens.GRID)
        units = min(choices, key=lambda w: (
            fsum(r["log_loss"] for r in ens._scores(train, lambda row: ens._blend(row, [v/ens.GRID for v in w]))),
            tuple(-v for v in w)))
        weights = [v/ens.GRID for v in units]
        temperature = min(ens.TEMPERATURES, key=lambda t: (
            fsum(r["log_loss"] for r in ens._scores(calibration, lambda row: ens._temperature(ens._blend(row, weights),t))),
            abs(1-t), t))
        ret["aggregate"] = {m: ens._mean(ens._scores(holdout, lambda row: row["vectors"][m]["p"]))
                            for m in ens.MODELS}
        ret["ensemble"] = dict(weights=dict(zip(ens.MODELS, weights)), temperature=temperature,
                               train_digest=digest(train), calibration_digest=digest(calibration),
                               holdout_digest=digest(holdout), holdout=ens._holdout(holdout, weights, temperature))
    ret["report_hash"] = digest(ret)
    return ret


def load_batch(path, *, now):
    """Verify each immutable pinned forecast and its two exact FT evidence files."""
    batch = f.read(path.read_bytes())
    require(set(batch) == {"entries"} and isinstance(batch["entries"], list), "exact batch schema required")
    origin = path.resolve().parent
    rows = []
    for item in batch["entries"]:
        fields = ("forecast", "ft", "provider_capture", "official_extract")
        require(set(item) == set(fields), "exact batch entry required")
        paths = [(origin / item[k]).resolve() for k in fields]
        require(all(p.is_relative_to(origin) for p in paths), "evidence must stay inside batch directory")
        rows.append(pair(*(p.read_bytes() for p in paths), now=now))
    return rows


def main(argv=None):
    parser = ArgumentParser(description=__doc__)
    parser.add_argument("batch", type=Path, help="JSON {entries: [{forecast,ft,provider_capture,official_extract}]} with relative files")
    args = parser.parse_args(argv)
    try:
        rows = load_batch(args.batch, now=f.clock())
        # Print only after the entire batch validates; the CLI never writes a file/database.
        print(f.dump(evaluate_pairs(rows)))
    except (OSError, ValueError, KeyError, TypeError, OverflowError) as exc:
        parser.exit(2, f"prospective scorecard rejected: {exc}\n")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
