"""Match Center routes: real pinned archives and isolated replay of a captured round."""
from copy import deepcopy
from datetime import timedelta
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch
import json
import unittest

import android_bridge as bridge
import android_match_center as center
import android_live_match_center as live
import android_intelligence as lane
import android_research_view as view
from research.genesis import forward as f
from test_intelligence_research import CAPTURE, install_snapshot
from test_research_view import hashes

def req(root, action, **kw):
    return json.loads(bridge.dispatch(str(root),json.dumps(dict(action=action,**kw))))

class MatchCenterTest(unittest.TestCase):
    def test_all_five_leagues_work_without_state(self):
        with TemporaryDirectory() as folder:
            root=Path(folder)/'must-not-exist'
            for league in center.LEAGUES:
                x=req(root,'match_center_index',scope='archive',league=league,season='2025-26')
                self.assertEqual(len(x['items']),45)
                self.assertEqual(x['next_offset'],45)
                m=req(root,'match_center',id=x['items'][0]['id'])
                self.assertEqual(m['provenance']['scope'],'ARCHIVE_REPLAY')
                self.assertFalse(m['verified'])
                self.assertAlmostEqual(sum(m['outcomes'].values()),1)
                self.assertTrue(all(v['date']<=m['provenance']['cutoff'] for s in ('home','away') for v in m['archive_context'][s]['recent']))
                self.assertNotEqual(x['items'][0]['id'],req(root,'match_center_index',scope='archive',league=league,season='2025-26',offset=45)['items'][0]['id'])
            self.assertFalse(root.exists())

    def test_search_and_early_abstention(self):
        with TemporaryDirectory() as root:
            x=req(root,'match_center_index',scope='archive',league='en.1',season='2025-26',query='Arsenal')
            self.assertEqual(x['total'],38)
            x=req(root,'match_center_index',scope='archive',league='en.1',season='2023-24',query='2023-08-11')
            r=req(root,'match_center',id=x['items'][0]['id'])
            self.assertIsNotNone(r['outcomes'])
            self.assertGreater(r['provenance']['history_count'],0)
            x=req(root,'match_center_index',scope='archive',league='en.1',season='2017-18',query='2017-08-11')
            r=req(root,'match_center',id=x['items'][0]['id'])
            self.assertIsNone(r['outcomes']);self.assertEqual(r['provenance']['prediction_status'],'ABSTAIN')
            self.assertEqual(r['provenance']['history_count'],0)

    def test_target_and_future_scores_do_not_affect_calculation(self):
        catalog,meta,groups=center.archive()
        target=groups['en.1','2025-26'][-2][1]
        a=center.archived_match(target)
        edits=dict(groups)
        edits['en.1','2025-26']=tuple(r[:6]+(9,8) if r[0]>a['provenance']['cutoff'] else r for r in edits['en.1','2025-26'])
        with patch.object(center,'archive',return_value=(catalog,meta,edits)):
            b=center.archived_match(target)
        self.assertNotEqual(a['archived_score'],b['archived_score'])
        self.assertEqual(a['outcomes'],b['outcomes']);self.assertEqual(a['score_model'],b['score_model'])
        self.assertEqual(a['archive_context'],b['archive_context'])

    def test_read_only_real_captured_round_and_pending_sequence(self):
        observed=f.timestamp('2026-12-13T11:18:09.600357Z');now=observed+timedelta(seconds=2)
        with TemporaryDirectory() as root, patch.object(f,'clock',return_value=now):
            data,ledger,inbox=bridge.state(root)
            bridge.android_openliga.watch(data,2026,13)
            before=hashes(Path(root))
            batch=install_snapshot(data,CAPTURE.read_bytes(),observed)
            with patch.object(bridge.android_openliga,'sync',side_effect=AssertionError('network called')):
                mid='oldb:bl1:2026:83266'
                abstain=req(root,'match_center',id=mid)
                self.assertIsNone(abstain['outcomes']);self.assertIsNone(abstain['score_model'])
                lane.advance(data,batch,clock=lambda:now)
                before=hashes(Path(root))
                actual=req(root,'match_center',id=mid)
                self.assertIn(mid,[i['id'] for i in req(root,'match_center_index',scope='live')['items']])
                j=view.research(data,view.calendar(data)['fixtures'])
                r=next(x for x in j['recent'] if x['identity']['id']==mid)
                self.assertEqual(actual['outcomes'],r['probabilities'])
                self.assertEqual(actual['provenance']['forecast_digest'],r['forecast_digest'])
                self.assertEqual(actual['strategy']['independent_corroborations'],0)
                self.assertEqual(len(actual['strategy']['roles']),12)
                self.assertIsNone(actual['score_model'])
                self.assertTrue(any('нет проверяемой сетки' in msg for msg in actual['limitations']))
                both=deepcopy(j)
                q=next(x for x in both['recent'] if x['identity']['id']==mid)
                q['intelligence']['simulator']['exact'].update(OVER_2_5=1.0,BTTS=1.0)
                self.assertGreater(q['intelligence']['simulator']['exact']['SCORELESS_FT'],0)
                changed=live.build_frozen_match(mid,view.calendar(data),both)
                self.assertIsNone(changed['score_model']);self.assertEqual(changed['outcomes'],actual['outcomes'])
                self.assertEqual(changed['strategy'],actual['strategy'])
                self.assertEqual(before,hashes(Path(root)));self.assertFalse(ledger.exists())
                self.assertEqual(list(inbox.iterdir()),[])

if __name__=='__main__': unittest.main()
