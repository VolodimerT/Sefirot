"""Read-only descriptive football intelligence from pinned historical Wyscout evidence."""
from collections import Counter
from hashlib import sha256
import json
from pathlib import Path

ARCHIVE_SHA256 = "81acf339f2fd45dd9bb482911618d79c534303acc085809bfe1f4411230bc633"
ARCHIVE_FILENAME = "wyscout_bundesliga_2017_historical.json"
SCOPE = "HISTORICAL_RESEARCH_ONLY"
LIMIT = 300_000


def load_archive(path):
    with Path(path).open("rb") as handle:
        return read_archive(handle)


def read_archive(handle):
    body = handle.read(LIMIT+1)
    if len(body)>LIMIT or sha256(body).hexdigest()!=ARCHIVE_SHA256:
        raise ValueError("Wyscout historical archive hash mismatch")
    archive = json.loads(body)
    if archive.get("scope") != SCOPE or archive["policy"]["prematch_admitted"] or archive["policy"]["verified_admitted"]:
        raise ValueError("unsafe historical evidence scope")
    return archive


def _id(value):
    if type(value) is int and value > 0:
        return value
    if type(value) is str and value.isascii() and value.isdecimal() and 0<len(value)<12 and int(value)>0:
        return int(value)
    raise ValueError("positive Wyscout ID expected")


def _base(archive):
    return dict(scope=SCOPE, season=archive["season"], competition=archive["competition"],
                provenance=archive["provenance"], can_affect_forecast=False,
                historical_publication_before_kickoff="UNKNOWN")


def _contexts(archive,team_id=None):
    for match in archive["matches"]:
        duo = match["squads"]
        for s,o in (("home","away"),("away","home")):
            if team_id is None or duo[s]["team"]==team_id:
                yield match, duo[s], duo[o]


def _split_context(rows):
    total = len(rows)
    wins = sum(s["score"]>o["score"] for _,s,o in rows)
    losses = sum(s["score"]<o["score"] for _,s,o in rows)
    draws = total-wins-losses
    return dict(n=total,wins=wins,draws=draws,losses=losses,
                points_per_match=round((3*wins+draws)/total,3) if total else None,
                goals_for=sum(s["score"] for _,s,_ in rows),
                goals_against=sum(o["score"] for _,_,o in rows))


def _event_sample(archive, key, ident):
    types=Counter()
    joins=[]
    for match, evidence in archive["events"].items():
        counts=evidence[key].get(str(ident))
        if counts:
            joins.append(dict(match=int(match),scope=evidence["scope"],count=sum(counts.values())))
            types.update(counts)
    return dict(sample_scope="BOUNDED_EVENT_PREFIX_NOT_SEASON_METRICS" if joins else "NO_SAMPLE",
                fixture_groups=sorted(joins,key=lambda r:r["match"]),events=dict(sorted(types.items())),
                limitations=["No per-90 estimates", "Incomplete event archive", "No pressing/formation inference"])


def summary(archive):
    rows=list(_contexts(archive))
    starts=[p for _,s,_ in rows for p in s["starters"]]
    bench=[p for _,s,_ in rows for p in s["bench"]]
    out=_base(archive)
    out.update(status="HISTORICAL_AVAILABLE",matches=len(archive["matches"]),
               team_count=len({s["team"] for _,s,_ in rows}),starter_rows=len(starts),
               distinct_starters=len(set(starts)), bench_rows=len(bench),
               bench_catalog_rows=sum(str(p) in archive["players"] for p in bench),
               players_with_catalog=len(archive["players"]),
               coach_known_slots=sum(s["coach"] is not None for _,s,_ in rows),team_slots=len(rows),
               event_records=sum(e["count"] for e in archive["events"].values()),
               event_fixture_groups=len(archive["events"]), truncated_event_fixture_groups=
               sum(e["scope"]=="TRUNCATED_LAST_GROUP" for e in archive["events"].values()),
               unknown=["current lineups", "injuries", "suspensions", "actual tactical formations", "current coach", "season-wide event rates"])
    return out


