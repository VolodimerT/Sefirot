"""Specifies durable, chronology-safe local match memory."""
import copy
from pathlib import Path
import sqlite3
import subprocess
import sys
from tempfile import TemporaryDirectory
import unittest

from research.genesis import forward, mind


def pack(synthetic=True):
    return {
        "synthetic": synthetic,
        "status": "FINAL_REGULATION_90",
        "match": dict(id="oldb:bl1:2026:77", home="10", away="11", league="bl1",
                      kickoff="2020-01-01T10:00:00Z", sport="football",
                      format="REGULATION_90", competition_profile="MEN"),
        "provider": {"url": "https://api.openligadb.de/getmatchdata/bl1/2026/13",
                     "observed_at": "2020-01-01T12:00:00Z", "sha256": "1"*64, "score": [4, 1]},
        "dfl": {"url": "https://www.bundesliga.com/en/test",
                "observed_at": "2020-01-01T12:10:00Z", "sha256": "2"*64, "score": [4, 1]},
    }


class MindTests(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.path = self.root / "mind.db"
        self.db = mind.connect(self.path)
        self.addCleanup(self.db.close)
        self.now = forward.timestamp("2020-01-01T13:00:00Z")

    def put(self, p, now=None, **kwargs):
        now = now or self.now
        row, ns, seen = mind.validated_packet(forward.dump(p), now)
        return mind.ingest(self.db, row, ns, seen, now, **kwargs)

    def team(self, cutoff="2020-01-01T14:00:00Z", ns="synthetic", team="10", league="bl1"):
        return mind.profile(self.db, ns, league, "MEN", team, forward.timestamp(cutoff))

    def test_persistence_across_real_process_restart(self):
        p = self.root / "ft.json"
        p.write_text(forward.dump(pack()))
        argv = [sys.executable, "-m", "research.genesis.mind"]
        cmd = [*argv, "ingest-ft", "--db", str(self.path), "--ft", str(p)]
        first = forward.read(subprocess.check_output(cmd))
        second = forward.read(subprocess.check_output(cmd))
        self.assertEqual((first["status"], second["status"]), ("RECORDED", "ALREADY_RECORDED"))
        result = forward.read(subprocess.check_output(
            [*argv, "team", "--db", str(self.path), "--namespace", "synthetic", "--league", "bl1",
             "--competition-profile", "MEN", "--team", "11", "--as-of", "now"]))
        self.assertEqual((result["matches"], result["losses"], result["goals_for"]), (1, 1, 1))
        self.assertEqual(result["observations"][0]["fingerprint"], first["fingerprint"])

    def test_isolation_and_explicit_scope(self):
        self.put(pack()); self.put(pack(False))
        self.assertEqual(self.team(ns="real")["matches"], 1)
        self.assertEqual(self.team()["matches"], 1)
        self.assertEqual(self.team(league="other")["matches"], 0)
        self.assertEqual(self.team(team="unseen")["matches"], 0)

    def test_archive_does_not_backdate_memory(self):
        self.put(pack())
        self.assertEqual(self.team(cutoff="2020-01-01T12:59:59.999999Z")["matches"], 0)
        self.assertEqual(self.team(cutoff=forward.z(self.now))["matches"], 1)

    def test_explicit_correction_leaves_old_view_and_origin(self):
        first = self.put(pack())
        correction = pack()
        for k in ("provider", "dfl"):
            correction[k]["score"] = [1, 1]
            correction[k]["observed_at"] = "2020-01-01T13:20:00Z"
        now = forward.timestamp("2020-01-01T13:30:00Z")
        with self.assertRaisesRegex(ValueError, "latest --supersedes"):
            self.put(correction, now)
        with self.assertRaisesRegex(ValueError, "reason"):
            self.put(correction, now, supersedes=first["fingerprint"])
        fixed = self.put(correction, now, supersedes=first["fingerprint"], reason="Corrected regulation recording")
        self.assertEqual(fixed["revision"], 2)
        self.assertEqual(self.team(cutoff="2020-01-01T13:29:59.999999Z")["wins"], 1)
        current = self.team()
        self.assertEqual((current["wins"], current["draws"], current["matches"]), (0, 1, 1))
        self.assertEqual(current["observations"][0]["supersedes"], first["fingerprint"])
        self.assertEqual(self.put(correction, now)["status"], "ALREADY_RECORDED")
        with self.assertRaisesRegex(ValueError, "older"):
            self.put(pack(), now, supersedes=fixed["fingerprint"], reason="Old replay")

    def test_reject_early_future_conflicting_and_implicit_provenance(self):
        for part, key, value in [
            ("provider", "observed_at", "2020-01-01T11:29:59Z"),
            ("dfl", "observed_at", "2020-01-01T13:00:00.000001Z"),
            ("provider", "score", [True, 1]), ("dfl", "score", [1, 1]),
            ("dfl", "url", "https://api.openligadb.de/getmatchdata/bl1/2026/13"),
            (None, "synthetic", None),
        ]:
            with self.subTest(part=part, key=key, value=value):
                p = copy.deepcopy(pack())
                (p[part] if part else p)[key] = value
                with self.assertRaises((ValueError, TypeError)):
                    self.put(p)
        self.assertEqual(self.team()["matches"], 0)

    def test_ordinary_update_delete_do_not_mutate_memory(self):
        self.put(pack())
        for q in ("DELETE FROM match_observation", "UPDATE match_observation SET record='{}'"):
            with self.assertRaisesRegex(sqlite3.IntegrityError, "append-only"):
                self.db.execute(q)
        self.assertEqual(self.team()["matches"], 1)

    def alias(self, score=(1, 4)):
        p = pack()
        p["match"].update(id="oldb:bl1:2026:88", home="11", away="10",
                          kickoff="2020-01-01T10:00:00.000000+00:00")
        for k in ("provider", "dfl"):
            p[k]["score"] = list(score)
        return p

    def seed_pre_fix_row(self, p, available_at):
        # Preserve the original v1 ledger layout and demonstrate safe new reads
        # over records materialized before physical-fixture validation existed.
        with self.db:
            self.db.execute("INSERT INTO match_observation VALUES (?,?,?,?,?,?,?,?,?)",
                            ("synthetic", p["match"]["id"], 1, available_at, available_at,
                             forward.digest(p), forward.dump(p), None, None))

    def test_new_alias_is_rejected_with_or_without_matching_score(self):
        original = self.put(pack())
        for goals, error in (((1, 4), "duplicate physical"), ((4, 1), "conflicting physical")):
            with self.subTest(goals=goals):
                with self.assertRaisesRegex(ValueError, error):
                    self.put(self.alias(goals))
        same_orientation = pack()
        same_orientation["match"]["id"] = "other-provider"
        with self.assertRaisesRegex(ValueError, "duplicate physical"):
            self.put(same_orientation)
        self.assertEqual(self.put(pack())["fingerprint"], original["fingerprint"])
        self.assertEqual((self.team()["matches"], self.team()["goals_for"]), (1, 4))

    def test_legacy_compatible_aliases_count_once_and_are_not_deleted(self):
        self.put(pack())
        self.seed_pre_fix_row(self.alias(), "2020-01-01T13:30:00.000000Z")
        early = self.team(cutoff="2020-01-01T13:29:59Z")
        later = self.team()
        self.assertEqual((early["matches"], later["matches"], later["goals_for"]), (1, 1, 4))
        self.assertEqual(early["observations"][0]["equivalent_legacy_aliases"], [])
        self.assertEqual(later["observations"][0]["equivalent_legacy_aliases"][0]["match_id"], "oldb:bl1:2026:88")
        self.assertEqual(self.db.execute("SELECT COUNT(*) FROM match_observation").fetchone()[0], 2)
        changed = pack()
        for k in ("provider", "dfl"):
            changed[k]["score"] = [2, 1]
        with self.assertRaisesRegex(ValueError, "conflicting physical"):
            self.put(changed, forward.timestamp("2020-01-01T14:00:00Z"),
                     supersedes=forward.digest(pack()), reason="Review needs explicit reconciliation")

    def test_legacy_conflict_fails_closed_only_from_its_visibility(self):
        self.put(pack())
        self.seed_pre_fix_row(self.alias(score=(4, 1)), "2020-01-01T13:30:00.000000Z")
        self.assertEqual(self.team(cutoff="2020-01-01T13:29:59Z")["matches"], 1)
        with self.assertRaisesRegex(ValueError, "ambiguous historical aliases"):
            self.team()
        self.assertEqual(self.team(team="unrelated")["matches"], 0)

    def test_separate_league_namespace_and_kickoff_are_distinct(self):
        self.put(pack())
        self.put(pack(False))
        for match_id, edits in (("other-league", {"league": "lab-cup"}),
                                ("second-kickoff", {"kickoff": "2020-01-01T10:01:00Z"})):
            p = pack()
            p["match"].update(id=match_id, **edits)
            self.put(p)
        self.assertEqual(self.team()["matches"], 2)
        self.assertEqual(self.team(ns="real")["matches"], 1)
        self.assertEqual(self.team(league="lab-cup")["matches"], 1)
