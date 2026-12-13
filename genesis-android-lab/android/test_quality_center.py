import json, math
from pathlib import Path
from tempfile import TemporaryDirectory
from datetime import timedelta
from unittest.mock import patch
import unittest

import android_bridge as bridge
import android_intelligence as lane
from genesis_quality_metrics import summarize
from paper_score_projection import project_paper
from test_intelligence_research import CAPTURE, install_snapshot
from test_research_view import hashes
from research.genesis import forward as f

def call(root):
    return json.loads(bridge.dispatch(str(root),'{"action":"quality_center"}'))

class Quality(unittest.TestCase):
    def test_exact_archive_and_blank_without_writes(self):
        with TemporaryDirectory() as temp:
            root=Path(temp)/'never-created'
            report=call(root)
            self.assertFalse(root.exists())
            self.assertEqual(report['research']['metrics']['n'],0)
            self.assertEqual(report['verified']['metrics']['n'],0)
            a=report['archive'];self.assertEqual(a['n'],1681)
            self.assertEqual([a['groups'][i][0]['n'] for i in ('de.1','en.1','es.1','fr.1','it.1')],[298,364,359,296,364])
            p,e=a['groups']['ALL'][:2];self.assertLess(e['log_loss'],p['log_loss']);self.assertLess(e['top1_accuracy'],p['top1_accuracy'])
            self.assertFalse(report['model_update_permitted'])

    def test_metric_known_value_and_tie_policy(self):
        s=summarize([([.5,.3,.2],0,'2026-01-01'),([.2,.4,.4],2,'2026-01-02')])
        self.assertEqual((s['top1_n'],s['tie_n'],s['top1_accuracy']),(1,1,1.0))
        self.assertAlmostEqual(s['brier'],(.38+.56)/2)
        self.assertAlmostEqual(s['rps'],(.145+.20)/2)
        self.assertAlmostEqual(s['log_loss'],(-math.log(.5)-math.log(.4))/2)
        self.assertIsNone(s['ece'])

    def test_local_single_source_settlement_is_rederived_not_mixed(self):
        with TemporaryDirectory() as root:
            data,ledger,inbox=bridge.state(root);raw=CAPTURE.read_bytes()
            t=f.timestamp('2026-12-13T11:18:09.600357Z')
            first=install_snapshot(data,raw,t)
            lane.advance(data,first,clock=lambda:t+timedelta(seconds=2))
            # Deliberately constructed final fixture for test; not a claim of a live cycle.
            values=json.loads(raw)
            for row in values:
                if row['matchID'] in (83267,83266):
                    row['matchIsFinished']=True
                    row['matchResults']=[dict(resultTypeKind='After90Minutes',pointsTeam1=0,pointsTeam2=0)]
            t2=f.timestamp('2026-12-13T18:56:00Z')
            final=install_snapshot(data,json.dumps(values).encode(),t2)
            with patch.object(f,'clock', return_value=t2+timedelta(seconds=2)):
                self.assertEqual(lane.advance(data,final,clock=f.clock)['new_scores'],2)
                before=hashes(Path(root))
                with patch.object(bridge.android_openliga,'sync',side_effect=AssertionError('network forbidden')):
                    s=call(root)
                self.assertEqual(hashes(Path(root)),before)
            self.assertEqual(s['research']['metrics']['n'],2)
            self.assertEqual(s['research']['metrics']['outcomes'],{'DRAW':2})
            self.assertIsNone(s['research']['metrics']['ece'])
            self.assertEqual(s['verified']['metrics']['n'],0)
            self.assertFalse(ledger.exists());self.assertFalse(list(inbox.iterdir()))
            self.assertEqual(s['archive']['n'],1681)
            # Work regression: seals and final receipt survive, but originating
            # prematch bytes are gone. Drop the test DB trigger only in our copy.
            import sqlite3
            from contextlib import closing
            with closing(sqlite3.connect(lane.paths(data)[1])) as db,db:
                db.execute('DROP TRIGGER keep_observations_d')
                db.execute('DELETE FROM observations WHERE observed=?',(f.z(t),))
            before=hashes(Path(root))
            with patch.object(f,'clock',return_value=t2+timedelta(seconds=2)):
                withheld=call(root)
            self.assertEqual(withheld['research']['status'],'LOCAL_EVIDENCE_UNAVAILABLE')
            self.assertNotIn('metrics',withheld['research'])
            self.assertEqual(withheld['archive']['n'],1681)
            self.assertEqual(before,hashes(Path(root)))

    def test_score_present_but_not_finished_is_not_a_prematch_snapshot(self):
        from copy import deepcopy
        from android_quality_center import _recheck_prematch
        from research.genesis import openliga_bridge as ol
        rows=ol.parse_matches(CAPTURE.read_bytes(),2026,13)
        original=rows[83266]; m=ol.match_identity(original,2026)
        _recheck_prematch(original,2026,m)
        forged=deepcopy(original)
        forged['matchResults']=[{'resultTypeKind':'After90Minutes','pointsTeam1':1,'pointsTeam2':3}]
        with self.assertRaises(ValueError):
            _recheck_prematch(forged,2026,m)

    def test_markets_exact_push_quarter_and_european_not_same(self):
        d=project_paper({(0,0):1.0})
        self.assertEqual(d['draw_no_bet']['HOME']['PUSH'],1)
        self.assertEqual(d['clean_sheet'],{'HOME':1.,'AWAY':1.})
        self.assertEqual(d['asian_handicap']['HOME']['1']['HALF_WIN'],1)
        self.assertEqual(d['asian_handicap']['HOME']['-1']['HALF_LOSS'],1)
        a=project_paper({(2,1):1.0})
        self.assertEqual(a['european_handicap']['-1']['DRAW'],1)
        self.assertEqual(a['asian_handicap']['HOME']['-4']['PUSH'],1)
        self.assertEqual(a['asian_handicap']['HOME']['-3']['HALF_WIN'],1)
        self.assertEqual(a['asian_handicap']['HOME']['-5']['HALF_LOSS'],1)
        mix=project_paper({(2,1):.6,(1,1):.1,(0,0):.3})
        for q,p in mix['asian_handicap']['HOME'].items():
            opp=mix['asian_handicap']['AWAY'][str(-int(q))]
            self.assertEqual(list(p.values()),list(reversed(opp.values())))
            self.assertAlmostEqual(sum(p.values()),1.)
        with self.assertRaises(ValueError):project_paper({(False,1):1.0})
        with self.assertRaises(ValueError):project_paper({(0,1):float('nan')})

if __name__=='__main__': unittest.main()
