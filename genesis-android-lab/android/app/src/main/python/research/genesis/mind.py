"""Durable local, as-of football memory for corroborated regulation results."""
from argparse import ArgumentParser
from contextlib import closing
from datetime import timedelta
from pathlib import Path
import sqlite3

from research.genesis.forward import check, clock, digest, dump, identity, read, source, timestamp


SCHEMA = """
CREATE TABLE IF NOT EXISTS match_observation (
    namespace TEXT NOT NULL CHECK(namespace IN ('real','synthetic')),
    match_id TEXT NOT NULL,
    revision INTEGER NOT NULL CHECK(revision > 0),
    available_at TEXT NOT NULL,
    ingested_at TEXT NOT NULL,
    fingerprint TEXT NOT NULL,
    record TEXT NOT NULL,
    prior_fingerprint TEXT,
    correction_reason TEXT,
    PRIMARY KEY(namespace, match_id, revision)
);
CREATE TRIGGER IF NOT EXISTS match_observation_immutable_update BEFORE UPDATE ON match_observation
BEGIN SELECT RAISE(ABORT,'observations are append-only'); END;
CREATE TRIGGER IF NOT EXISTS match_observation_immutable_delete BEFORE DELETE ON match_observation
BEGIN SELECT RAISE(ABORT,'observations are append-only'); END;
"""


def utc_key(t):
    return t.isoformat(timespec="microseconds").replace("+00:00", "Z")


def connect(path, *, readonly=False):
    db = sqlite3.connect(path.resolve().as_uri() + "?mode=ro", uri=True) if readonly else sqlite3.connect(path)
    db.row_factory = sqlite3.Row
    try:
        if not readonly:
            db.execute("PRAGMA recursive_triggers=ON")
            db.executescript(SCHEMA)
        return db
    except BaseException:
        db.close()
        raise


def validated_packet(raw, now):
    obj = read(raw)
    check(set(obj) == {"match", "synthetic", "status", "provider", "dfl"}
          and obj["status"] == "FINAL_REGULATION_90", "exact corroborated regulation FT packet required")
    match, synthetic, kickoff, _ = identity(dict(obj, as_of=utc_key(now)))
    times = []
    for kind in ("provider", "dfl"):
        entry = obj[kind]
        check(isinstance(entry, dict) and set(entry) == {"url", "observed_at", "sha256", "score"},
              f"invalid {kind} source fields")
        seen = source(entry, kind, synthetic, match)
        check(kickoff + timedelta(minutes=90) <= seen <= now, f"inadmissible {kind} observation time")
        times.append(seen)
        pair = entry["score"]
        check(type(pair) is list and len(pair) == 2 and all(type(n) is int and 0 <= n <= 99 for n in pair),
              f"invalid {kind} score")
    check(obj["provider"]["url"] != obj["dfl"]["url"] and obj["provider"]["score"] == obj["dfl"]["score"],
          "FT sources must be distinct and agree")
    return obj, ("synthetic" if synthetic else "real"), max(times)


def physical_fixture(match):
    """A provider ID and display orientation are not physical-fixture identifiers."""
    return (match["sport"], match["format"], match["league"], match["competition_profile"],
            utc_key(timestamp(match["kickoff"])), *sorted((match["home"], match["away"])))


def oriented_score(obj):
    h, a = obj["provider"]["score"]
    match = obj["match"]
    return (h, a) if match["home"] < match["away"] else (a, h)


def latest_rows(db, namespace, cutoff=None):
    # Compatible with pre-fix ledgers: interpret existing append-only rows in
    # place, without a destructive backfill or losing historical revisions.
    cutoff_filter = " AND available_at<=?" if cutoff is not None else ""
    params = (namespace, utc_key(cutoff), namespace) if cutoff is not None else (namespace, namespace)
    rows = db.execute(f"""SELECT o.* FROM match_observation o
        JOIN (SELECT match_id, MAX(revision) AS rev FROM match_observation
              WHERE namespace=?{cutoff_filter} GROUP BY match_id) v
        ON o.match_id=v.match_id AND o.revision=v.rev WHERE o.namespace=?
        ORDER BY o.match_id""", params)
    for row in rows:
        obj = read(row["record"])
        check(digest(obj) == row["fingerprint"] and obj["match"]["id"] == row["match_id"] and
              type(obj["synthetic"]) is bool and obj["synthetic"] == (namespace == "synthetic"),
              "stored memory record differs from hash or partition")
        yield row, obj


def identity_of_row(row):
    return {k: row[k] for k in ("match_id", "revision", "fingerprint", "available_at")}


