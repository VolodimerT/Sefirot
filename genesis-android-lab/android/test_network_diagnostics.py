from datetime import timedelta
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch
import unittest
import android_openliga as p

AT=p.f.timestamp('2026-12-13T14:08:00Z')
def fail(code, preconnect=False):
    def no(*args):
        raise p.NetworkFault(code,preconnect=preconnect)
    return no

class AppNetwork(unittest.TestCase):
    def test_saved_server_or_generic_pause_never_shortened(self):
        for reason,status in [(p.TRANSPORT,None),(p.SERVER,429)]:
            with self.subTest(reason=reason), TemporaryDirectory() as td:
                d=Path(td);p.watch_automatic(d); rate=d/'openliga-rate.json'
                hold='2026-12-14T02:08:00Z'
                doc={'failures':2,'next_attempt_utc':hold,'reason':reason, 'http_status':status}
                rate.write_bytes(p.bridge.json_bytes(doc)); original=rate.read_bytes()
                with patch.object(p.f,'clock',return_value=AT+timedelta(hours=9)):
                    with patch.object(p,'android_transport',side_effect=AssertionError('attempt during hold')):
                        got=p.sync(d,lambda *args: self.fail('attempt during hold'))
                    self.assertEqual(got['next_attempt_utc'],hold)
                    self.assertEqual(rate.read_bytes(),original)
    def test_preconnect_is_typed_and_bounded_but_tls_and_timeout_escalate(self):
        for code,early,hours in [('DNS',True,6),('NO_ROUTE',True,6),('DNS',False,12),
                                 ('NO_ROUTE',False,12),('TLS_HANDSHAKE',True,12),
                                 ('TLS_CERTIFICATE',False,12),('READ_TIMEOUT',False,12)]:
            with self.subTest(code=code),TemporaryDirectory() as td,patch.object(p,'randbelow',return_value=0):
                d=Path(td);p.watch_automatic(d)
                with patch.object(p.f,'clock',return_value=AT): p.sync(d,fail(code,early))
                second=AT+timedelta(hours=6,seconds=1)
                with patch.object(p.f,'clock',return_value=second):
                    got=p.sync(d,fail(code,early))
                    self.assertEqual(got['network_diagnostic'],code)
                    self.assertEqual(got['next_attempt_utc'],p.f.z(second+timedelta(hours=hours)))
                    self.assertEqual(p.sync(d,lambda *a:self.fail('no traffic'))['network_diagnostic'],code)
                    self.assertEqual(got['failure_count'],2)
    def test_matchday_failure_survives_nested_capture(self):
        with TemporaryDirectory() as td, patch.object(p.f,'clock',return_value=AT):
            d=Path(td);p.watch(d,2026,13)
            def transport(url,_):
                if '/getlastchangedate/' in url:return 200,{},b'"2026-12-13T14:00:00"'
                return fail('HEADERS_TIMEOUT')()
            got=p.sync(d,transport)
            self.assertEqual((got['status'],got['last_stage'],got['network_diagnostic']),
                             ('WAIT_TRANSPORT','matchday_snapshot','HEADERS_TIMEOUT'))
if __name__=='__main__': unittest.main()
