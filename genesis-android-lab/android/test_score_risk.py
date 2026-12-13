import json
from math import sqrt
from tempfile import TemporaryDirectory
from unittest import TestCase
from android_bridge import dispatch
from score_risk import summarize_score_risk as risk
from sefirot.probability import distribution

class ScoreRiskTest(TestCase):
    def test_point_mass_and_flip(self):
        p=risk({(2,1):1.})
        self.assertEqual(p['total_goals'],dict(mean=3.,sd=0.,q10=3,median=3,q90=3))
        self.assertEqual(p['margin_bands']['home_by_one'],1)
        self.assertEqual(risk({(1,2):1.})['margin_bands']['away_by_one'],1)
        self.assertFalse(p['verified'])

    def test_poisson_grid_respects_same_events_and_tail(self):
        mass,tail=distribution(1.094498,1.442950)
        s=risk(mass,tail_bound=tail)
        self.assertAlmostEqual(s['total_goals']['mean'],2.537448,places=8)
        self.assertAlmostEqual(s['total_goals']['sd'],sqrt(2.537448),places=8)
        self.assertEqual(s['omitted_score_mass_upper_bound'],tail)
        self.assertAlmostEqual(sum(s['goal_bands'].values()),1.)
        self.assertAlmostEqual(sum(s['margin_bands'].values()),1.)

    def test_exact_app_bridge_only_archive(self):
        with TemporaryDirectory() as tmp:
            i=json.loads(dispatch(tmp,'{"action":"match_center_index","scope":"archive","season":"2021-22","league":"en.1"}'))
            got=json.loads(dispatch(tmp,json.dumps(dict(action='match_center',id=i['items'][0]['id']))))
            s=got['score_model']['risk']
            self.assertTrue(s['model_dispersion_only'])
            m=s['margin_bands']
            for key,w in zip(('HOME','DRAW','AWAY'),(m['home_by_two_plus']+m['home_by_one'],
                  m['draw'],m['away_by_two_plus']+m['away_by_one'])):
                self.assertAlmostEqual(got['outcomes'][key],w)
            self.assertFalse(got['verified'])

    def test_bad_mass_fails_closed(self):
        for g in ({(1,0):float('nan')},{(1,0):0.9},{(True,0):1.},{(51,0):1.}):
            with self.assertRaises(ValueError):risk(g)
