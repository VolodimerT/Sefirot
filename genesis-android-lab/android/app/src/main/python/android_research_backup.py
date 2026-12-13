"""One portable v2 export; restore verified and research into separate databases atomically."""
from contextlib import closing
from pathlib import Path
from tempfile import TemporaryDirectory
import sqlite3

import android_intelligence as lane
from ledger_recovery import empty_destination, reconnect, restore_paths, MAX_FILE
from research.genesis import forward as f, openliga_bridge as ol, team_archive

TABLE='genesis_research_backup_v2'
FORMAT='genesis-android-research-backup-v3'
MEM=('genesis_team_archive_receipt','genesis_team_archive_match')
CYCLE=('observations','seals','accepted','proven','scores')

def rows(db, query, limit):
    result=db.execute(query).fetchmany(limit+1)
    f.check(len(result)<=limit,'Слишком много записей RESEARCH для резервной копии')
    return result

def export_into(dst, data):
    folder,cycle=lane.paths(data)
    mem=folder/'memory.sqlite3'
    obj=dict(format=FORMAT,scope=lane.SCOPE,observations=[],journal=[],memory=[])
    # The bridge holds its operation lock across this export. A local seed does
    # not create cycle.sqlite3, but its authenticated archive receipts still travel.
    if cycle.is_file():
        with closing(reconnect(cycle)) as db:
            db.execute('BEGIN')
            for sha,as_at,season,day,raw in rows(db,
                  'SELECT sha,observed,season,day,raw FROM observations ORDER BY observed,sha',1024):
                obj['observations'].append([sha,as_at,season,day,raw.decode('utf-8')])
            for s,a,p,t in rows(db,'''SELECT s.body,a.body,p.body,t.body FROM seals s JOIN accepted a USING(id)
                                  JOIN proven p USING(id) LEFT JOIN scores t USING(id) ORDER BY s.id''',2000):
                lane.read_proof(p,a,s)
                obj['journal'].append([s,a,p,t])
    if mem.is_file():
        with closing(reconnect(mem)) as md:
            md.execute('BEGIN')
            obj['memory']=rows(md,'''SELECT sha,season,observed,available,parsed
                                     FROM genesis_team_archive_receipt ORDER BY available,rowid''',1024)
    raw=f.dump(obj)
    f.check(len(raw.encode())<=MAX_FILE,'Резервная копия RESEARCH больше 32 МиБ')
    with dst:
        dst.execute(f'CREATE TABLE {TABLE} (body TEXT NOT NULL,digest TEXT NOT NULL)')
        dst.execute(f'INSERT INTO {TABLE} VALUES (?,?)',(raw,f.sha(raw.encode())))

def read_bundle(src):
    with closing(reconnect(src,immutable=True)) as db:
        found=db.execute('SELECT type FROM sqlite_schema WHERE name=?',(TABLE,)).fetchone()
        if not found:
            return None
        f.check(found==('table',) and [r[1] for r in db.execute(f'PRAGMA table_info({TABLE})')]==
                ['body','digest'],'Неверный формат RESEARCH')
        entries=db.execute(f'SELECT body,digest FROM {TABLE}').fetchmany(2)
        f.check(len(entries)==1,'Нужен ровно один пакет RESEARCH')
        raw,sha=entries[0]
        f.check(type(raw) is str and f.sha(raw.encode())==sha,'Контрольная сумма RESEARCH не совпала')
        obj=f.read(raw)
        f.check(raw==f.dump(obj) and set(obj)=={'format','scope','observations','journal','memory'} and
                obj['format']==FORMAT and obj['scope']==lane.SCOPE,'Неверный формат RESEARCH')
        for key,limit in [('observations',1024),('journal',2000),('memory',1024)]:
            f.check(type(obj[key]) is list and len(obj[key])<=limit,'Неверный объём RESEARCH')
        return obj

