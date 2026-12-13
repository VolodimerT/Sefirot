import json
from pathlib import Path
import tempfile
import unittest
import historical_people as h

ARCHIVE=Path(__file__).resolve().parents[1] / "app/src/main/python/intelligence_history" / h.ARCHIVE_FILENAME
class HistoricalPeopleTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.archive=h.load_archive(ARCHIVE)
    def test_coverage(self):
        s=h.summary(self.archive)
        self.assertEqual((s["matches"],s["team_count"],s["starter_rows"],s["distinct_starters"]), (306,18,6732,428))
        self.assertEqual((s["bench_rows"],s["bench_catalog_rows"],s["coach_known_slots"],s["team_slots"]), (4270,4268,578,612))
        self.assertEqual((s["event_records"],s["event_fixture_groups"],s["truncated_event_fixture_groups"]),(10976,7,1))
        self.assertFalse(s["can_affect_forecast"])
    def test_team_changes_uncausal(self):
        t=h.team_profile(self.archive,2444)
        self.assertEqual((t["matches"],t["coach_known_matches"]),(34,32))
        self.assertEqual([r["next_coach"] for r in t["changes"]],[190909,14710])
        self.assertTrue(all(r["interpretation"]=="OBSERVED_COACH_ID_CHANGE_NOT_CAUSAL" for r in t["changes"]))
        self.assertIsNone(t["current_roster"])
    def test_player_coach(self):
        t=h.player_profile(self.archive,14732)
        self.assertEqual((t["reported_starts"],t["recorded_player_goals"]),(22,8))
        self.assertEqual(t["directory"],dict(name="T. Müller",nominal_role="FWD"))
        c=h.coach_profile(self.archive,14710)
        self.assertEqual((c["teams"][2444]["n"],c["teams"][2444]["points_per_match"]),(25,2.56))
        self.assertIsNone(c["formation"])
        self.assertIsNone(c["causal_effect_of_coach"])
    def test_partial_fixture(self):
        last=next(k for k,v in self.archive["events"].items() if v["scope"]=="TRUNCATED_LAST_GROUP")
        e=h.fixture_evidence(self.archive,last)
        self.assertEqual(e["event_summary"]["scope"],"TRUNCATED_LAST_GROUP")
        self.assertEqual(e["pre_match_lineup_availability"],"UNKNOWN")
        self.assertFalse(e["can_affect_forecast"])
        self.assertEqual(h.fixture_evidence(self.archive,2517036)["event_summary"]["scope"],"NO_SAMPLE")
    def test_unknown(self):
        for fun in (h.team_profile,h.player_profile,h.coach_profile,h.fixture_evidence):
            self.assertEqual(fun(self.archive,999999999)["status"],"NOT_IN_HISTORICAL_ARCHIVE")
            with self.assertRaises(ValueError):
                fun(self.archive,"openligadb:2444")
            with self.assertRaises(ValueError):
                fun(self.archive,True)
    def test_hash_fails_closed(self):
        with tempfile.TemporaryDirectory() as d:
            p=Path(d)/"archive.json"
            a=json.loads(ARCHIVE.read_bytes())
            a["policy"]["verified_admitted"]=True
            p.write_text(json.dumps(a))
            with self.assertRaisesRegex(ValueError,"hash mismatch"):
                h.load_archive(p)
if __name__=="__main__":
    unittest.main()
