"""Offline CC0 top-flight historical intake, separate from live and VERIFIED lanes."""
from argparse import ArgumentParser
from collections import Counter, defaultdict
from datetime import date, datetime, timezone
from hashlib import sha256
import json
from pathlib import Path
import re
import unicodedata
from capture import FILES, LEAGUES, PIN, UPSTREAM, LOCAL_SHA

SCHEMA='genesis-openfootball-historical-v1'
SCOPE='CC0_HISTORICAL_RESEARCH_ONLY'
EXPECTED={'en.1':380,'de.1':306,'es.1':380,'it.1':380,'fr.1':306}
NAME_PATTERNS={'en.1':r'premier league','de.1':r'bundesliga','es.1':r'primera divisi[oó]n|la liga',
               'it.1':r'serie a','fr.1':r'ligue 1'}
FLAGS={'awarded','abandoned','cancelled','canceled','walkover','postponed','suspended'}
HEX=re.compile('[0-9a-f]{64}')
TIME=re.compile(r'(?:[01][0-9]|2[0-3]):[0-5][0-9]')

def check(cond,msg):
    if not cond:
        raise ValueError(msg)

def utc(x):
    check(type(x) is str and bool(re.fullmatch(r'\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}(?:\.\d{1,6})?Z',x)), 'invalid observed UTC')
    return datetime.fromisoformat(x.replace('Z','+00:00'))

def serialize(obj):
    return json.dumps(obj,ensure_ascii=False,sort_keys=True,separators=(',',':'),allow_nan=False)

def digest(x):
    return sha256(serialize(x).encode('utf-8')).hexdigest()

def strict_pairs(pairs):
    d={}
    for k,v in pairs:
        check(k not in d,'duplicate JSON key')
        d[k]=v
    return d

def load(b):
    return json.loads(b,object_pairs_hook=strict_pairs,parse_constant=lambda n: (_ for _ in ()).throw(ValueError('nonfinite JSON')))

def read_capture(root, as_of):
    manifest=root/'CAPTURE.json'
    check(manifest.stat().st_size<=24_000,'capture receipt exceeds bounds')
    m=load(manifest.read_bytes())
    check(m['repository']=='openfootball/football.json' and m['commit']==PIN and m['license']=='CC0-1.0'
          and m['receipt_semantics']=='ACTUAL_DOWNLOAD_NOT_MATCH_FIRST_PUBLICATION', 'wrong capture policy/commit')
    check(type(m['sources']) is list and len(m['sources'])==len(FILES) and
          {x['path'] for x in m['sources']}==set(FILES), 'capture file set mismatch')
    pins=load(LOCAL_SHA.read_bytes())
    check(set(pins)==set(FILES), 'static input file allowlist mismatch')
    out=[]
    for r in m['sources']:
        path=root/r['path']
        check(path.stat().st_size<=500_000, f'capture exceeds bounds: {r["path"]}')
        b=path.read_bytes()
        check(r['http_status']==200 and r['size_bytes']==len(b) and 0<len(b)<=500_000 and
              r['url']==UPSTREAM+PIN+'/'+r['path'] and HEX.fullmatch(r['sha256']) and
              sha256(b).hexdigest()==r['sha256']==pins[r['path']], f'capture bytes mismatch: {r["path"]}')
        check(utc(r['started_at_utc'])<=utc(r['observed_at_utc'])<=as_of,
              f'missing observation by requested cutoff: {r["path"]}')
        if r['path']=='README.md':
            check('dedicated to the public domain' in b.decode('utf-8'),'missing license declaration')
        else:
            out.append((r,load(b)))
    return out

def clean_name(x):
    check(type(x) is str,'invalid team name')
    t=unicodedata.normalize('NFC',x)
    check(1<=len(t)<=100 and t==t.strip() and
          all(not unicodedata.category(c).startswith('C') for c in t),'invalid team name')
    return ' '.join(t.split())

def key_name(x):
    return clean_name(x).casefold()

def near_signature(x):
    return ''.join(c for c in unicodedata.normalize('NFKD', x.casefold()) if c.isalnum())

def team_id(league,name):
    return f'openfootball:{league}:'+sha256(key_name(name).encode()).hexdigest()[:24]

def score_pair(pair):
    check(type(pair) is list and len(pair)==2 and all(type(n) is int and 0<=n<=50 for n in pair),
          'invalid goals data')
    return pair