def validate(obj, cycle, memory, *, now=None):
    right_now=f.clock() if now is None else now()
    seen={}
    seeded={sha:(s,ob,raw) for s,ob,sha,raw in lane.captures(max(lane.PINS),right_now)}
    with closing(lane.connect(cycle)) as cd, closing(team_archive.open_db(memory)) as md:
        with cd:
            for sha,stamped,season,day,text in obj['observations']:
                raw=text.encode('utf-8')
                at=f.timestamp(stamped)
                f.check(type(text) is str and 0<len(raw)<=ol.MAX_BYTES and f.z(at)==stamped and
                        at<=right_now and f.sha(raw)==sha,'Неверное наблюдение OpenLigaDB')
                found=ol.parse_matches(raw,season,day)
                ol.url(season,day)
                seen[(sha,stamped)]=(season,at,raw,found)
                cd.execute('INSERT INTO observations VALUES (?,?,?,?,?)',(sha,stamped,season,day,raw))
            for raw,witness,proof,score in obj['journal']:
                p,w,evidence=lane.read_proof(proof,witness,raw)
                f.check(raw==f.dump(p) and witness==f.dump(w) and
                        p['model']=='BASELINE_V1' and p['model_update_permitted'] is False and
                        w['model_update_permitted'] is False and evidence['model_update_permitted'] is False and
                        proof==f.dump(evidence) and f.HEX.fullmatch(p['model_report_hash']),
                        'Неверная исследовательская запись')
                m=p['match']
                prov=seen[(p['source_sha256'],p['source_observed'])]
                ident=int(m['id'].split(':')[-1]); event=prov[3][ident]
                asof, trusted=f.timestamp(p['as_of']),f.timestamp(evidence['accepted_durable_before_utc'])
                f.check(ol.match_identity(event,prov[0])==m and event['matchIsFinished'] is False and
                        not event['matchResults'] and trusted<=right_now and
                        timedelta_zero_to_12h(asof-prov[1]),'История прогноза не совпала с источником')
                # Reuse shared probability validation before storing a restored forecast.
                lane.evaluate_score(p,[0,0],trusted,p['source_sha256'])
                mid=m['id']
                cd.execute('INSERT INTO seals VALUES (?,?,?,?,?)',(mid,raw,m['kickoff'],m['home'],m['away']))
                cd.execute('INSERT INTO accepted VALUES (?,?)',(mid,witness))
                cd.execute('INSERT INTO proven VALUES (?,?)',(mid,proof))
                if score is not None:
                    scored=lane.read_verified(score)
                    result=seen[(scored['source_sha256'],scored['source_observed'])]
                    final=result[3][ident]
                    goals=ol.regulation(final,result[1])
                    f.check(goals is not None and ol.match_identity(final,result[0])==m and
                            scored==lane.evaluate_score(p,goals,result[1],scored['source_sha256']) and
                            score==f.dump(scored),'Результат RESEARCH не совпал с исходной печатью')
                    cd.execute('INSERT INTO scores VALUES (?,?)',(mid,score))
        for sha, season, observed, available, parsed in obj['memory']:
            obs,avail=f.timestamp(observed),f.timestamp(available)
            f.check(obs<=avail<=right_now and type(parsed) is int,'Неверная хронология памяти RESEARCH')
            source=seeded.get(sha) or seen.get((sha,f.z(obs)))
            f.check(source is not None and source[:2]==(season,obs),'Не найден исходник памяти RESEARCH')
            got=team_archive.ingest(md,[(season,obs,sha,source[2])],avail)['receipts'][0]
            f.check(got['status']=='RECORDED' and got['parsed']==parsed,
                    'Дубликат или несовпадение окна памяти RESEARCH')

def timedelta_zero_to_12h(dt):
    return 0<=dt.total_seconds()<=43200

