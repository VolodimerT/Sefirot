import copy, unittest
from datetime import datetime,timedelta,timezone
from research.genesis import ensemble as ens, prospective_scorecard as sc
from sefirot.contracts import digest
from diagnostics import evaluate, BASELINE

def sample(holdout=30):
    rows=[]
    for split,count in [('PILOT',2),('TRAIN',30),('CALIBRATION',20),('HOLDOUT',holdout)]:
        for j in range(count):
            i=len(rows); t=datetime(2020,1,1,12,tzinfo=timezone.utc)+timedelta(days=i)
            y=j%3; p=[.25]*3; p[y]=.5; q=[.2]*3; q[y]=.6
            rows.append(dict(id=str(i),match={'league':'T','home':f'H{i}','away':f'A{i}'},synthetic=True,
                split=split,kickoff=t.isoformat(),cutoff=(t-timedelta(hours=1)).isoformat(),
                received_at=(t+timedelta(hours=3)).isoformat(),outcome=ens.OUTCOMES[y],
                vectors={m:{'p':(p if m==BASELINE else q).copy()} for m in ens.MODELS}))
    return sc.evaluate_pairs(rows,synthetic=True)

class Tests(unittest.TestCase):
    @classmethod
    def setUpClass(cls): cls.report=sample(); cls.result=evaluate(cls.report)
    def test_scope(self):
        self.assertTrue(self.result['synthetic']); self.assertFalse(self.result['promotion_allowed']); self.assertFalse(self.result['monetary_permission'])
    def test_holdout_only(self):
        self.assertEqual(self.result['holdout_n'],30); self.assertEqual(self.result['excluded_pilot_train_calibration'],52)
    def test_baseline_zero(self):
        m=self.result['models'][BASELINE]['metrics']['log_loss']; self.assertEqual(m['exploratory_95_interval'],[0.,0.])
    def test_known_delta(self):
        m=self.result['models'][ens.MODELS[1]]['metrics']['log_loss']; self.assertLess(m['exploratory_95_interval'][1],0); self.assertFalse(self.result['research_target_met'])
    def test_small_holdout(self): self.assertIsNone(evaluate(sample(28))['models'])
    def test_tampering(self):
        r=copy.deepcopy(self.report); r['per_fixture'][0]['scores'][BASELINE]['log_loss']=123
        with self.assertRaises(ValueError): evaluate(r)
    def test_rehashed_tampering(self):
        r=copy.deepcopy(self.report); r['per_fixture'][0]['scores'][BASELINE]['log_loss']=123; r.pop('report_hash'); r['report_hash']=digest(r)
        with self.assertRaises(ValueError): evaluate(r)
    def test_determinism(self): self.assertEqual(evaluate(self.report),self.result)
    def test_reliability(self):
        for model in self.result['models'].values():
            for cls in model['reliability']: self.assertEqual(sum(b['n'] for b in cls['bins']),30)
if __name__=='__main__': unittest.main()
