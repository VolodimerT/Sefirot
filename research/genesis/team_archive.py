"""Persistent team form from pinned OpenLigaDB archives, research-only."""
from argparse import ArgumentParser
from contextlib import closing
from pathlib import Path
import re
import sqlite3

from .forward import check, clock, dump, sha, timestamp
from .mind import utc_key
from .observed_benchmark import rows_from_snapshot

SCOPE = "SINGLE_SOURCE_RESEARCH_ONLY"
SCHEMA = """
CREATE TABLE IF NOT EXISTS genesis_team_archive_receipt (
 sha TEXT PRIMARY KEY, season INTEGER NOT NULL, observed TEXT NOT NULL, available TEXT NOT NULL,
 parsed INTEGER NOT NULL
);
CREATE TABLE IF NOT EXISTS genesis_team_archive_match (
 id TEXT PRIMARY KEY, season INTEGER NOT NULL, kickoff TEXT NOT NULL, home TEXT NOT NULL,
 away TEXT NOT NULL, hg INTEGER NOT NULL, ag INTEGER NOT NULL, receipt_sha TEXT NOT NULL
 REFERENCES genesis_team_archive_receipt(sha)
);
CREATE UNIQUE INDEX IF NOT EXISTS genesis_team_archive_physical
 ON genesis_team_archive_match(kickoff, min(home, away), max(home, away));
CREATE INDEX IF NOT EXISTS genesis_team_archive_home ON genesis_team_archive_match(home);
CREATE INDEX IF NOT EXISTS genesis_team_archive_away ON genesis_team_archive_match(away);
CREATE TRIGGER IF NOT EXISTS genesis_team_archive_r_no_update BEFORE UPDATE ON genesis_team_archive_receipt
 BEGIN SELECT RAISE(ABORT, 'read-only archive observation'); END;
CREATE TRIGGER IF NOT EXISTS genesis_team_archive_r_no_delete BEFORE DELETE ON genesis_team_archive_receipt
 BEGIN SELECT RAISE(ABORT, 'read-only archive observation'); END;
CREATE TRIGGER IF NOT EXISTS genesis_team_archive_m_no_update BEFORE UPDATE ON genesis_team_archive_match
 BEGIN SELECT RAISE(ABORT, 'read-only archive observation'); END;
CREATE TRIGGER IF NOT EXISTS genesis_team_archive_m_no_delete BEFORE DELETE ON genesis_team_archive_match
 BEGIN SELECT RAISE(ABORT, 'read-only archive observation'); END;
"""
MAX_SNAPSHOT = 24 * 1024 * 1024


def open_db(path, *, read_only=False):
    db = sqlite3.connect(path.resolve().as_uri() + "?mode=ro", uri=True) if read_only else sqlite3.connect(path)
    db.row_factory = sqlite3.Row
    try:
        if not read_only:
            db.execute("PRAGMA foreign_keys=ON")
            db.execute("PRAGMA recursive_triggers=ON")
            db.executescript(SCHEMA)
        return db
    except BaseException:
        db.close()
        raise


def validate(season, observed, expected, raw, now):
    check(re.fullmatch(r"[0-9a-f]{64}", expected) and expected == sha(raw), "archive SHA256 pin mismatch")
    check(2000 <= season <= now.year and observed <= now, "inadmissible season or receipt time")
    check(0 < len(raw) <= MAX_SNAPSHOT, "archive exceeds size policy")
    rows, _ = rows_from_snapshot(season, raw, observed, now)
    check(0 < len(rows) <= 306, "expected one Bundesliga season with completed regulation fixtures")
    return rows


def identity(row):
    return (row["season"], utc_key(timestamp(row["kickoff"])), row["home"], row["away"],
            row["home_goals"], row["away_goals"])


def ingest(db, captures, now):
    prepared = [(season, observed, expected, validate(season, observed, expected, raw, now))
                for season, observed, expected, raw in captures]
    check(1 <= len(prepared) <= 8, "one to eight archives required")
    receipts = []
    with db:
        db.execute("BEGIN IMMEDIATE")
        for season, observed, expected, rows in prepared:
            prior = db.execute("SELECT * FROM genesis_team_archive_receipt WHERE sha=?", (expected,)).fetchone()
            if prior:
                check((prior["season"], prior["observed"], prior["parsed"]) == (season, utc_key(observed), len(rows)),
                      "recorded archive cannot be re-dated or relabelled")
                receipts.append(dict(sha256=expected, season=season, observed_at=prior["observed"],
                                     available_at=prior["available"], parsed=len(rows), inserted=0,
                                     status="ALREADY_RECORDED"))
                continue
            db.execute("INSERT INTO genesis_team_archive_receipt VALUES(?,?,?,?,?)",
                       (expected, season, utc_key(observed), utc_key(now), len(rows)))
            inserted = 0
            for row in rows:
                current = identity(row)
                old = db.execute("SELECT * FROM genesis_team_archive_match WHERE id=?", (row["id"],)).fetchone()
                if old:
                    check(tuple(old[k] for k in ("season", "kickoff", "home", "away", "hg", "ag")) == current,
                          "archive result conflicts with recorded fixture; no automatic correction")
                    continue
                alias = db.execute("""SELECT id FROM genesis_team_archive_match
                    WHERE kickoff=? AND min(home,away)=? AND max(home,away)=?""",
                                   (current[1], *sorted(current[2:4]))).fetchone()
                check(not alias, "same physical fixture under a different ID")
                db.execute("INSERT INTO genesis_team_archive_match VALUES(?,?,?,?,?,?,?,?)",
                           (row["id"], *current, expected))
                inserted += 1
            receipts.append(dict(sha256=expected, season=season, observed_at=utc_key(observed),
                                 available_at=utc_key(now), parsed=len(rows), inserted=inserted,
                                 status="RECORDED"))
    return dict(scope=SCOPE, corroborated=False, receipts=receipts, inserted=sum(r["inserted"] for r in receipts))