def attach(sql,path,name):
    sql.execute(f'ATTACH DATABASE ? AS {name}',(str(path),))
    f.check(sql.execute(f'PRAGMA {name}.journal_mode=DELETE').fetchone()==('delete',),
            'Восстановлению нужен совместимый журнал SQLite')
    sql.execute(f'PRAGMA {name}.synchronous=EXTRA')


def permit_pristine_seed(db, checked_at, schema="mem"):
    """A launched app may already contain embedded seed only, never user history."""
    receipts=rows(db,
        f'SELECT sha,season,observed,available,parsed FROM {schema}.genesis_team_archive_receipt ORDER BY available,rowid',2)
    if not receipts:
        f.check(not db.execute(f'SELECT 1 FROM {schema}.genesis_team_archive_match LIMIT 1').fetchone(),
                'Текущая память RESEARCH не пуста')
        return
    pins={sha:(season, observed, raw) for season,observed,sha,raw
          in lane.captures(max(lane.PINS),checked_at)}
    with closing(team_archive.open_db(':memory:')) as expected:
        for sha,season,observed,available,parsed in receipts:
            obs,avail=f.timestamp(observed),f.timestamp(available)
            source=pins.get(sha)
            f.check(source and source[:2]==(season,obs) and obs<=avail<=checked_at,
                    'Текущая память RESEARCH содержит пользовательские данные')
            ingested=team_archive.ingest(expected,[(season,obs,sha,source[2])],avail)['receipts'][0]
            f.check((ingested['observed_at'],ingested['available_at'],ingested['parsed'])==
                    (observed,available,parsed),'Текущая память RESEARCH содержит иной снимок')
        old_query='SELECT id,season,kickoff,home,away,hg,ag,receipt_sha FROM '
        limit=306*len(receipts)
        actual=rows(db,old_query+f'{schema}.genesis_team_archive_match ORDER BY id',limit)
        reference=rows(expected,old_query+'genesis_team_archive_match ORDER BY id',limit)
        f.check(actual==[tuple(r) for r in reference],
                'Текущая память RESEARCH содержит иные результаты')


def merge_memories(db):
    pin_table, match_table=MEM
    f.check(not db.execute(f"""SELECT 1 FROM mem.{pin_table} o JOIN new_mem.{pin_table} n USING(sha)
                     WHERE o.season<>n.season OR o.observed<>n.observed OR o.parsed<>n.parsed LIMIT 1""").fetchone(),
            'Резервная память не совпала с локальным снимком')
    f.check(not db.execute(f"""SELECT 1 FROM mem.{match_table} o JOIN new_mem.{match_table} n USING(id)
                     WHERE o.season<>n.season OR o.kickoff<>n.kickoff OR o.home<>n.home OR
                           o.away<>n.away OR o.hg<>n.hg OR o.ag<>n.ag LIMIT 1""").fetchone(),
            'Резервная память содержит конфликтующий результат')
    # Existing embedded seed retains its actual local availability. Only
    # append missing IDs; a conflicting physical alias still triggers UNIQUE.
    for table,key in [(pin_table,'sha'),(match_table,'id')]:
        db.execute(f"""INSERT INTO mem.{table} SELECT n.* FROM new_mem.{table} n
                      WHERE NOT EXISTS(SELECT 1 FROM mem.{table} o WHERE o.{key}=n.{key})""")


