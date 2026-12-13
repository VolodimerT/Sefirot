import unittest, json, tempfile, hashlib
from pathlib import Path
from datetime import datetime, timedelta, timezone
from contextlib import closing
from research.genesis import team_archive, people
from research.genesis.forward import digest, dump
from memory2 import report

UTC=timezone.utc
NOW=datetime(2026,12,10,tzinfo=UTC)
def capture(start, count, id_start=1, season=2026):
    rows=[]
    for i in range(count):
        k=start+timedelta(days=i)
        ident=id_start+i
        home=i%2==0
        gf,ga=(0,2) if ident<=5 else (3,1)
        rows.append(dict(leagueShortcut='bl1',leagueSeason=season,matchID=ident,
                         team1={'teamId':1 if home else 2},team2={'teamId':2 if home else 1},
                         matchDateTimeUTC=k.isoformat(),matchIsFinished=True,
                         matchResults=[dict(resultTypeKind='After90Minutes',pointsTeam1=gf if home else ga,
                                            pointsTeam2=ga if home else gf)]))
    return json.dumps(rows).encode()

class Tests(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory(); self.addCleanup(self.temp.cleanup)
        self.path=Path(self.temp.name)/'archive.db'
        self.db=team_archive.open_db(self.path); self.addCleanup(self.db.close)
        self.ingest(NOW-timedelta(days=20),10,NOW-timedelta(days=9))
    def ingest(self,start,count,available,id_start=1):
        raw=capture(start,count,id_start)
        team_archive.ingest(self.db,[(2026,available-timedelta(hours=1),hashlib.sha256(raw).hexdigest(),raw)],available)
    def get(self,cutoff=NOW,**kwargs):
        return report(self.db,'1',cutoff,synthetic=True,now=NOW,**kwargs)
    def test_windows(self):
        r=self.get(); self.assertEqual(r['recent_five']['points_per_game'],3); self.assertEqual(r['previous_five']['points_per_game'],0)
        self.assertEqual(r['trend']['delta']['goal_difference_per_game'],4)
        self.assertFalse(set(r['recent_five']['fixture_ids']) & set(r['previous_five']['fixture_ids']))
    def test_venue(self):
        r=self.get(); self.assertEqual(r['home']['matches'],5); self.assertEqual(r['away']['matches'],5)
        self.assertEqual(r['overall']['goals_for'],15)
    def test_cutoff(self):
        r=self.get(NOW-timedelta(days=10)); self.assertEqual(r['overall']['matches'],0); self.assertIsNone(r['trend']['delta'])
    def test_cutoff_boundary(self):
        self.assertEqual(self.get(NOW-timedelta(days=9))['overall']['matches'],10)
    def test_future_invariance(self):
        before=self.get(NOW-timedelta(days=1)); self.ingest(NOW-timedelta(days=2),1,NOW,11)
        self.assertEqual(before,self.get(NOW-timedelta(days=1))); self.assertEqual(self.get()['overall']['matches'],11)
    def test_recency(self):
        r=self.get(half_life_days=3)['recency']; self.assertGreater(r['points_per_game'],1.5)
        self.assertTrue(1<=r['effective_matches']<=10)
    def test_future_cutoff(self):
        with self.assertRaises(ValueError): self.get(NOW+timedelta(seconds=1))
    def test_hash_repeat(self):
        a=self.get(); b=self.get(); self.assertEqual(a,b); h=a.pop('report_hash'); self.assertEqual(h,digest(a))
    def test_guardrails(self):
        r=self.get(); self.assertFalse(any(r[k] for k in ('source_rights_verified','corroborated','training_eligible','monetary_permission')))
        self.assertEqual(r['coach_context']['comparison'],'UNKNOWN')
    def test_readonly(self):
        with closing(team_archive.open_db(self.path,read_only=True)) as db:
            before=self.path.read_bytes(); self.assertEqual(report(db,'1',NOW,synthetic=True,now=NOW),self.get()); self.assertEqual(before,self.path.read_bytes())
    def test_bad_receipt(self):
        # Simulate corrupted provenance in an isolated test database.
        self.db.execute('DROP TRIGGER genesis_team_archive_r_no_update')
        self.db.execute("UPDATE genesis_team_archive_receipt SET observed='2026-01-01T00:00:00.000000Z'")
        with self.assertRaises(ValueError): self.get()
    def test_coach(self):
        with closing(people.open_db(Path(self.temp.name)/'people.db')) as db:
            def append(entity,status,when):
                row=dict(team='1',kind='COACH',entity=entity,name=entity,status=status,
                         source_url='https://example.invalid/coach',source_sha256='a'*64,
                         observed_at=when.isoformat(timespec='microseconds').replace('+00:00','Z'),synthetic=True)
                people.append(db,row,'synthetic',now=lambda:when)
            append('A','AFFILIATED',NOW-timedelta(days=30)); append('A','LEFT',NOW-timedelta(days=3)); append('B','AFFILIATED',NOW-timedelta(days=3))
            r=self.get(personnel_db=db)['coach_context']; self.assertEqual(r['comparison'],'DIFFERENT_OBSERVED_AFFILIATIONS'); self.assertIsNone(r['causal_effect'])
            append('C','AFFILIATED',NOW-timedelta(days=1)); self.assertEqual(self.get(personnel_db=db)['coach_context']['comparison'],'UNKNOWN')
    def test_unknown_team(self):
        r=report(self.db,'999',NOW,synthetic=True,now=NOW); self.assertIsNone(r['recency']['points_per_game'])
    def test_insufficient(self):
        self.ingest(NOW-timedelta(days=2),1,NOW,11)
        # separate team with zero games is also insufficient; archive filter excludes all previous rows
        r=self.get(season=2025); self.assertEqual(r['trend']['status'],'INSUFFICIENT_HISTORY')

if __name__=='__main__': unittest.main()
