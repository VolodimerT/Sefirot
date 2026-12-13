"""Finish proven older RESEARCH rounds without borrowing the VERIFIED lane."""
from contextlib import closing
from datetime import timedelta
import sqlite3

import android_intelligence as lane
from research.genesis import forward as f, openliga_bridge as ol


HORIZON = timedelta(days=14)
FRESH = timedelta(hours=12)
MAX_PENDING = 90


def due_rounds(data, current, now):
    """Bound by actual accepted seals; derive season/round from original raw receipts."""
    _,path=lane.paths(data)
    if not path.is_file():
        return {}
    result={}
    cache={}
    with closing(sqlite3.connect(path.resolve().as_uri()+'?mode=ro',uri=True)) as db:
        db.execute('PRAGMA query_only=ON')
        recent=db.execute('''SELECT s.body,a.body,p.body FROM seals s JOIN accepted a USING(id)
            JOIN proven p USING(id) LEFT JOIN scores t USING(id) WHERE t.id IS NULL
            AND s.kickoff>=? AND s.kickoff<=? ORDER BY s.kickoff,s.id LIMIT ?''',
            (f.z(now-HORIZON),f.z(now-timedelta(minutes=90)),MAX_PENDING)).fetchall()
        for candidate,witness,proof in recent:
            seal,_,_=lane.read_proof(proof,witness,candidate)
            m=seal['match']
            kick=f.timestamp(m['kickoff'])
            if not now-HORIZON<=kick<=now-timedelta(minutes=90):
                continue
            key=(seal['source_sha256'],seal['source_observed'])
            if key not in cache:
                row=db.execute('SELECT season,day,raw FROM observations WHERE sha=? AND observed=?',key).fetchone()
                f.check(row is not None and f.sha(row[2])==key[0],'Missing original round evidence')
                cache[key]=(row[0],row[1],ol.parse_matches(row[2],row[0],row[1]))
            season,day,original=cache[key]
            if (season,day)>=current:
                continue
            original_row=original.get(int(m['id'].split(':')[-1]))
            f.check(original_row is not None and ol.match_identity(original_row,season)==m,
                    'Original match identity mismatch')
            f.check(original_row['matchIsFinished'] is False and not original_row['matchResults'],
                    'Original observation was not prematch')
            groups={r['group'].get('groupID') for r in original.values()}
            f.check(len(groups)==1 and all(type(g) is int and g>0 for g in groups), 'Original round group mismatch')
            group=groups.pop()
            round_key=(season,day)
            old=result.setdefault(round_key,dict(group=group, matches={}))
            f.check(old['group']==group,'Inconsistent original group identity')
            old['matches'][m['id']]=(m,seal)
    return result


def choose(data, rounds, now):
    """Oldest attempt wins among older rounds, not a permanent round priority."""
    cache=data/'openliga-cache'
    slots=[]
    for pair in rounds:
        folder,_,file=ol.paths(cache,*pair)
        last=now-HORIZON
        selection=folder/'settlement-selected.json'
        if selection.is_file():
            with selection.open('rb') as stream: raw=stream.read(257)
            f.check(len(raw)<=256,'Invalid older-round selection checkpoint')
            selected=f.timestamp(f.read(raw)['at'])
            f.check(selected<=now,'Older-round selection is in the future')
            last=max(last,selected)
        if file.is_file():
            with file.open('rb') as stream: raw=stream.read(4097)
            f.check(len(raw)<=4096,'Invalid older-round cooldown checkpoint')
            saved=f.read(raw)
            if now<f.timestamp(saved['next_attempt_utc']):
                continue
            last=max(last,f.timestamp(saved['next_attempt_utc']))
        slots.append((last,*pair))
    return tuple(min(slots)[1:]) if slots else None


def mark_selected(data, pair, when):
    folder,_,_=ol.paths(data/'openliga-cache',*pair)
    ol.save(folder/'settlement-selected.json',ol.json_bytes({'at':f.z(when)}),overwrite=True)


def validate_round(rows, group):
    f.check(bool(rows) and all(type(r['group'].get('groupID')) is int and
                               r['group']['groupID']==group for r in rows.values()),
            'Older round group mismatch')


def settle_cached(data, current, *, now=None):
    """Score exact original proven matches; never forecast or seed from older snapshots."""
    now=f.clock() if now is None else now
    rounds=due_rounds(data,current,now)
    count=0
    if not rounds:
        return count
    cache=data/'openliga-cache'
    _,path=lane.paths(data)
    with closing(lane.connect(path)) as db:
        for (season,day),entry in rounds.items():
            folder,pointer,_=ol.paths(cache,season,day)
            if not pointer.is_file():
                continue
            rows,receipt=ol.load_capture(cache,season,day)
            obs=f.timestamp(receipt['retrieved_completed_utc'])
            if not timedelta(0)<=now-obs<=FRESH:
                continue
            validate_round(rows,entry['group'])
            sha=receipt['sha256']
            eligible=[]
            for mid,(m,seal) in entry['matches'].items():
                row=rows.get(int(mid.split(':')[-1]))
                if row is None or ol.match_identity(row,season)!=m:
                    continue
                goals=lane.regulation(row,obs)
                if goals is not None:
                    score=lane.evaluate_score(seal,goals,obs,sha)
                    eligible.append((mid,f.dump(score)))
            if not eligible:
                continue
            raw=(folder/'bodies'/(sha+'.json')).read_bytes()
            f.check(f.sha(raw)==sha,'Older FT source changed while scoring')
            with db:
                db.execute('INSERT OR IGNORE INTO observations VALUES(?,?,?,?,?)',
                           (sha,f.z(obs),season,day,raw))
                for mid, body in eligible:
                    count+=db.execute('INSERT OR IGNORE INTO scores VALUES(?,?)',(mid,body)).rowcount
    return count
