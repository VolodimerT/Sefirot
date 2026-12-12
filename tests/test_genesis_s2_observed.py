import unittest
from unittest.mock import patch

from research.genesis import forward as f
from research.genesis.s2_observed import analyze, halftime


class S2ObservedTests(unittest.TestCase):
    # Mock provider input is synthetic test data, never admitted as real evidence.
    def setUp(self):
        self.cutoff = f.timestamp("2026-08-31T12:00:00Z")
        self.target = dict(id="oldb:bl1:2026:901", home="1", away="2", kickoff="2026-09-01T12:00:00Z",
                           league="bl1", sport="football", format="REGULATION_90", competition_profile="MEN")
        self.sports = dict(synthetic=False, match=self.target, as_of=f.z(self.cutoff))
        self.future = self.fixture(901,2026,1,2,self.target["kickoff"],None,None)
        self.first=[]
        self.second=[self.future]
        self.clock=patch.object(f,"clock",return_value=self.cutoff)
        self.clock.start()
        self.addCleanup(self.clock.stop)

    @staticmethod
    def fixture(i, season, home, away, at, ht, ft):
        r = [dict(resultTypeKind=name,pointsTeam1=x[0],pointsTeam2=x[1]) for name,x in
             (("HalfTime",ht),("After90Minutes",ft)) if x is not None]
        return dict(matchID=i,leagueShortcut="bl1",leagueSeason=season,team1=dict(teamId=home),
                    team2=dict(teamId=away),matchDateTimeUTC=at,matchIsFinished=ft is not None,matchResults=r)

    def run_eval(self):
        data=[(s,f.dump(rows).encode(),self.cutoff) for s,rows in ((2025,self.first),(2026,self.second))]
        return analyze(data,self.sports,self.cutoff)

    def test_real_activation_and_insufficient_role_model_refused(self):
        r = self.run_eval()
        self.assertFalse(r["activated_for_live_halftime"])
        self.assertEqual("INSUFFICIENT_ROLE_HISTORY",r["status"])
        self.assertIsNone(r["league_baseline"])
        self.sports["synthetic"]=True
        with self.assertRaisesRegex(ValueError,"real target"):
            self.run_eval()

    def test_distinguishes_invalid_nonzero_missing_and_after90(self):
        for ht,c in ((None,"missing_halftime"),((2,0),"invalid_halftime"),((1,0),"nonzero_halftime"),((0,0),"admitted_0_0")):
            src=self.fixture(4,2025,4,5,"2026-01-05T12:00:00Z",ht,(1,1))
            self.assertEqual(halftime(src,dict(home_goals=1,away_goals=1))[1],c)

    def test_candidate_only_with_support_and_no_result_leakage(self):
        self.second.extend(self.fixture(i,2026,1,2,f"2026-08-{i:02}T12:00:00Z",(0,0),(i%4,0))
                           for i in range(1,31))
        r = self.run_eval()
        self.assertTrue(r["counts"]["league"] == 30)
        self.assertAlmostEqual(sum(r["league_baseline"].values()),1)
        self.assertAlmostEqual(sum(r["role_shrunk_hypothesis"].values()),1)
        self.assertFalse(r["performance_claim"])
        self.future["matchResults"]=[{"resultTypeKind":"HalfTime","pointsTeam1":0,"pointsTeam2":0}]
        with self.assertRaisesRegex(ValueError,"outcome present"):
            self.run_eval()

    def test_cross_snapshot_alias_rejected(self):
        self.first.append(self.fixture(2,2025,1,2,"2026-08-01T12:00:00Z",(0,0),(0,1)))
        self.second.append(self.fixture(3,2026,2,1,"2026-08-01T12:00:00Z",(0,0),(1,0)))
        with self.assertRaisesRegex(ValueError,"fixture alias"):
            self.run_eval()
