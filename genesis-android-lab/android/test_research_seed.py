"""Offline manual memory import and backup; real pinned bytes, no owner/vault simulation."""
from contextlib import closing, ExitStack
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch
import json
import sqlite3
import unittest

import android_bridge as bridge
import android_intelligence as lane
from research.genesis import forward as f, team_archive

NOW=f.timestamp('2026-12-13T12:00:00Z')


def act(path, op):
    return json.loads(bridge.dispatch(path, json.dumps({'action':op})))


class TestResearchSeed(unittest.TestCase):
    def test_manual_import_receipts_no_network_no_forecasts_and_no_verified_changes(self):
        with TemporaryDirectory() as src, patch.object(f,'clock',return_value=NOW), ExitStack() as stack:
            for owner,name in [(bridge.android_openliga,'sync'),(bridge.android_openliga,'research_observation'),
                               (lane,'advance'),(lane,'forecast')]:
                stack.enter_context(patch.object(owner,name,side_effect=AssertionError('manual seed moved other lane')))
            data=Path(src)/'genesis'
            start=act(src,'research_seed')
            self.assertEqual((start['matches'],start['teams'],start['snapshots'],start['added_matches']),
                             (419,21,2,419))
            self.assertEqual(start['verified_gate'],'SECOND_SOURCE_REQUIRED')
            self.assertFalse(start['model_update_permitted'])
            self.assertEqual(set(p.name for p in data.iterdir()),{'research-intelligence'})
            self.assertEqual(set(p.name for p in lane.memory_path(data).parent.iterdir()),{'memory.sqlite3'})
            # Disk bytes and receipt times must not change on a repeat. SQL count not packaged JSON must answer.
            original=f.sha(lane.memory_path(data).read_bytes())
            with patch.object(lane,'files', side_effect=AssertionError('archive unnecessarily reloaded')):
                resent=act(src,'research_seed')
                self.assertEqual((resent['matches'],resent['added_matches']),(419,0))
                status=act(src,'autopilot_status')
                self.assertEqual(status['research_history']['matches'],419)
                self.assertEqual(status['research']['status'],'RESEARCH_NO_RUN')
                self.assertEqual(status['status'],'SECOND_SOURCE_REQUIRED')
            self.assertEqual(f.sha(lane.memory_path(data).read_bytes()),original)
            # Preserve pre-existing legacy journal and queue byte-for-byte on repeat, even if unrelated queue is not empty.
            _,vault,inbox=bridge.state(src)
            with closing(f.open_ledger(vault)) as db:
                self.assertEqual(db.execute('SELECT COUNT(*) FROM records').fetchone()[0],0)
            legacy_hash=f.sha(vault.read_bytes())
            marker=inbox/'untouched-marker'; marker.write_text('legacy queue')
            self.assertEqual(act(src,'research_seed')['added_matches'],0)
            self.assertEqual(f.sha(vault.read_bytes()),legacy_hash)
            self.assertEqual(marker.read_text(),'legacy queue')

    def test_corrupt_second_pin_does_not_partially_seed_first(self):
        with TemporaryDirectory() as src:
            data=Path(src)/'genesis'
            original=lane.files
            class Altered:
                def joinpath(self, filename):
                    if filename=='bl1-2026.json':
                        class Bad:
                            def read_bytes(self): return b'[]'
                        return Bad()
                    return original('intelligence_history').joinpath(filename)
            with patch.object(lane,'files',return_value=Altered()):
                with self.assertRaisesRegex(ValueError,'Historical snapshot pin mismatch'):
                    lane.seed_history(data,now=NOW)
            self.assertEqual(lane.history_status(data,now=NOW)['matches'],0)
            self.assertFalse(lane.paths(data)[1].exists())

    def test_seed_only_backup_restore_no_research_fake_observations(self):
        with TemporaryDirectory() as src, TemporaryDirectory() as dest, patch.object(f,'clock',return_value=NOW):
            data,legacy,_=bridge.state(src)
            dest_data,dest_vault,dest_inbox=bridge.state(dest)
            with closing(f.open_ledger(legacy)) as db:
                self.assertEqual(db.execute('SELECT COUNT(*) FROM records').fetchone()[0],0)
            legacy_hash=f.sha(legacy.read_bytes())
            self.assertEqual(act(src,'research_seed')['matches'],419)
            self.assertFalse(lane.paths(data)[1].exists())
            backup=bridge.backup(src)
            with closing(sqlite3.connect(backup)) as db:
                obj=json.loads(db.execute('SELECT body FROM genesis_research_backup_v2').fetchone()[0])
                self.assertEqual((obj['observations'],obj['journal'],len(obj['memory'])),([],[],2))
                self.assertEqual(db.execute('SELECT COUNT(*) FROM records').fetchone()[0],0)
            self.assertFalse(lane.paths(data)[1].exists())
            self.assertEqual(f.sha(legacy.read_bytes()),legacy_hash)
            result=json.loads(bridge.restore(dest,backup))
            self.assertEqual((result['status'],result['research_records'],result['research_observations'],
                              result['research_memory_receipts']),('RESTORED',0,0,2))
            self.assertEqual(act(dest,'autopilot_status')['research_history']['matches'],419)
            self.assertEqual(act(dest,'autopilot_status')['research']['recorded'],0)
            self.assertEqual(list(dest_inbox.iterdir()),[])
            with closing(f.open_ledger(dest_vault)) as db:
                self.assertEqual(db.execute('SELECT COUNT(*) FROM records').fetchone()[0],0)
            with closing(team_archive.open_db(lane.memory_path(dest_data),read_only=True)) as db:
                self.assertEqual(db.execute('SELECT COUNT(*) FROM genesis_team_archive_match').fetchone()[0],419)
                self.assertEqual(db.execute('PRAGMA quick_check').fetchone()[0],'ok')

    def test_future_pinned_observations_not_admitted(self):
        with TemporaryDirectory() as src:
            data=Path(src)/'genesis'
            first=f.timestamp('2026-12-12T17:52:52.670234Z')
            status=lane.seed_history(data,now=first)
            self.assertEqual((status['available_snapshots'],status['added_matches']),(0,0))
            self.assertFalse(data.exists())

    def test_operational_backup_into_eager_seed_merges_without_changing_existing_seed_receipts(self):
        from test_intelligence_research import install_snapshot, CAPTURE
        from datetime import timedelta
        obs=f.timestamp('2026-12-13T11:18:09.600357Z')
        pre=obs+timedelta(seconds=2)
        with TemporaryDirectory() as src, TemporaryDirectory() as target, patch.object(f,'clock',return_value=pre):
            data,_,_=bridge.state(src)
            batch=install_snapshot(data,CAPTURE.read_bytes(),obs)
            res=lane.advance(data,batch,clock=lambda:pre)
            self.assertGreater(res['new_forecasts'],0)
            archive=bridge.backup(src)
            with patch.object(f,'clock',return_value=NOW):
                self.assertEqual(act(target,'research_seed')['matches'],419)
                target_data=Path(target)/'genesis'
                def read_pins():
                    with closing(team_archive.open_db(lane.memory_path(target_data),read_only=True)) as db:
                        return {r[0]:r[1] for r in db.execute(
                              'SELECT sha,available FROM genesis_team_archive_receipt') if r[0] in {v[1] for v in lane.PINS.values()}}
                previous=read_pins()
                restored=json.loads(bridge.restore(target,archive))
                self.assertEqual(restored['research_records'],res['new_forecasts'])
                self.assertEqual(read_pins(),previous)
                self.assertEqual(lane.status(target_data),lane.status(data))
                self.assertEqual(act(target,'autopilot_status')['research_history']['matches'],420)
                with self.assertRaisesRegex(ValueError,'RESEARCH'):
                    bridge.restore(target,archive)
                self.assertEqual(lane.status(target_data),lane.status(data))

    def test_legacy_backup_with_valid_seal_restores_into_eager_seed_without_mutation(self):
        from test_bridge import D
        from datetime import datetime, timezone
        proof=lambda kind,at:dict(url="https://test.invalid/"+kind,observed_at=at,sha256="a"*64)
        draft={'synthetic':True, 'match':D['match'],
               **{key:proof(key,D['as_of']) for key in ('provider','dfl')}}
        with TemporaryDirectory() as src, TemporaryDirectory() as target:
            _,vault,_=bridge.state(src)
            with patch.object(f,'clock',return_value=datetime(2000,1,1,13,tzinfo=timezone.utc)):
                seal=bridge.dispatch(src,json.dumps({'action':'seal','sports':json.dumps(D),
                                        'schedule':json.dumps(draft)}))
                self.assertEqual(json.loads(seal)['status'],'SEALED')
            with patch.object(f,'clock',return_value=NOW):
                self.assertEqual(act(target,'research_seed')['matches'],419)
                target_data=Path(target)/'genesis'
                mem=lane.memory_path(target_data)
                prior=f.sha(mem.read_bytes())
                got=json.loads(bridge.restore(target,vault))
                self.assertEqual(got['research_format'],'LEGACY_BACKUP_WITHOUT_RESEARCH')
                self.assertEqual(act(target,'journal')['local'],act(src,'journal')['local'])
                self.assertEqual(f.sha(mem.read_bytes()),prior)
                self.assertFalse(lane.paths(target_data)[1].exists())

    def test_legacy_backup_refused_if_research_already_has_proven_records(self):
        from test_intelligence_research import install_snapshot, CAPTURE
        from datetime import timedelta
        obs=f.timestamp('2026-12-13T11:18:09.600357Z')
        pre=obs+timedelta(seconds=2)
        with TemporaryDirectory() as legacy, TemporaryDirectory() as target, patch.object(f,'clock',return_value=pre):
            old=Path(legacy)/'old.sqlite3'
            with closing(f.open_ledger(old)):
                pass
            data,ledger,_=bridge.state(target)
            batch=install_snapshot(data,CAPTURE.read_bytes(),obs)
            self.assertGreater(lane.advance(data,batch,clock=lambda:pre)['new_forecasts'],0)
            folder,cycle=lane.paths(data)
            prior=(f.sha(cycle.read_bytes()),f.sha((folder/'memory.sqlite3').read_bytes()))
            with self.assertRaisesRegex(ValueError,'RESEARCH'):
                bridge.restore(target,old)
            self.assertFalse(ledger.exists())
            self.assertEqual(prior,(f.sha(cycle.read_bytes()),f.sha((folder/'memory.sqlite3').read_bytes())))

    def test_refuses_destination_archive_with_nonbootstrap_provider_receipt_atomically(self):
        from test_intelligence_research import CAPTURE
        obs=f.timestamp('2026-12-13T11:18:09.600357Z')
        with TemporaryDirectory() as src, TemporaryDirectory() as target, patch.object(f,'clock',return_value=NOW):
            act(src,'research_seed')
            backup=bridge.backup(src)
            act(target,'research_seed')
            target_data=Path(target)/'genesis'
            mem=lane.memory_path(target_data)
            raw=CAPTURE.read_bytes()
            with closing(team_archive.open_db(mem)) as db:
                team_archive.ingest(db,[(2026,obs,f.sha(raw),raw)],NOW)
            prior=f.sha(mem.read_bytes())
            with self.assertRaisesRegex(ValueError,'Too many|Слишком много|RESEARCH'):
                bridge.restore(target,backup)
            self.assertEqual(f.sha(mem.read_bytes()),prior)
            self.assertFalse((target_data/'history.sqlite3').exists())
            self.assertFalse(lane.paths(target_data)[1].exists())