def tally(rows):
    return dict(matches=len(rows), wins=sum(r["gf"] > r["ga"] for r in rows),
                draws=sum(r["gf"] == r["ga"] for r in rows), losses=sum(r["gf"] < r["ga"] for r in rows),
                goals_for=sum(r["gf"] for r in rows), goals_against=sum(r["ga"] for r in rows))


def profile(db, team, cutoff, season=None):
    check(re.fullmatch(r"[1-9][0-9]{0,11}", team), "OpenLigaDB numeric team ID required")
    check(season is None or 2000 <= season <= cutoff.year, "invalid season at cutoff")
    params = (team, team, utc_key(cutoff))
    rows, sources = [], {}
    sql = """SELECT m.*,r.observed,r.available,r.season AS r_season
             FROM genesis_team_archive_match m JOIN genesis_team_archive_receipt r ON m.receipt_sha=r.sha
             WHERE (m.home=? OR m.away=?) AND r.available<=?"""
    if season is not None:
        sql += " AND m.season=?"
        params += (season,)
    for r in db.execute(sql + " ORDER BY m.kickoff,m.id", params):
        check(r["season"] == r["r_season"] and r["observed"] <= r["available"],
              "archive observation integrity error")
        venue = "home" if team == r["home"] else "away"
        gf, ga = (r["hg"], r["ag"]) if venue == "home" else (r["ag"], r["hg"])
        rows.append(dict(id=r["id"], kickoff=r["kickoff"], season=r["season"], venue=venue, gf=gf, ga=ga,
                         receipt_sha=r["receipt_sha"]))
        sources[r["receipt_sha"]] = dict(sha256=r["receipt_sha"], observed_at=r["observed"],
                                         available_at=r["available"],
                                         url=f"https://api.openligadb.de/getmatchdata/bl1/{r['season']}")
    return dict(schema="genesis-team-archive-v1", scope=SCOPE, corroborated=False, complete_history=False,
                training_eligible=False, team=team, season=season, as_of=utc_key(cutoff),
                overall=tally(rows), home=tally([r for r in rows if r["venue"] == "home"]),
                away=tally([r for r in rows if r["venue"] == "away"]), last_five=tally(rows[-5:]),
                observations=rows, sources=sources,
                attribution="OpenLigaDB (www.openligadb.de), ODbL 1.0; community results, not league-certified.")


def main(argv=None):
    parser = ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="action", required=True)
    put = sub.add_parser("ingest")
    put.add_argument("--db", type=Path, required=True)
    put.add_argument("--snapshot", action="append", nargs=4, required=True,
                     metavar=("SEASON", "OBSERVED_UTC", "SHA256", "JSON"))
    show = sub.add_parser("profile")
    show.add_argument("--db", type=Path, required=True)
    show.add_argument("--team", required=True)
    show.add_argument("--as-of", default="now")
    show.add_argument("--season", type=int)
    args = parser.parse_args(argv)
    try:
        now = clock()
        if args.action == "ingest":
            captures = []
            check(len(args.snapshot) <= 8, "one to eight archives required")
            for season, observed, pin, path in args.snapshot:
                with Path(path).open("rb") as handle:
                    captures.append((int(season), timestamp(observed), pin, handle.read(MAX_SNAPSHOT + 1)))
            with closing(open_db(args.db)) as db:
                out = ingest(db, captures, now)
        else:
            cutoff = now if args.as_of == "now" else timestamp(args.as_of)
            check(cutoff <= now, "profile cutoff may not be in the future")
            with closing(open_db(args.db, read_only=True)) as db:
                out = profile(db, args.team, cutoff, args.season)
        print(dump(out))
        return 0
    except (TypeError, AttributeError, KeyError, ValueError, OverflowError, OSError, sqlite3.Error) as exc:
        parser.error(str(exc))


if __name__ == "__main__":
    raise SystemExit(main())
