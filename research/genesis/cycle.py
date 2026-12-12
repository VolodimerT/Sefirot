"""Run one restartable, offline GENESIS research cycle over an approved file inbox."""
import argparse
from contextlib import closing
import json
from pathlib import Path
import sqlite3
import stat

from . import forward as f

ARTIFACT_LIMIT = 16 * 1024 * 1024
NAMES = ("sports.json", "schedule.json", "ft.json")


def present(path):
    # lstat also catches dangling symlinks, which are not an absent inbox file.
    try:
        path.lstat()
    except FileNotFoundError:
        return False
    return True


def bounded_read(path):
    metadata = path.lstat()
    f.check(stat.S_ISREG(metadata.st_mode) and metadata.st_size <= ARTIFACT_LIMIT,
            f"expected a regular, bounded file: {path.name}")
    with path.open("rb") as handle:
        raw = handle.read(ARTIFACT_LIMIT + 1)
    f.check(len(raw) <= ARTIFACT_LIMIT, f"inbox artifact exceeds size limit: {path.name}")
    return raw


def archive(db, *artifacts):
    # Keep each accepted input byte-for-byte, independently of mutable inbox paths.
    with db:
        for raw in artifacts:
            sha = f.sha(raw)
            db.execute("INSERT OR IGNORE INTO cycle_artifacts VALUES (?, ?)", (sha, raw))
            stored, = db.execute("SELECT raw FROM cycle_artifacts WHERE sha=?", (sha,)).fetchone()
            f.check(stored == raw, "stored inbox artifact has changed")


def check_artifact(db, sha):
    row = db.execute("SELECT raw FROM cycle_artifacts WHERE sha=?", (sha,)).fetchone()
    f.check(row is not None and f.sha(row[0]) == sha, "cycle inbox evidence absent or changed")


def prior(db, stage, source_id):
    row = db.execute("SELECT record_digest, record FROM records WHERE stage=? AND source_id=?",
                     (stage, source_id)).fetchone()
    if row is None:
        return None
    digest, body = row
    value = f.read(body)
    f.check(body == f.dump(value) and digest == f.digest(value), "stored cycle record has changed")
    return value


def work(db, path, allow_synthetic):
    files = {name: path / name for name in NAMES}
    if not all(present(files[name]) for name in NAMES[:2]):
        return {"status": "WAITING_INPUT"}
    sports_raw, schedule_raw = (bounded_read(files[name]) for name in NAMES[:2])
    sports = f.read(sports_raw)
    match, synthetic, kickoff, cutoff = f.identity(sports)
    context = {"fixture": match["id"], "synthetic": synthetic}
    if synthetic and not allow_synthetic:
        return dict(context, status="SYNTHETIC_DISABLED")
    source_id = ("synthetic:" if synthetic else "real:") + match["id"]
    saved = prior(db, "seal", source_id)
    has_ft = present(files["ft.json"])
    if saved is None:
        now = f.clock()
        if now >= kickoff:
            return dict(context, status="MISSED_CUTOFF")
        if has_ft:
            return dict(context, status="NEEDS_CORRECTION", reason="FT present before a seal")
        if now < cutoff:
            return dict(context, status="WAITING_INPUT_CUTOFF")
        saved = f.build_seal(sports_raw, schedule_raw, now)
        archive(db, sports_raw, schedule_raw)
        f.register(db, "seal", match, synthetic, saved, kickoff=kickoff)
        return dict(context, status="SEALED", seal_digest=f.digest(saved))

    f.check(saved["input_bytes_sha256"] == f.sha(sports_raw) and
            saved["schedule_bytes_sha256"] == f.sha(schedule_raw),
            "inbox does not match the original sealed inputs")
    check_artifact(db, saved["input_bytes_sha256"])
    check_artifact(db, saved["schedule_bytes_sha256"])
    data = f.verify_seal(saved)
    seal_digest = f.digest(saved)
    context["seal_digest"] = seal_digest
    completed = prior(db, "score", source_id)
    if completed is not None:
        f.check(completed["sealed_forecast_reference"] == seal_digest and
                completed["match"] == match and completed["synthetic"] is synthetic,
                "stored score does not match its original seal")
        ft_sha = completed["ft_sha256"]
        check_artifact(db, ft_sha)
        if has_ft and f.sha(bounded_read(files["ft.json"])) != ft_sha:
            return dict(context, status="COMPLETED_INPUT_CHANGED", score=completed)
        return dict(context, status="ALREADY_SCORED", score=completed)
    if not has_ft:
        return dict(context, status="AWAITING_FT")
    ft_raw = bounded_read(files["ft.json"])
    now = f.clock()
    # Wait without calculating or writing anything until both observations exist in local time.
    ft = f.read(ft_raw)
    if any(f.timestamp(ft[k]["observed_at"]) > now for k in ("provider", "dfl")):
        return dict(context, status="WAITING_FT_OBSERVATION")
    result = f.score(data, seal_digest, ft_raw, now)
    archive(db, ft_raw)
    f.register(db, "score", match, synthetic, result)
    return dict(context, status="SCORED", score=result)


