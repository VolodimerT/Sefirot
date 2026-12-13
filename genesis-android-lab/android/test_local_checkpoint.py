"""Exercise the app bridge and restore guards with real SQLite, without Android."""
from contextlib import closing
from datetime import datetime, timezone
import json
import os
from pathlib import Path
import sqlite3
import subprocess
import sys
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from test_bridge import D, b, f, req
import android_local_checkpoint as local


NOW = 1797187320
SEAL_TIME = datetime(2000, 1, 1, 13, tzinfo=timezone.utc)


def seal(root):
    receipts = {key: dict(url='https://test.invalid/' + key, observed_at=D['as_of'], sha256='a' * 64)
                for key in ('provider', 'dfl')}
    schedule = dict(synthetic=True, match=D['match'], **receipts)
    with patch.object(f, 'clock', return_value=SEAL_TIME):
        req(root, 'seal', sports=json.dumps(D), schedule=json.dumps(schedule))


def checkpoint(root, at):
    with patch.object(local, '_now', return_value=at):
        return req(root, 'checkpoint')


class LocalCheckpointTest(unittest.TestCase):
    def test_snapshot_is_private_and_explicit_restore_preserves_live_state(self):
        with TemporaryDirectory() as src, TemporaryDirectory() as fresh:
            self.assertEqual(checkpoint(src, NOW)['status'], 'CHECKPOINT_EMPTY')
            self.assertEqual(req(src, 'checkpoint_status')['status'], 'CHECKPOINT_MISSING')
            seal(src)
            data, ledger, inbox = b.state(src)
            live = ledger.read_bytes()
            marker = inbox / 'not-restored'
            marker.write_text('queue remains local')
            result = checkpoint(src, NOW)
            candidate = data / 'checkpoint.sqlite3'
            self.assertEqual(result['status'], 'CHECKPOINT_SAVED')
            self.assertEqual(req(src, 'checkpoint_status')['saved_at_ms'], NOW * 1000)
            self.assertFalse(result['survives_uninstall'])
            self.assertEqual(candidate.stat().st_mode & 0o777, 0o600)
            self.assertEqual(ledger.read_bytes(), live)
            self.assertEqual(marker.read_text(), 'queue remains local')
            self.assertFalse((data / 'export.sqlite3').exists())
            with closing(sqlite3.connect(candidate)) as db:
                self.assertEqual(db.execute('PRAGMA integrity_check').fetchone(), ('ok',))
            restored = json.loads(b.restore(fresh, candidate))
            self.assertEqual((restored['records'], restored['queue_restored']), (1, False))
            with self.assertRaises(ValueError):
                b.restore(src, candidate)
            self.assertEqual(ledger.read_bytes(), live)
            self.assertEqual(Path(b.backup(src)).name, 'export.sqlite3')
            self.assertEqual(req(src, 'checkpoint_status')['saved_at_ms'], NOW * 1000)

    def test_invalid_sqlite_record_cannot_replace_prior_and_errors_throttle(self):
        with TemporaryDirectory() as src, TemporaryDirectory() as fresh:
            seal(src)
            data, ledger, _ = b.state(src)
            self.assertEqual(checkpoint(src, NOW)['status'], 'CHECKPOINT_SAVED')
            candidate = data / 'checkpoint.sqlite3'
            verified = candidate.read_bytes()
            revision = ledger.read_bytes()
            with closing(sqlite3.connect(ledger)) as db, db:
                db.execute("UPDATE records SET record_digest='bad'")
            first_retry = NOW + 86400
            result = checkpoint(src, first_retry)
            self.assertEqual((result['status'], result['available']), ('CHECKPOINT_FAILED', True))
            self.assertEqual(candidate.read_bytes(), verified)
            self.assertEqual(json.loads(b.restore(fresh, candidate))['records'], 1)
            ledger.write_bytes(revision)
            self.assertEqual(checkpoint(src, first_retry + 3599)['status'], 'CHECKPOINT_RETRY_LATER')
            self.assertEqual(candidate.read_bytes(), verified)
            self.assertEqual(checkpoint(src, first_retry + 3600)['status'], 'CHECKPOINT_SAVED')

    def test_process_death_before_publish_keeps_last_copy_and_next_job_recovers(self):
        with TemporaryDirectory() as src:
            seal(src)
            data, _, _ = b.state(src)
            self.assertEqual(checkpoint(src, NOW)['status'], 'CHECKPOINT_SAVED')
            candidate = data / 'checkpoint.sqlite3'
            verified = candidate.read_bytes()
            py = Path(b.__file__).parent
            env = dict(os.environ, PYTHONDONTWRITEBYTECODE='1', PYTHONPATH=str(py))
            child = """
import android_bridge as b, android_local_checkpoint as local, json, os, sys
local._now = lambda: int(sys.argv[2])
local._sync = lambda *_args, **_kwargs: os._exit(42)
b.dispatch(sys.argv[1], json.dumps({'action': 'checkpoint'}))
"""
            at = NOW + 86400
            self.assertEqual(subprocess.run([sys.executable, '-c', child, src, str(at)],
                                            env=env, check=False).returncode, 42)
            self.assertTrue((data / '.checkpoint-stage').is_dir())
            self.assertEqual(candidate.read_bytes(), verified)
            self.assertEqual(checkpoint(src, at + 1)['status'], 'CHECKPOINT_RETRY_LATER')
            self.assertEqual(checkpoint(src, at + 3600)['status'], 'CHECKPOINT_SAVED')
            self.assertFalse((data / '.checkpoint-stage').exists())
            self.assertEqual(checkpoint(src, at + 3601)['status'], 'CHECKPOINT_CURRENT')

    def test_post_replace_sync_and_rollback_sync_failure_keep_verified_reader(self):
        with TemporaryDirectory() as root:
            seal(root)
            data, ledger, _ = b.state(root)
            dest = data / 'checkpoint.sqlite3'
            self.assertEqual(checkpoint(root, NOW)['status'], 'CHECKPOINT_SAVED')
            original = dest.read_bytes()
            # Persistently fail both publication's final directory sync and
            # rollback's. Earlier intent/pin synchronization still succeeds.
            real_sync = local._sync
            inspected = []
            def fail(path, *, directory=False):
                if directory and path == data and (dest.stat().st_mtime == NOW + 86400 or inspected):
                    inspected.append((req(root, 'checkpoint_status')['saved_at_ms'],
                                      Path(b.checkpoint_path(root)).read_bytes()))
                    raise OSError('injected directory sync failure')
                return real_sync(path, directory=directory)
            at = NOW + 86400
            with patch.object(local, '_sync', side_effect=fail):
                result = checkpoint(root, at)
            self.assertEqual((result['status'], result['available']), ('CHECKPOINT_FAILED', True))
            self.assertEqual(inspected, [(NOW * 1000, original)] * 2)
            self.assertTrue((data / '.checkpoint-pending').is_file())
            self.assertEqual(req(root, 'checkpoint_status')['saved_at_ms'], NOW * 1000)
            self.assertEqual(dest.read_bytes(), original)
            self.assertEqual(checkpoint(root, at + 1)['status'], 'CHECKPOINT_RETRY_LATER')
            self.assertFalse((data / '.checkpoint-pending').exists())
            self.assertEqual(checkpoint(root, at + 3600)['status'], 'CHECKPOINT_SAVED')

    def test_first_publication_sync_failure_is_not_available_or_current(self):
        with TemporaryDirectory() as root:
            seal(root)
            data, _, _ = b.state(root)
            dest = data / 'checkpoint.sqlite3'
            real_sync = local._sync
            fault_active = False
            def fail(path, *, directory=False):
                nonlocal fault_active
                if directory and path == data and (dest.is_file() or fault_active):
                    fault_active = True
                    self.assertEqual(req(root, 'checkpoint_status')['status'], 'CHECKPOINT_MISSING')
                    self.assertEqual(b.checkpoint_path(root), '')
                    self.assertEqual(req(root, 'restore_checkpoint')['status'], 'CHECKPOINT_MISSING')
                    raise OSError('injected first publication sync failure')
                return real_sync(path, directory=directory)
            with patch.object(local, '_sync', side_effect=fail):
                result = checkpoint(root, NOW)
            self.assertTrue(fault_active)
            self.assertEqual((result['status'], result['available']), ('CHECKPOINT_FAILED', False))
            self.assertEqual(req(root, 'checkpoint_status')['status'], 'CHECKPOINT_MISSING')
            self.assertEqual(checkpoint(root, NOW + 1)['status'], 'CHECKPOINT_RETRY_LATER')
            self.assertEqual(checkpoint(root, NOW + 3600)['status'], 'CHECKPOINT_SAVED')

    def test_process_death_after_replace_keeps_old_read_path_and_guarded_restore(self):
        with TemporaryDirectory() as root:
            seal(root)
            data, ledger, _ = b.state(root)
            dest = data / 'checkpoint.sqlite3'
            self.assertEqual(checkpoint(root, NOW)['status'], 'CHECKPOINT_SAVED')
            original = dest.read_bytes()
            with patch.object(f, 'clock', return_value=f.timestamp('2026-12-13T12:00:00Z')):
                self.assertEqual(req(root, 'research_seed')['matches'], 419)
            env = dict(os.environ, PYTHONDONTWRITEBYTECODE='1', PYTHONPATH=str(Path(b.__file__).parent))
            child = """
import android_bridge as b, android_local_checkpoint as local, json, os, sys
local._now = lambda: int(sys.argv[2])
replace = local.os.replace
def crash(src, dst):
    replace(src, dst)
    if dst.name == 'checkpoint.sqlite3' and dst.parent.name == 'genesis':
        os._exit(43)
local.os.replace = crash
b.dispatch(sys.argv[1], json.dumps({'action': 'checkpoint'}))
"""
            at = NOW + 86400
            self.assertEqual(subprocess.run([sys.executable, '-c', child, root, str(at)],
                                            env=env, check=False).returncode, 43)
            self.assertTrue((data / '.checkpoint-pending').is_file())
            self.assertNotEqual(dest.read_bytes(), original)
            self.assertEqual(Path(b.checkpoint_path(root)).read_bytes(), original)
            self.assertEqual(req(root, 'checkpoint_status')['saved_at_ms'], NOW * 1000)
            # Same live state remains nonempty; app-managed restore cannot overwrite.
            with self.assertRaises(ValueError):
                req(root, 'restore_checkpoint')
            self.assertEqual(checkpoint(root, at + 1)['status'], 'CHECKPOINT_RETRY_LATER')
            self.assertEqual(dest.read_bytes(), original)
            self.assertEqual(Path(b.checkpoint_path(root)), dest)
            self.assertEqual(checkpoint(root, at + 3600)['status'], 'CHECKPOINT_SAVED')
            self.assertNotEqual(dest.read_bytes(), original)

    def test_future_mtime_and_malformed_intent_are_never_current(self):
        with TemporaryDirectory() as root:
            seal(root)
            data, _, _ = b.state(root)
            self.assertEqual(checkpoint(root, NOW)['status'], 'CHECKPOINT_SAVED')
            pending = data / '.checkpoint-pending'
            # Only FileNotFound is treated as absence; invalid markers fail closed.
            pending.mkdir()
            self.assertEqual(b.checkpoint_path(root), '')
            self.assertEqual(req(root, 'checkpoint_status')['status'], 'CHECKPOINT_MISSING')
            self.assertEqual(checkpoint(root, NOW - 1)['status'], 'CHECKPOINT_FAILED')
            pending.rmdir()
            self.assertEqual(checkpoint(root, NOW - 1)['status'], 'CHECKPOINT_SAVED')

    def test_previous_generation_publishes_when_platform_cannot_link(self):
        with TemporaryDirectory() as root:
            seal(root)
            data, _, _ = b.state(root)
            with patch.object(local.os, 'link', side_effect=NotImplementedError('hardlinks unavailable')) as link:
                self.assertEqual(checkpoint(root, NOW)['status'], 'CHECKPOINT_SAVED')
                canonical = data / 'checkpoint.sqlite3'
                original = canonical.read_bytes()
                self.assertEqual(checkpoint(root, NOW + 86400)['status'], 'CHECKPOINT_SAVED')
                link.assert_not_called()
            previous = data / '.checkpoint-previous'
            self.assertNotEqual(canonical.stat().st_ino, previous.stat().st_ino)
            self.assertEqual(previous.stat().st_mtime_ns, NOW * 1_000_000_000)
            self.assertEqual(previous.stat().st_mode & 0o777, 0o600)
            self.assertEqual(previous.read_bytes(), original)
            self.assertFalse((data / '.checkpoint-transfer').exists())
            self.assertFalse((data / '.checkpoint-pending').exists())

    def test_previous_copy_publication_error_preserves_current_bytes(self):
        with TemporaryDirectory() as root:
            seal(root)
            data, _, _ = b.state(root)
            self.assertEqual(checkpoint(root, NOW)['status'], 'CHECKPOINT_SAVED')
            canonical = data / 'checkpoint.sqlite3'
            original = canonical.read_bytes()
            replace = local.os.replace
            def fail(src, dst):
                if dst == data / '.checkpoint-previous':
                    self.assertEqual(src.read_bytes(), original)
                    raise OSError('prior copy could not be published')
                return replace(src, dst)
            with patch.object(local.os, 'replace', side_effect=fail):
                result = checkpoint(root, NOW + 86400)
            self.assertEqual((result['status'], result['available']), ('CHECKPOINT_FAILED', True))
            self.assertEqual(canonical.read_bytes(), original)
            self.assertEqual(req(root, 'checkpoint_status')['saved_at_ms'], NOW * 1000)
            self.assertFalse((data / '.checkpoint-transfer').exists())
            self.assertFalse((data / '.checkpoint-pending').exists())

    def test_embedded_research_history_is_recoverable_from_snapshot(self):
        with TemporaryDirectory() as src, TemporaryDirectory() as fresh:
            with patch.object(f, 'clock', return_value=f.timestamp('2026-12-13T12:00:00Z')):
                self.assertEqual(req(src,'research_seed')['matches'],419)
                self.assertEqual(checkpoint(src, NOW)['status'], 'CHECKPOINT_SAVED')
                candidate = b.state(src)[0] / 'checkpoint.sqlite3'
                restored = json.loads(b.restore(fresh, candidate))
                self.assertEqual((restored['research_restored'], restored['research_memory_receipts']), (True, 2))
                self.assertEqual(req(fresh, 'autopilot_status')['research_history']['matches'], 419)


if __name__ == '__main__':
    unittest.main(verbosity=2)
