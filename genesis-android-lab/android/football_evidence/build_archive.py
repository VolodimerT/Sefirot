"""Build an attributed non-operational Bundesliga 2017/18 historical research artifact."""
import argparse
from collections import Counter
from datetime import datetime
from hashlib import sha256
import json
from pathlib import Path
import re
import struct
import zipfile
import zlib

INPUTS = {
    "matches.zip": "c8f92bb7533e5c127e043cee764c991b5c25b4f5e70a65be931baae0b1765ce9",
    "players.json": "877a111cb1005b73df5645e9338bd74fb4b496bace2fbc545a72abb3b73efa2e",
    "events.de-prefix": "567ad7de6580445c077ca1de5973cc7618243371c308427b868347051253b50f",
}
LICENSE = "https://creativecommons.org/licenses/by/4.0/"
SOURCES = {
    "matches": "10.6084/m9.figshare.7770422.v1",
    "players": "10.6084/m9.figshare.7765196.v3",
    "events": "10.6084/m9.figshare.7770599.v1",
}

def check(ok, reason):
    if not ok:
        raise ValueError(reason)

def decode_event_prefix(source, prefix):
    header = (source/"events.de-prefix.headers").read_text()
    check(re.search(r"^content-range: bytes 32158787-32420930/77323413\s*$", header, re.I|re.M),
          "event range mismatch")
    sig, _, flags, method, _, _, _, _, _, n, extra = struct.unpack_from("<IHHHHHIIIHH", prefix)
    check(sig == 0x04034b50 and method == 8 and not flags & 1 and
          prefix[30:30+n] == b"events_Germany.json", "unexpected ZIP member")
    raw = zlib.decompressobj(-15).decompress(prefix[30+n+extra:], 5_000_000).decode("utf-8", "ignore")
    check(raw.startswith("["), "event JSON prefix expected")
    parser = json.JSONDecoder()
    pos = 1
    rows = []
    while pos < len(raw):
        while pos < len(raw) and (raw[pos].isspace() or raw[pos] == ","):
            pos += 1
        try:
            row, pos = parser.raw_decode(raw, pos)
        except ValueError:
            break
        rows.append(row)
    check(len(rows) == len({r["id"] for r in rows}) == 10976, "unexpected event coverage")
    return rows

def historical_match(row, players):
    check(row["competitionId"] == 426 and row["seasonId"] == 181137 and
          row["duration"] == "Regular" and row["status"] == "Played", "unexpected fixture")
    squads = {}
    for ident, side in row["teamsData"].items():
        check(str(side["teamId"]) == ident and side["side"] not in squads, "invalid squad")
        formation = side["formation"]
        xi = [r["playerId"] for r in formation["lineup"]]
        bench = [r["playerId"] for r in formation["bench"]]
        changes = [[x["minute"],x["playerIn"],x["playerOut"]] for x in formation["substitutions"]]
        check(len(xi) == len(set(xi)) == 11 and all(p in players for p in xi), "invalid XI")
        check(all(0 <= sub[0] <= 130 for sub in changes), "invalid change minute")
        check(not set(xi)&set(bench) and len(bench)==len(set(bench)), "duplicate player position")
        observed_goals = {}
        for p in formation["lineup"] + formation["bench"]:
            x = p["goals"]
            check(x == "null" or str(x).isdigit(), "unexpected player goals value")
            if x != "null" and int(x):
                observed_goals[str(p["playerId"])] = int(x)
        coach = side["coachId"]
        squads[side["side"]] = dict(team=side["teamId"], coach=coach if coach > 0 else None,
                                    score=side["score"], starters=xi, bench=bench, changes=changes,
                                    recorded_player_goals=observed_goals)
    check(set(squads) == {"home","away"}, "expected both squads")
    return dict(id=row["wyId"], kickoff_utc=datetime.strptime(row["dateutc"],"%Y-%m-%d %H:%M:%S").strftime("%Y-%m-%dT%H:%M:%SZ"),
                round=row["gameweek"], squads=squads)

