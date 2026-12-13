"""As-of football personnel observations; no inferred names, roles or tactics."""
import argparse
from contextlib import closing
from pathlib import Path
import re
import sqlite3
from urllib.parse import urlsplit

from .forward import check, clock, digest, dump, read, sha, timestamp


def utc(value):
    return value.isoformat(timespec="microseconds").replace("+00:00", "Z")


SCHEMA = """
CREATE TABLE IF NOT EXISTS personnel (
 namespace TEXT NOT NULL, team TEXT NOT NULL, kind TEXT NOT NULL,
 entity TEXT NOT NULL, available TEXT NOT NULL, observed TEXT NOT NULL,
 fingerprint TEXT NOT NULL, record TEXT NOT NULL,
 PRIMARY KEY(namespace,team,kind,entity,fingerprint)
);
CREATE INDEX IF NOT EXISTS personnel_lookup
 ON personnel(namespace,team,kind,entity,available,observed);
CREATE TRIGGER IF NOT EXISTS personnel_no_update BEFORE UPDATE ON personnel
 BEGIN SELECT RAISE(ABORT, 'personnel observations are append-only'); END;
CREATE TRIGGER IF NOT EXISTS personnel_no_delete BEFORE DELETE ON personnel
 BEGIN SELECT RAISE(ABORT, 'personnel observations are append-only'); END;
"""
ID = re.compile(r"[A-Za-z0-9][A-Za-z0-9_.:-]{0,95}")
FIELDS = {"team", "kind", "entity", "name", "status", "source_url", "source_sha256",
          "observed_at", "synthetic"}
LIMIT = 2 * 1024 * 1024
STATUSES = {"AFFILIATED", "LEFT", "UNKNOWN"}


def limited(path):
    with path.open("rb") as handle:
        raw = handle.read(LIMIT + 1)
    check(len(raw) <= LIMIT, "input exceeds 2 MiB")
    return raw


def open_db(path, read_only=False):
    db = sqlite3.connect(path.resolve().as_uri() + "?mode=ro", uri=True) if read_only else sqlite3.connect(path)
    db.row_factory = sqlite3.Row
    try:
        if not read_only:
            db.executescript(SCHEMA)
        return db
    except BaseException:
        db.close()
        raise


def validate(raw, evidence, hosts, now):
    row = read(raw)
    check(set(row) == FIELDS and type(row["synthetic"]) is bool, "explicit exact observation fields required")
    check(all(isinstance(row[k], str) and ID.fullmatch(row[k]) for k in ("team", "entity")),
          "stable ASCII team and person IDs required")
    check(row["kind"] in {"PLAYER", "COACH"} and row["status"] in STATUSES,
          "invalid kind or affiliation status")
    name = row["name"]
    check(name is None or isinstance(name, str) and name == name.strip() and
          1 <= len(name) <= 140 and name.isprintable(), "invalid display name")
    check(row["status"] != "UNKNOWN" or name is None, "unknown status must not supply a name")
    url = urlsplit(row["source_url"])
    check(url.scheme == "https" and url.hostname and not url.username and not url.password and
          url.port is None and not url.query and not url.fragment, "plain HTTPS provenance required")
    if not row["synthetic"]:
        check(url.hostname in hosts, "real source host needs explicit operator admission")
    check(evidence and row["source_sha256"] == sha(evidence), "source file is empty or SHA-256 differs")
    observed = timestamp(row["observed_at"])
    check(observed <= now, "future observation")
    row["observed_at"] = utc(observed)
    return row, ("synthetic" if row["synthetic"] else "real")


def append(db, row, namespace, now=clock):
    body = dump(row)
    fingerprint = digest(row)
    key = (namespace, row["team"], row["kind"], row["entity"])
    with db:
        db.execute("BEGIN IMMEDIATE")
        existing = db.execute(
            "SELECT record FROM personnel WHERE namespace=? AND team=? AND kind=? AND entity=? AND fingerprint=?",
            (*key, fingerprint)).fetchone()
        if existing:
            check(existing["record"] == body, "existing observation does not match fingerprint")
            return {"status": "ALREADY_RECORDED", "fingerprint": fingerprint}
        ingested = utc(now())
        check(row["observed_at"] <= ingested, "local clock before observation")
        db.execute("INSERT INTO personnel VALUES (?,?,?,?,?,?,?,?)",
                   (*key, ingested, row["observed_at"], fingerprint, body))
    return {"status": "RECORDED", "fingerprint": fingerprint, "available_at": ingested}


def profile(db, team, cutoff, synthetic):
    check(bool(ID.fullmatch(team)), "stable team ID required")
    namespace = "synthetic" if synthetic else "real"
    latest = {}
    for entry in db.execute("""SELECT * FROM personnel WHERE namespace=? AND team=? AND available<=?
            ORDER BY observed DESC, fingerprint""", (namespace, team, utc(cutoff))):
        row = read(entry["record"])
        check(digest(row) == entry["fingerprint"] and row["team"] == team and
              row["entity"] == entry["entity"] and row["kind"] == entry["kind"] and
              row["observed_at"] == entry["observed"] and row["synthetic"] is synthetic and
              timestamp(entry["observed"]) <= timestamp(entry["available"]), "personnel ledger integrity error")
        key = (row["kind"], row["entity"])
        found = latest.get(key)
        if found is None:
            latest[key] = (row["observed_at"], [row])
        elif found[0] == row["observed_at"]:
            found[1].append(row)
    people = []
    for (kind, entity), (_, evidence) in sorted(latest.items()):
        values = {(x["name"], x["status"]) for x in evidence}
        name, status = next(iter(values)) if len(values) == 1 else (None, "UNKNOWN_CONFLICT")
        people.append(dict(kind=kind, entity=entity, name=name, status=status,
                           provenance=[{k: x[k] for k in ("source_url", "source_sha256", "observed_at")}
                                       for x in evidence]))
    return {"team": team, "as_of": utc(cutoff), "synthetic": synthetic,
            "coverage": {kind: ("OBSERVATIONS_ONLY" if any(p["kind"] == kind for p in people) else "UNKNOWN")
                         for kind in ("PLAYER", "COACH")},
            "people": people,
            "limit": "Declared affiliation observations only; no complete roster or source authentication."}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="command", required=True)
    add = sub.add_parser("record")
    add.add_argument("--db", type=Path, required=True)
    add.add_argument("--observation", type=Path, required=True)
    add.add_argument("--source-file", type=Path, required=True)
    add.add_argument("--admit-host", action="append", default=[])
    get = sub.add_parser("team")
    get.add_argument("--db", type=Path, required=True)
    get.add_argument("--team", required=True)
    get.add_argument("--as-of", required=True)
    get.add_argument("--synthetic", action="store_true")
    args = parser.parse_args()
    try:
        now = clock()
        if args.command == "record":
            row, namespace = validate(limited(args.observation), limited(args.source_file),
                                               args.admit_host, now)
            with closing(open_db(args.db)) as db:
                report = append(db, row, namespace)
        else:
            cutoff = timestamp(args.as_of)
            check(cutoff <= now, "future query cutoff")
            with closing(open_db(args.db, read_only=True)) as db:
                report = profile(db, args.team, cutoff, args.synthetic)
        print(dump(report))
        return 0
    except (OSError, ValueError, sqlite3.Error, KeyError, TypeError, OverflowError) as exc:
        parser.exit(2, f"{exc}\n")


if __name__ == "__main__":
    raise SystemExit(main())
