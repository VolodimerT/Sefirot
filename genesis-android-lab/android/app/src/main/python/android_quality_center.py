"""No training, cross-contour joins, calendar fetches or state writes."""
from contextlib import closing
from functools import lru_cache
from datetime import timedelta
from importlib.resources import files
import sqlite3
import android_intelligence as lane
from android_research_view import read_db
from genesis_quality_metrics import summarize, OUTCOMES
from research.genesis import dashboard, forward as f, openliga_bridge as ol

MAX_RECORDS=2048

def result(goals):
    if not isinstance(goals,list) or len(goals)!=2 or any(type(v) is not int or not 0<=v<=99 for v in goals):
        raise ValueError('Некорректный финальный счёт')
    return 0 if goals[0]>goals[1] else 2 if goals[0]<goals[1] else 1

def _recheck_prematch(pre,season,match):
    f.check(pre is not None and ol.match_identity(pre,season)==match,
            'Идентичность предматчевого снимка не совпала')
    f.check(pre['matchIsFinished'] is False and pre['matchResults']==[],
            'В предматчевом снимке уже есть данные о счёте')

def _research(data):
    _,path=lane.paths(data)
    if not path.is_file():
        return dict(recorded=0,rejected=0,pending=0,status='EMPTY',metrics=summarize([]))
    rows=[];captures={}
    with closing(read_db(path)) as db:
        db.execute('BEGIN')
        total=db.execute('SELECT count(*) FROM seals').fetchone()[0]
        rec=db.execute('SELECT count(*) FROM proven').fetchone()[0]
        rej=db.execute('SELECT count(*) FROM rejected').fetchone()[0]
        if total>MAX_RECORDS:
            return dict(status='LIMIT',recorded=rec,rejected=rej)
        for mid,s,a,p,t in db.execute('''SELECT s.id,s.body,a.body,p.body,t.body FROM proven p
                JOIN accepted a USING(id) JOIN seals s USING(id) LEFT JOIN scores t USING(id)
                ORDER BY s.kickoff,s.id'''):
            seal,_,_=lane.read_proof(p,a,s)
            m=seal['match'];f.check(mid==m['id'],'ID записи не совпал')
            if t is None:
                continue
            # A proven local seal authenticates neither availability of its source
            # nor match identity by itself. Require the original matching bytes.
            prematch=(seal['source_sha256'],seal['source_observed'])
            seen=f.timestamp(prematch[1])
            f.check(seen<=f.timestamp(seal['as_of'])<f.timestamp(m['kickoff']),'Неверное время предматчевого снимка')
            if prematch not in captures:
                cap=db.execute('SELECT season,day,raw FROM observations WHERE sha=? AND observed=?',prematch).fetchone()
                f.check(cap is not None and f.sha(cap[2])==prematch[0],'Нет исходного предматчевого снимка')
                captures[prematch]=cap[0],ol.parse_matches(cap[2],cap[0],cap[1])
            pre_season,pre_rows=captures[prematch]
            pre=pre_rows.get(int(mid.rsplit(':',1)[1]))
            _recheck_prematch(pre,pre_season,m)
            score=lane.read_verified(t); when=f.timestamp(score['source_observed'])
            ref=(score['source_sha256'],score['source_observed'])
            if ref not in captures:
                cap=db.execute('SELECT season,day,raw FROM observations WHERE sha=? AND observed=?',ref).fetchone()
                f.check(cap is not None and f.sha(cap[2])==ref[0],'Нет исходного снимка результата')
                captures[ref]=cap[0],ol.parse_matches(cap[2],cap[0],cap[1])
            season,allrows=captures[ref]
            provider=allrows.get(int(mid.rsplit(':',1)[1]))
            f.check(provider is not None and ol.match_identity(provider,season)==m and
                f.timestamp(m['kickoff'])+timedelta(minutes=90)<=when<=f.clock(),'Результат не подтверждён локальной квитанцией')
            goals=lane.regulation(provider,when)
            f.check(goals is not None and lane.evaluate_score(seal,goals,when,ref[0])==score,'Оценка не воспроизводится')
            rows.append(([seal['outcomes'][k] for k in OUTCOMES],result(list(goals)),m['kickoff'][:10]))
    f.check(0<=rec+rej<=total,'Несогласованные счётчики')
    return dict(recorded=rec,rejected=rej,pending=total-rec-rej,status='ONE_SOURCE_ONLY',metrics=summarize(rows))

def _verified(data):
    path=data/'history.sqlite3'
    if path.is_file():
        with closing(read_db(path)) as db:
            if db.execute('SELECT count(*) FROM records').fetchone()[0]>MAX_RECORDS*2:
                return dict(status='LIMIT')
    records=dashboard.local_records(path)
    real=[r for r in records if r['synthetic'] is False]
    # Distinct contour; this is a summary of already validated local receipts,
    # not a new independent approval or a provider request.
    scored=[([r['probabilities'][k] for k in OUTCOMES],result(r['score']['regulation_score']),r['match']['kickoff'][:10])
            for r in sorted(real,key=lambda x:(x['match']['kickoff'],x['match']['id'])) if r['score'] is not None]
    return dict(status='LOCAL_TWO_RECEIPTS',recorded=len(real),synthetic_excluded=len(records)-len(real),metrics=summarize(scored))

def _safe(fn,data):
    try:return fn(data)
    except (OSError, ValueError, KeyError, TypeError, sqlite3.Error, OverflowError, AttributeError):
        return dict(status='LOCAL_EVIDENCE_UNAVAILABLE')

@lru_cache(maxsize=1)
def retrospective():
    from android_quality_pin import SHA256
    raw=files('intelligence_history').joinpath('quality-retrospective.json').read_bytes()
    f.check(len(raw)<200_000 and f.sha(raw)==SHA256,'Не совпала контрольная сумма ретротеста')
    d=f.read(raw)
    f.check(d['scope']=='REUSED_HISTORICAL_NOT_RELEASE_EVIDENCE' and d['n']==1681,'Неизвестная выборка')
    return d

def quality(data):
    try:archive=retrospective()
    except (OSError,ValueError,KeyError):archive=None
    try:
        from android_history_catalog import snapshot
        catalog=snapshot()
        pool=dict(matches=catalog['historical_ft'],
                  leagues=len({r['league'] for r in catalog['sources']}),
                  seasons=len({r['season'] for r in catalog['sources']}))
    except (OSError,ValueError,KeyError,TypeError):
        pool=None
    return dict(view='QUALITY_CENTER',archive=archive,archive_catalog=pool,
                research=_safe(_research,data),verified=_safe(_verified,data),
                model_update_permitted=False)
