"""Rolling app-private snapshot. Never imports into the active workspace."""
import os
import shutil
import sqlite3
import stat
from time import time as _now

from android_intelligence import paths
from android_research_backup import restore
from ledger_recovery import MAX_FILE


_NAME = 'checkpoint.sqlite3'
_STAGE = '.checkpoint-stage'
_ATTEMPT = '.checkpoint-attempt'
_PENDING = '.checkpoint-pending'
_PREVIOUS = '.checkpoint-previous'
_TRANSFER = '.checkpoint-transfer'
_DAY = 24 * 60 * 60
_RETRY = 60 * 60


def _stat_file(path):
    try:
        info = path.lstat()
    except FileNotFoundError:
        return None
    if not stat.S_ISREG(info.st_mode):
        raise OSError('Invalid checkpoint file')
    return info


def _info(path):
    try:
        return _stat_file(path)
    except OSError:
        return None


def _is_pending(data):
    return _stat_file(data / _PENDING) is not None


def readable_path(data):
    # Pending never exposes the just-renamed generation. This also works
    # before the first worker invocation after process death.
    try:
        path = data / (_PREVIOUS if _is_pending(data) else _NAME)
        return path if _info(path) else None
    except OSError:
        return None


def status(data):
    path = readable_path(data)
    info = _info(path) if path else None
    if not info:
        return {'status': 'CHECKPOINT_MISSING', 'survives_uninstall': False}
    return {'status': 'CHECKPOINT_AVAILABLE', 'survives_uninstall': False,
            'saved_at_ms': info.st_mtime_ns // 1_000_000, 'bytes': info.st_size}


def _result(data, state):
    result = status(data)
    result['available'] = result['status'] == 'CHECKPOINT_AVAILABLE'
    result['status'] = state
    return result


def _recent(info, now, interval):
    return info is not None and 0 <= now - info.st_mtime < interval


def _sync(path, *, directory=False):
    fd = os.open(path, os.O_RDONLY | (os.O_DIRECTORY if directory else 0))
    try:
        os.fsync(fd)
    finally:
        os.close(fd)


def _replace_with_copy(data, source, target):
    """Pin or restore a prior immutable file without Linux hardlink support."""
    staged = data / _TRANSFER
    staged.unlink(missing_ok=True)
    try:
        src_fd = os.open(source, os.O_RDONLY | os.O_NOFOLLOW)
        with os.fdopen(src_fd, 'rb') as original:
            info = os.fstat(original.fileno())
            if not stat.S_ISREG(info.st_mode) or not 0 < info.st_size <= MAX_FILE:
                raise OSError('Invalid prior checkpoint')
            dst_fd = os.open(staged, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600)
            with os.fdopen(dst_fd, 'wb') as copy:
                remaining = info.st_size
                while remaining:
                    chunk = original.read(min(256 * 1024, remaining))
                    if not chunk:
                        raise OSError('Incomplete prior checkpoint')
                    copy.write(chunk)
                    remaining -= len(chunk)
                if original.read(1):
                    raise OSError('Prior checkpoint changed size')
                copy.flush()
                os.utime(staged, ns=(info.st_atime_ns, info.st_mtime_ns))
                os.fsync(copy.fileno())
        os.replace(staged, target)
    finally:
        staged.unlink(missing_ok=True)


def _rollback(data):
    pending, previous, dest = data / _PENDING, data / _PREVIOUS, data / _NAME
    if not _is_pending(data):
        return
    # Keep the pin until the canonical rollback is durable and the intent
    # is removed. If rollback also fails, readers still use this pin.
    if _stat_file(previous) is not None:
        _replace_with_copy(data, previous, dest)
    else:
        dest.unlink(missing_ok=True)
    _sync(data, directory=True)
    pending.unlink()


def _publish(data, candidate):
    pending, previous, dest = data / _PENDING, data / _PREVIOUS, data / _NAME
    old = _stat_file(dest)
    # Persist removal of any old intent before recycling its previous pin.
    _sync(data, directory=True)
    previous.unlink(missing_ok=True)
    if old is not None:
        _replace_with_copy(data, dest, previous)
    fd = os.open(pending, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600)
    try:
        os.fsync(fd)
    finally:
        os.close(fd)
    _sync(data, directory=True)
    os.replace(candidate, dest)
    _sync(data, directory=True)
    # The new generation is durable. Removing the intent is the final
    # visibility step. If power loss restores the intent, recovery keeps
    # the previous copy; it never accepts a pending generation as current.
    pending.unlink()


def refresh(data, ledger, write_backup):
    """Called under the bridge lock, at most once a day; retry errors hourly."""
    now = _now()
    dest, stage, attempt = data / _NAME, data / _STAGE, data / _ATTEMPT
    try:
        _rollback(data)
        if _recent(_info(dest), now, _DAY):
            return _result(data, 'CHECKPOINT_CURRENT')
        if _recent(_info(attempt), now, _RETRY):
            return _result(data, 'CHECKPOINT_RETRY_LATER')
        fragment, cycle = paths(data)
        if not any(_info(path) for path in (ledger, cycle, fragment / 'memory.sqlite3')):
            return _result(data, 'CHECKPOINT_EMPTY')
        if attempt.is_symlink() or stage.is_symlink():
            return _result(data, 'CHECKPOINT_FAILED')
        # This private directory also bounds leftovers after process death.
        if stage.exists():
            shutil.rmtree(stage)
        fd = os.open(attempt, os.O_WRONLY | os.O_CREAT | os.O_NOFOLLOW, 0o600)
        os.close(fd)
        os.utime(attempt, (now, now))
        stage.mkdir(mode=0o700)
        try:
            candidate = stage / _NAME
            verified = stage / 'restore'
            verified.mkdir(mode=0o700)
            inbox = verified / 'inbox'
            inbox.mkdir(mode=0o700)
            write_backup(candidate, data, ledger)
            # Use the actual guarded restore against clean scratch data.
            result = restore(candidate, verified, verified / 'history.sqlite3', inbox)
            if result['status'] != 'RESTORED' or result['research_restored'] is not True:
                return _result(data, 'CHECKPOINT_FAILED')
            os.chmod(candidate, 0o600)
            os.utime(candidate, (now, now))
            _sync(candidate)
            _publish(data, candidate)
            return _result(data, 'CHECKPOINT_SAVED')
        finally:
            shutil.rmtree(stage, ignore_errors=True)
    except (OSError, ValueError, KeyError, TypeError, OverflowError, sqlite3.Error):
        try:
            _rollback(data)
        except OSError:
            pass  # The durable intent still pins the last verified copy.
        return _result(data, 'CHECKPOINT_FAILED')