def poll(inbox, ledger, allow_synthetic, limit):
    f.check(inbox.is_dir() and not inbox.is_symlink(), "expected an existing ordinary inbox directory")
    # An OS-enforced SQLite lock is released on crash, unlike a stale PID/sentinel file.
    # The guard is separate so accepted forward transactions can commit independently.
    with closing(sqlite3.connect(str(ledger.resolve()) + ".poll-lock", timeout=0)) as guard:
        try:
            guard.execute("BEGIN IMMEDIATE")
        except sqlite3.OperationalError as exc:
            if getattr(exc, "sqlite_errorcode", None) == sqlite3.SQLITE_BUSY:
                raise ValueError("another cycle is already running on this ledger") from exc
            raise
        return poll_exclusive(inbox, ledger, allow_synthetic, limit)


def poll_exclusive(inbox, ledger, allow_synthetic, limit):
    db = f.open_ledger(ledger)
    try:
        with db:
            db.execute("""CREATE TABLE IF NOT EXISTS cycle_artifacts (
                sha TEXT PRIMARY KEY NOT NULL, raw BLOB NOT NULL)""")
        # Resume after a single job directory with a temporary I/O or data error.
        jobs = []
        for path in sorted(inbox.iterdir(), key=lambda p: p.name):
            if path.name.startswith(".") or path.is_symlink() or not path.is_dir():
                continue
            jobs.append(path)
        f.check(len(jobs) <= limit, "inbox job limit exceeded; use a smaller inbox")
        rows = []
        for path in jobs:
            try:
                result = work(db, path, allow_synthetic)
            except FileNotFoundError:
                result = {"status": "WAITING_INPUT"}
            except (OSError, sqlite3.OperationalError) as exc:
                result = {"status": "RETRYABLE_IO", "reason": str(exc)}
            except (ValueError, KeyError, TypeError, OverflowError, sqlite3.DatabaseError) as exc:
                result = {"status": "NEEDS_CORRECTION", "reason": str(exc)}
            rows.append(dict(result, job=path.name))
        return {"scope": f.SCOPE, "mode": "offline_one_poll", "results": rows}
    finally:
        db.close()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--inbox", type=Path, required=True)
    parser.add_argument("--ledger", type=Path, required=True)
    parser.add_argument("--allow-synthetic", action="store_true")
    parser.add_argument("--limit", type=int, default=100, choices=range(1, 1001),
                        metavar="1–1000")
    args = parser.parse_args()
    try:
        report = poll(args.inbox, args.ledger, args.allow_synthetic, args.limit)
    except (OSError, sqlite3.Error, ValueError) as exc:
        parser.exit(2, f"cycle could not open state: {exc}\n")
    print(json.dumps(report, ensure_ascii=False, sort_keys=True, allow_nan=False))
    failed = {"NEEDS_CORRECTION", "RETRYABLE_IO", "COMPLETED_INPUT_CHANGED", "MISSED_CUTOFF",
              "SYNTHETIC_DISABLED"}
    return 1 if any(row["status"] in failed for row in report["results"]) else 0


if __name__ == "__main__":
    raise SystemExit(main())
