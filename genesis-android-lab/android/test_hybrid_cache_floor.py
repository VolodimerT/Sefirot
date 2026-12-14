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

if __name__ == '__main__':
    from pathlib import Path
    from tempfile import TemporaryDirectory

    with TemporaryDirectory() as folder:
        test_cache_damage_keeps_floor(Path(folder))
    print('PASS cache floor remains visible in automatic and manual modes')