def team_profile(archive, wyscout_team_id):
    t=_id(wyscout_team_id)
    rows=list(_contexts(archive,t))
    out=_base(archive)
    if not rows:
        return out | dict(team=t,status="NOT_IN_HISTORICAL_ARCHIVE")
    starters=Counter(p for _,s,_ in rows for p in s["starters"])
    bench=Counter(p for _,s,_ in rows for p in s["bench"])
    replacements=Counter(x[1] for _,s,_ in rows for x in s["changes"])
    overlaps=[len(set(a[1]["starters"])&set(b[1]["starters"])) for a,b in zip(rows,rows[1:])]
    transitions=[]; prev=None; last_seen=None; unknown_gap=0
    for match,s,_ in rows:
        cid=s["coach"]
        if cid is None:
            unknown_gap+=1
            continue
        if prev is not None and cid!=prev:
            transitions.append(dict(previous_coach=prev, next_coach=cid,
                last_observed_previous_utc=last_seen, first_observed_next_utc=match["kickoff_utc"],
                unknown_matches_in_gap=unknown_gap, interpretation="OBSERVED_COACH_ID_CHANGE_NOT_CAUSAL"))
        prev=cid; last_seen=match["kickoff_utc"]; unknown_gap=0
    return out | dict(team=t, status="HISTORICAL_AVAILABLE", matches=len(rows),
        squad_depth=dict(distinct_starters=len(starters),distinct_bench_ids=len(bench),
            distinct_players_listed=len(starters.keys()|bench.keys()),
            catalog_missing_bench_ids=sorted(p for p in bench if str(p) not in archive["players"]),
            recorded_substitutions=sum(replacements.values()),distinct_players_subbed_in=len(replacements),
            avg_starting_xi_overlap=round(sum(overlaps)/len(overlaps),3) if overlaps else None,
            adjacent_fixture_pairs=len(overlaps), substitute_quality=None),
        coach_known_matches=sum(s["coach"] is not None for _,s,_ in rows), changes=transitions,
        events=_event_sample(archive,"team_events",t), current_roster=None)


def player_profile(archive, wyscout_player_id):
    p=_id(wyscout_player_id)
    out=_base(archive)
    rows=[(m,s) for m,s,_ in _contexts(archive) if p in s["starters"] or p in s["bench"] or
          any(p in change[1:] for change in s["changes"])]
    if not rows:
        return out | dict(player=p,status="NOT_IN_HISTORICAL_ARCHIVE")
    cnt=Counter()
    teams=Counter()
    for _,s in rows:
        teams[s["team"]]+=1
        cnt["start"]+=p in s["starters"]
        cnt["bench"]+=p in s["bench"]
        cnt["sub_in"]+=sum(x[1]==p for x in s["changes"])
        cnt["sub_out"]+=sum(x[2]==p for x in s["changes"])
        cnt["goals"]+=s["recorded_player_goals"].get(str(p),0)
    return out | dict(player=p,status="HISTORICAL_AVAILABLE", team_fixture_counts=dict(teams),
        directory=archive["players"].get(str(p)), reported_starts=cnt["start"],
        recorded_bench=cnt["bench"],subbed_in=cnt["sub_in"],subbed_out=cnt["sub_out"],
        recorded_player_goals=cnt["goals"], events=_event_sample(archive,"player_events",p),
        missing=["injury and suspension history","exact minutes and per-90 contribution","rating of defensive contribution",
                 "current availability","team affiliation today"])


def coach_profile(archive, wyscout_coach_id):
    c=_id(wyscout_coach_id)
    out=_base(archive)
    team_rows={}
    for row in _contexts(archive):
        if row[1]["coach"]==c:
            team_rows.setdefault(row[1]["team"],[]).append(row)
    if not team_rows:
        return out | dict(coach=c,status="NOT_IN_HISTORICAL_ARCHIVE")
    return out | dict(coach=c, status="HISTORICAL_AVAILABLE",
        teams={tid:_split_context(rows)|dict(first_utc=rows[0][0]["kickoff_utc"],
                   last_utc=rows[-1][0]["kickoff_utc"],
                   recorded_substitutions=sum(len(q["changes"]) for _,q,_ in rows)) for tid,rows in team_rows.items()},
        formation=None, opponent_adaptation=None, causal_effect_of_coach=None, current_affiliation=None)


def fixture_evidence(archive, wyscout_match_id):
    mid=_id(wyscout_match_id)
    out=_base(archive)
    for m in archive["matches"]:
        if m["id"]==mid:
            e=archive["events"].get(str(mid))
            return out | dict(status="HISTORICAL_AVAILABLE",match=m, event_summary=
                (dict(scope=e["scope"],count=e["count"],team_events=e["team_events"],
                      unattributed=e["unattributed"],unjoined_player=e["unjoined_player"]) if e
                 else dict(scope="NO_SAMPLE")), pre_match_lineup_availability="UNKNOWN", formation=None)
    return out | dict(status="NOT_IN_HISTORICAL_ARCHIVE",match=mid)
