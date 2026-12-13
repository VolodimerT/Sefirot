"""Read-only view models: real archived evidence; no live network or backdating claims."""
import hashlib
import json
from pathlib import Path
from tempfile import TemporaryDirectory
from datetime import timedelta
from unittest.mock import patch
import unittest
import android_bridge as bridge
import android_intelligence as lane
from research.genesis import forward as f
from test_intelligence_research import CAPTURE, install_snapshot


def view(root, section):
    return json.loads(bridge.dispatch(root,json.dumps(dict(action='research_view',section=section))))


def hashes(root):
    return {str(p.relative_to(root)):hashlib.sha256(p.read_bytes()).hexdigest()
            for p in root.rglob('*') if p.is_file()}


class ResearchViewTest(unittest.TestCase):
    def test_blank_and_unusable_consent_remains_honest(self):
        with TemporaryDirectory() as root:
            data,ledger,inbox=bridge.state(root)
            self.assertEqual(view(root,'matches')['calendar']['status'],'OPENLIGA_WATCH_DISABLED')
            self.assertFalse(view(root,'matches')['calendar']['consent_enabled'])
            (data/'openliga-watch.json').write_text('{"malformed":true}')
            self.assertFalse(view(root,'matches')['calendar']['consent_enabled'])
            self.assertEqual(view(root,'stats')['verified']['scored'],0)
            self.assertEqual(view(root,'memory')['teams'],[])
            self.assertFalse(ledger.exists())
            self.assertEqual(list(inbox.iterdir()),[])

    def test_history_cards_without_network_or_live_calendar(self):
        now=f.timestamp('2026-12-13T13:00:00Z')
        with TemporaryDirectory() as root,patch.object(f,'clock',return_value=now):
            data,ledger,inbox=bridge.state(root)
            with patch.object(bridge.android_openliga,'sync',side_effect=AssertionError("unexpected transport")):
                seeded=json.loads(bridge.dispatch(root,'{"action":"research_seed"}'))
                self.assertEqual((seeded['matches'],seeded['teams']),(419,21))
                before=hashes(Path(root))
                past=view(root,'matches')
                self.assertEqual(past['calendar']['fixtures'],[])
                self.assertEqual(len(past['archive']),10)
                self.assertTrue(all(row['observed_at'] for row in past['archive']))
                self.assertTrue(all(not row['match']['home_name'].startswith('Команда ') for row in past['archive']))
                self.assertEqual(view(root,'stats')['research']['recorded'],0)
                self.assertEqual(before,hashes(Path(root)))
                self.assertFalse(ledger.exists())

    def test_stale_manual_calendar_is_labelled_and_does_not_create_forecasts(self):
        now=f.timestamp('2026-12-13T11:18:09.600357Z')
        with TemporaryDirectory() as root,patch.object(f,'clock',return_value=now+timedelta(hours=48)):
            data,ledger,_=bridge.state(root)
            bridge.android_openliga.watch(data,2026,13)
            install_snapshot(data,CAPTURE.read_bytes(),now)
            result=view(root,'matches')
            self.assertEqual(result['calendar']['status'],'STALE_ROUND')
            self.assertEqual(result['calendar']['observed_at'],f.z(now))
            self.assertEqual(len(result['calendar']['fixtures']),9)
            self.assertEqual(result['research']['recorded'],0)
            self.assertFalse(ledger.exists())

    def test_archived_cards_show_named_teams_proven_seals_and_gates_read_only(self):
        obs=f.timestamp('2026-12-13T11:18:09.600357Z')
        now=obs+timedelta(seconds=2)
        raw=CAPTURE.read_bytes()
        with TemporaryDirectory() as root,patch.object(f,'clock',return_value=now):
            data,ledger,inbox=bridge.state(root)
            bridge.android_openliga.watch(data,2026,13)
            batch=install_snapshot(data,raw,obs)
            saved_prove=lane.prove_accepted
            def keep_pending(db,mid,*,clock):
                return False if mid.endswith(':83267') else saved_prove(db,mid,clock=clock)
            with patch.object(lane,'prove_accepted',side_effect=keep_pending):
                lane.advance(data,batch,clock=lambda:now)
            before=hashes(Path(root))
            with patch.object(bridge.android_openliga,'sync',side_effect=AssertionError("unexpected transport")):
                cal=view(root,'matches')['calendar']
                insights=view(root,'insights')['research']
                memory=view(root,'memory')
                stats=view(root,'stats')
            rows={m['match']['id']:m for m in cal['fixtures']}
            self.assertTrue(cal['consent_enabled'])
            self.assertEqual(cal['observed_at'],f.z(obs))
            self.assertIn("Mainz",rows['oldb:bl1:2026:83267']['match']['home_name'])
            self.assertNotIn('research',rows['oldb:bl1:2026:83267']) # provisional only
            record=rows['oldb:bl1:2026:83266']['research']
            self.assertIn("Bayern",record['match']['away_name'])
            self.assertEqual(record['recorded_at'],f.z(now))
            self.assertIsNone(record['score'])
            intelligence=record['intelligence']
            self.assertEqual(intelligence['tactical']['status'],'ABSTAIN')
            self.assertEqual(intelligence['simulator']['status'],'SCENARIO_ONLY')
            self.assertEqual(intelligence['diagnostics']['status'],'WAIT_FOR_COHORT')
            self.assertFalse(intelligence['adaptive']['model_update_permitted'])
            team=next(t for t in memory['teams'] if "Bayern" in t['name'])
            self.assertGreater(team['overall']['matches'],40)
            self.assertEqual(team['last_five']['matches'],5)
            self.assertGreater(insights['recorded'],0)
            self.assertEqual(stats['verified']['recorded'],0)
            self.assertIsNone(stats['verified']['brier'])
            self.assertTrue(stats['second_source_required'])
            self.assertFalse(ledger.exists())
            self.assertEqual(list(inbox.iterdir()),[])
            self.assertEqual(before,hashes(Path(root)))

if __name__=='__main__': unittest.main()
