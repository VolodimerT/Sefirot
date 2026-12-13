"""Archived real data replay, not a live/dated Android experiment."""
import json
from pathlib import Path
import tempfile
from datetime import timedelta
from contextlib import closing
from concurrent.futures import ThreadPoolExecutor
import sqlite3
import subprocess
import sys
from time import monotonic
import unittest
from unittest.mock import patch
import android_bridge
import android_intelligence as intel
from research.genesis import forward as f, openliga_bridge as ol

HERE=Path(__file__).resolve().parent
CAPTURE=HERE/'test_data'/'bl1-2026-round13-2026-12-13-111809Z.json'


def install_snapshot(data, raw, observed, season=2026, day=13):
    receipt=dict(sha256=f.sha(raw), byte_length=len(raw), url=ol.url(season,day),http_status=200,
                 retrieved_started_utc=f.z(observed-timedelta(seconds=5)),retrieved_completed_utc=f.z(observed))
    folder,pointer,_=ol.paths(data/'openliga-cache',season,day)
    serialized=ol.json_bytes(receipt); rid=f.sha(serialized)
    ol.save(folder/'receipts'/(rid+'.json'),serialized)
    ol.save(folder/'bodies'/(receipt['sha256']+'.json'),raw)
    ol.save(pointer,ol.json_bytes({'receipt':rid}),overwrite=True)
    return dict(status='CAPTURED',season=season,matchday=day,source=dict(sha256=receipt['sha256']))

