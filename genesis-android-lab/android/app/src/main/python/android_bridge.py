"""App-private offline adapter. No HTTP listener, network or shell."""
import json
import os
import sqlite3
from contextlib import closing
from pathlib import Path
from tempfile import NamedTemporaryFile
from threading import RLock
from research.genesis import forward as f, dashboard, worker
import android_openliga

_LOCK = RLock()
_LIMIT = 750_000

def state(root):
    data = Path(root).resolve() / 'genesis'
    data.mkdir(mode=0o700, exist_ok=True)
    inbox = data / 'inbox'
    inbox.mkdir(mode=0o700, exist_ok=True)
    return data, data / 'history.sqlite3', inbox

def poll(root):
    with _LOCK:
        data, ledger, inbox = state(root)
        receipt = worker.run(inbox, ledger, data / 'worker-status.json', 60, False, 100,
                             stop=__import__('threading').Event(), once=True)
        return f.dump(receipt)

def dispatch(root, raw):
    if not isinstance(raw, str) or len(raw.encode('utf-8')) > _LIMIT:
        raise ValueError('Превышен предел запроса')
    payload = f.read(raw)
    with _LOCK:
        op = payload['action']
        if op == 'offline_source_audit':
            from android_offline_source_audit import audit
            return f.dump(audit(Path(root).resolve() / 'genesis'))
        if op == 'research_seed':
            from android_intelligence import seed_history
            return f.dump(seed_history(Path(root).resolve() / 'genesis'))
        if op == 'football_archive':
            from android_football_archive import lookup
            return f.dump(lookup(payload.get('kind','overview'),payload.get('query','')))
        if op == 'history_catalog':
            from android_history_catalog import snapshot
            return f.dump(snapshot())
        if op == 'historical_league':
            from android_historical_tables import table
            return f.dump(table(payload['league'],payload['season'],payload.get('query','')))
        if op in ('match_center_index','match_center'):
            from android_match_center import index, detail
            data = Path(root).resolve() / 'genesis'
            return f.dump(index(data,payload) if op == 'match_center_index' else detail(data,payload['id']))
        if op == 'quality_center':
            from android_quality_center import quality
            return f.dump(quality(Path(root).resolve() / 'genesis'))
        data, ledger, inbox = state(root)
        if op in ('checkpoint', 'checkpoint_status'):
            import android_local_checkpoint as saved
            result = saved.refresh(data, ledger, _write_backup) if op == 'checkpoint' else saved.status(data)
            return f.dump(result)
        if op == 'restore_checkpoint':
            from android_local_checkpoint import readable_path
            from android_research_backup import restore as restore_bundle
            source = readable_path(data)
            if source is None:
                return f.dump({'status': 'CHECKPOINT_MISSING'})
            return f.dump(restore_bundle(source, data, ledger, inbox))
        if op == 'research_view':
            from android_research_view import view
            return f.dump(view(data,ledger,payload['section']))
        if op == 'autopilot_status':
            from android_autopilot import status
            from android_intelligence import history_status, status as research_status
            return f.dump(dict(status(data, inbox), research=research_status(data),
                               research_history=history_status(data)))
        if op == 'compare_models':
            import android_models
            src = f.read(dashboard.input_bytes(payload, 'sports'))
            items = payload.get('artifacts', [])
            f.check(isinstance(items, list) and len(items) <= 2, 'Неверные frozen fit файлы')
            return f.dump(android_models.compare(src, artifacts=[f.read(raw) for raw in items],
                                                 season=payload.get('season')))
        if op == 'journal':
            return f.dump({'local': dashboard.local_records(ledger),
                           'worker': dashboard.worker_status(data / 'worker-status.json')})
        if op == 'provider_watch':
            if payload.get('automatic') is True:
                if 'season' in payload or 'matchday' in payload:
                    raise ValueError('Automatic selection cannot accept a manual matchday')
                return f.dump(android_openliga.watch_automatic(data))
            return f.dump(android_openliga.watch(data, payload['season'], payload['matchday']))
        if op == 'provider_stop':
            return f.dump(android_openliga.stop(data))
        if op == 'provider_sync':
            from android_intelligence import advance, base
            observed=android_openliga.sync(data)
            try:
                eligible=android_openliga.research_observation(data, observed)
                observed['research']=advance(data, eligible) if eligible else base('RESEARCH_NO_FRESH_OBSERVATION')
            except (OSError, ValueError, KeyError, TypeError, OverflowError, sqlite3.Error):
                observed['research']=base('RESEARCH_UNAVAILABLE')
            # Late completion and the current-round lane are independent: a failed
            # or absent current snapshot cannot block scoring valid older evidence.
            try:
                from android_late_ft import settle_cached
                active=android_openliga.config(data)
                current=android_openliga.auto_cached(data) if active and active.get('automatic') is True else None
                if current:
                    count=settle_cached(data,(current['season'],current['matchday']))
                    if count:
                        observed['research']['late_scores']=count
                        observed['research']['new_scores']=observed['research'].get('new_scores',0)+count
                        observed['research']['current_research_status']=observed['research']['status']
                        observed['research']['status']='RESEARCH_PROCESSED'
            except (OSError,ValueError,KeyError,TypeError,OverflowError,sqlite3.Error):
                observed['settlement_status']='RESEARCH_SETTLEMENT_UNAVAILABLE'
            return f.dump(observed)
        if op == 'intelligence_lab':
            from android_intelligence import lab
            return f.dump(lab(payload))
        if op == 'poll':
            return poll(root)
        if op == 'queue':
            sports = dashboard.input_bytes(payload, 'sports')
            schedule = dashboard.input_bytes(payload, 'schedule')
            match, synthetic, kickoff, cutoff = f.identity(f.read(sports))
            f.check(not synthetic, 'Синтетика запрещена в рабочей очереди')
            f.schedule_check(f.read(schedule), match, synthetic, cutoff)
            job = inbox / f.sha(match['id'].encode())
            job.mkdir(mode=0o700, exist_ok=True)
            # Never replace sealed inputs. Retry of identical content is safe.
            for name, body in [('sports.json', sports), ('schedule.json', schedule)]:
                path = job / name
                if path.exists():
                    f.check(path.read_bytes() == body, 'Вход для этой задачи уже отличается')
            for name, body in [('sports.json', sports), ('schedule.json', schedule)]:
                path = job / name
                if not path.exists():
                    with NamedTemporaryFile(dir=job, prefix='.', delete=False) as stream:
                        tmp = Path(stream.name)
                        try:
                            stream.write(body); stream.flush(); os.fsync(stream.fileno())
                            os.replace(tmp, path)
                        finally:
                            tmp.unlink(missing_ok=True)
            return f.dump({'status':'QUEUED', 'match':match['id']})
        if op == 'queue_ft':
            raw_ft = dashboard.input_bytes(payload, 'ft')
            ft = f.read(raw_ft)
            f.check(ft['synthetic'] is False, 'Синтетика запрещена в рабочей очереди')
            job = inbox / f.sha(ft['match']['id'].encode())
            f.check(job.is_dir() and (job/'sports.json').is_file() and (job/'schedule.json').is_file(), 'Нет исходной задачи')
            match, synthetic, kickoff, cutoff = f.identity(f.read((job/'sports.json').read_bytes()))
            f.check(ft['match']==match and f.clock()>=kickoff, 'Несовпадение матча или матч ещё не начался')
            f.check(ledger.is_file(), 'Нет предматчевой печати')
            with closing(f.open_ledger(ledger)) as db:
                row=db.execute("SELECT record_digest,record FROM records WHERE stage='seal' AND source_id=?", ('real:'+match['id'],)).fetchone()
                f.check(row is not None, 'Нет предматчевой печати')
                seal=f.read(row[1]); f.check(f.digest(seal)==row[0], 'Повреждена печать')
                f.score(f.verify_seal(seal),row[0],raw_ft,f.clock())
            path=job/'ft.json'
            if path.exists():
                f.check(path.read_bytes()==raw_ft, 'FT уже отличается')
            else:
                with NamedTemporaryFile(dir=job,prefix='.',delete=False) as stream:
                    tmp=Path(stream.name)
                    try:
                        stream.write(raw_ft);stream.flush();os.fsync(stream.fileno());os.replace(tmp,path)
                    finally: tmp.unlink(missing_ok=True)
            return f.dump({'status':'FT_QUEUED','match':match['id']})
        if op == 'seal':
            # Preserve the original seal contract and ensure cutoff is still valid at commit.
            result = f.build_seal(dashboard.input_bytes(payload,'sports'),dashboard.input_bytes(payload,'schedule'),f.clock())
            match, synthetic, kickoff, _, _ = f.verify_seal(result)
            f.check(f.clock() < kickoff, 'Матч уже начался')
            with closing(f.open_ledger(ledger)) as db:
                f.register(db,'seal',match,synthetic,result,kickoff=kickoff)
            return f.dump({'status':'SEALED','match':match['id'],'digest':f.digest(result)})
        if op not in ('run','score'):
            raise ValueError('Неизвестная операция')
        return f.dump(dashboard.action(payload, ledger))