def restore(src,data,ledger,inbox):
    src=Path(src).resolve(strict=True)
    f.check(src!=ledger and src.is_file() and 512<=src.stat().st_size<=MAX_FILE,
            'Неподдерживаемый размер или путь резервной копии')
    obj=read_bundle(src)
    if obj is None:
        # Legacy format does not describe RESEARCH. Do not mix it into a
        # used workspace; only a pristine embedded history may coexist.
        folder,cycle=lane.paths(data)
        memory=folder/'memory.sqlite3'
        f.check(not cycle.is_symlink() and not memory.is_symlink(),'Неверный путь RESEARCH')
        if cycle.is_file():
            with closing(reconnect(cycle)) as existing:
                for table in (*CYCLE,'rejected'):
                    f.check(not existing.execute(f'SELECT 1 FROM {table} LIMIT 1').fetchone(),
                            'Текущий журнал RESEARCH не пуст; ничего не перезаписано')
        if memory.is_file():
            with closing(reconnect(memory)) as existing:
                permit_pristine_seed(existing,f.clock(),schema='main')
        return dict(restore_paths(src,data,ledger,inbox),research_restored=False,
                    research_format='LEGACY_BACKUP_WITHOUT_RESEARCH')
    empty_destination(ledger,inbox)
    with TemporaryDirectory(prefix='.restore-bundle-',dir=data) as work:
        stage=Path(work); queue=stage/'queue'; queue.mkdir()
        verified_temp=stage/'verified.sqlite3'
        cycle_temp=stage/'cycle.sqlite3'
        mem_temp=stage/'memory.sqlite3'
        result=restore_paths(src,stage,verified_temp,queue,research_table=TABLE)
        validate(obj,cycle_temp,mem_temp)
        folder,cycle=lane.paths(data)
        folder.mkdir(mode=0o700,exist_ok=True)
        memory=folder/'memory.sqlite3'
        f.check(not cycle.is_symlink() and not memory.is_symlink(),'Неверный путь RESEARCH')
        if memory.is_file():
            with closing(reconnect(memory)) as existing:
                permit_pristine_seed(existing,f.clock(),schema='main')
        # Stage all validation first. SQLite's rollback super-journal makes the
        # following one transaction across three target DB files atomic.
        with closing(lane.connect(cycle)),closing(team_archive.open_db(memory)),              closing(f.open_ledger(ledger)) as db:
            f.check(db.execute('PRAGMA journal_mode=DELETE').fetchone()==('delete',),
                    'Восстановлению нужен совместимый журнал SQLite')
            db.execute('PRAGMA synchronous=EXTRA')
            db.execute('PRAGMA foreign_keys=ON')
            for path,name in ((cycle,'cycle'),(memory,'mem'),(cycle_temp,'new_cycle'),
                              (mem_temp,'new_mem'),(verified_temp,'new_verified')):
                attach(db,path,name)
            with db:
                db.execute('BEGIN IMMEDIATE')
                f.check(not any(inbox.iterdir()) and
                        not db.execute('SELECT 1 FROM main.records LIMIT 1').fetchone(),
                        'Текущий журнал и очередь должны быть пусты')
                artifacts=db.execute("SELECT 1 FROM main.sqlite_schema WHERE name='cycle_artifacts'").fetchone()
                f.check(not artifacts or not db.execute('SELECT 1 FROM main.cycle_artifacts LIMIT 1').fetchone(),
                        'Архив VERIFIED не пуст')
                for table in (*CYCLE,'rejected'):
                    f.check(not db.execute(f'SELECT 1 FROM cycle.{table} LIMIT 1').fetchone(),
                            'Текущий журнал RESEARCH не пуст; ничего не перезаписано')
                permit_pristine_seed(db,f.clock())
                merge_memories(db)
                db.execute('INSERT INTO main.records SELECT * FROM new_verified.records')
                if db.execute("SELECT 1 FROM new_verified.sqlite_schema WHERE name='cycle_artifacts'").fetchone():
                    db.execute('CREATE TABLE IF NOT EXISTS main.cycle_artifacts (sha TEXT PRIMARY KEY NOT NULL,raw BLOB NOT NULL)')
                    db.execute('INSERT INTO main.cycle_artifacts SELECT * FROM new_verified.cycle_artifacts')
                for table in CYCLE:
                    db.execute(f'INSERT INTO cycle.{table} SELECT * FROM new_cycle.{table}')
        return dict(result,research_restored=True,research_records=len(obj['journal']),
                    research_observations=len(obj['observations']),research_memory_receipts=len(obj['memory']))
