"""Real S2 history coverage and non-operational 0–0 HT conditional hypothesis."""
import argparse
from collections import Counter
from pathlib import Path

from research.genesis import forward as f
from research.genesis.observed_benchmark import require, rows_from_snapshot, SOURCE
from sefirot.contracts import Policy

LABELS = ("0", "1", "2", "3+")
DONOR = "54ada4acda9352405f390063d7449684463640d5"
MIN_LEAGUE, MIN_ROLE, SHRINK = 30, 10, 20


def halftime(m, row):
    values = [x for x in m["matchResults"] if x.get("resultTypeKind") == "HalfTime"]
    if not values:
        return None, "missing_halftime"
    if len(values) != 1:
        return None, "ambiguous_halftime"
    ht = (values[0].get("pointsTeam1"), values[0].get("pointsTeam2"))
    if any(type(x) is not int or not 0 <= x <= cap
           for x, cap in zip(ht, (row["home_goals"], row["away_goals"]))):
        return None, "invalid_halftime"
    if ht != (0, 0):
        return None, "nonzero_halftime"
    total = row["home_goals"] + row["away_goals"]
    return LABELS[min(total, 3)], "admitted_0_0"


def analyze(snapshots, sports, cutoff, *, replay=False):
    match, syn, kickoff, _ = f.identity(sports)
    require(syn is False and cutoff < kickoff and cutoff <= f.clock(),
            "real target and genuine pre-kickoff capture cutoff required")
    target_season, target_id = map(int, match["id"].split(":")[2:])
    require([s[0] for s in snapshots] == [target_season - 1, target_season], "two consecutive seasons required")
    evidence, rows, target, seen = [], [], None, set()
    excluded = Counter()
    stats = {g: Counter() for g in ("league", "target_home_at_home", "target_away_away")}
    for season, raw, observed in snapshots:
        normalized, original = rows_from_snapshot(season, raw, observed, cutoff)
        raw_by_id = {m["matchID"]: m for m in original}
        if season == target_season:
            target = raw_by_id.get(target_id)
        evidence.append(dict(source_id=SOURCE, http_body_sha256=f.sha(raw), observed_at=f.z(observed),
                             url=f"https://api.openligadb.de/getmatchdata/bl1/{season}"))
        for r in normalized:
            start = f.timestamp(r["kickoff"])
            require(start < cutoff, "completed history after forecast cutoff")
            key = (start, *sorted((r["home"], r["away"])))
            require(key not in seen and r["id"] != match["id"], "historical fixture alias or target outcome")
            seen.add(key)
            if (cutoff-start).total_seconds() > Policy().history_days * 86400:
                excluded["outside_history_window"] += 1
                continue
            label, reason = halftime(raw_by_id[int(r["id"].split(":")[-1])], r)
            if label is None:
                excluded[reason] += 1
                continue
            groups = ["league"]
            if r["home"] == match["home"]:
                groups.append("target_home_at_home")
            if r["away"] == match["away"]:
                groups.append("target_away_away")
            for g in groups:
                stats[g][label] += 1
            rows.append(dict(fixture=r["id"], kickoff=r["kickoff"], observed_complete_at=r["received_at"],
                             receipt_sha256=r["receipt_sha"], label=label, groups=groups))
    require(target is not None and target["matchIsFinished"] is False and target["matchResults"] == []
            and f.timestamp(target["matchDateTimeUTC"]) == kickoff and
            [str(target[k]["teamId"]) for k in ("team1","team2")] == [match["home"], match["away"]],
            "target mismatch or outcome present in captured target")
    require(replay or f.clock() < kickoff, "kickoff passed before publication")
    n = {g: sum(c.values()) for g, c in stats.items()}
    baseline = candidate = None
    if n["league"] >= MIN_LEAGUE:
        baseline = {k:(1+stats["league"][k])/(4+n["league"]) for k in LABELS}
        a,b = ("target_home_at_home", "target_away_away")
        if min(n[a],n[b]) >= MIN_ROLE:
            # Average two role-conditional categorical forecasts. This is an
            # uncalibrated comparison candidate, not the synthetic donor's band model.
            candidate = {k:sum((stats[g][k]+SHRINK*baseline[k])/(n[g]+SHRINK) for g in (a,b))/2
                         for k in LABELS}
    result = dict(schema="genesis-s2-observed-v1", match=match, forecast_cutoff=f.z(cutoff),
                  synthetic=False, status="RESEARCH_CONDITIONAL_ONLY" if candidate else "INSUFFICIENT_ROLE_HISTORY",
                  target="regulation_second_half_goals_given_observed_halftime_0_0",
                  donor_commit=DONOR, receipts=evidence, counts=n, by_class={g:{k:c[k] for k in LABELS} for g,c in stats.items()},
                  excluded=dict(sorted(excluded.items())), lineage_sha256=f.digest(rows),
                  league_baseline=baseline, role_shrunk_hypothesis=candidate,
                  independently_corroborated_historical_scores=False,
                  activated_for_live_halftime=False, performance_claim=False,
                  evidence_limit="Completed HT/FT observed on single community-source snapshots. No historical publication/wall-clock HT claims.",
                  attribution="OpenLigaDB (https://www.openligadb.de), ODbL 1.0")
    return dict(result, report_hash=f.digest(result))


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--capture-dir", type=Path, required=True)
    ap.add_argument("--target", type=Path, required=True)
    ap.add_argument("--cutoff", required=True)
    ap.add_argument("--verify-archived", type=Path, help="read-only match against exact saved report")
    args = ap.parse_args(argv)
    try:
        target = f.read(args.target.read_bytes())
        season = int(target["match"]["id"].split(":")[2])
        snapshots = []
        for s in (season-1, season):
            p = args.capture_dir / f"bl1-{s}"
            snapshots.append((s,p.with_suffix(".json").read_bytes(),
                              f.timestamp(p.with_suffix(".utc").read_text(encoding="utf-8").strip())))
        result = analyze(snapshots,target,f.timestamp(args.cutoff),replay=args.verify_archived is not None)
        raw = f.dump(result)
        if args.verify_archived is not None:
            require(args.verify_archived.read_bytes() == (raw+"\n").encode(), "archived report differs")
            print(f.dump(dict(status="MATCHES_ARCHIVED_BYTES",report_hash=result["report_hash"])))
        else:
            print(raw)
    except (KeyError, OSError, TypeError, ValueError, OverflowError) as exc:
        ap.exit(2, f"S2 research rejected: {exc}\n")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