def _write_backup(path, data, ledger):
    with closing(f.open_ledger(ledger)) as db, closing(sqlite3.connect(path)) as dest:
        db.backup(dest)
        from android_research_backup import export_into
        export_into(dest,data)
        f.check(dest.execute('PRAGMA integrity_check').fetchone() == ('ok',), 'Ошибка копии')
    from ledger_recovery import MAX_FILE
    f.check(path.stat().st_size<=MAX_FILE,'Резервная копия больше 32 МиБ')


def backup(root):
    with _LOCK:
        data, ledger, _ = state(root)
        with NamedTemporaryFile(dir=data, suffix='.sqlite3', delete=False) as stream:
            path = Path(stream.name)
        try:
            _write_backup(path, data, ledger)
            os.replace(path, data/'export.sqlite3')
        finally:
            path.unlink(missing_ok=True)
        return str(data/'export.sqlite3')


def checkpoint_path(root):
    """Engine opens this app-private generation before releasing its Java lock."""
    from android_local_checkpoint import readable_path
    with _LOCK:
        data, _, _ = state(root)
        path = readable_path(data)
        return str(path) if path is not None else ''


def restore(root, source):
    """Import only a verified journal into clean data; do not overwrite current history."""
    from android_research_backup import restore as restore_bundle
    with _LOCK:
        data, ledger, inbox = state(root)
        return f.dump(restore_bundle(source, data, ledger, inbox))