class Research(unittest.TestCase):
    def test_mock_ft_no_duplicate_and_immutable_conflict(self):
        raw=CAPTURE.read_bytes()
        original_obs=f.timestamp('2026-12-13T11:18:09.600357Z')
        mock_obs=f.timestamp('2026-12-13T18:56:00Z')
        with tempfile.TemporaryDirectory() as tmp:
            data,ledger,_=android_bridge.state(tmp)
            batch=install_snapshot(data,raw,original_obs)
            before=advance(data,batch,clock=lambda:original_obs+timedelta(seconds=2))
            self.assertGreaterEqual(before['new_forecasts'],2)
            fake=json.loads(raw)
            for row in fake:
                if row['matchID'] in (83267,83266):
                    row['matchIsFinished']=True
                    row['matchResults']=[dict(resultTypeKind='After90Minutes',pointsTeam1=0,pointsTeam2=0)]
            later=install_snapshot(data,json.dumps(fake).encode(),mock_obs)
            with patch.object(f,'clock',return_value=mock_obs+timedelta(seconds=2)):
                after=advance(data,later,clock=f.clock)
                replay=advance(data,later,clock=f.clock)
                self.assertEqual(after['new_scores'],2)
                self.assertEqual(replay['new_scores'],0)
                self.assertEqual(intel.status(data)['research_stats']['scored'],2)
                self.assertFalse(ledger.exists())
                for row in fake:
                    if row['matchID']==83267:row['matchResults'][0]['pointsTeam1']=1
                changed=install_snapshot(data,json.dumps(fake).encode(),mock_obs)
                rejected=advance(data,changed,clock=f.clock)
                self.assertEqual(rejected['status'],'RESEARCH_HISTORY_CONFLICT')
                self.assertEqual(intel.status(data)['research_stats']['scored'],2)

    def test_real_archived_capture_through_bridge_restart_no_verified_touch(self):
        raw=CAPTURE.read_bytes()
        source_sha='dc39f595b1499ed4fca9a1742d4cd969ab86ba2598cf96417745c3745a75151e'
        self.assertEqual(f.sha(raw),source_sha)
        observed=f.timestamp('2026-12-13T11:18:09.600357Z')
        now=observed+timedelta(seconds=2)
        with tempfile.TemporaryDirectory() as tmp:
            data,ledger,inbox=android_bridge.state(tmp)
            receipt=dict(sha256=f.sha(raw), byte_length=len(raw), url=ol.url(2026,13),http_status=200,
                         retrieved_started_utc=f.z(observed-timedelta(seconds=5)),retrieved_completed_utc=f.z(observed))
            folder,pointer,_=ol.paths(data/'openliga-cache',2026,13)
            serialized=ol.json_bytes(receipt); rid=f.sha(serialized)
            ol.save(folder/'receipts'/(rid+'.json'),serialized)
            ol.save(folder/'bodies'/(receipt['sha256']+'.json'),raw)
            ol.save(pointer,ol.json_bytes({'receipt':rid}))
            android_bridge.android_openliga.watch(data,2026,13)
            batch=dict(status='CAPTURED',season=2026,matchday=13,source=dict(sha256=source_sha))
            with patch.object(android_bridge.android_openliga,'sync',return_value=batch.copy()), patch.object(intel,'advance',side_effect=lambda d,o:advance(d,o,clock=lambda:now)):
                result=json.loads(android_bridge.dispatch(tmp,'{"action":"provider_sync"}'))['research']
                second=json.loads(android_bridge.dispatch(tmp,'{"action":"provider_sync"}'))['research']
            self.assertGreaterEqual(result['new_forecasts'],2)
            self.assertEqual(second['new_forecasts'],0)
            status=json.loads(android_bridge.dispatch(tmp,'{"action":"autopilot_status"}'))
            self.assertEqual(status['research']['recorded'],result['new_forecasts'])
            self.assertEqual(status['status'],'SECOND_SOURCE_REQUIRED')
            self.assertFalse(ledger.exists())
            self.assertEqual(list(inbox.iterdir()),[])
            for record in status['research']['recent']:
                self.assertEqual(record['intelligence']['tactical']['status'],'ABSTAIN')
                self.assertEqual(record['intelligence']['simulator']['status'],'SCENARIO_ONLY')
                self.assertFalse(record['model_update_permitted'])
            too_late=observed+timedelta(hours=13)
            self.assertEqual(advance(data,batch,clock=lambda:too_late)['status'],'RESEARCH_STALE_CAPTURE')

    def test_cooldown_crash_resume_no_http_and_disabled_refusal(self):
        obs=f.timestamp('2026-12-13T11:18:09.600357Z')
        now=obs+timedelta(seconds=2)
        with tempfile.TemporaryDirectory() as tmp, patch.object(f,'clock',return_value=now):
            data,ledger,_=android_bridge.state(tmp)
            provider=android_bridge.android_openliga
            provider.watch(data,2026,13)
            install_snapshot(data,CAPTURE.read_bytes(),obs)
            _,_,attempt=ol.paths(data/'openliga-cache',2026,13)
            started=f.z(obs-timedelta(seconds=5))
            ol.save(attempt,ol.json_bytes(dict(status='ATTEMPT_PENDING',attempted_utc=started,
                    next_attempt_utc=f.z(obs+timedelta(minutes=5)))))
            rate=dict(failures=0,last_attempt_utc=started,next_attempt_utc=f.z(obs+timedelta(hours=6)),
                      reason=provider.RESERVED)
            ol.save(data/'openliga-rate.json',ol.json_bytes(rate))
            def no_http(*args): self.fail('unexpected HTTP during cooldown')
            sync=provider.sync
            with patch.object(provider,'sync',side_effect=lambda d:sync(d,transport=no_http)),                  patch.object(intel,'advance',side_effect=lambda d,o:advance(d,o,clock=lambda:now)):
                first=json.loads(android_bridge.dispatch(tmp,'{"action":"provider_sync"}'))
                self.assertEqual(first['status'],'WAIT_COOLDOWN')
                self.assertGreaterEqual(first['research']['new_forecasts'],2)
                second=json.loads(android_bridge.dispatch(tmp,'{"action":"provider_sync"}'))
                self.assertEqual(second['research']['new_forecasts'],0)
                ol.save(data/'openliga-rate.json',ol.json_bytes(dict(rate,reason=provider.SERVER)),overwrite=True)
                self.assertEqual(json.loads(android_bridge.dispatch(tmp,'{"action":"provider_sync"}'))['research']['status'],
                                 'RESEARCH_NO_FRESH_OBSERVATION')
                provider.stop(data)
                self.assertEqual(json.loads(android_bridge.dispatch(tmp,'{"action":"provider_sync"}'))['status'],
                                 'OPENLIGA_WATCH_DISABLED')
            self.assertFalse(ledger.exists())

    def test_after_commit_witness_boundary_and_concurrency(self):
        obs=f.timestamp('2026-12-13T11:18:09.600357Z')
        pre=obs+timedelta(seconds=2)
        kick=f.timestamp('2026-12-13T14:30:00Z')
        for late in (kick,kick+timedelta(microseconds=1)):
            with tempfile.TemporaryDirectory() as tmp:
                data,_,_=android_bridge.state(tmp)
                batch=install_snapshot(data,CAPTURE.read_bytes(),obs)
                path=intel.paths(data)[1]
                owner_commit=intel.accept_committed
                def delayed_commit(db,mid,*,clock):
                    with closing(sqlite3.connect(path)) as separate:
                        self.assertTrue(separate.execute('SELECT 1 FROM seals WHERE id=?',(mid,)).fetchone())
                    return owner_commit(db,mid,clock=(lambda:late) if mid.endswith(':83267') else clock)
                with patch.object(intel,'accept_committed',side_effect=delayed_commit):
                    advance(data,batch,clock=lambda:pre)
                with closing(intel.connect(path)) as db:
                    self.assertIsNotNone(db.execute('SELECT 1 FROM rejected WHERE id LIKE "%83267"').fetchone())
                    self.assertFalse(owner_commit(db,'oldb:bl1:2026:83267',clock=lambda:pre))
                self.assertNotIn('oldb:bl1:2026:83267',
                                 [x['match']['id'] for x in intel.status(data)['recent']])
        with tempfile.TemporaryDirectory() as tmp:
            data,_,_=android_bridge.state(tmp)
            batch=install_snapshot(data,CAPTURE.read_bytes(),obs)
            with patch.object(intel,'accept_committed',side_effect=RuntimeError('simulated crash after commit')):
                with self.assertRaisesRegex(RuntimeError,'simulated crash'):
                    advance(data,batch,clock=lambda:pre)
            self.assertEqual(intel.status(data)['recorded'],0)
            path=intel.paths(data)[1]
            with closing(intel.connect(path)) as db:
                mid=db.execute('SELECT id FROM seals').fetchone()[0]
            def resume():
                with closing(sqlite3.connect(path)) as handle:
                    return intel.accept_committed(handle,mid,clock=lambda:pre+timedelta(seconds=10))
            with ThreadPoolExecutor(max_workers=2) as pool:
                self.assertEqual(sum(pool.map(lambda _:resume(),range(2))),1)
            self.assertEqual(intel.status(data)['recorded'],1)

    def test_real_second_commit_contention_at_and_after_kickoff(self):
        mid='oldb:bl1:2026:83267'
        kick=f.timestamp('2026-12-13T14:30:00Z')
        pre=kick-timedelta(microseconds=1)
        for late in (kick,kick+timedelta(microseconds=1)):
            with tempfile.TemporaryDirectory() as tmp:
                data,_,_=android_bridge.state(tmp)
                folder,path=intel.paths(data)
                folder.mkdir()
                clock=Path(tmp)/'clock'
                clock.write_text(f.z(pre))
                seal=dict(intel.base('RESEARCH_CANDIDATE'),schema=intel.PENDING_SCHEMA,
                          match=dict(id=mid,kickoff=f.z(kick)),candidate_at=f.z(pre),as_of=f.z(pre))
                seal['digest']=f.digest(seal)
                with closing(intel.connect(path)) as db:
                    with db:
                        db.execute('INSERT INTO seals VALUES(?,?,?,?,?)',
                                   (mid,f.dump(seal),f.z(kick),'81','112'))
                    code=(
                        "import sqlite3,sys,time,pathlib\n"
                        "db=sqlite3.connect(sys.argv[1]);db.execute('BEGIN')\n"
                        "assert db.execute('SELECT count(*) FROM accepted').fetchone()==(0,)\n"
                        "print('LOCKED',flush=True);time.sleep(.4)\n"
                        "pathlib.Path(sys.argv[2]).write_text(sys.argv[3]);db.commit()\n"
                    )
                    procs=[]
                    def blocker():
                        proc=subprocess.Popen([sys.executable,'-c',code,str(path),str(clock),f.z(late)],
                                              stdout=subprocess.PIPE,text=True)
                        procs.append(proc)
                        self.assertEqual(proc.stdout.readline().strip(),'LOCKED')
                        proc.stdout.close()
                        return pre
                    try:
                        start=monotonic()
                        self.assertTrue(intel.stage_acceptance(db,mid,clock=blocker))
                        self.assertGreaterEqual(monotonic()-start,.35)
                    finally:
                        for proc in procs:
                            self.assertEqual(proc.wait(timeout=5),0)
                    self.assertEqual(db.execute('SELECT count(*) FROM accepted').fetchone(),(1,))
                    self.assertEqual(intel.status(data)['recorded'],0)
                    self.assertFalse(intel.prove_accepted(db,mid,clock=lambda:f.timestamp(clock.read_text())))
                    self.assertEqual(db.execute('SELECT reason FROM rejected').fetchone(),
                                     ('ACCEPTANCE_NOT_DURABLE_BEFORE_KICKOFF',))
                    self.assertFalse(intel.prove_accepted(db,mid,clock=lambda:pre))

    def test_pre_kickoff_recovery_of_committed_provisional_acceptance(self):
        obs=f.timestamp('2026-12-13T11:18:09.600357Z')
        pre=obs+timedelta(seconds=2)
        with tempfile.TemporaryDirectory() as tmp:
            data,_,_=android_bridge.state(tmp)
            batch=install_snapshot(data,CAPTURE.read_bytes(),obs)
            with patch.object(intel,'prove_accepted',side_effect=RuntimeError('crash after second commit')):
                with self.assertRaisesRegex(RuntimeError,'crash after second commit'):
                    advance(data,batch,clock=lambda:pre)
            path=intel.paths(data)[1]
            self.assertEqual(intel.status(data)['recorded'],0)
            with closing(sqlite3.connect(Path(android_bridge.backup(tmp)))) as export:
                raw,=export.execute('SELECT body FROM genesis_research_backup_v2').fetchone()
                self.assertEqual(f.read(raw)['journal'],[])
            with closing(intel.connect(path)) as db:
                self.assertEqual(db.execute('SELECT count(*) FROM accepted').fetchone(),(1,))
            self.assertGreater(advance(data,batch,clock=lambda:pre+timedelta(seconds=5))['new_forecasts'],0)
            self.assertGreater(intel.status(data)['recorded'],0)

    def test_backup_research_memory_legacy_and_fail_closed(self):
        obs=f.timestamp('2026-12-13T11:18:09.600357Z')
        pre=obs+timedelta(seconds=2)
        with tempfile.TemporaryDirectory() as tmp, tempfile.TemporaryDirectory() as dst,              tempfile.TemporaryDirectory() as bad, tempfile.TemporaryDirectory() as legacy:
            data,ledger,_=android_bridge.state(tmp)
            batch=install_snapshot(data,CAPTURE.read_bytes(),obs)
            owner_commit=intel.accept_committed
            def keep_pending(db,mid,*,clock):
                return False if mid.endswith(':83267') else owner_commit(db,mid,clock=clock)
            with patch.object(intel,'accept_committed',side_effect=keep_pending):
                advance(data,batch,clock=lambda:pre)
            before=intel.status(data)
            self.assertGreater(before['recorded'],0)
            export=Path(android_bridge.backup(tmp))
            restored=json.loads(android_bridge.restore(dst,export))
            self.assertTrue(restored['research_restored'])
            self.assertGreater(restored['research_memory_receipts'],0)
            dst_data,_,_=android_bridge.state(dst)
            self.assertEqual(intel.status(dst_data),before)
            with closing(intel.connect(intel.paths(dst_data)[1])) as db:
                self.assertIsNone(db.execute('SELECT 1 FROM seals WHERE id LIKE "%83267"').fetchone())
            with self.assertRaises(ValueError): android_bridge.restore(dst,export)
            bad_copy=Path(bad)/'tampered.sqlite3'
            bad_copy.write_bytes(export.read_bytes())
            with closing(sqlite3.connect(bad_copy)) as handle, handle:
                raw=handle.execute('SELECT body FROM genesis_research_backup_v2').fetchone()[0]
                payload=f.read(raw)
                payload['observations'][0][-1]+=' '
                changed=f.dump(payload)
                handle.execute('UPDATE genesis_research_backup_v2 SET body=?,digest=?',(changed,f.sha(changed.encode())))
            with self.assertRaises(ValueError): android_bridge.restore(bad,bad_copy)
            bad_data,bad_ledger,_=android_bridge.state(bad)
            self.assertFalse(bad_ledger.exists())
            self.assertFalse(intel.paths(bad_data)[1].exists())
            old=Path(legacy)/'old.sqlite3'
            with closing(f.open_ledger(old)): pass
            compatible=json.loads(android_bridge.restore(legacy,old))
            self.assertEqual(compatible['research_format'],'LEGACY_BACKUP_WITHOUT_RESEARCH')

advance=intel.advance
if __name__=='__main__': unittest.main()