def ingest(db, obj, namespace, seen, now, *, supersedes=None, reason=None):
    match = obj["match"]
    fingerprint = digest(obj)
    with db:
        db.execute("BEGIN IMMEDIATE")
        prior = db.execute("""SELECT * FROM match_observation WHERE namespace=? AND match_id=?
                           ORDER BY revision DESC LIMIT 1""", (namespace, match["id"])).fetchone()
        if prior and prior["fingerprint"] == fingerprint:
            check(prior["record"] == dump(obj), "stored memory record differs from hash")
            check(reason is None or supersedes is not None, "orphan correction reason")
            check(supersedes is None or (supersedes == prior["prior_fingerprint"] and
                                        reason == prior["correction_reason"]), "retry correction metadata differs")
            return {"status": "ALREADY_RECORDED", "revision": prior["revision"], "fingerprint": fingerprint,
                    "available_at": prior["available_at"], "namespace": namespace}
        contenders = [(row, old) for row, old in latest_rows(db, namespace)
                      if row["match_id"] != match["id"] and physical_fixture(old["match"]) == physical_fixture(match)]
        if contenders:
            check(all(oriented_score(old) == oriented_score(obj) for _, old in contenders),
                  "conflicting physical fixture under a different provider ID")
            check(False, "duplicate physical fixture under a different provider ID; original retained")
        rev = 1
        # Operational visibility starts at ingestion, not archival observation.
        available = now
        if prior:
            old = read(prior["record"])
            check(prior["fingerprint"] == digest(old), "prior memory record differs from hash")
            check(old["match"] == match, "correction changes frozen fixture identity")
            check(supersedes == prior["fingerprint"], "explicit latest --supersedes digest required")
            check(isinstance(reason, str) and reason.strip() == reason and 1 <= len(reason) <= 500,
                  "explicit non-empty correction reason required")
            check(seen >= max(timestamp(old[k]["observed_at"]) for k in ("provider", "dfl")),
                  "correction evidence is older than current evidence")
            check(now > timestamp(prior["available_at"]), "correction ingestion clock did not advance")
            rev = prior["revision"] + 1
        else:
            check(supersedes is None and reason is None, "no existing revision to correct")
        db.execute("""INSERT INTO match_observation
                    (namespace,match_id,revision,available_at,ingested_at,fingerprint,record,prior_fingerprint,correction_reason)
                    VALUES (?,?,?,?,?,?,?,?,?)""",
                   (namespace, match["id"], rev, utc_key(available), utc_key(now), fingerprint, dump(obj),
                    supersedes, reason))
    return {"status": "RECORDED", "revision": rev, "fingerprint": fingerprint,
            "available_at": utc_key(available), "namespace": namespace}


def profile(db, namespace, league, competition_profile, team, cutoff):
    check(all(x and x == x.strip() for x in (league, competition_profile, team)), "explicit league, profile and team required")
    groups = {}
    for row, obj in latest_rows(db, namespace, cutoff):
        match = obj["match"]
        if (match["league"], match["competition_profile"]) == (league, competition_profile) and team in (
            match["home"], match["away"]
        ):
            groups.setdefault(physical_fixture(match), []).append((row, obj))
    results = []
    tally = dict(matches=0, wins=0, draws=0, losses=0, goals_for=0, goals_against=0)
    for contenders in groups.values():
        contenders.sort(key=lambda pair: (timestamp(pair[0]["available_at"]), pair[0]["match_id"]))
        row, obj = contenders[0]
        match = obj["match"]
        check(all(oriented_score(other) == oriented_score(obj) for _, other in contenders[1:]),
              f"ambiguous historical aliases for physical fixture {match['id']}; no profile published")
        h, a = obj["provider"]["score"]
        gf, ga = (h, a) if team == match["home"] else (a, h)
        tally["matches"] += 1
        tally["goals_for"] += gf
        tally["goals_against"] += ga
        tally["wins" if gf > ga else "draws" if gf == ga else "losses"] += 1
        results.append(dict(match=match, score=[h, a], revision=row["revision"],
                            available_at=row["available_at"], ingested_at=row["ingested_at"],
                            fingerprint=row["fingerprint"], supersedes=row["prior_fingerprint"],
                            correction_reason=row["correction_reason"], provider=obj["provider"], dfl=obj["dfl"],
                            equivalent_legacy_aliases=[identity_of_row(other) for other, _ in contenders[1:]]))
    results.sort(key=lambda x: (timestamp(x["match"]["kickoff"]), x["match"]["id"]))
    return dict(schema="genesis-mind-team-v1", namespace=namespace, league=league, team=team,
                competition_profile=competition_profile, as_of=utc_key(cutoff), **tally,
                observations=results, complete_history=False,
                scope="Observed regulation results only; no inferred player, coach or tactical knowledge.")


def main(argv=None):
    parser = ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="command", required=True)
    put = sub.add_parser("ingest-ft")
    put.add_argument("--db", type=Path, required=True)
    put.add_argument("--ft", type=Path, required=True)
    put.add_argument("--supersedes")
    put.add_argument("--reason")
    show = sub.add_parser("team")
    show.add_argument("--db", type=Path, required=True)
    show.add_argument("--namespace", choices=("real", "synthetic"), required=True)
    show.add_argument("--league", required=True)
    show.add_argument("--competition-profile", required=True)
    show.add_argument("--team", required=True)
    show.add_argument("--as-of", required=True, help="ISO timestamp in UTC, or now")
    args = parser.parse_args(argv)
    try:
        if args.command == "ingest-ft":
            now = clock()
            obj, namespace, seen = validated_packet(args.ft.read_bytes(), now)
            with closing(connect(args.db)) as db:
                out = ingest(db, obj, namespace, seen, now, supersedes=args.supersedes, reason=args.reason)
        else:
            cutoff = clock() if args.as_of == "now" else timestamp(args.as_of)
            check(cutoff <= clock(), "as-of may not be in the future")
            check(args.db.is_file(), "existing GENESIS Mind database required")
            with closing(connect(args.db, readonly=True)) as db:
                out = profile(db, args.namespace, args.league, args.competition_profile, args.team, cutoff)
        print(dump(out))
        return 0
    except (ValueError, KeyError, TypeError, OverflowError, OSError, sqlite3.Error) as exc:
        parser.error(str(exc))


if __name__ == "__main__":
    raise SystemExit(main())
