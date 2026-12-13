from datetime import datetime, timezone, timedelta
import json
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import patch
import android_bridge


def run(root):
    return json.loads(android_bridge.dispatch(root,'{"action":"offline_source_audit"}'))

class OfflineAuditTest(TestCase):
    def test_absent_state_creates_nothing(self):
        with TemporaryDirectory() as tmp:
            p=Path(tmp)/'must-stay-absent'
            a=run(p)
            self.assertFalse(p.exists())
            self.assertEqual(a['snapshot']['state'],'DISABLED')
            self.assertEqual(a['rate']['state'],'NO_LOCAL_RECEIPT')
            for key in ('request_made','fresh_https_verified','worker_execution_verified','verified'):
                self.assertIs(a[key],False)
            self.assertIs(a['second_source_required'],True)

    def test_clock_limit_is_informational_and_never_rewritten(self):
        with TemporaryDirectory() as t:
            base=Path(t)/'genesis';base.mkdir()
            receipt=base/'openliga-rate.json'
            receipt.write_text(json.dumps(dict(failures=1,next_attempt_utc='2026-12-14T02:08:00Z')))
            exact=receipt.read_bytes()
            when=datetime(2026,12,14,2,8,tzinfo=timezone.utc)
            with patch('research.genesis.forward.clock',return_value=when-timedelta(seconds=1)):
                self.assertEqual(run(t)['rate']['state'],'WAIT_LOCAL_FLOOR')
            with patch('research.genesis.forward.clock',return_value=when):
                self.assertEqual(run(t)['rate']['state'],'LOCAL_FLOOR_ELAPSED')
            self.assertEqual(receipt.read_bytes(),exact)
            self.assertEqual(list(base.iterdir()),[receipt])

    def test_future_and_malformed_receipts_rejected(self):
        with TemporaryDirectory() as t:
            base=Path(t)/'genesis';base.mkdir()
            bad=base/'openliga-rate.json';bad.write_text('{"failures":2,"next_attempt_utc":4}')
            when=datetime(2026,12,14,2,8,tzinfo=timezone.utc)
            with patch('research.genesis.forward.clock',return_value=when), \
                 patch('android_research_view.calendar',return_value=dict(status='CACHED_ROUND',observed_at='2026-12-14T02:09:00Z')):
                info=run(t)
            self.assertEqual(info['rate']['state'],'UNAVAILABLE')
            self.assertEqual(info['snapshot']['state'],'UNAVAILABLE')

    def test_past_kickoff_never_counted_future_and_no_id_leaks(self):
        when=datetime(2026,12,14,2,8,tzinfo=timezone.utc)
        rows=[dict(status='SCHEDULED',identity={'id':'private','kickoff':'2026-12-14T03:08:00Z'}),
              dict(status='SCHEDULED',identity={'id':'also-private','kickoff':'2026-12-14T02:08:00Z'}),
              dict(status='FINISHED_SINGLE_SOURCE',score=[4,2],identity={'id':'not-exported'})]
        with TemporaryDirectory() as t, patch('research.genesis.forward.clock',return_value=when), \
                patch('android_research_view.calendar',return_value=dict(status='STALE_ROUND',observed_at='2026-12-12T02:08:00Z',fixtures=rows)):
            info=run(t)
        self.assertEqual(info['snapshot']['scheduled_future'],1)
        self.assertEqual(info['snapshot']['finished_single_source'],1)
        self.assertEqual(info['snapshot']['state'],'STALE')
        self.assertNotIn('private',json.dumps(info))
        self.assertNotIn('score',json.dumps(info))
