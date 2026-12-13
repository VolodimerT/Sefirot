"""Offline prospective seal and paper 1X2 score; no source or clock authentication."""
import argparse
from datetime import datetime, timedelta, timezone
import hashlib
import json
import math
from pathlib import Path
import re
import sqlite3
from urllib.parse import urlsplit

from research.genesis.run import run

BASE_HEAD = "e668869dc23e1a1dd44c3c932c0b8b09e7e4dba2"
IMPORTER_SHA256 = "26f191d938836008c4fcb5f80998af50ead7dca6f7c3ffb5185a548a1ee57c56"
LEGACY_RECEIPT_SHA256 = "cb66ce2ff7a9697ddb9f4a1b999a6d24d3f0d66a1a099b9f04f1af97e1fde2ff"
SCOPE = "GENESIS_RESEARCH_ONLY"
LABELS = ("HOME", "DRAW", "AWAY")
HEX = re.compile(r"[0-9a-f]{64}")
UTC = timezone.utc


def check(condition, message):
    if not condition:
        raise ValueError(message)


def no_duplicates(pairs):
    result = {}
    for key, value in pairs:
        check(key not in result, f"duplicate JSON key: {key}")
        result[key] = value
    return result


def read(raw):
    def reject(value):
        raise ValueError(f"invalid JSON constant: {value}")
    obj = json.loads(raw, object_pairs_hook=no_duplicates, parse_constant=reject)
    check(isinstance(obj, dict), "top-level JSON object required")
    dump(obj)  # includes overflow such as 1e999
    return obj


def dump(obj):
    return json.dumps(obj, sort_keys=True, ensure_ascii=False, separators=(",", ":"), allow_nan=False)


def sha(raw):
    return hashlib.sha256(raw).hexdigest()


def digest(obj):
    return sha(dump(obj).encode("utf-8"))


def clock():
    return datetime.now(UTC)


def timestamp(raw):
    check(isinstance(raw, str) and bool(re.fullmatch(
        r"\d{4}-\d\d-\d\dT\d\d:\d\d:\d\d(?:\.\d{1,6})?(?:Z|\+00:00)", raw
    )), "explicit ISO UTC timestamp required")
    return datetime.fromisoformat(raw.replace("Z", "+00:00"))


def z(value):
    return value.isoformat().replace("+00:00", "Z")


def identity(sports):
    match = sports["match"]
    synthetic = sports["synthetic"]
    check(type(synthetic) is bool, "explicit boolean synthetic required")
    fields = {"id", "home", "away", "league", "kickoff", "sport", "format", "competition_profile"}
    check(isinstance(match, dict) and set(match) == fields and
          all(isinstance(v, str) and v and v == v.strip() for v in match.values()),
          "exact GENESIS match identity required")
    check(match["home"] != match["away"] and match["sport"] == "football" and
          match["format"] == "REGULATION_90", "only distinct regulation football teams supported")
    if not synthetic:
        check(bool(re.fullmatch(r"oldb:bl1:[0-9]{4}:[1-9][0-9]*", match["id"])) and
              match["league"] == "bl1" and match["competition_profile"] == "MEN" and
              all(re.fullmatch(r"[1-9][0-9]*", match[k]) for k in ("home", "away")),
              "real pilot requires OpenLigaDB Bundesliga team and fixture IDs")
    return match, synthetic, timestamp(match["kickoff"]), timestamp(sports["as_of"])


def source(record, kind, synthetic, match):
    check(isinstance(record, dict), f"{kind} evidence record required")
    check(bool(HEX.fullmatch(record.get("sha256", ""))), f"{kind} evidence SHA-256 required")
    url = urlsplit(record["url"])
    check(url.scheme == "https" and not url.username and not url.password and url.port is None and
          bool(url.path), "clean HTTPS provenance URL required")
    if not synthetic and kind == "provider":
        _, league, season, _ = match["id"].split(":")
        check(url.hostname == "api.openligadb.de" and bool(re.fullmatch(
            rf"/getmatchdata/{league}/{season}(?:/[1-9][0-9]*)?", url.path.lower()
        )), "OpenLigaDB matchdata provenance required")
    if not synthetic and kind == "dfl":
        check(url.hostname in {"www.bundesliga.com", "bundesliga.com", "products.bundesliga.com",
                              "www.dfl.de", "dfl.de"}, "official DFL/Bundesliga provenance required")
    return timestamp(record["observed_at"])


def schedule_check(schedule, match, synthetic, cutoff):
    check(type(schedule["synthetic"]) is bool and schedule["synthetic"] == synthetic and
          schedule["match"] == match, "schedule fixture or provenance differs")
    check(set(schedule) == {"synthetic", "match", "provider", "dfl"}, "unexpected schedule fields")
    for kind in ("provider", "dfl"):
        check(set(schedule[kind]) == {"url", "observed_at", "sha256"}, "unexpected schedule source fields")
        check(source(schedule[kind], kind, synthetic, match) <= cutoff, "schedule observed after input cutoff")
    check(schedule["provider"]["url"] != schedule["dfl"]["url"], "schedule needs two distinct sources")


