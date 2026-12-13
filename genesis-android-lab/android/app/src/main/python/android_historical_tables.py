"""Descriptive historical results. No live-model admission or user-database writes."""
from datetime import date
from functools import lru_cache
from gzip import GzipFile
from hashlib import sha256
from importlib.resources import files
import json
import unicodedata
from android_history_catalog import snapshot

LEAGUES = ('en.1','de.1','es.1','it.1','fr.1')
SEASONS = tuple(f'{year}-{(year+1)%100:02d}' for year in range(2017,2026))
PIN = 'ad258596e3f66e4095c74322dc12b17453847e392aa6635cc448ecf0b2172342'

def fold(value):
    return ''.join(c for c in unicodedata.normalize('NFKD',value.casefold()) if not unicodedata.combining(c))

@lru_cache(maxsize=1)
def archive():
    seen = set()
    groups = {(a,b): [] for a in LEAGUES for b in SEASONS}
    catalog = snapshot()
    meta = {(r['league'],r['season']):r for r in catalog['sources']}
    if len(meta) != len(catalog['sources']) or set(meta) != set(groups):
        raise ValueError('Неполное покрытие исторических сезонов')
    archive_hash = sha256()
    size = 0
    with files('intelligence_history').joinpath('openfootball-ft.jsonl.gz').open('rb') as packed, GzipFile(fileobj=packed) as stream:
        while line := stream.readline(4097):
            size += len(line)
            if size > 16_000_000 or len(line) > 4096 or len(seen) >= 15942:
                raise ValueError('Архив превышает допустимый размер')
            archive_hash.update(line)
            r = json.loads(line)
            k = r['league'],r['season']
            m = r['match_id']
            h,a = r['ft']
            day = date.fromisoformat(r['match_date']).isoformat()
            hid,aid = r['home_team_id'],r['away_team_id']
            if (r['scope'] != 'CC0_HISTORICAL_RESEARCH_ONLY' or r['status'] != 'HISTORICAL_FT_AS_REPORTED'
                    or r['regulation_verified'] is not False or r['source_sha256'] != meta[k]['sha256']
                    or m in seen or hid == aid or not all(v.startswith('openfootball:'+k[0]+':') for v in (hid,aid))
                    or any(type(v) is not int or not 0<=v<=99 for v in (h,a))):
                raise ValueError('Некорректная архивная запись')
            seen.add(m)
            groups[k].append((day,m,hid,r['home_name'],aid,r['away_name'],h,a))
    if archive_hash.hexdigest() != PIN:
        raise ValueError('Контрольная сумма исторических матчей не совпадает')
    if len(seen)!=15942 or catalog['historical_ft']!=len(seen) or any(len(rows)!=meta[k]['historical_ft'] for k,rows in groups.items()):
        raise ValueError('Количество исторических матчей не совпадает')
    return catalog,meta,{k:tuple(sorted(rows)) for k,rows in groups.items()}

def add(stats,gf,ga):
    stats[0]+=1
    stats[1 if gf>ga else 2 if gf==ga else 3]+=1
    stats[4]+=gf
    stats[5]+=ga

def table(league,season,query=''):
    if league not in LEAGUES or season not in SEASONS or not isinstance(query,str) or len(query)>80:
        raise ValueError('Некорректный фильтр архива')
    c,meta,groups=archive()
    k=league,season
    rows=groups[k]
    teams={}
    goals=home=draw=away=0
    for day,mid,hid,hn,aid,an,h,a in rows:
        goals+=h+a
        home+=h>a
        draw+=h==a
        away+=h<a
        for tid,name,gf,ga,side,opp in ((hid,hn,h,a,'home',an),(aid,an,a,h,'away',hn)):
            x=teams.setdefault(tid,dict(team_id=tid,name=name,total=[0]*6,home=[0]*6,away=[0]*6,recent=[]))
            x['name']=name
            add(x['total'],gf,ga)
            add(x[side],gf,ga)
            x['recent'].append(dict(date=day,opponent=opp,gf=gf,ga=ga,side=side))
    selected=[]
    needle=fold(query.strip())
    for x in teams.values():
        st=x['total']
        x['points']=3*st[1]+st[2]
        x['recent']=list(reversed(x['recent'][-5:]))
        if needle in fold(x['name']) or needle==x['team_id']:
            selected.append(x)
    selected.sort(key=lambda x:(-x['points'],-(x['total'][4]-x['total'][5]),-x['total'][4],fold(x['name']),x['team_id']))
    return dict(status='HISTORICAL_LEAGUE_TABLE',scope='CC0_HISTORICAL_RESEARCH_ONLY',league=league,season=season,
        query=query.strip(),source='OpenFootball',license=c['license'],commit=c['source_commit'],observed_at=meta[k]['observed_at_utc'],
        source_sha256=meta[k]['sha256'],archive_sha256=PIN,expected=meta[k]['expected'],matches=len(rows),total_teams=len(teams),
        goals=goals,outcomes=[home,draw,away],teams=selected,official_standings=False,live_admission=False)
