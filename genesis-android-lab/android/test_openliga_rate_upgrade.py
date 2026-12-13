import json
from datetime import timedelta
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

import android_openliga as g


def test():
    now = g.f.timestamp('2026-12-12T22:45:00Z')
    with patch.object(g.f,'clock',return_value=now), patch.object(g,'randbelow',return_value=0):
        with TemporaryDirectory() as td:
            root=Path(td)
            g.watch(root,2026,13)
            # Already-written v0.2 phone-state isn't shortened or overwritten.
            old = dict(failures=1, next_attempt_utc='2026-12-13T10:51:34.904782Z')
            state=root/'openliga-rate.json'
            state.write_text(json.dumps(old))
            def never(*_):
                raise AssertionError('transport called during cooldown')
            ready=g.sync(root,never)
            assert ready['next_attempt_utc']==old['next_attempt_utc']
            assert ready['cooldown_reason']==g.LEGACY and json.loads(state.read_text())==old
            stage, _, deadline=g.bridge.paths(root/'openliga-cache',2026,13)
            stage.mkdir(parents=True)
            deadline.write_text(json.dumps(dict(status='WAIT_HTTP',http_status=429,
                      next_attempt_utc=g.f.z(now+timedelta(days=2)))))
            g.watch_automatic(root)
            wait=g.sync(root,never)
            assert wait['next_attempt_utc']==g.f.z(now+timedelta(days=2))
            assert wait['cooldown_reason']==g.SERVER and wait['http_status']==429
        with TemporaryDirectory() as td:
            root=Path(td);g.watch(root,2026,13)
            sent=[]
            def full_rate(url, _):
                sent.append(url)
                if 'getlastchangedate' in url:
                    return 200,{},b'"2026-12-12T22:30:00Z"'
                return 429,{'Retry-After':'Mon, 14 Dec 2026 22:45:00 GMT'},None
            fail=g.sync(root,full_rate)
            assert fail['last_stage']=='matchday_snapshot' and fail['http_status']==429
            assert fail['next_attempt_utc']==g.f.z(now+timedelta(days=2))
            assert len(sent)==2
            g.watch(root,2026,14)
            with patch.object(g.f,'clock',return_value=now+timedelta(hours=13)):
                fail_later=g.sync(root,never)
                assert fail_later['cooldown_reason']==g.SERVER and fail_later['http_status']==429
                assert fail_later['next_attempt_utc']==fail['next_attempt_utc']
        with TemporaryDirectory() as td:
            root=Path(td);g.watch(root,2026,13)
            def offline(*_):
                raise OSError('fixture-network-fail')
            first=g.sync(root,offline)
            assert first['cooldown_reason']==g.TRANSPORT
            assert first['next_attempt_utc']==g.f.z(now+timedelta(hours=6))
            assert g.sync(root,never)['cooldown_reason']==g.TRANSPORT
            with patch.object(g.f,'clock',return_value=now+timedelta(hours=6, seconds=1)):
                second=g.sync(root,offline)
                assert second['next_attempt_utc']==g.f.z(g.f.clock()+timedelta(hours=12))
            assert not (root/'history.sqlite3').exists()
    print('PASS preserved legacy deadline; legacy full-body hold overrides league retries; HTTP-date full-body retry survives mode change; first transport 6h, repeat 12h, no ledger writes')
if __name__=='__main__': test()
