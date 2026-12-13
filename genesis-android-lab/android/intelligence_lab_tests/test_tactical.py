import unittest
from copy import deepcopy
from tactical import build_report
from sefirot.contracts import digest

H='a'*64

def fixture():
    d={'synthetic':True,'source':'test','rights_ref':H,'as_of':'2026-12-13T12:00:00Z','match':{'id':'target','league':'L','season':2026,'home':'H','away':'A','kickoff':'2026-12-13T16:00:00Z','format':'REGULATION_90','competition_profile':'MEN'},'history':[]}
    for i in range(1,9):
        for side in ('H','A'):
            r={'id':f'{side}{i}','league':'L','season':2026,'home':'H' if side=='H' else f'O{i}','away':'A' if side=='A' else f'P{i}','kickoff':f'2026-11-{i:02d}T12:00:00Z','finished_at':f'2026-11-{i:02d}T14:00:00Z','received_at':f'2026-11-{i:02d}T14:05:00Z','format':'REGULATION_90','competition_profile':'MEN','source':'test','synthetic':True,'receipt_sha256':H,'home_stats':{'possession_pct':60,'shots':15,'shots_on_target':6,'corners':7,'fouls':10},'away_stats':{'possession_pct':40,'shots':8,'shots_on_target':3,'corners':3,'fouls':14}}
            d['history'].append(r)
    return d

def lineup():
    return {'match_id':'target','team':'H','source':'test','synthetic':True,'observed_at':'2026-12-13T11:00:00Z','received_at':'2026-12-13T11:01:00Z','receipt_sha256':H,'players':[f'p{i}' for i in range(11)],'formation':'4-3-3','status':'CONFIRMED_BY_SOURCE'}

class Tests(unittest.TestCase):
    def test_descriptive(self):
        r=build_report(fixture()); self.assertEqual(r['status'],'DESCRIPTIVE_ONLY'); self.assertEqual(r['comparison']['shots']['home_for_vs_away_against'],[15,15]); self.assertEqual(r['away']['metrics']['fouls']['for_mean'],14); self.assertFalse(r['monetary_permission']); self.assertFalse(r['source_rights_verified'])
    def test_hash(self):
        r=build_report(fixture()); h=r.pop('report_hash'); self.assertEqual(digest(r),h)
    def test_sealed_report_detached_from_caller(self):
        d=fixture(); d['lineups']=[lineup()]
        report=build_report(d); saved=deepcopy(report)
        d['match']['home']='other'
        d['lineups'][0]['players'][0]='changed'
        d['history'][0]['home_stats']['shots']=20
        self.assertEqual(report,saved)
        self.assertEqual(digest({k:v for k,v in report.items() if k!='report_hash'}),report['report_hash'])
    def test_order(self):
        d=fixture(); r=build_report(d); d['history'].reverse(); self.assertEqual(r,build_report(d))
    def test_late(self):
        d=fixture(); r=build_report(d); x=deepcopy(d['history'][0]); x['received_at']='2026-12-14T00:00:00Z'; d['history'].append(x); self.assertEqual(r,build_report(d))
    def test_cutoff(self):
        d=fixture(); d['as_of']=d['match']['kickoff']; self.assertRaises(ValueError,build_report,d)
    def test_duplicates(self):
        d=fixture(); d['history'].append(deepcopy(d['history'][0])); self.assertRaises(ValueError,build_report,d)
    def test_alias(self):
        d=fixture(); x=deepcopy(d['history'][0]); x['id']='different'; d['history'].append(x); self.assertRaises(ValueError,build_report,d)
    def test_missing(self):
        d=fixture(); del d['history'][0]['home_stats']['shots']; r=build_report(d); self.assertEqual(r['home']['metrics']['shots']['n'],7); self.assertIsNone(r['home']['metrics']['shots']['for_mean']); self.assertEqual(r['comparison']['shots']['status'],'ABSTAIN')
    def test_zero(self):
        d=fixture(); d['history'][0]['home_stats']['corners']=0; self.assertEqual(build_report(d)['home']['metrics']['corners']['for_mean'],49/8)
    def test_invalid_counts(self):
        d=fixture(); d['history'][0]['home_stats']['shots_on_target']=99; self.assertRaises(ValueError,build_report,d)
    def test_possession(self):
        d=fixture(); d['history'][0]['home_stats']['possession_pct']=99; self.assertRaises(ValueError,build_report,d)
    def test_mixed_source(self):
        d=fixture(); d['history'][0]['source']='other'; self.assertRaises(ValueError,build_report,d)
    def test_namespace(self):
        d=fixture(); d['history'][0]['synthetic']=False; self.assertRaises(ValueError,build_report,d)
    def test_real_admission(self):
        d=fixture(); d['synthetic']=False
        for x in d['history']: x['synthetic']=False
        self.assertRaises(ValueError,build_report,d); self.assertFalse(build_report(d,admitted_sources=['test'])['source_rights_verified'])
    def test_format_filter(self):
        d=fixture(); d['history'][0]['format']='EXTRA_TIME'; self.assertEqual(build_report(d)['home']['games'],7)
    def test_chronology(self):
        d=fixture(); d['history'][0]['finished_at']=d['history'][0]['kickoff']; self.assertRaises(ValueError,build_report,d)
    def test_lineup(self):
        d=fixture(); d['lineups']=[lineup()]; r=build_report(d); self.assertEqual(r['lineups']['home']['formation'],'4-3-3'); self.assertEqual(r['lineups']['away']['status'],'ABSTAIN')
    def test_late_lineup(self):
        d=fixture(); x=lineup(); x['received_at']='2026-12-13T13:00:00Z'; d['lineups']=[x]; self.assertEqual(build_report(d)['lineups']['home']['status'],'ABSTAIN')
    def test_lineup_conflict(self):
        d=fixture(); x=lineup(); y=deepcopy(x); y['formation']='4-4-2'; d['lineups']=[x,y]; self.assertEqual(build_report(d)['lineups']['home']['reason'],'CONFLICTING_LINEUPS')
    def test_withdrawal(self):
        d=fixture(); x=lineup(); y=deepcopy(x); y.update(status='WITHDRAWN',players=[],formation=None,observed_at='2026-12-13T11:05:00Z',received_at='2026-12-13T11:06:00Z'); d['lineups']=[x,y]; self.assertEqual(build_report(d)['lineups']['home']['reason'],'LATEST_LINEUP_NOT_CONFIRMED')
    def test_duplicate_players(self):
        d=fixture(); x=lineup(); x['players']=['p']*11; d['lineups']=[x]; self.assertRaises(ValueError,build_report,d)

if __name__=='__main__': unittest.main()