def probabilities(result):
    check(result["status"] == "PROVISIONAL", "no scoreable provisional forecast")
    forecast = result["r0"]["forecast"]
    check(forecast["model"] == "BASELINE_V1", "only frozen baseline is supported")
    p = forecast["outcomes"]
    check(set(p) == set(LABELS) and all(type(v) in (int, float) and 0 < v < 1 for v in p.values()) and
          math.isclose(sum(p.values()), 1.0, rel_tol=0, abs_tol=1e-9), "invalid probability vector")
    return p


def build_seal(sports_raw, schedule_raw, now):
    sports, schedule = read(sports_raw), read(schedule_raw)
    match, synthetic, kickoff, cutoff = identity(sports)
    check(cutoff <= now < kickoff, "seal must use actual pre-kickoff local time after input cutoff")
    schedule_check(schedule, match, synthetic, cutoff)
    output = run(sports, mode="quick")
    probabilities(output)
    # The CLI re-stamps and rechecks after computation; the argument is for offline tests.
    return {"schema": "genesis-forward-seal-v1", "scope": SCOPE, "synthetic": synthetic,
            "base_head": BASE_HEAD, "importer_sha256": IMPORTER_SHA256,
            "sealed_at": z(now), "sports": sports, "schedule": schedule, "output": output,
            "input_bytes_sha256": sha(sports_raw), "schedule_bytes_sha256": sha(schedule_raw),
            "input_digest": digest(sports), "schedule_digest": digest(schedule), "output_digest": digest(output)}


def verify_seal(seal):
    check(seal["schema"] == "genesis-forward-seal-v1" and seal["scope"] == SCOPE and
          seal["base_head"] == BASE_HEAD and seal["importer_sha256"] == IMPORTER_SHA256,
          "unrecognized seal version")
    sports = seal["sports"]
    match, synthetic, kickoff, cutoff = identity(sports)
    check(type(seal["synthetic"]) is bool and seal["synthetic"] == synthetic, "seal provenance differs")
    sealed = timestamp(seal["sealed_at"])
    check(cutoff <= sealed < kickoff, "stale or invalid pre-match seal")
    check(all(HEX.fullmatch(seal[k]) for k in ("input_bytes_sha256", "schedule_bytes_sha256")),
          "invalid exact input byte hashes")
    check(seal["input_digest"] == digest(sports) and seal["schedule_digest"] == digest(seal["schedule"])
          and seal["output_digest"] == digest(seal["output"]), "seal digest mismatch")
    schedule_check(seal["schedule"], match, synthetic, cutoff)
    check(run(sports, mode="quick") == seal["output"], "frozen output does not reproduce")
    return match, synthetic, kickoff, sealed, probabilities(seal["output"])


def legacy(path):
    # Explicitly preserve the one earlier frozen pilot and its exact receipt; never reseal it.
    raw = (path / "receipt.json").read_bytes()
    check(sha(raw) == LEGACY_RECEIPT_SHA256, "unrecognized or corrupt pilot receipt")
    receipt = read(raw)
    sports_raw, out_raw = ((path / name).read_bytes() for name in ("input.json", "output.json"))
    check(receipt["head"] == BASE_HEAD and receipt["input_sha256"] == sha(sports_raw)
          and receipt["output_sha256"] == sha(out_raw), "pilot file hash mismatch")
    sports, output = read(sports_raw), read(out_raw)
    match, synthetic, kickoff, cutoff = identity(sports)
    sealed = timestamp(receipt["sealed_at_cloud_clock_utc"])
    check(not synthetic and cutoff <= sealed < kickoff and kickoff == timestamp(receipt["kickoff_utc"])
          and match["id"].endswith(":" + str(receipt["match_id"])), "invalid pilot fixture or time")
    check(output["r0"]["report_hash"] == receipt["report_hash"] and run(sports, mode="quick") == output,
          "pilot forecast does not reproduce")
    return raw, (match, synthetic, kickoff, sealed, probabilities(output))


def open_ledger(path):
    db = sqlite3.connect(path)
    try:
        with db:
            db.execute("""CREATE TABLE IF NOT EXISTS records (
                stage TEXT NOT NULL, source_id TEXT NOT NULL, fixture_key TEXT NOT NULL,
                record_digest TEXT NOT NULL, record TEXT NOT NULL,
                PRIMARY KEY (stage, source_id), UNIQUE(stage, fixture_key))""")
        return db
    except BaseException:
        db.close()
        raise


