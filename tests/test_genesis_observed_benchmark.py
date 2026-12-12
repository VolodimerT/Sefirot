import json
import unittest
from datetime import timedelta

from research.genesis.forward import timestamp
from research.genesis.observed_benchmark import rows_from_snapshot


class ObservedHistoryTests(unittest.TestCase):
    def setUp(self):
        self.match = dict(matchID=1, leagueShortcut="bl1", leagueSeason=2025, team1=dict(teamId=10),
                          team2=dict(teamId=20), matchDateTimeUTC="2025-01-01T15:00:00Z",
                          matchIsFinished=True, matchResults=[
                              dict(resultTypeKind="HalfTime", pointsTeam1=2, pointsTeam2=1),
                              dict(resultTypeKind="After90Minutes", pointsTeam1=2, pointsTeam2=3)])
        self.observed = timestamp("2026-12-12T16:45:00Z")

    def data(self, matches=None):
        return json.dumps(matches if matches is not None else [self.match]).encode()

    def test_capture_uses_observation_bound_not_kickoff_or_first_publication(self):
        rows, _ = rows_from_snapshot(2025, self.data(), self.observed, self.observed)
        self.assertEqual([(x["finished_at"], x["received_at"], x["home_goals"], x["away_goals"])
                          for x in rows], [("2026-12-12T16:45:00Z", "2026-12-12T16:45:00Z", 2, 3)])

    def test_cannot_retroactively_admit_current_snapshot(self):
        with self.assertRaisesRegex(ValueError, "not available"):
            rows_from_snapshot(2025, self.data(), self.observed, self.observed-timedelta(microseconds=1))

    def test_false_final_or_halftime_excluded(self):
        self.match["matchIsFinished"] = False
        self.assertEqual(rows_from_snapshot(2025, self.data(), self.observed, self.observed)[0], [])
        self.match["matchIsFinished"] = True
        self.match["matchResults"].pop()
        self.assertEqual(rows_from_snapshot(2025, self.data(), self.observed, self.observed)[0], [])

    def test_duplicates_and_false_regulation_minute_rejected(self):
        with self.assertRaisesRegex(ValueError, "duplicate"):
            rows_from_snapshot(2025, self.data([self.match, self.match]), self.observed, self.observed)
        early = timestamp("2025-01-01T16:29:59Z")
        with self.assertRaisesRegex(ValueError, "prematurely"):
            rows_from_snapshot(2025, self.data(), early, early)
