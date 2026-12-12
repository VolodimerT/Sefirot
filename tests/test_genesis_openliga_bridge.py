"""Mocked public responses; no live match requests or proof claims."""
from datetime import timedelta
import json
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from research.genesis import cycle, forward as f, openliga_bridge as b


class OpenLigaBridgeTests(unittest.TestCase):
    def setUp(self):
        t = TemporaryDirectory()
        self.addCleanup(t.cleanup)
        self.root = Path(t.name)
        self.cache = self.root / "cache"
        self.inbox = self.root / "inbox"
        self.ledger = self.root / "ledger.sqlite"
        self.now = f.timestamp("2042-10-17T12:00:00Z")
        self.kickoff = self.now + timedelta(hours=3)
        self.day0 = self.now - timedelta(days=7)
        self.target = self.match(7, 91, 1, 2, self.kickoff)
        self.history = [self.match(6, 89, 1, 3, self.day0, [2, 1]),
                        self.match(6, 90, 4, 2, self.day0, [1, 3])]

    def match(self, day, mid, home, away, kickoff, ft=None):
        return {"leagueShortcut": "bl1", "leagueSeason": 2042, "group": {"groupOrderID": day},
                "matchID": mid, "matchDateTimeUTC": f.z(kickoff), "team1": {"teamId": home},
                "team2": {"teamId": away}, "matchIsFinished": ft is not None,
                "matchResults": [{"resultTypeKind": "After90Minutes", "pointsTeam1": ft[0],
                                  "pointsTeam2": ft[1]}] if ft is not None else []}

    def capture(self, day, payload, at):
        with patch.object(f, "clock", return_value=at), patch.object(
                b, "request", return_value=(200, {"ETag": '"abc"'}, json.dumps(payload).encode())):
            return b.capture(self.cache, 2042, day)

    def args(self, **kwargs):
        return SimpleNamespace(**dict({"cache": self.cache, "inbox": self.inbox, "season": 2042,
                               "matchday": 7, "match_id": 91, "history_day": [6],
                               "dfl_schedule": None, "dfl_history": None, "dfl_ft": None}, **kwargs))

    def proof(self, row, at, score=None):
        fields = {"url": "https://www.bundesliga.com/test-fixture", "observed_at": f.z(at),
                  "sha256": "b"*64}
        if score is not None:
            fields["score"] = score
        return dict(match=b.match_identity(row, 2042), synthetic=False, dfl=fields)

    def write(self, name, data):
        path = self.root / name
        path.write_text(json.dumps(data))
        return path

    def test_save_closes_temp_handle_before_atomic_replace(self):
        real_open = b.tempfile.NamedTemporaryFile
        real_replace = b.os.replace
        handles = []

        def open_temp(*args, **kwargs):
            handle = real_open(*args, **kwargs)
            handles.append(handle)
            return handle

        def replace(src, dst):
            self.assertTrue(handles[-1].closed)
            real_replace(src, dst)

        dest = self.cache / "portable.json"
        with patch.object(b.tempfile, "NamedTemporaryFile", side_effect=open_temp), \
             patch.object(b.os, "replace", side_effect=replace):
            b.save(dest, b"old", overwrite=True)
            b.save(dest, b"new", overwrite=True)
        self.assertEqual(dest.read_bytes(), b"new")
        self.assertEqual(list(dest.parent.iterdir()), [dest])

    def test_revalidation_does_not_restamp_data_and_blocks_early_retry(self):
        payload = [self.target]
        result = self.capture(7, payload, self.now)
        self.assertEqual(result["status"], "CAPTURED")
        with patch.object(f, "clock", return_value=self.now + timedelta(minutes=1)), patch.object(
                b, "request") as request:
            self.assertEqual(b.capture(self.cache, 2042, 7)["status"], "WAIT_COOLDOWN")
            request.assert_not_called()
        with patch.object(f, "clock", return_value=self.now + timedelta(minutes=6)), patch.object(
                b, "request", return_value=(304, {}, None)) as request:
            after = b.capture(self.cache, 2042, 7)
            self.assertEqual((after["status"], after["provider_observed_utc"]),
                             ("REVALIDATED_CACHE", f.z(self.now)))
            request.assert_called_once_with(b.url(2042, 7), '"abc"')
            _, original = b.load_capture(self.cache, 2042, 7)
            self.assertEqual(original["retrieved_completed_utc"], f.z(self.now))

    def test_http_retry_is_deferred_across_invocations(self):
        with patch.object(f, "clock", return_value=self.now), patch.object(
                b, "request", return_value=(429, {"Retry-After": "7200"}, None)) as request:
            result = b.capture(self.cache, 2042, 7)
            self.assertEqual((result["status"], result["next_attempt_utc"]),
                             ("WAIT_HTTP", f.z(self.now + timedelta(hours=2))))
            request.assert_called_once()
        with patch.object(f, "clock", return_value=self.now + timedelta(minutes=90)), patch.object(
                b, "request") as request:
            self.assertEqual(b.capture(self.cache, 2042, 7)["status"], "WAIT_COOLDOWN")
            request.assert_not_called()

    def test_bad_capture_refused(self):
        with self.assertRaisesRegex(ValueError, "ambiguous provider fixture"):
            self.capture(7, [self.target, self.target], self.now)
        self.assertFalse(b.paths(self.cache, 2042, 7)[1].exists())

    def test_no_staging_without_dfl_then_cycle_runs_once_on_mocked_fulltime(self):
        self.capture(7, [self.target], self.now)
        self.capture(6, self.history, self.now)
        with patch.object(f, "clock", return_value=self.now + timedelta(minutes=1)):
            self.assertEqual(b.stage(self.args())["status"], "WAIT_DFL_SCHEDULE")
            schedule = self.write("schedule-evidence.json", self.proof(self.target, self.now))
            self.assertEqual(b.stage(self.args(dfl_schedule=schedule))["status"], "WAIT_DFL_HISTORY")
            hp = self.write("historical-evidence.json", {"fixtures": {
                "89": self.proof(self.history[0], self.now, [2, 1]),
                "90": self.proof(self.history[1], self.now, [1, 3])}})
            args = self.args(dfl_schedule=schedule, dfl_history=hp)
            staged = b.stage(args)
            self.assertEqual(staged["status"], "STAGED_PREMATCH")
            self.assertEqual(b.stage(args)["status"], "ALREADY_STAGED_PREMATCH")
            sealed = cycle.poll(self.inbox, self.ledger, False, 100)
            self.assertEqual(sealed["results"][0]["status"], "SEALED")
        final = self.match(7, 91, 1, 2, self.kickoff, [1, 0])
        now = self.kickoff + timedelta(minutes=110)
        self.capture(7, [final], now)
        with patch.object(f, "clock", return_value=now):
            self.assertEqual(b.stage(args)["status"], "WAIT_DFL_FT")
            self.assertEqual(cycle.poll(self.inbox, self.ledger, False, 100)["results"][0]["status"], "AWAITING_FT")
            args.dfl_ft = self.write("full-time-evidence.json", self.proof(final, now, [0, 1]))
            with self.assertRaisesRegex(ValueError, "disagree"):
                b.stage(args)
            args.dfl_ft = self.write("full-time-evidence.json", self.proof(final, now, [1, 0]))
            self.assertEqual(b.stage(args)["status"], "STAGED_FT")
            self.assertEqual(b.stage(args)["status"], "ALREADY_STAGED_FT")
            scored = cycle.poll(self.inbox, self.ledger, False, 100)["results"][0]
            self.assertEqual((scored["status"], scored["score"]["regulation_score"]), ("SCORED", [1, 0]))
            self.assertEqual(cycle.poll(self.inbox, self.ledger, False, 100)["results"][0]["status"], "ALREADY_SCORED")

    def test_existing_pilot_blocked_even_without_cache(self):
        result = b.stage(self.args(season=2026, matchday=13, match_id=83268))
        self.assertEqual(result["status"], "WAIT_EXISTING_PILOT")
        self.assertFalse(self.inbox.exists())