def parse_score(sc):
    if sc is None or sc=={}:
        return None,None
    if type(sc) is list:
        return score_pair(sc),None
    check(type(sc) is dict,'invalid score')
    check(not(set(sc)-{'ft','ht'}),'extra time, shootout or other score kind not accepted')
    ft=score_pair(sc['ft']) if 'ft' in sc else None
    ht=score_pair(sc['ht']) if 'ht' in sc else None
    check(ft is not None and (ht is None or all(a<=b for a,b in zip(ht,ft))),'invalid half-time/full-time provenance')
    return ft,ht

def aliases_from(path):
    if path is None:
        return {}
    raw=load(path.read_bytes())
    check(type(raw) is list,'alias list required')
    out={}
    for row in raw:
        check(type(row) is dict and set(row)=={'league','label','canonical','evidence'} and
              row['league'] in LEAGUES and type(row['evidence']) is str and row['evidence'].startswith('https://'),
              'manual alias must cite identity evidence')
        k=(row['league'],clean_name(row['label']))
        check(k not in out,'duplicate alias')
        out[k]=clean_name(row['canonical'])
    check(all((league,canonical) not in out for (league,label),canonical in out.items()),
          'alias chains/cycles not permitted')
    return out

def admit(files, aliases=None):
    aliases=aliases or {}
    names=defaultdict(lambda:defaultdict(set)); raw_names=defaultdict(set); rows=[]; captures=[]
    for receipt,doc in files:
        season,file=receipt['path'].split('/')
        league=file.removesuffix('.json')
        year=int(season[:4]); suffix=season[:4]+'/'+season[-2:]
        check(type(doc.get('name')) is str and suffix in doc['name'] and
              re.search(NAME_PATTERNS[league],doc['name'],re.I)
              and type(doc.get('matches')) is list and 0<len(doc['matches'])<=800,
              'invalid source league header or count')
        for index,row in enumerate(doc['matches']):
            try:
                raw_a=clean_name(row['team1']); raw_b=clean_name(row['team2'])
                raw_names[league].update((raw_a,raw_b))
                a=aliases.get((league,raw_a),raw_a); b=aliases.get((league,raw_b),raw_b)
                check(key_name(a)!=key_name(b),'same club on both sides')
                for n in (a,b):
                    names[league][near_signature(n)].add(n)
                k=f'openfootball:{league}:{season}:{team_id(league,a).split(":")[-1]}:{team_id(league,b).split(":")[-1]}'
                rows.append((receipt, index, league, season, year, row, a,b,k,None))
            except (ValueError,KeyError,TypeError,AttributeError):
                rows.append((receipt,index,league,season,year,row,None,None,None,'INVALID_PARTICIPANTS'))
        captures.append(dict(league=league,season=season,title=doc['name'],rows=len(doc['matches']),
                             expected=EXPECTED[league],sha256=receipt['sha256'],
                             observed_at_utc=receipt['observed_at_utc']))
    for key, canonical in aliases.items():
        # First-order aliases only; cite the stable team externally and never merge by fuzzy similarity.
        check({key[1],canonical} <= raw_names[key[0]],
              'alias original or canonical name not in admitted pinned dataset')
    duplicates=Counter(k for *_,k,err in rows if k)
    good=[]; fixtures=[]; quarantine=[]
    by_file=defaultdict(Counter)
    for receipt,idx,lg,s,year,row,a,b,k,bad in rows:
        loc={'source_path':receipt['path'],'row_index':idx,'league':lg,'season':s,
             'source_sha256':receipt['sha256'],'observed_at_utc':receipt['observed_at_utc']}
        try:
            check(bad is None,bad)
            check(duplicates[k]==1,'DUPLICATE_OR_CONFLICTING_FIXTURE_IDENTITY')
            check(not any(len(names[lg][near_signature(n)])>1 for n in (a,b)),
                  'UNRESOLVED_TEAM_LABEL_COLLISION')
            check(not any(unicodedata.category(c).startswith('C') for n in (a,b) for c in n),
                  'INVALID_PARTICIPANTS')
            check(type(row.get('date')) is str,'DATE_MISSING')
            d=date.fromisoformat(row['date'])
            check(d.isoformat()==row['date'] and date(year,7,1)<=d<=date(year+1,6,30),'DATE_OUTSIDE_SEASON')
            check(d<utc(receipt['observed_at_utc']).date(),'FUTURE_OR_SAME_DAY_FIXTURE_NOT_HISTORICAL')
            status=str(row.get('status','')).lower()
            check(status not in FLAGS,'ADMINISTRATIVE_STATUS:'+status)
            check(status in {'','finished','final','scheduled','timed'},'UNSUPPORTED_STATUS')
            check(not set(row)&FLAGS,'ADMINISTRATIVE_MATCH_FLAG')
            ft,ht=parse_score(row.get('score'))
            check(status not in {'scheduled','timed'} or ft is None,'SCHEDULED_WITH_SCORE')
            check(status not in {'finished','final'} or ft is not None,'FINAL_WITHOUT_SCORE')
            t=row.get('time')
            # Keep a local hint; timezone and prospective scheduling were not authenticated.
            tm=t if type(t) is str and TIME.fullmatch(t) else None
            common=dict(loc,schema=SCHEMA,scope=SCOPE,match_id=k,match_date=d.isoformat(),
                        kickoff_precision='SOURCE_LOCAL_TIME_HINT' if tm else 'SOURCE_DATE_ONLY',
                        kickoff_local_hint=tm,kickoff_utc=None,home_team_id=team_id(lg,a),away_team_id=team_id(lg,b),
                        home_name=a,away_name=b,round=row.get('round') if type(row.get('round')) is str else None)
            if ft is None:
                fixtures.append(dict(common,status='FIXTURE_ONLY'))
                by_file[(lg,s)]['fixture_only']+=1
            else:
                good.append(dict(common,status='HISTORICAL_FT_AS_REPORTED',ft=ft,ht=ht,
                                 regulation_verified=False,source_status=status or None))
                by_file[(lg,s)]['historical_ft']+=1
        except (ValueError,KeyError,TypeError,AttributeError) as e:
            quarantine.append(dict(loc,match_id=k,status='QUARANTINED',reason=str(e)))
            by_file[(lg,s)]['quarantined']+=1
    for c in captures:
        c.update({k:by_file[(c['league'],c['season'])][k] for k in ('historical_ft','fixture_only','quarantined')})
        c['expected_fixture_count_met']=c['rows']==c['expected']
        c['expected_result_count_met']=c['historical_ft']==c['expected']
    all_sort=lambda x:(x['league'],x['season'],x.get('match_date',''),x.get('match_id') or '',x['row_index'])
    return tuple(sorted(p,key=all_sort) for p in (good,fixtures,quarantine))+(captures,)

