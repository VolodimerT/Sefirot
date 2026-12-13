import unittest,copy,json
from pathlib import Path
from datetime import timedelta
from research.genesis import ensemble, prospective_scorecard
from research.genesis.forward import timestamp
import integration as i, adaptive
from test_simulator import fixture as old_fixture
from test_adaptive import design, events, t

def fixture():
    s=old_fixture(); m=s['match']; m.update(id='oldb:bl1:2026:999',home='1',away='2',league='bl1')
    rows=[]
    for n,r in enumerate(s['history'],1):
        r.update(id=f'oldb:bl1:2026:{n}',home='1' if r['home']=='H' else str(100+n),away='2' if r['away']=='A' else str(200+n),league='bl1')
        rows.append({**{k:r[k] for k in ('id','home','away','league','competition_profile','kickoff','finished_at','received_at')},'season':2026,'format':'REGULATION_90','source':'test','synthetic':True,'receipt_sha256':'a'*64,'home_stats':dict(shots=15,shots_on_target=6,corners=7,fouls=10,possession_pct=60),'away_stats':dict(shots=8,shots_on_target=3,corners=3,fouls=14,possession_pct=40)})
    tactical=dict(synthetic=True,source='test',rights_ref='b'*64,as_of=s['as_of'],match={**{k:m[k] for k in ('id','league','home','away','kickoff','format','competition_profile')},'season':2026},history=rows)
    return s,tactical

def cohort():
    j=adaptive.append(adaptive.register(design()),events()); plan,members,forecasts,results,head=adaptive.replay(j)
    rows=[]
    def add(mid,split,kick,cut,rec,p,outcome):
        rows.append(dict(id=mid,match=dict(league='T',home='H'+mid,away='A'+mid),synthetic=True,split=split,kickoff=kick,cutoff=cut,received_at=rec,outcome=outcome,vectors={m:dict(p=list(p)) for m in ensemble.MODELS}))
    for r in plan['design']['training']: add(r['id'],'TRAIN',r['kickoff'],r['sealed_at'],r['received_at'],r['p'],r['outcome'])
    for k in range(20): add('c'+str(k),'CALIBRATION',t(41+k//3,12),t(41+k//3,11),t(41+k//3,15),[.4,.2,.4],ensemble.OUTCOMES[k%3])
    for mid,m in members.items(): add(mid,'HOLDOUT',m['kickoff'],forecasts[mid]['at'],results[mid]['at'],forecasts[mid]['p'],results[mid]['outcome'])
    return prospective_scorecard.evaluate_pairs(rows,synthetic=True),j,head

class IntegrationTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.s,cls.t=fixture(); cls.r=i.analyze(cls.s,cls.t,draws=100); cls.sc,cls.j,cls.h=cohort(); cls.ev=i.evaluate(cls.sc,cls.j,expected_head=cls.h)
    def test_same_parent(self): self.assertEqual(self.r['simulation']['r0_report_hash'],self.r['base']['r0']['report_hash'])
    def test_memory(self): self.assertEqual([self.r['memory'][s]['overall']['matches'] for s in ('home','away')],[8,8])
    def test_tactics(self): self.assertEqual(self.r['tactical']['status'],'DESCRIPTIVE_ONLY')
    def test_repeat(self): self.assertEqual(self.r,i.analyze(self.s,self.t,draws=100))
    def test_parent_and_child_seals_detached_from_tactical_input(self):
        s,t=fixture()
        report=i.analyze(s,t,draws=100); saved=copy.deepcopy(report)
        t['match']['home']='9'
        t['history'][0]['home_stats']['shots']=20
        self.assertEqual(report,saved)
        i.sealed(report['tactical'])
        i.sealed(report)
    def test_no_tactics(self): self.assertIsNone(i.analyze(self.s,None,draws=100)['tactical'])
    def test_cutoff(self):
        t=copy.deepcopy(self.t); t['as_of']='2026-12-13T11:00:00Z'; self.assertRaises(ValueError,i.analyze,self.s,t)
    def test_wrong_match(self):
        t=copy.deepcopy(self.t); t['match']['home']='9'; self.assertRaises(ValueError,i.analyze,self.s,t)
    def test_unmatched_history(self):
        t=copy.deepcopy(self.t); t['history'][0]['id']='bad'; self.assertRaises(ValueError,i.analyze,self.s,t)
    def test_late_stats(self):
        t=copy.deepcopy(self.t); t['history'][0]['received_at']='2026-12-15T00:00:00Z'; r=i.analyze(self.s,t,draws=100); self.assertEqual(r['tactical']['home']['games'],7); self.assertEqual(r['tactical']['status'],'ABSTAIN')
    def test_real_block(self):
        s=copy.deepcopy(self.s); s['synthetic']=False; self.assertRaises(ValueError,i.analyze,s,self.t)
    def test_live_block(self):
        s=copy.deepcopy(self.s); s['as_of']=s['match']['kickoff']; self.assertRaises(ValueError,i.analyze,s,self.t)
    def test_closed_cohort(self): self.assertEqual(len(self.ev['cohort_ids']),300); self.assertEqual(self.ev['diagnostics']['holdout_n'],300); self.assertEqual(self.ev['adaptive']['paired'],300)
    def test_head(self): self.assertRaises(ValueError,i.evaluate,self.sc,self.j,expected_head='bad')
    def test_score_mismatch(self):
        sc=copy.deepcopy(self.sc); next(r for r in sc['per_fixture'] if r['split']=='HOLDOUT')['outcome']='AWAY'; self.assertRaises(ValueError,i.evaluate,sc,self.j)
    def test_tamper(self):
        sc=copy.deepcopy(self.sc); sc['status']='bad'; self.assertRaises(ValueError,i.evaluate,sc,self.j)
    def test_permissions(self):
        for r in (self.r,self.ev): self.assertFalse(r['model_update_permitted']); self.assertFalse(r['monetary_permission']); self.assertFalse(r['source_rights_verified']); i.sealed(r)
    def test_no_model_change(self): self.assertEqual(self.r['base'],i.run(self.s,mode='research'))

if __name__=='__main__': unittest.main()