def build(source):
    raw = {}
    manifest=json.loads((source/"Wyscout-historical-LAB"/"SOURCE-METADATA.json").read_bytes())
    for kind, doi in SOURCES.items():
        item=manifest[kind]
        check(item["doi"] == doi and any(r.get("rightsIdentifier") == "cc-by-4.0"
              for r in item["datacite"]["rightsList"]), "unverified source rights")
    for name,digest in INPUTS.items():
        raw[name] = (source/name).read_bytes()
        check(sha256(raw[name]).hexdigest() == digest, f"wrong source hash: {name}")
    z = zipfile.ZipFile(source/"matches.zip")
    with z:
        check(z.testzip() is None, "match ZIP CRC failure")
        matches = json.loads(z.read("matches_Germany.json"))
    players = {p["wyId"]: {"name":p["shortName"].encode().decode(), "nominal_role":p["role"]["code3"]}
               for p in json.loads(raw["players.json"])}
    for p in players.values():
        # Provider escapes Unicode in some display strings. Decode only literal \uNNNN.
        p["name"] = re.sub(r"\\u([0-9a-fA-F]{4})", lambda m:chr(int(m[1],16)), p["name"])
    matches = sorted([historical_match(r,players) for r in matches],key=lambda a:(a["kickoff_utc"],a["id"]))
    indexed = {r["id"]:r for r in matches}
    check(len(matches)==len(indexed)==306 and len({r["round"] for r in matches})==34,"unexpected scope")
    ids = {i for m in matches for s in m["squads"].values() for i in
           (s["starters"]+s["bench"]+[p for sub in s["changes"] for p in sub[1:]])}
    events={}
    last=None
    for row in decode_event_prefix(source,raw["events.de-prefix"]):
        mid=row["matchId"]
        tid=row["teamId"]
        check(mid in indexed and tid in {s["team"] for s in indexed[mid]["squads"].values()}, "bad event-team join")
        check(row["matchPeriod"] in ("1H","2H") and row["positions"] and
              all(0<=p[k]<=100 for p in row["positions"] for k in "xy"), "bad event scope")
        if mid != last:
            check(mid not in events,"unordered event batch")
            events[mid] = {"scope":"BOUNDED_PREFIX_GROUP_ENDED", "count":0, "team_events":{}, "player_events":{},
                           "unattributed":0, "unjoined_player":0}
        e = events[mid]
        e["count"] += 1
        label = row["subEventName"] or row["eventName"]
        if not isinstance(label, str) or not label:
            label = "Unlabelled action"
        e["team_events"].setdefault(str(tid),Counter())[label] += 1
        pid=row["playerId"]
        if not pid:
            e["unattributed"] += 1
        elif pid not in ids or pid not in players:
            e["unjoined_player"] += 1
        else:
            e["player_events"].setdefault(str(pid),Counter())[label] += 1
        last = mid
    check(len(events)==7 and last is not None,"unexpected event group coverage")
    events[last]["scope"]="TRUNCATED_LAST_GROUP"
    # Do not include currentTeamId, private attributes, event coordinates or raw records.
    return dict(schema="GENESIS_WYSCOUT_HISTORICAL_V1", scope="HISTORICAL_RESEARCH_ONLY",
                policy=dict(prematch_admitted=False, verified_admitted=False, current=False,
                            historical_first_publication="UNKNOWN", extended_event_archive_crc="NOT_TESTED"),
                provenance=dict(doi=SOURCES, collection="10.6084/m9.figshare.c.4415000.v2",
                                article="10.1038/s41597-019-0247-7", license=LICENSE,
                                attribution="Wyscout; Luca Pappalardo and Emanuele Massucco (2019); GENESIS derived aggregates",
                                receipt_validation_date_utc="2026-12-13", source_sha256=INPUTS,
                                event_member="events_Germany.json", event_range="bytes 32158787-32420930/77323413"),
                competition="Bundesliga", competition_id=426, season="2017/18", season_id=181137,
                matches=matches, players={str(p):players[p] for p in sorted(ids & players.keys())}, events=events)

if __name__=="__main__":
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("input_dir",type=Path)
    parser.add_argument("output",type=Path)
    args=parser.parse_args()
    value=build(args.input_dir)
    args.output.write_text(json.dumps(value,ensure_ascii=True,sort_keys=True,separators=(",",":"))+"\n",encoding="utf-8")
    print(sha256(args.output.read_bytes()).hexdigest(),args.output.stat().st_size)
