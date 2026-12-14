"""No network: damaged cached display data must not hide an active HTTP floor."""
import json
from datetime import datetime, timedelta, timezone
from unittest.mock import patch

import android_openliga as a
from android_bridge import dispatch


def test_cache_damage_keeps_floor(tmp_path):
    now = datetime(2026, 12, 14, 13, tzinfo=timezone.utc)
    data = tmp_path / 'genesis'
    data.mkdir()
    until = a.f.z(now + timedelta(hours=12))
    for automatic in (False, True):
        if automatic:
            a.watch_automatic(data)
            (data / a.AUTO_SELECTION).write_text('{')
        else:
            a.watch(data, 2026, 13)
            _, latest, _ = a.bridge.paths(data/'openliga-cache', 2026, 13)
            latest.parent.mkdir(parents=True)
            latest.write_text('{')
        rate = data/'openliga-rate.json'
        rate.write_text(json.dumps(dict(failures=1,next_attempt_utc=until,reason=a.SERVER,http_status=429)))
        original = rate.read_bytes()
        with patch.object(a.f, 'clock', return_value=now), patch.object(
                a, 'android_transport', side_effect=AssertionError("No network allowed")):
            response = json.loads(dispatch(tmp_path, '{"action":"provider_sync"}'))
        assert response['status']=='WAIT_COOLDOWN'
        assert response['cache_status']=='UNAVAILABLE'
        assert response['next_attempt_utc']==until and response['http_status']==429
        assert response['gate']==a.WAIT_GATE
        assert 'source' not in response and 'fixtures' not in response
        assert response['research']['status']!='RESEARCH_PROCESSED'
        assert rate.read_bytes()==original
        assert not (data/'history.sqlite3').exists()


def test_http_retry_saved_despite_cache_damage(tmp_path):
    now = datetime(2026, 12, 14, 13, tzinfo=timezone.utc)
    for automatic in (False, True):
        root = tmp_path / str(automatic)
        data = root / 'genesis'
        data.mkdir(parents=True)
        if automatic:
            a.watch_automatic(data)
        else:
            a.watch(data, 2026, 13)
        _, latest, _ = a.bridge.paths(data/'openliga-cache', 2026, 13)
        latest.parent.mkdir(parents=True)
        latest.write_text('{')
        rate = data/'openliga-rate.json'
        rate.write_text(json.dumps(dict(failures=1,next_attempt_utc=a.f.z(now-timedelta(hours=1)),reason=a.SERVER,http_status=429)))
        calls = []
        def transport(url, etag):
            calls.append(url)
            if url == a.CURRENT_GROUP:
                return 200, {}, b'{"groupOrderID":13,"groupID":7654}'
            return 429, {'Retry-After':'259200'}, b''
        original_sync = a.sync
        # The default transport is bound at function definition time.
        with patch.object(a.f,'clock',return_value=now) as clock, patch.object(
                a, 'sync', side_effect=lambda data: original_sync(data, transport)):
            result = json.loads(dispatch(root, '{"action":"provider_sync"}'))
            assert result['status']=='WAIT_HTTP', result
            assert result['cache_status']=='UNAVAILABLE' and result['gate']==a.WAIT_GATE
            assert 'source' not in result and 'fixtures' not in result
            deadline = a.f.z(now+timedelta(hours=72))
            assert result['next_attempt_utc']==deadline and a.rate_state(rate)['next_attempt_utc']==deadline
            original = rate.read_bytes()
            assert len(calls)==(2 if automatic else 1)
            for hours in (12, 71):
                clock.return_value = now+timedelta(hours=hours)
                retry = json.loads(dispatch(root, '{"action":"provider_sync"}'))
                assert retry['status']=='WAIT_COOLDOWN' and retry['next_attempt_utc']==deadline, retry
                assert rate.read_bytes()==original
            assert len(calls)==(2 if automatic else 1)

if __name__ == '__main__':
    from pathlib import Path
    from tempfile import TemporaryDirectory

    for test in (test_cache_damage_keeps_floor, test_http_retry_saved_despite_cache_damage):
        with TemporaryDirectory() as folder:
            test(Path(folder))
        print('PASS', test.__name__)
