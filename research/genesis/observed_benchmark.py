"""Research-only 1X2 comparison from actual OpenLigaDB observation snapshots.

A current capture can prepare future comparison vectors. It cannot demonstrate
that a prior result was available on any earlier date.
"""
import argparse
from hashlib import sha256
from pathlib import Path

from research.genesis import forward as f
from research.genesis.forecast import forecast
from research.prediction_edge_v3.models import fit
from sefirot.contracts import Policy

SOURCE = "openligadb-single-source-lab"
LABEL = "PROSPECTIVE_INPUT_CAPTURE_RESEARCH"


def require(ok, reason):
    if not ok:
        raise ValueError(reason)


def rows_from_snapshot(season, raw, observed, cutoff):
    require(observed <= cutoff, "capture was not available by forecast cutoff")
    matches = f.read(b'{"matches":' + raw + b'}')["matches"]
    require(isinstance(matches, list), "match list required")
    ids, rows = set(), []
    for m in matches:
        require(m["leagueShortcut"] == "bl1" and type(m["leagueSeason"]) is int
                and m["leagueSeason"] == season, "snapshot league/season mismatch")
        ident, home, away = m["matchID"], m["team1"]["teamId"], m["team2"]["teamId"]
        require(all(type(x) is int and x > 0 for x in (ident, home, away)) and home != away
                and ident not in ids, "duplicate fixture or invalid numeric identity")
        ids.add(ident)
        started = f.timestamp(m["matchDateTimeUTC"])
        require(type(m["matchIsFinished"]) is bool, "invalid finish flag")
        if not m["matchIsFinished"]:
            continue
        final = [x for x in m["matchResults"] if x.get("resultTypeKind") == "After90Minutes"]
        if not final:
            continue
        require(len(final) == 1 and (observed - started).total_seconds() >= 5400,
                "ambiguous final or final observed prematurely")
        hg, ag = final[0]["pointsTeam1"], final[0]["pointsTeam2"]
        require(all(type(n) is int and 0 <= n <= 50 for n in (hg, ag)), "invalid goals")
        # Observation is an upper bound on finished_at, not actual whistle or publication.
        rows.append(dict(id=f"oldb:bl1:{season}:{ident}", home=str(home), away=str(away),
                         league="bl1", competition_profile="MEN", kickoff=f.z(started),
                         finished_at=f.z(observed), received_at=f.z(observed),
                         home_goals=hg, away_goals=ag, source_id=SOURCE, season=season,
                         receipt_sha=sha256(raw).hexdigest(), synthetic=False))
    return rows, matches


def compare_capture(snapshots, target_sports, cutoff, *, replay=False):
    match = target_sports["match"]
    require(target_sports["synthetic"] is False and match["id"].startswith("oldb:bl1:"),
            "explicit real Bundesliga pilot fixture required")
    kickoff = f.timestamp(match["kickoff"])
    require(cutoff < kickoff and cutoff <= f.clock(), "forecast cutoff must be pre-match and not future")
    target_season, target_id = map(int, match["id"].split(":")[2:])
    require([i[0] for i in snapshots] == [target_season - 1, target_season], "expected two pinned seasons")
    rows, target, receipts = [], None, []
    for season, raw, observed in snapshots:
        part, matches = rows_from_snapshot(season, raw, observed, cutoff)
        rows += part
        receipts.append(dict(season=season, observed_at=f.z(observed), rows=len(part),
                             sha256=f.sha(raw), url=f"https://api.openligadb.de/getmatchdata/bl1/{season}"))
        if season == target_season:
            found = [m for m in matches if m["matchID"] == target_id]
            require(len(found) == 1, "target fixture missing")
            target = found[0]
    require(target is not None and target["matchIsFinished"] is False and not target["matchResults"]
            and f.timestamp(target["matchDateTimeUTC"]) == kickoff
            and [str(target[k]["teamId"]) for k in ("team1", "team2")] == [match["home"], match["away"]],
            "target fixture has outcomes or contradicts frozen identity")
    policy = Policy()
    rows = [r for r in rows if (cutoff - f.timestamp(r["kickoff"])).total_seconds() <= policy.history_days * 86400]
    inputs = dict(match=match, as_of=f.z(cutoff), synthetic=False, evidence=[],
                  sources=[dict(id=SOURCE, independence_group="OpenLigaDB-single-source",
                                reliability=policy.min_source_reliability, enabled=True)],
                  history=[{k:v for k,v in r.items() if k not in ("synthetic", "receipt_sha", "season")}
                           for r in rows])
    artifacts = [fit(model, rows, cutoff=f.z(cutoff), league="bl1", profile="MEN", season=target_season)
                 for model in ("DC_DYNAMIC_V1", "SOS_LITE_V1")]
    primary = forecast(inputs, artifacts=artifacts, season=target_season, compare_models=True)
    require(replay or f.clock() < kickoff, "kickoff passed before publication of comparison")
    report = dict(schema="genesis-observed-cohort-v1", scope=LABEL,
                  attribution="Data from OpenLigaDB (www.openligadb.de), ODbL 1.0",
                  observation="Independent provenance of historic publication and whistle not asserted.",
                  limitations=["single community source; reliability parameter is a threshold, not a measured rate",
                               "same-snapshot results share conservative receipt; Elo and SOS temporal context is limited",
                               "not a retrospective backtest, calibrated model, ensemble or evidence of accuracy"],
                  receipts=receipts, sports=inputs, result=primary,
                  artifact_hashes={a["model"]:a["hash"] for a in artifacts})
    report["report_hash"] = f.digest(report)
    return report


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--capture-dir", type=Path, required=True)
    ap.add_argument("--target", type=Path, required=True)
    ap.add_argument("--cutoff", required=True)
    ap.add_argument("--verify-archived", type=Path,
                    help="check exact frozen output; print digest only, never a new forecast")
    args = ap.parse_args(argv)
    try:
        target = f.read(args.target.read_bytes())
        season = int(target["match"]["id"].split(":")[2])
        captures = []
        for s in (season - 1, season):
            p = args.capture_dir / f"bl1-{s}"
            obs = f.timestamp(p.with_suffix(".utc").read_text().strip())
            captures.append((s, p.with_suffix(".json").read_bytes(), obs))
        result = compare_capture(captures, target, f.timestamp(args.cutoff), replay=args.verify_archived is not None)
        canonical = f.dump(result)
        if args.verify_archived:
            require(args.verify_archived.read_bytes() == (canonical + "\n").encode(),
                    "comparison differs from exact archived output")
            print(f.dump(dict(status="MATCHES_ARCHIVED_BYTES", report_hash=result["report_hash"],
                              independently_timestamped=False)))
        else:
            print(canonical)
    except (OSError, TypeError, KeyError, ValueError) as exc:
        ap.exit(2, f"observed comparison rejected: {exc}\n")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
