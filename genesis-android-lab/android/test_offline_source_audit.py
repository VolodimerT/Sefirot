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

    def test_sha_valid_local_capture_with_malformed_ft_fails_closed(self):
        from hashlib import sha256
        from research.genesis import forward as f
        from test_intelligence_research import CAPTURE, install_snapshot

        observed=f.timestamp('2026-12-13T11:18:09.600357Z')
        when=observed+timedelta(seconds=2)
        cases=(('control', None), ('null_ft', [None]), ('mixed_valid_and_null_ft', 'mixed'))
        for name,replacement in cases:
            with self.subTest(name=name), TemporaryDirectory() as root, \
                    patch.object(f,'clock',return_value=when), \
                    patch('android_openliga.sync',side_effect=AssertionError('Unexpected provider sync')):
                data=Path(root)/'genesis'
                data.mkdir()
                android_bridge.android_openliga.watch(data,2026,13)
                rows=json.loads(CAPTURE.read_bytes())
                old=next(r for r in rows if r['matchID']==83269)
                if replacement=='mixed':
                    old['matchResults'].append(None)
                elif replacement is not None:
                    old['matchResults']=replacement
                install_snapshot(data,json.dumps(rows).encode(),observed)
                receipt=data/'openliga-rate.json'
                receipt.write_text(json.dumps(dict(failures=1,next_attempt_utc='2026-12-14T02:08:00Z')))
                def state():
                    return {p.relative_to(data).as_posix():sha256(p.read_bytes()).hexdigest()
                            for p in data.rglob('*') if p.is_file()}
                before=state()
                info=run(root)
                self.assertEqual(state(),before)
                self.assertEqual(info['rate'],dict(state='WAIT_LOCAL_FLOOR',not_before='2026-12-14T02:08:00Z'))
                for key in ('request_made','fresh_https_verified','worker_execution_verified','verified'):
                    self.assertIs(info[key],False)
                self.assertIs(info['second_source_required'],True)
                if name=='control':
                    self.assertEqual(info['snapshot']['state'],'RECENT_LOCAL')
                    self.assertEqual(info['snapshot']['fixtures'],9)
                    self.assertEqual(info['snapshot']['scheduled_future'],3)
                    self.assertEqual(info['snapshot']['finished_single_source'],6)
                else:
                    self.assertEqual(info['snapshot'],{'state':'UNAVAILABLE'})

    def test_saved_connect_failure_explained_without_touching_existing_floor(self):
        with TemporaryDirectory() as tmp:
            root=Path(tmp)
            data=root/'genesis'
            data.mkdir()
            floor='2026-12-15T02:23:00Z'
            at='2026-12-14T02:17:00Z'
            rate=data/'openliga-rate.json'
            rate.write_text(json.dumps(dict(failures=3,next_attempt_utc=floor,last_attempt_utc=at,
                                  reason='TRANSPORT_BACKOFF',last_stage='current_group',
                                  network_diagnostic='CONNECT_FAILED',http_status=403)))
            encoded=rate.read_bytes()
            now=datetime(2026,12,14,7,40,tzinfo=timezone.utc)
            with patch('research.genesis.forward.clock',return_value=now), \
                 patch('android_openliga.sync',side_effect=AssertionError('unexpected provider request')):
                info=run(root)
            self.assertEqual(info['rate'],dict(state='WAIT_LOCAL_FLOOR',not_before=floor,last_failure=dict(
                             failure_count=3,reason='TRANSPORT_BACKOFF',last_stage='current_group',
                             last_attempt_utc=at,elapsed_since_attempt_seconds=19380,
                             network_diagnostic='CONNECT_FAILED')))
            self.assertEqual(rate.read_bytes(),encoded)
            self.assertEqual(list(data.iterdir()),[rate])
            self.assertIs(info['request_made'],False)
            self.assertIs(info['fresh_https_verified'],False)
            self.assertIs(info['worker_execution_verified'],False)
            self.assertIs(info['verified'],False)
            self.assertIs(info['second_source_required'],True)

    def test_bad_optional_values_do_not_erase_server_floor_or_leak_text(self):
        with TemporaryDirectory() as tmp:
            data=Path(tmp)/'genesis'
            data.mkdir()
            floor='2026-12-15T02:23:00Z'
            rate=data/'openliga-rate.json'
            rate.write_text(json.dumps(dict(failures=2,next_attempt_utc=floor,reason='SERVER_BACKOFF',
                                  last_attempt_utc='not a timestamp',last_stage='arbitrary details',
                                  network_diagnostic='arbitrary details',http_status=429)))
            raw=rate.read_bytes()
            now=datetime(2026,12,14,7,40,tzinfo=timezone.utc)
            with patch('research.genesis.forward.clock',return_value=now), \
                 patch('android_openliga.sync',side_effect=AssertionError('unexpected provider request')):
                info=run(tmp)
            self.assertEqual(info['rate'],dict(state='WAIT_LOCAL_FLOOR',not_before=floor,last_failure=dict(
                             failure_count=2,reason='SERVER_BACKOFF',http_status=429)))
            self.assertNotIn('arbitrary details',json.dumps(info))
            self.assertEqual(rate.read_bytes(),raw)