def register(db, stage, match, synthetic, obj, *, kickoff=None):
    namespace = "synthetic" if synthetic else "real"
    source_id = f"{namespace}:{match['id']}"
    key = dump([namespace, match["league"], match["competition_profile"], z(timestamp(match["kickoff"])),
                *sorted((match["home"], match["away"]))])
    try:
        with db:
            if kickoff is not None:
                # Obtain the write lock (and exclude readers in rollback-journal
                # mode) before sampling the timestamp or writing the receipt.
                db.execute("BEGIN EXCLUSIVE")
                sealed = clock()
                check(timestamp(obj["sports"]["as_of"]) <= sealed < kickoff,
                      "kickoff passed or local clock moved before input cutoff")
                obj["sealed_at"] = z(sealed)
            body = dump(obj)
            db.execute("INSERT INTO records VALUES (?,?,?,?,?)",
                       (stage, source_id, key, sha(body.encode("utf-8")), body))
            if kickoff is not None:
                check(sealed <= clock() < kickoff, "kickoff passed or local clock moved before commit")
    except sqlite3.IntegrityError as exc:
        raise ValueError(f"duplicate {stage} for this fixture in the local ledger") from exc


def trusted_seal(db, path):
    seal = read(path.read_bytes())
    data = verify_seal(seal)
    match, synthetic, *_ = data
    row = db.execute("SELECT record_digest, record FROM records WHERE stage='seal' AND source_id=?",
                     (("synthetic:" if synthetic else "real:") + match["id"],)).fetchone()
    check(row is not None and row[0] == digest(seal) and row[1] == dump(seal), "seal absent or changed in the original local ledger")
    return data, digest(seal)


def score(data, seal_digest, ft_raw, now):
    match, synthetic, kickoff, sealed, p = data
    ft = read(ft_raw)
    check(type(ft["synthetic"]) is bool and ft["synthetic"] == synthetic and ft["match"] == match,
          "result fixture or provenance differs")
    check(ft["status"] == "FINAL_REGULATION_90", "confirmed regulation FT required")
    scores = []
    for kind in ("provider", "dfl"):
        record = ft[kind]
        observed = source(record, kind, synthetic, match)
        check(sealed < observed <= now and observed - kickoff >= timedelta(minutes=90),
              f"{kind} FT observation outside admissible window")
        pair = record["score"]
        check(isinstance(pair, list) and len(pair) == 2 and all(type(n) is int and 0 <= n <= 99 for n in pair),
              f"invalid {kind} regulation score")
        scores.append(tuple(pair))
    check(ft["provider"]["url"] != ft["dfl"]["url"] and scores[0] == scores[1],
          "FT sources must be distinct and agree")
    home, away = scores[0]
    label = "HOME" if home > away else "AWAY" if away > home else "DRAW"
    return {"schema": "genesis-forward-score-v1", "scope": SCOPE, "synthetic": synthetic,
            "single_sample_only": True, "sealed_forecast_reference": seal_digest, "ft_sha256": sha(ft_raw),
            "match": match, "probabilities": p, "regulation_score": [home, away], "outcome": label,
            "brier_sum_1x2": sum((p[c] - (c == label)) ** 2 for c in LABELS),
            "log_loss": -math.log(p[label]), "ft_provenance": ft,
            "evidence_guarantee": "Local chronology, declared provenance and hash consistency only; no external authentication."}


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="cmd", required=True)
    seal_parser = sub.add_parser("seal")
    for name in ("sports", "schedule", "ledger"):
        seal_parser.add_argument("--" + name, type=Path, required=True)
    for name in ("verify", "score"):
        p = sub.add_parser(name)
        bundle = p.add_mutually_exclusive_group(required=True)
        bundle.add_argument("--seal", type=Path)
        bundle.add_argument("--legacy-pilot", type=Path)
        p.add_argument("--ledger", type=Path, required=name == "score")
        if name == "score":
            p.add_argument("--ft", type=Path, required=True)
    args = parser.parse_args(argv)
    db = None
    try:
        if args.cmd == "seal":
            result = build_seal(args.sports.read_bytes(), args.schedule.read_bytes(), clock())
            match, synthetic, kickoff, _, _ = verify_seal(result)
            db = open_ledger(args.ledger)
            register(db, "seal", match, synthetic, result, kickoff=kickoff)
        else:
            if args.ledger:
                check(args.ledger.is_file() or args.legacy_pilot is not None, "original ledger required")
                db = open_ledger(args.ledger)
            if args.legacy_pilot:
                raw, data = legacy(args.legacy_pilot)
                seal_digest = sha(raw)
            else:
                check(db is not None, "original ledger required")
                data, seal_digest = trusted_seal(db, args.seal)
            match, synthetic, kickoff, sealed, _ = data
            if args.cmd == "score":
                result = score(data, seal_digest, args.ft.read_bytes(), clock())
                register(db, "score", match, synthetic, result)
            else:
                result = {"status": "VERIFIED_LOCAL_SEAL", "scope": SCOPE, "synthetic": synthetic,
                          "match": match, "kickoff": z(kickoff), "sealed_at": z(sealed),
                          "seal_digest": seal_digest, "externally_authenticated": False}
        print(dump(result))
        return 0
    except (OSError, ValueError, OverflowError, KeyError, TypeError, sqlite3.Error) as exc:
        parser.error(str(exc))
    finally:
        if db:
            db.close()


if __name__ == "__main__":
    raise SystemExit(main())
