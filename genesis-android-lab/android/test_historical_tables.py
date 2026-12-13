import json
import tempfile
from pathlib import Path
import unittest

from android_bridge import dispatch
from android_historical_tables import LEAGUES, SEASONS

class HistoricalTablesTest(unittest.TestCase):
    def setUp(self):
        d=tempfile.TemporaryDirectory()
        self.addCleanup(d.cleanup)
        self.root=Path(d.name)/'must-stay-missing'

    def table(self,league,season,query=''):
        row=json.loads(dispatch(str(self.root),json.dumps(dict(action='historical_league',league=league,season=season,query=query))))
        self.assertEqual(row['status'],'HISTORICAL_LEAGUE_TABLE')
        return row

    def test_all_45_buckets(self):
        rows=[self.table(l,s) for l in LEAGUES for s in SEASONS]
        self.assertEqual(sum(r['matches'] for r in rows),15942)
        self.assertEqual(sum(r["goals"] for r in rows if r["season"] in {"2023-24","2024-25","2025-26"}),14816)
        for r in rows:
            self.assertFalse(r['live_admission'])
            self.assertFalse(r['official_standings'])
            self.assertEqual(sum(r['outcomes']),r['matches'])
            self.assertEqual(sum(t['total'][0] for t in r['teams']),2*r['matches'])
        self.assertFalse(self.root.exists())

    def test_filters_and_incomplete_bucket(self):
        b=self.table('de.1','2025-26','Bayern Munchen')['teams']
        self.assertEqual(len(b),1)
        self.assertEqual(b[0]['total'],[34,28,5,1,122,36])
        self.assertEqual(b[0]['home'],[17,14,2,1,68,19])
        self.assertEqual(b[0]['away'],[17,14,3,0,54,17])
        self.assertEqual(len(b[0]['recent']),5)
        r=self.table('it.1','2024-25')
        self.assertEqual((r['matches'],r['expected']),(370,380))
        self.assertEqual(self.table('fr.1','2023-24','no matching club')['teams'],[])

if __name__=='__main__':
    unittest.main()
