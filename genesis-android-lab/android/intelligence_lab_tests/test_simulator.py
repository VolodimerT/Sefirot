import unittest
from copy import deepcopy
from datetime import datetime,timedelta,timezone
from math import exp,fsum
from simulator import build,exact,sample,EVENTS,OUTCOMES
from sefirot.contracts import digest
from sefirot.probability import distribution
from research.genesis.forecast import forecast


def fixture():
    now=datetime(2026,12,13,12,tzinfo=timezone.utc)
    rows=[]
    for i in range(8):
        for side in ('H','A'):
            k=now-timedelta(days=3+i*3)
            rows.append(dict(id=f'{side}{i}',home='H' if side=='H' else f'O{i}',away=f'P{i}' if side=='H' else 'A',league='L',competition_profile='MEN',kickoff=k.isoformat(),finished_at=(k+timedelta(hours=2)).isoformat(),received_at=(k+timedelta(hours=3)).isoformat(),home_goals=2 if side=='H' else 1,away_goals=0 if side=='H' else i%3,source_id='test'))
    return dict(synthetic=True,as_of=now.isoformat(),match=dict(id='target',home='H',away='A',league='L',kickoff=(now+timedelta(hours=4)).isoformat(),sport='football',format='REGULATION_90',competition_profile='MEN'),sources=[dict(id='test',independence_group='test',reliability=1.,enabled=True)],history=rows,evidence=[])

class Tests(unittest.TestCase):
    @classmethod
    def setUpClass(cls): cls.r=build(fixture()); cls.s=cls.r['simulation']
    def test_status(self): self.assertEqual(self.r['status'],'SCENARIO_ONLY'); self.assertFalse(self.r['monetary_permission']); self.assertFalse(self.r['source_rights_verified'])
    def test_hash(self): r=dict(self.r); h=r.pop('report_hash'); self.assertEqual(h,digest(r))
    def test_base(self):
        base=forecast(fixture()); self.assertEqual(self.r['r0_report_hash'],base['report_hash'])
        for k,e in zip(OUTCOMES,('HOME_WIN','DRAW','AWAY_WIN')): self.assertAlmostEqual(self.s['exact']['events'][e],base['forecast']['outcomes'][k],places=10)
    def test_ft_markets(self):
        b=forecast(fixture())['forecast']; e=self.s['exact']['events']; self.assertAlmostEqual(e['OVER_2_5'],b['over_2_5'],places=10); self.assertAlmostEqual(e['BTTS'],b['both_teams_score'],places=10)
    def test_joint_mass(self): self.assertAlmostEqual(fsum(v for row in self.s['exact']['ht_ft'].values() for v in row.values()),1.,places=10)
    def test_joint_columns(self):
        j=self.s['exact']['ht_ft']; e=self.s['exact']['events']
        for k,key in zip(OUTCOMES,('HOME_WIN','DRAW','AWAY_WIN')): self.assertAlmostEqual(sum(j[h][k] for h in OUTCOMES),e[key],places=10)
    def test_comeback(self):
        j=self.s['exact']['ht_ft']; e=self.s['exact']['events']; self.assertAlmostEqual(j['AWAY']['HOME'],e['HOME_TRAILING_HT_WIN_FT']); self.assertAlmostEqual(j['HOME']['AWAY'],e['AWAY_TRAILING_HT_WIN_FT'])
    def test_no_goals(self): e=exact({(0,0):1.})['events']; self.assertEqual(e['SCORELESS_FT'],1.); self.assertEqual(e['GOALS_IN_BOTH_HALVES'],0.)
    def test_two_goals(self): e=exact({(2,0):1.})['events']; self.assertEqual(e['GOALS_IN_BOTH_HALVES'],.5); self.assertEqual(e['SCORELESS_HT'],.25)
    def test_known_comeback(self): self.assertEqual(exact({(2,1):1.})['events']['HOME_TRAILING_HT_WIN_FT'],.125)
    def test_analytic_halftime(self):
        m,_=distribution(1.6,1.0); e=exact(m)['events']; self.assertAlmostEqual(e['SCORELESS_HT'],exp(-1.3),places=11)
    def test_stress(self):
        for k,p in self.s['exact']['events'].items(): lo,hi=self.s['rate_stress_bounds'][k]; self.assertLessEqual(lo,p); self.assertGreaterEqual(hi,p)
    def test_mc_accuracy(self):
        for k,p in self.s['exact']['events'].items(): self.assertLess(abs(self.s['monte_carlo']['events'][k]['frequency']-p),.02)
    def test_mc_counts(self): self.assertEqual(sum(x['count'] for x in self.s['monte_carlo']['score_counts']),20000)
    def test_repeat(self): self.assertEqual(sample({(1,2):.7,(0,0):.3},seed=5,draws=100),sample({(0,0):.3,(1,2):.7},seed=5,draws=100))
    def test_seed(self): self.assertNotEqual(sample({(1,2):.7,(0,0):.3},seed=5,draws=100),sample({(1,2):.7,(0,0):.3},seed=6,draws=100))
    def test_bad_mass(self):
        for m in ({(1,0):.8},{(1,0):1.1,(0,0):-.1},{(36,0):1.}): self.assertRaises(ValueError,exact,m)
    def test_limits(self):
        for seed,n in [(True,10),(-1,10),(0,0),(0,50001),(0,True)]: self.assertRaises(ValueError,build,fixture(),seed=seed,draws=n)
    def test_real(self): d=fixture(); d['synthetic']=False; self.assertRaises(ValueError,build,d)
    def test_live(self): d=fixture(); d['as_of']=d['match']['kickoff']; self.assertEqual(build(d)['status'],'ABSTAIN')
    def test_insufficient(self): d=fixture(); d['history']=d['history'][:-1]; self.assertIsNone(build(d)['simulation'])
    def test_duplicate(self): d=fixture(); d['history'].append(deepcopy(d['history'][0])); self.assertRaises(ValueError,build,d)
    def test_alias(self): d=fixture(); x=deepcopy(d['history'][0]); x['id']='alias'; d['history'].append(x); self.assertRaises(ValueError,build,d)
    def test_late(self):
        d=fixture(); d['history'][0]['received_at']='2026-12-14T00:00:00Z'; self.assertIsNone(build(d)['simulation'])
    def test_future_format(self): d=fixture(); d['match']['format']='EXTRA_TIME'; self.assertIsNone(build(d)['simulation'])

if __name__=='__main__': unittest.main()
