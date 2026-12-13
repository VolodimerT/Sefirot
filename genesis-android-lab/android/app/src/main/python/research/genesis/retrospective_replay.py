"""Descriptive single-match replay against later OpenLigaDB snapshots, never a seal."""
import argparse
from collections import Counter
from datetime import datetime, timedelta, timezone
from hashlib import sha256
from math import log
from pathlib import Path
from research.genesis import forward as f
from research.genesis.forecast import forecast
from research.prediction_edge_v3.models import fit
from sefirot.contracts import Policy

SOURCE = "openligadb-retrospective-update-proxy"
MATCH_KEYS = {"id","home","away","league","kickoff","sport","format","competition_profile"}

def proxy_time(value):
    stamp = datetime.fromisoformat(value)
    # Source wall time has no offset. UTC is conservative versus Europe/Berlin.
    return stamp.replace(tzinfo=timezone.utc) if stamp.tzinfo is None else stamp.astimezone(timezone.utc)

def predict_replay(snapshots, original, embargo_hours=3):
    if original["synthetic"] is not False or set(original["match"]) != MATCH_KEYS:
        raise ValueError("expected immutable real target identity only")
    match = original["match"]
    cutoff, kickoff = f.timestamp(original["as_of"]), f.timestamp(match["kickoff"])
    league, profile = match["league"], match["competition_profile"]
    namespace, identity_league, year, match_id = match["id"].split(":")
    season = int(year)
    if (namespace, identity_league, league, profile, match["format"]) != ("oldb","bl1","bl1","MEN","REGULATION_90") or cutoff >= kickoff or embargo_hours < 3:
        raise ValueError("expected regulation Bundesliga and conservative prematch cutoff")
    if [s for s,_,_ in snapshots] != [season-1, season]:
        raise ValueError("expected two ordered seasons")
    p = Policy()
    rows, receipts, skipped, known = [], [], Counter(), set()
    for sy, raw, observed in snapshots:
        if observed <= kickoff:
            raise ValueError("this command labels post-kickoff captures only")
        receipt = sha256(raw).hexdigest()
        season_rows = []
        for r in f.read(b'{"matches":' + raw + b'}')["matches"]:
            # Target and same-day/future rows leave without reading result fields.
            if str(r["matchID"]) == match_id:
                skipped["target_id"] += 1
                continue
            started = f.timestamp(r["matchDateTimeUTC"])
            if started.date() >= cutoff.date() or started + timedelta(hours=embargo_hours) > cutoff:
                skipped["calendar_or_embargo"] += 1
                continue
            if (cutoff-started).total_seconds() > p.history_days*86400:
                skipped["policy_lookback"] += 1
                continue
            home, away = str(r["team1"]["teamId"]), str(r["team2"]["teamId"])
            if r["leagueSeason"] != sy or r["leagueShortcut"] != league or home == away:
                raise ValueError("bad fixture identity")
            try:
                proxy = proxy_time(r["lastUpdateDateTime"])
            except (TypeError, ValueError):
                skipped["invalid_update_proxy"] += 1
                continue
            if proxy < started + timedelta(minutes=90) or proxy > cutoff:
                skipped["update_proxy_outside_window"] += 1
                continue
            if r["matchIsFinished"] is not True:
                skipped["not_finished"] += 1
                continue
            final = [x for x in r["matchResults"] if x.get("resultTypeKind") == "After90Minutes"]
            if len(final) != 1:
                skipped["no_unique_regulation_ft"] += 1
                continue
            key = (started, frozenset((home,away)))
            if key in known:
                raise ValueError("duplicate physical fixture")
            known.add(key)
            season_rows.append(dict(id=f"oldb:bl1:{sy}:{r['matchID']}",home=home,away=away,league=league,
                competition_profile=profile,kickoff=f.z(started),finished_at=f.z(proxy),received_at=f.z(proxy),
                home_goals=final[0]["pointsTeam1"],away_goals=final[0]["pointsTeam2"],
                source_id=SOURCE,season=sy,synthetic=False))
        # Predictor metadata is also isolated from the unfiltered source hash.
        season_rows.sort(key=lambda row: row["id"])
        redacted_digest = f.digest(season_rows)
        rows.extend(dict(row, receipt_sha=redacted_digest) for row in season_rows)
        receipts.append(dict(season=sy,observed_at=f.z(observed),sha256=receipt,
                             redacted_model_rows_sha256=redacted_digest,included=len(season_rows)))
    sports = dict(match=match,as_of=f.z(cutoff),synthetic=False,evidence=[],
        sources=[dict(id=SOURCE,independence_group="OpenLigaDB-single-source",
                      reliability=p.min_source_reliability,enabled=True)],
        history=[{k:v for k,v in r.items() if k not in {"season","receipt_sha","synthetic"}} for r in rows])
    artifacts = [fit(m,rows,cutoff=f.z(cutoff),league=league,profile=profile,season=season)
                 for m in ("DC_DYNAMIC_V1","SOS_LITE_V1")]
    result = forecast(sports,artifacts=artifacts,season=season,compare_models=True)
    return dict(scope="RETROSPECTIVE_ONLY_NOT_A_FORECAST_OR_SEAL", attribution="OpenLigaDB (www.openligadb.de), ODbL 1.0",
        verified_historical_availability=False, calibrated=False, receipt_semantics="observed_at is capture time; offsetless lastUpdateDateTime interpreted as UTC, used as latest-update proxy, not verified whistle, receipt or first publication; model receipt hash binds redacted rows, archive SHA binds the post-kickoff snapshot",
        embargo_hours=embargo_hours, receipts=receipts, excluded=dict(skipped), result=result)

def metrics(p, winning):
    return dict(brier_sum_1x2=sum((x-(k==winning))**2 for k,x in p.items()), log_loss=-log(p[winning]))

def main():
    ap=argparse.ArgumentParser()
    ap.add_argument("--captures",type=Path,required=True)
    ap.add_argument("--target",type=Path,required=True)
    ap.add_argument("--settled-score",type=Path)
    ap.add_argument("--embargo-hours",type=int,default=3)
    args=ap.parse_args()
    original=f.read(args.target.read_bytes())
    season=int(original["match"]["id"].split(":")[2])
    snapshots=[(s,(args.captures/f"bl1-{s}.json").read_bytes(),f.timestamp((args.captures/f"bl1-{s}.utc").read_text().strip())) for s in (season-1,season)]
    report=predict_replay(snapshots, original, args.embargo_hours)
    # The settled FT is read only after all models have returned.
    if args.settled_score:
        scored=f.read(args.settled_score.read_bytes())
        if scored["match"] != original["match"]:
            raise ValueError("sealed score is for a different fixture")
        report["retrospective_single_match_metrics"]={
            "original":metrics(scored["probabilities"],scored["outcome"]),
            **{m["model"]:metrics(m["outcomes"],scored["outcome"])
               for m in report["result"]["comparison"]["models"] if m["outcomes"]}}
    print(f.dump(report))

if __name__ == "__main__":
    main()
