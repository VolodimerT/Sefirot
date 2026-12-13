import unittest,copy
from datetime import datetime,timedelta,timezone
from adaptive import register,append,evaluate,replay,adjust,POLICY
from research.genesis.ensemble import OUTCOMES

START=datetime(2020,1,1,tzinfo=timezone.utc)
def t(day,h=0): return (START+timedelta(days=day,hours=h)).isoformat()
def design(n=300):
    return dict(synthetic=True,id='DRAW-001',registered_at=t(50),model='BASELINE_V1',viewed_ids=['old-test'],
        training=[dict(id=f't{i}',kickoff=t(i),sealed_at=t(i-1,23),received_at=t(i,3),p=[.4,.2,.4],outcome=OUTCOMES[1 if i%5<2 else (0 if i%5<4 else 2)]) for i in range(40)],
        members=[dict(id=f'h{i}',kickoff=t(i//10+51,12)) for i in range(n)])
def events(n=300,wrong=False):
    out=[]
    for i in range(n):
        day=i//10+51; y=(1 if i%5<2 else (0 if i%5<4 else 2)) if not wrong else (1 if i%10==0 else (0 if i%2 else 2))
        out.extend([dict(kind='FORECAST',at=t(day,11),id=f'h{i}',p=[.4,.2,.4]),dict(kind='RESULT',at=t(day,15),finished_at=t(day,14),id=f'h{i}',outcome=OUTCOMES[y])])
    return sorted(out,key=lambda x:x['at'])

class Tests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.j=register(design()); cls.full=append(cls.j,events()); cls.report=evaluate(cls.full)
    def test_fit(self): self.assertGreater(self.j['plan']['offset'],0)
    def test_simplex(self): self.assertAlmostEqual(sum(adjust([.4,.2,.4],.5)),1)
    def test_real_denied(self):
        d=design(); d['synthetic']=False
        with self.assertRaises(ValueError): register(d)
    def test_train_min(self):
        d=design(); d['training']=d['training'][:29]
        with self.assertRaises(ValueError): register(d)
    def test_overlap(self):
        d=design(); d['members'][0]['id']='t0'
        with self.assertRaises(ValueError): register(d)
    def test_viewed_overlap(self):
        d=design(); d['members'][0]['id']='old-test'
        with self.assertRaises(ValueError): register(d)
    def test_late_training(self):
        d=design(); d['training'][0]['received_at']=t(50)
        with self.assertRaises(ValueError): register(d)
    def test_retro_registry(self):
        d=design(); d['members'][0]['kickoff']=t(50)
        with self.assertRaises(ValueError): register(d)
    def test_late_forecast(self):
        e=events()[0]; e['at']=t(51,12)
        with self.assertRaises(ValueError): append(self.j,[e])
    def test_duplicate(self):
        e=events()[0]
        with self.assertRaises(ValueError): append(self.j,[e,e])
    def test_bad_vector(self):
        e=events()[0]; e['p']=[.4,.2,.5]
        with self.assertRaises(ValueError): append(self.j,[e])
    def test_early_result(self):
        e=dict(kind='RESULT',id='h0',at=t(51,13),finished_at=t(51,13),outcome='DRAW')
        with self.assertRaises(ValueError): append(self.j,[e])
    def test_no_interim(self): self.assertIsNone(evaluate(append(self.j,events()[:20]))['metrics'])
    def test_candidate(self): self.assertEqual(self.report['status'],'SYNTHETIC_REVIEW_CANDIDATE'); self.assertFalse(self.report['model_update_permitted'])
    def test_reject_bad(self): self.assertEqual(evaluate(append(self.j,events(wrong=True)))['status'],'NO_IMPROVEMENT')
    def test_hash_tamper(self):
        j=copy.deepcopy(self.full); j['events'][0]['payload']['p']=[.3,.3,.4]
        with self.assertRaises(ValueError): replay(j)
    def test_plan_tamper(self):
        j=copy.deepcopy(self.j); j['plan']['offset']=0
        with self.assertRaises(ValueError): replay(j)
    def test_truncation_external_head(self):
        j=copy.deepcopy(self.full); j['events'].pop()
        with self.assertRaises(ValueError): replay(j,expected_head=self.report['journal_head'])
    def test_missing(self):
        es=events(); es.pop(0); r=evaluate(append(self.j,es)); self.assertIn('MISSING_FORECASTS',r['gates']); self.assertIsNone(r['metrics'])
    def test_deterministic(self): self.assertEqual(evaluate(self.full),self.report)
    def test_input_unchanged(self): self.assertEqual(self.j['events'],[])
    def test_fit_independent_of_holdout(self):
        d=design(); d['members'][0]['id']='other'; self.assertEqual(register(d)['plan']['offset'],self.j['plan']['offset'])
if __name__=='__main__': unittest.main()
