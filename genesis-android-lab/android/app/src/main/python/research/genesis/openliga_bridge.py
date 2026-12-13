"""Capture authorized public Bundesliga fixtures and stage a local GENESIS job."""
import argparse
from contextlib import closing
from datetime import timedelta
import json
import os
from pathlib import Path
import sqlite3
import tempfile
from time import monotonic
from urllib.error import HTTPError, URLError
from urllib.request import HTTPRedirectHandler, Request, build_opener

from . import forward as f
from .forecast import Policy

API = "https://api.openligadb.de"
AGENT = "SEFIROT-GENESIS-LAB/0.1 (+https://github.com/VolodimerT/Sefirot)"
MAX_BYTES = 2 * 1024 * 1024
COOLDOWN = timedelta(minutes=5)
RATE_BACKOFF = timedelta(hours=1)


def save(path, raw, *, overwrite=False):
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = None
    try:
        with tempfile.NamedTemporaryFile(dir=path.parent, delete=False) as file:
            temporary = Path(file.name)
            file.write(raw)
            file.flush()
            os.fsync(file.fileno())
        # Windows won't rename or unlink an opened NamedTemporaryFile.
        if overwrite:
            os.replace(temporary, path)
        else:
            try:
                os.link(temporary, path)
            except FileExistsError:
                f.check(path.read_bytes() == raw, f"existing bytes differ: {path.name}")
    finally:
        if temporary is not None:
            temporary.unlink(missing_ok=True)


def json_bytes(value):
    return f.dump(value).encode()


def number(value, minimum, maximum, label):
    f.check(type(value) is int and minimum <= value <= maximum, f"invalid {label}")
    return value


def url(season, day):
    return f"{API}/getmatchdata/bl1/{number(season, 1990, 9998, 'season')}/{number(day, 1, 34, 'matchday')}"


def parse_matches(raw, season, day):
    # Reuse the strict JSON parser with an object envelope; reject duplicate keys,
    # nonfinite values, mismatched matchday receipts and ambiguous fixture IDs.
    data = f.read(b'{"records":' + raw + b'}')["records"]
    f.check(isinstance(data, list) and 0 < len(data) <= 25, "unexpected fixture count")
    output = {}
    aliases = set()
    for row in data:
        f.check(row["leagueShortcut"] == "bl1" and type(row["leagueSeason"]) is int and
                row["leagueSeason"] == season and type(row["group"]["groupOrderID"]) is int and
                row["group"]["groupOrderID"] == day, "unexpected league, season or matchday")
        identifier = number(row["matchID"], 1, 2**63 - 1, "match ID")
        match = match_identity(row, season)
        f.check(type(row["matchIsFinished"]) is bool and isinstance(row["matchResults"], list),
                "unexpected result state")
        key = (match["kickoff"], *sorted((match["home"], match["away"])))
        f.check(identifier not in output and key not in aliases, "ambiguous provider fixture")
        output[identifier] = row
        aliases.add(key)
    return output


def match_identity(row, season):
    def team(record):
        return str(number(record["teamId"], 1, 2**63 - 1, "team ID"))
    home, away = team(row["team1"]), team(row["team2"])
    f.check(home != away, "fixture uses the same team twice")
    kickoff = f.z(f.timestamp(row["matchDateTimeUTC"]))
    return dict(id=f"oldb:bl1:{season}:{row['matchID']}", home=home, away=away, league="bl1",
                kickoff=kickoff, sport="football", format="REGULATION_90", competition_profile="MEN")


def regulation(row, observed):
    if row["matchIsFinished"] is not True:
        return None
    kickoff = f.timestamp(row["matchDateTimeUTC"])
    f.check(observed - kickoff >= timedelta(minutes=90), "FT observed before the minimum time")
    finals = [x for x in row["matchResults"] if x.get("resultTypeKind") == "After90Minutes"]
    f.check(len(finals) == 1, "missing or duplicated After90Minutes result")
    return [number(finals[0][k], 0, 99, "goals") for k in ("pointsTeam1", "pointsTeam2")]


def paths(cache, season, day):
    folder = cache / str(season) / str(day)
    return folder, folder / "latest.json", folder / "attempt.json"


