"""Run the bounded GENESIS inbox poll repeatedly, with a durable status receipt."""
import argparse
from collections import Counter
from contextlib import closing
import json
import os
from pathlib import Path
import signal
import sqlite3
import tempfile
from threading import Event

from . import cycle
from . import forward as f


def status_write(path, body):
    raw = json.dumps(body, ensure_ascii=False, allow_nan=False, sort_keys=True)
    fd, name = tempfile.mkstemp(prefix=".status-", dir=path.parent)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as stream:
            stream.write(raw + "\n")
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(name, path)
    finally:
        Path(name).unlink(missing_ok=True)


def tick(inbox, ledger, allow_synthetic, limit):
    receipt = {"scope": f.SCOPE, "mode": "semiautomatic_inbox",
               "poll_started_at": f.z(f.clock())}
    try:
        report = cycle.poll(inbox, ledger, allow_synthetic, limit)
        counts = Counter(row["status"] for row in report["results"])
        blocked = {"NEEDS_CORRECTION", "RETRYABLE_IO", "COMPLETED_INPUT_CHANGED",
                   "MISSED_CUTOFF", "SYNTHETIC_DISABLED"}
        receipt.update(status="INPUT_ATTENTION" if blocked.intersection(counts) else
                       ("NO_JOBS" if not counts else "CHECKED"),
                       outcomes=dict(counts), jobs=len(report["results"]))
    except (OSError, sqlite3.Error, ValueError):
        # Do not leak file paths, provider artifacts, or exceptions in the status receipt.
        receipt.update(status="POLL_UNAVAILABLE", outcomes={}, jobs=None)
    receipt["poll_finished_at"] = f.z(f.clock())
    return receipt


def run(inbox, ledger, status, interval, allow_synthetic, limit, *, stop, once=False):
    paths = (inbox.resolve(), ledger.resolve(), status.resolve())
    if len(set(paths)) != 3 or status.is_symlink() or inbox.resolve() in status.resolve().parents:
        raise ValueError("use a separate status file outside the inbox")
    protected = [Path(str(ledger.resolve()) + suffix) for suffix in
                 ("-wal", "-shm", "-journal", ".poll-lock", ".worker-lock")]
    if status.resolve() in protected:
        raise ValueError("status path aliases SQLite state")
    # A process-wide OS lock avoids conflicting status and repeated polls;
    # unlike PID files it is released by the OS on SIGKILL.
    with closing(sqlite3.connect(str(ledger.resolve()) + ".worker-lock", timeout=0)) as guard:
        guard.execute("BEGIN IMMEDIATE")
        while not stop.is_set():
            receipt = tick(inbox, ledger, allow_synthetic, limit)
            status_write(status, receipt)
            if once:
                return receipt
            stop.wait(interval)
    return None


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--inbox", type=Path, required=True)
    parser.add_argument("--ledger", type=Path, required=True)
    parser.add_argument("--status", type=Path, required=True)
    parser.add_argument("--interval", type=int, default=60)
    parser.add_argument("--limit", type=int, default=100, choices=range(1, 1001),
                        metavar="1–1000")
    parser.add_argument("--allow-synthetic", action="store_true")
    parser.add_argument("--once", action="store_true")
    args = parser.parse_args(argv)
    if not 5 <= args.interval <= 3600:
        parser.error("--interval must be 5–3600 seconds")
    stop = Event()
    for sig in (signal.SIGINT, signal.SIGTERM):
        signal.signal(sig, lambda *_: stop.set())
    os.umask(0o077)
    try:
        receipt = run(args.inbox, args.ledger, args.status, args.interval, args.allow_synthetic,
                      args.limit, stop=stop, once=args.once)
    except (OSError, sqlite3.Error, ValueError) as exc:
        parser.exit(2, f"worker unavailable: {exc}\n")
    if receipt is not None:
        print(json.dumps(receipt, sort_keys=True))
        return 1 if receipt["status"] in {"POLL_UNAVAILABLE", "INPUT_ATTENTION"} else 0
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
