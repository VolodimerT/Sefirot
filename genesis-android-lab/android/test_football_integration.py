from datetime import timedelta
import json
from pathlib import Path
import unittest
from tempfile import TemporaryDirectory
from unittest.mock import patch
import android_bridge as bridge
import android_intelligence as lane
import genesis_strategic as strategy
from research.genesis import forward as f
from test_intelligence_research import CAPTURE,install_snapshot
from test_research_view import hashes

def request(root,**payload):
    return json.loads(bridge.dispatch(root,json.dumps(payload)))

class FootballIntegrationTest(unittest.TestCase):
    def test_historical_search_real_and_no_state_writes(self):
        with TemporaryDirectory() as name:
            root=Path(name)
            before=hashes(root)
            with patch.object(bridge.android_openliga,'sync',side_effect=AssertionError('no transport')):
                archive=request(root,action='football_archive')
                self.assertEqual(archive['item']['matches'],306)
                self.assertEqual(len(archive['choices']),18)
                self.assertEqual(archive['item']['event_records'],10976)
                self.assertFalse(archive['forecast_effect'])
                player=request(root,action='football_archive',kind='player',query='Müller')
                if len(player['choices'])!=1:
                    self.assertIn('14732',[r['id'] for r in player['choices']])
                    player=request(root,action='football_archive',kind='player',query='14732')
                self.assertEqual(player['item']['reported_starts'],22)
                self.assertFalse(player['current_football_data'])
                team=request(root,action='football_archive',kind='team',query='Bayern')
                self.assertEqual(team['item']['matches'],34)
                self.assertEqual(len(team['item']['changes']),2)
                coach=request(root,action='football_archive',kind='coach',query='14710')
                self.assertEqual(coach['item']['teams']['2444']['n'],25)
                self.assertIsNone(coach['item']['causal_effect_of_coach'])
                fixture=request(root,action='football_archive',kind='fixture',query='2516739')
                self.assertEqual(fixture['item']['match']['squads']['home']['team'],2444)
                self.assertGreater(fixture['item']['event_summary']['count'],0)
                self.assertIsNone(fixture['item']['formation'])
                missing=request(root,action='football_archive',kind='fixture',query='1')
                self.assertEqual(missing['item']['status'],'NOT_IN_HISTORICAL_ARCHIVE')
            self.assertEqual(before,hashes(root))
            self.assertEqual(list(root.iterdir()),[])

    def test_receipt_profiles_and_real_research_explanation_read_only(self):
        obs=f.timestamp('2026-12-13T11:18:09.600357Z')
        now=obs+timedelta(seconds=2)
        with TemporaryDirectory() as name,patch.object(f,'clock',return_value=now):
            data,ledger,inbox=bridge.state(name)
            bridge.android_openliga.watch(data,2026,13)
            batch=install_snapshot(data,CAPTURE.read_bytes(),obs)
            lane.advance(data,batch,clock=lambda:now)
            seal_state=hashes(Path(name))
            with patch.object(bridge.android_openliga,'sync',side_effect=AssertionError('no transport')):
                memo=request(name,action='research_view',section='memory')
                team=next(r for r in memo['teams'] if 'Bayern' in r['name'])
                self.assertGreater(team['contextual_form']['eligible_matches'],3)
                insights=request(name,action='research_view',section='insights')
                reports=insights['research']['recent']
                self.assertGreater(len(reports),0)
                for report in reports:
                    self.assertEqual(report['strategic']['as_of'],report['as_of'])
                    self.assertEqual(set(report['strategic']['roles']),set(strategy.ROLES))
                    self.assertEqual(report['strategic']['roles']['scout']['status'],'ABSTAIN')
                    self.assertEqual(report['strategic']['roles']['tactician']['status'],'ABSTAIN')
                    self.assertEqual(report['strategic']['status'],'RESEARCH_ONLY')
                    self.assertTrue(insights['second_source_required'])
            self.assertEqual(seal_state,hashes(Path(name)))
            self.assertFalse(ledger.exists())
            self.assertFalse(list(inbox.iterdir()))

    def test_strategy_compares_differing_leaders_but_keeps_baseline(self):
        rows=[{'model':'BASELINE_V1','outcomes':dict(HOME=.6,DRAW=.2,AWAY=.2)},
              {'model':'ELO','outcomes':dict(HOME=.25,DRAW=.15,AWAY=.6)},
              {'model':'MISSING','outcomes':None}]
        initial=json.dumps(rows)
        result=strategy.model_disagreement(rows,comparable=True)
        self.assertEqual(len(result['comparisons']),1)
        self.assertTrue(result['comparisons'][0]['leader_changed'])
        self.assertTrue(result['comparisons'][0]['material'])
        self.assertAlmostEqual(result['comparisons'][0]['total_variation'],.4)
        self.assertFalse(result['baseline_replaced'])
        self.assertEqual(strategy.model_disagreement(rows,comparable=False)['comparisons'],[])
        self.assertEqual(json.dumps(rows),initial)

if __name__=='__main__': unittest.main()