def load_capture(cache, season, day):
    folder, pointer, _ = paths(cache, season, day)
    receipt_id = f.read(pointer.read_bytes())["receipt"]
    f.check(isinstance(receipt_id, str) and f.HEX.fullmatch(receipt_id), "invalid capture reference")
    receipt_raw = (folder / "receipts" / (receipt_id + ".json")).read_bytes()
    f.check(f.sha(receipt_raw) == receipt_id, "capture receipt digest mismatch")
    receipt = f.read(receipt_raw)
    sha = receipt["sha256"]
    f.check(isinstance(sha, str) and f.HEX.fullmatch(sha), "invalid capture body reference")
    raw = (folder / "bodies" / (sha + ".json")).read_bytes()
    f.check(f.sha(raw) == sha and 0 < len(raw) == receipt["byte_length"] <= MAX_BYTES
            and receipt["url"] == url(season, day) and receipt["http_status"] == 200,
            "capture body or provenance mismatch")
    f.check(f.timestamp(receipt["retrieved_started_utc"]) <=
            f.timestamp(receipt["retrieved_completed_utc"]) <= f.clock(), "invalid capture chronology")
    return parse_matches(raw, season, day), receipt


class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, *args, **kwargs):
        return None


def request(endpoint, etag):
    headers = {"User-Agent": AGENT, "Accept": "application/json", "Accept-Encoding": "identity"}
    if etag:
        headers["If-None-Match"] = etag
    req = Request(endpoint, headers=headers, method="GET")
    opener = build_opener(NoRedirect)
    deadline = monotonic() + 16
    try:
        with opener.open(req, timeout=8) as response:
            encoding = response.headers.get("Content-Encoding", "identity")
            f.check(encoding == "identity", "unsupported response encoding")
            chunks = bytearray()
            while True:
                f.check(monotonic() <= deadline, "response exceeded elapsed-time budget")
                chunk = response.read1(min(32 * 1024, MAX_BYTES + 1 - len(chunks)))
                if not chunk:
                    break
                chunks.extend(chunk)
                f.check(len(chunks) <= MAX_BYTES, "oversized response")
            f.check(monotonic() <= deadline and chunks, "empty or late response")
            return response.status, response.headers, bytes(chunks)
    except HTTPError as exc:
        with exc:
            return exc.code, exc.headers, None


def capture(cache, season, day, *, transport=request):
    endpoint = url(season, day)
    folder, pointer, attempt = paths(cache, season, day)
    # A single process updates a matchday's attempt history and cache at a time.
    folder.mkdir(parents=True, exist_ok=True)
    with closing(sqlite3.connect(folder / ".capture-lock", timeout=0)) as lock:
        lock.execute("BEGIN IMMEDIATE")
        if attempt.exists():
            previous_attempt = f.read(attempt.read_bytes())
            if f.clock() < f.timestamp(previous_attempt["next_attempt_utc"]):
                return dict(previous_attempt, status="WAIT_COOLDOWN", url=endpoint)
        previous = load_capture(cache, season, day)[1] if pointer.exists() else None
        etag = previous.get("etag") if previous else None
        started = f.clock()
        def record(status, until, **detail):
            data = dict(status=status, next_attempt_utc=f.z(until), **detail)
            save(attempt, json_bytes(data), overwrite=True)
            return dict(data, url=endpoint)

        record("ATTEMPT_PENDING", started + COOLDOWN, attempted_utc=f.z(started))
        try:
            status, headers, raw = transport(endpoint, etag)
        except (OSError, ValueError, URLError) as exc:
            return record("WAIT_TRANSPORT", f.clock() + COOLDOWN, attempted_utc=f.z(started),
                          reason=str(exc))
        end = f.clock()
        f.check(started <= end, "clock moved backwards during capture")
        if status == 304:
            f.check(previous and etag, "304 without verified conditional cache")
            return record("REVALIDATED_CACHE", end + COOLDOWN, checked_utc=f.z(end),
                          provider_observed_utc=previous["retrieved_completed_utc"],
                          sha256=previous["sha256"])
        if status != 200:
            delay = RATE_BACKOFF if status in {429, 503} else COOLDOWN
            # No automatic immediate retry; schedule a later invocation.
            retry = headers.get("Retry-After", "")
            if retry.isascii() and 0 < len(retry) <= 12 and retry.isdecimal():
                delay = max(delay, timedelta(seconds=int(retry)))
            elif retry:
                from email.utils import parsedate_to_datetime
                try:
                    when = parsedate_to_datetime(retry)
                    if when.tzinfo is not None:
                        delay = max(delay, when - end)
                except (ValueError, TypeError, OverflowError):
                    pass
            return record("WAIT_HTTP", end + delay, http_status=status, attempted_utc=f.z(started))
        parse_matches(raw, season, day)
        new_etag = headers.get("ETag")
        if not (isinstance(new_etag, str) and len(new_etag) <= 255 and new_etag.isascii()
                and all(33 <= ord(c) <= 126 for c in new_etag)
                and new_etag.startswith(('"', 'W/"')) and new_etag.endswith('"')):
            new_etag = None
        sha = f.sha(raw)
        data = dict(url=endpoint, http_status=200, retrieved_started_utc=f.z(started),
                    retrieved_completed_utc=f.z(end), sha256=sha, byte_length=len(raw), etag=new_etag)
        raw_meta = json_bytes(data)
        rid = f.sha(raw_meta)
        save(folder / "bodies" / (sha + ".json"), raw)
        save(folder / "receipts" / (rid + ".json"), raw_meta)
        save(pointer, json_bytes(dict(receipt=rid)), overwrite=True)
        return record("CAPTURED", end + COOLDOWN, receipt=rid, **data)


