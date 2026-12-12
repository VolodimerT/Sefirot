from contextlib import closing
from datetime import timedelta
import json
from pathlib import Path
import sqlite3
from tempfile import TemporaryDirectory
import unittest

from research.genesis.forward import sha, timestamp
from research.genesis.team_archive import ingest, open_db, profile, SCOPE


class TeamArchiveTests(unittest.TestCase):
    def setUp(self):
        self.work = TemporaryDirectory()
        self.addCleanup(self.work.cleanup)
        self.path = Path(self.work.name) / "archive.sqlite"
        self.now = timestamp("2026-12-12T18:00:00Z")
        self.observed = self.now - timedelta(minutes=30)

    def fixture(self, ident=1, day=1, score=(2, 1), home=20, away=30):
        return dict(matchID=ident, leagueShortcut="bl1", leagueSeason=2025, team1=dict(teamId=home),
                    team2=dict(teamId=away), matchDateTimeUTC=f"2025-01-{day:02}T15:00:00Z",
                    matchIsFinished=True, matchResults=[dict(resultTypeKind="After90Minutes",
                    pointsTeam1=score[0], pointsTeam2=score[1])])

    def batch(self, *matches):
        raw = json.dumps(matches).encode()
        return 2025, self.observed, sha(raw), raw

    def test_restart_and_no_backfill_at_capture_time(self):
        batch = self.batch(self.fixture(), self.fixture(2, 2, (3, 1), 30, 20))
        with closing(open_db(self.path)) as db:
            self.assertEqual(ingest(db, [batch], self.now)["inserted"], 2)
        with closing(open_db(self.path, read_only=True)) as db:
            self.assertEqual(profile(db, "20", self.observed)["overall"]["matches"], 0)
            out = profile(db, "20", self.now)
            self.assertEqual(out["overall"], dict(matches=2, wins=1, draws=0, losses=1,
                                                 goals_for=3, goals_against=4))
            self.assertEqual((out["home"]["wins"], out["away"]["losses"]), (1, 1))
            self.assertEqual(out["scope"], SCOPE)
            self.assertFalse(out["training_eligible"])

    def test_replay_is_idempotent_and_cannot_relabel_receipt(self):
        batch = self.batch(self.fixture())
        with closing(open_db(self.path)) as db:
            ingest(db, [batch], self.now)
            later = self.now + timedelta(seconds=1)
            out = ingest(db, [batch], later)
            self.assertEqual(out["receipts"][0]["status"], "ALREADY_RECORDED")
            self.assertEqual(out["inserted"], 0)
            with self.assertRaisesRegex(ValueError, "re-dated"):
                ingest(db, [(batch[0], self.observed + timedelta(seconds=1), *batch[2:])], later)
            with self.assertRaises(sqlite3.IntegrityError):
                db.execute("DELETE FROM genesis_team_archive_match")

    def test_conflict_in_new_archive_does_not_partially_write(self):
        with closing(open_db(self.path)) as db:
            ingest(db, [self.batch(self.fixture())], self.now)
            with self.assertRaisesRegex(ValueError, "conflicts"):
                ingest(db, [self.batch(self.fixture(2, 2), self.fixture(score=(0, 2)))], self.now)
            self.assertEqual(db.execute("SELECT COUNT(*) FROM genesis_team_archive_receipt").fetchone()[0], 1)
            self.assertEqual(profile(db, "20", self.now)["overall"]["matches"], 1)

    def test_alias_and_invalid_sha_rejected(self):
        original = self.batch(self.fixture())
        with closing(open_db(self.path)) as db:
            with self.assertRaisesRegex(ValueError, "pin mismatch"):
                ingest(db, [(*original[:2], "0" * 64, original[3])], self.now)
            ingest(db, [original], self.now)
            with self.assertRaisesRegex(ValueError, "physical fixture"):
                ingest(db, [self.batch(self.fixture(2, home=30, away=20))], self.now)
            self.assertEqual(db.execute("SELECT COUNT(*) FROM genesis_team_archive_match").fetchone()[0], 1)

    def test_future_receipt_and_unfinished_row(self):
        row = self.fixture()
        row["matchIsFinished"] = False
        batch = self.batch(row)
        with closing(open_db(self.path)) as db:
            with self.assertRaisesRegex(ValueError, "completed"):
                ingest(db, [batch], self.now)
            with self.assertRaisesRegex(ValueError, "receipt time"):
                ingest(db, [(batch[0], self.now + timedelta(seconds=1), *batch[2:])], self.now)