def build(root,out,as_of,aliases=None):
    cutoff=utc(as_of)
    check(cutoff<=datetime.now(timezone.utc),'cutoff is in the future')
    completed=read_capture(root,cutoff)
    good,fx,quarantine,files=admit(completed,aliases_from(aliases))
    out.mkdir(parents=True,exist_ok=False)
    write=((n,('\n'.join(serialize(x) for x in p)+'\n').encode('utf-8') if p else b'') for n,p in
           [('historical_ft.jsonl',good),('fixtures_only.jsonl',fx),('quarantine.jsonl',quarantine)])
    hashes={}
    for name,data in write:
        (out/name).write_bytes(data)
        hashes[name]=sha256(data).hexdigest()
    report=dict(schema=SCHEMA,scope=SCOPE,as_of=as_of,source_commit=PIN,license='CC0-1.0',
        sources=files,historical_ft=len(good),fixtures_only=len(fx),quarantined=len(quarantine),
        team_ids=len({(x[k]) for x in good for k in ('home_team_id','away_team_id')}),
        immutable_outputs=hashes,alias_input_sha256=sha256(aliases.read_bytes()).hexdigest() if aliases else None,
        verified=False,live_forecast_admitted=False,as_observed_cutoff_verified=True,
        first_publication_known=False,independent_source=False,retrospective_only=True,
        caution='FT scores as recorded, not independent regulation-90 or awarded-status evidence; capture UTC is not original publication time. No prospective model admission. Whole-file allowlist, not automatic sync.')
    (out/'INTAKE.json').write_text(json.dumps(report,ensure_ascii=False,indent=2)+'\n',encoding='utf-8')
    return report

if __name__=='__main__':
    p=ArgumentParser()
    p.add_argument('inputs',type=Path)
    p.add_argument('output',type=Path)
    p.add_argument('--as-of',required=True)
    p.add_argument('--aliases',type=Path)
    a=p.parse_args()
    print(serialize(build(a.inputs,a.output,a.as_of,a.aliases)))
