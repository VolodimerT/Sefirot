"""R1/R3 replay, eligibility and CLI regressions on synthetic inputs."""
import copy
import json
import subprocess
import sys
import unittest

from research.genesis.world import build_world
from test_genesis_forecast import fixture


def cohort():
    sports = fixture()
    row = sports["history"][0]
    sports["history"] = [
        dict(row, id=f"TEST-HISTORY-{i}", kickoff=f"1999-12-{i:02d}T12:00:00Z",
             finished_at=f"1999-12-{i:02d}T14:00:00Z", received_at=f"1999-12-{i:02d}T14:01:00Z",
             home_goals=i % 4, away_goals=i % 2)
        for i in range(1, 9)
    ]
    return sports


class WorldTests(unittest.TestCase):
    def test_replay_and_accounting(self):
        sports = cohort()
        world = build_world(sports, seed=42, draws=1000)
        self.assertEqual(world, build_world(copy.deepcopy(sports), seed=42, draws=1000))
        self.assertEqual(world["status"], "SCENARIO_ONLY")
        self.assertTrue(world["synthetic"])
        self.assertFalse(world["source_rights_verified"])
        self.assertEqual(world["profiles"]["home"]["games"], 8)
        self.assertEqual(world["profiles"]["home"]["goals_for"], 12)
        self.assertAlmostEqual(world["profiles"]["home"]["shrunk_goals_for_per_game"], (12+4*1.225)/12)
        self.assertEqual(world["profiles"]["prior_donor_games"], 0)
        self.assertEqual(sum(world["simulation"]["1x2_counts"].values()), 1000)
        self.assertEqual(sum(row["count"] for row in world["simulation"]["score_counts"]), 1000)
        self.assertNotEqual(world["simulation"]["score_counts"],
                            build_world(sports, seed=43, draws=1000)["simulation"]["score_counts"])

    def test_late_receipt_not_used_for_memory_or_simulation(self):
        sports = cohort()
        late = sports["history"][-1]
        late["received_at"] = "2000-01-02T22:00:00Z"
        world = build_world(sports)
        self.assertNotIn(late["id"], {r["id"] for r in world["memory"]["rows"]})
        self.assertIn(late["id"], world["memory"]["excluded_fixture_ids"])
        self.assertEqual(world["profiles"]["home"]["games"], 7)
        self.assertEqual(world["status"], "PROFILE_ONLY")
        self.assertIsNone(world["simulation"])

    def test_target_alias_rejected_even_when_late(self):
        sports = fixture()
        row = sports["history"][0]
        row.update(home="A", away="H", kickoff=sports["match"]["kickoff"],
                   finished_at="2000-01-02T14:00:00Z", received_at="2000-01-02T14:01:00Z")
        with self.assertRaisesRegex(ValueError, "target fixture alias"):
            build_world(sports)

    def test_duplicate_physical_identity_rejected(self):
        sports = fixture()
        sports["history"].append(dict(sports["history"][0], id="ALIAS", home="A", away="H",
                                      kickoff="1999-12-01T13:00:00+01:00"))
        with self.assertRaisesRegex(ValueError, "duplicate physical fixture"):
            build_world(sports)

    def test_league_and_competition_profile_are_isolated(self):
        sports = cohort()
        # Other competitions and leagues must not alter profile or scenario.
        fresh = sports["history"][0]
        sports["history"].extend([
            dict(fresh, id="OTHER-LEAGUE", league="OTHER", home_goals=50),
            dict(fresh, id="OTHER-PROFILE", competition_profile="WOMEN", home_goals=50),
        ])
        actual = build_world(sports)
        self.assertEqual(actual["memory"]["excluded_fixture_ids"], ["OTHER-LEAGUE", "OTHER-PROFILE"])
        self.assertEqual(actual["profiles"], build_world(cohort())["profiles"])
        self.assertEqual(actual["simulation"], build_world(cohort())["simulation"])

    def test_kickoff_blocks_memory_under_target_envelope(self):
        sports = fixture()
        sports["as_of"] = sports["match"]["kickoff"]
        world = build_world(sports)
        self.assertEqual(world["status"], "UNKNOWN")
        self.assertIsNone(world["memory"])
        self.assertIsNone(world["profiles"])
        self.assertIsNone(world["simulation"])

    def test_empty_history_has_no_shrunk_number_or_simulation(self):
        sports = fixture()
        sports["history"] = []
        world = build_world(sports)
        self.assertEqual(world["profiles"]["home"]["status"], "INSUFFICIENT_HISTORY")
        self.assertIsNone(world["profiles"]["home"]["shrunk_goals_for_per_game"])
        self.assertIsNone(world["simulation"])

    def test_explicit_provenance_and_bounded_sampling(self):
        sports = fixture()
        del sports["synthetic"]
        with self.assertRaisesRegex(ValueError, "boolean provenance"):
            build_world(sports)
        for value in (0, 10001, True):
            with self.assertRaisesRegex(ValueError, "draws"):
                build_world(fixture(), draws=value)

    def test_actual_cli_replays(self):
        run = subprocess.run([sys.executable, "-m", "research.genesis.world", "/dev/stdin",
                              "--draws", "20", "--seed", "42"], input=json.dumps(cohort()),
                             text=True, check=True, capture_output=True)
        self.assertEqual(json.loads(run.stdout), build_world(cohort(), seed=42, draws=20))


if __name__ == "__main__":
    unittest.main()