def source(receipt, **extra):
    return dict(url=receipt["url"], sha256=receipt["sha256"],
                observed_at=receipt["retrieved_completed_utc"], **extra)


def proof(path, match, *, final=False):
    data = bounded_proof(path)
    f.check(data["match"] == match and data["synthetic"] is False, "DFL attestation fixture differs")
    row = data["dfl"]
    expected = {"url", "observed_at", "sha256"}
    if final:
        expected.add("score")
    f.check(set(row) == expected, "unexpected DFL attestation fields")
    f.source(row, "dfl", False, match)
    return row


def bounded_proof(path):
    with path.open("rb") as handle:
        raw = handle.read(MAX_BYTES + 1)
    f.check(len(raw) <= MAX_BYTES, "DFL attestation exceeds size limit")
    return f.read(raw)


def stage(args):
    if args.match_id in {83270, 83268, 83267, 83266} and args.season == 2026:
        # Existing, separately owned operation receipts are never recreated here.
        return {"status": "WAIT_EXISTING_PILOT", "match_id": args.match_id}
    now = f.clock()
    matches, receipt = load_capture(args.cache, args.season, args.matchday)
    f.check(args.match_id in matches, "requested fixture absent in cached matchday")
    row = matches[args.match_id]
    match = match_identity(row, args.season)
    kickoff = f.timestamp(match["kickoff"])
    status = {"fixture": match["id"]}
    workdir = args.inbox / f"bl1-{args.season}-{args.match_id}"

    if now >= kickoff:
        if not workdir.is_dir() or not (workdir / "sports.json").is_file():
            return dict(status, status="WAIT_NO_PREMATCH_JOB")
        original = bounded_proof(workdir / "sports.json")
        f.check(original["match"] == match and original["synthetic"] is False, "cached fixture identity changed")
        if not args.dfl_ft:
            return dict(status, status="WAIT_DFL_FT")
        score = regulation(row, f.timestamp(receipt["retrieved_completed_utc"]))
        if score is None:
            return dict(status, status="WAIT_PROVIDER_FT")
        independent = proof(args.dfl_ft, match, final=True)
        proof_at = f.timestamp(independent["observed_at"])
        if proof_at > now:
            return dict(status, status="WAIT_DFL_OBSERVATION")
        f.check(proof_at - kickoff >= timedelta(minutes=90), "DFL FT observed before minimum")
        f.check(independent["score"] == score and all(type(g) is int for g in independent["score"]),
                "provider and DFL regulation scores disagree")
        output = {"synthetic": False, "match": match, "status": "FINAL_REGULATION_90",
                  "provider": source(receipt, score=score), "dfl": independent}
        target = workdir / "ft.json"
        if target.exists():
            old = bounded_proof(target)
            f.check(old["match"] == match and old["provider"]["score"] == score and
                    old["dfl"]["score"] == score, "new FT differs from immutable staged FT")
            return dict(status, status="ALREADY_STAGED_FT")
        save(target, json_bytes(output))
        return dict(status, status="STAGED_FT")

    if workdir.exists():
        original = bounded_proof(workdir / "sports.json")
        f.check(original["match"] == match and original["synthetic"] is False, "cached fixture identity changed")
        return dict(status, status="ALREADY_STAGED_PREMATCH")
    if row["matchIsFinished"] or row["matchResults"]:
        return dict(status, status="WAIT_PROVIDER_NOT_PREMATCH")
    if not args.dfl_schedule:
        return dict(status, status="WAIT_DFL_SCHEDULE")
    independent = proof(args.dfl_schedule, match)
    if f.timestamp(independent["observed_at"]) > now:
        return dict(status, status="WAIT_DFL_OBSERVATION")
    if not args.dfl_history or not args.history_day:
        return dict(status, status="WAIT_DFL_HISTORY")
    f.check(len(set(args.history_day)) == len(args.history_day) <= 12 and args.matchday not in args.history_day,
            "use at most 12 distinct historical matchdays, not target matchday")
    confirmations = bounded_proof(args.dfl_history)["fixtures"]
    f.check(isinstance(confirmations, dict) and len(confirmations) <= 300, "invalid history attestation map")

    history = []
    keys, aliases, covered = set(), set(), set()
    targets = {match["home"], match["away"]}
    sid = "openligadb-dfl-manually-corroborated"
    for day in args.history_day:
        prior, previous_receipt = load_capture(args.cache, args.season, day)
        provider_at = f.timestamp(previous_receipt["retrieved_completed_utc"])
        f.check(provider_at <= now, "historical provider receipt later than cutoff")
        for old_id, fixture in prior.items():
            old = match_identity(fixture, args.season)
            teams = {old["home"], old["away"]}
            if not teams.intersection(targets) or str(old_id) not in confirmations:
                continue
            f.check(old_id != args.match_id, "target fixture cannot enter its own history")
            claim = confirmations[str(old_id)]
            f.check(claim["match"] == old and claim["synthetic"] is False, "DFL historical identity differs")
            dfl = claim["dfl"]
            f.check(set(dfl) == {"url", "observed_at", "sha256", "score"}, "invalid historical DFL fields")
            official_at = f.source(dfl, "dfl", False, old)
            observed = max(provider_at, official_at)
            f.check(observed <= now and official_at - f.timestamp(old["kickoff"]) >= timedelta(minutes=90),
                    "historical attestation violates cutoff or regulation chronology")
            pair = regulation(fixture, provider_at)
            f.check(pair is not None and dfl["score"] == pair and all(type(g) is int for g in dfl["score"]),
                    "historical FT is missing or the two sources disagree")
            alias = (old["kickoff"], *sorted(teams))
            f.check(old_id not in keys and alias not in aliases, "duplicated historical fixture")
            keys.add(old_id)
            aliases.add(alias)
            covered.update(teams.intersection(targets))
            history.append(dict(id=old["id"], home=old["home"], away=old["away"], league="bl1",
                                competition_profile="MEN", kickoff=old["kickoff"], finished_at=f.z(observed),
                                received_at=f.z(observed), home_goals=pair[0], away_goals=pair[1], source_id=sid))
    if covered != targets:
        return dict(status, status="WAIT_INSUFFICIENT_CORROBORATED_HISTORY")
    prematch = dict(synthetic=False, as_of=f.z(now), match=match, evidence=[], history=history,
                    sources=[dict(id=sid, independence_group="Corroborated-LAB",
                                  reliability=Policy().min_source_reliability, enabled=True)])
    schedule = dict(synthetic=False, match=match, provider=source(receipt), dfl=independent)
    f.schedule_check(schedule, match, False, now)
    # Cycle ignores dot-directories; atomically expose both complete inputs together.
    args.inbox.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=args.inbox, prefix=".openliga-stage-") as scratch:
        temp = Path(scratch) / "job"
        save(temp / "sports.json", json_bytes(prematch))
        save(temp / "schedule.json", json_bytes(schedule))
        os.rename(temp, workdir)
    return dict(status, status="STAGED_PREMATCH", corroborated_history=len(history))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="mode", required=True)
    for name in ("capture", "stage"):
        command = sub.add_parser(name)
        command.add_argument("--cache", type=Path, required=True)
        command.add_argument("--season", type=int, required=True)
        command.add_argument("--matchday", type=int, required=True)
    command.add_argument("--match-id", type=int, required=True)
    command.add_argument("--inbox", type=Path, required=True)
    command.add_argument("--history-day", action="append", type=int, default=[])
    command.add_argument("--dfl-schedule", type=Path)
    command.add_argument("--dfl-history", type=Path)
    command.add_argument("--dfl-ft", type=Path)
    args = parser.parse_args()
    try:
        url(args.season, args.matchday)
        if args.mode == "capture":
            result = capture(args.cache, args.season, args.matchday)
        else:
            try:
                result = stage(args)
            except FileNotFoundError:
                result = {"status": "WAIT_MISSING_INPUT"}
    except (OSError, ValueError, TypeError, KeyError, sqlite3.Error, OverflowError) as exc:
        parser.exit(2, f"bridge declined: {exc}\n")
    print(json.dumps(result, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
