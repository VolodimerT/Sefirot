"""Read-only, descriptive football match-up diagnostics; no probability updates."""
import argparse
import json
import re
from datetime import timedelta
from math import fsum
from pathlib import Path
from sefirot.contracts import digest, time, result_chronology, strict, number, integer

METRICS = ('possession_pct', 'shots', 'shots_on_target', 'corners', 'fouls')
ID = re.compile(r'[A-Za-z0-9][A-Za-z0-9_.:-]{0,95}')
SHA = re.compile(r'[a-f0-9]{64}')

def ident(x):
    if not isinstance(x, str) or not ID.fullmatch(x):
        raise ValueError('stable ID required')
    return x

def sha(x):
    if not isinstance(x, str) or not SHA.fullmatch(x):
        raise ValueError('receipt SHA-256 reference required')
    return x

def metrics(x):
    strict(x, (), METRICS)
    v = {k: (number(x[k], k, 0, 100) if k == 'possession_pct' else integer(x[k], k, 0, 1000)) for k in x}
    if {'shots','shots_on_target'} <= v.keys() and v['shots_on_target'] > v['shots']:
        raise ValueError('shots on target exceed shots')
    return v

def build_report(data, *, admitted_sources=(), min_games=8, window=12):
    """Source admission and receipt refs are caller attestations, not independently verified."""
    strict(data, ('synthetic','source','rights_ref','as_of','match','history'), ('lineups',))
    if type(data['synthetic']) is not bool:
        raise ValueError('explicit namespace required')
    synthetic = data['synthetic']; source = ident(data['source'])
    sha(data['rights_ref'])
    if not synthetic and source not in admitted_sources:
        raise ValueError('source not admitted by caller')
    integer(min_games,'min_games',2,100); integer(window,'window',min_games,100)
    match_fields = ('id','league','season','home','away','kickoff','format','competition_profile')
    strict(data['match'], match_fields)
    # Snapshot validated scalar fields: never seal an object owned by the caller.
    target = {k: data['match'][k] for k in match_fields}
    for k in ('id','league','home','away'): ident(target[k])
    integer(target['season'],'season',1900,2200)
    if target['home'] == target['away'] or target['format'] != 'REGULATION_90' or target['competition_profile'] not in ('MEN','WOMEN','RESERVE','LOWER'):
        raise ValueError('unsupported or ambiguous match identity')
    cutoff = time(data['as_of']); kickoff = time(target['kickoff'])
    if cutoff >= kickoff: raise ValueError('prematch cutoff required')
    if not isinstance(data['history'],list) or len(data['history']) > 20000: raise ValueError('invalid history')
    rows=[]; seen=set(); keys=set()
    for row in data['history']:
        # Validate time first; late snapshots cannot alter a historical report.
        if time(row['received_at']) > cutoff: continue
        strict(row, ('id','league','season','home','away','kickoff','finished_at','received_at','format','competition_profile','source','synthetic','receipt_sha256','home_stats','away_stats'))
        for k in ('id','league','home','away'): ident(row[k])
        if row['synthetic'] is not synthetic or row['source'] != source: raise ValueError('mixed source or namespace')
        if any(row[k] != target[k] for k in ('league','season','format','competition_profile')): continue
        sha(row['receipt_sha256'])
        start, end, receipt = result_chronology(row['kickoff'],row['finished_at'],row['received_at'])
        if row['home']==row['away']: raise ValueError('same team twice')
        key=(start,frozenset((row['home'],row['away'])))
        if row['id']==target['id'] or key==(kickoff,frozenset((target['home'],target['away']))): raise ValueError('target alias')
        if row['id'] in seen or key in keys: raise ValueError('duplicate or alias in history')
        seen.add(row['id']); keys.add(key)
        h,a=metrics(row['home_stats']),metrics(row['away_stats'])
        if 'possession_pct' in h and 'possession_pct' in a and abs(h['possession_pct']+a['possession_pct']-100)>1:
            raise ValueError('inconsistent possession pair')
        rows.append((start,row,h,a))
    rows.sort(key=lambda x:(x[0],x[1]['id']),reverse=True)
    def profile(team,venue):
        selected=[(row,h,a) if row['home']==team else (row,a,h) for _,row,h,a in rows if row[venue]==team][:window]
        result={}
        for k in METRICS:
            pairs=[(ours[k],theirs[k]) for _,ours,theirs in selected if k in ours and k in theirs]
            n=len(pairs)
            result[k]={'n':n,'coverage': n/len(selected) if selected else 0,'status':'DESCRIPTIVE' if n>=min_games else 'ABSTAIN', 'for_mean':fsum(x for x,_ in pairs)/n if n>=min_games else None,'against_mean':fsum(y for _,y in pairs)/n if n>=min_games else None}
        return {'team':team,'venue':venue,'games':len(selected),'fixtures':[{'id':r['id'],'receipt_sha256':r['receipt_sha256']} for r,_,_ in selected],'metrics':result}
    home=profile(target['home'],'home'); away=profile(target['away'],'away')
    comparison={}
    for k in METRICS:
        h,a=home['metrics'][k],away['metrics'][k]
        comparison[k]={'status':'DESCRIPTIVE' if h['status']==a['status']=='DESCRIPTIVE' else 'ABSTAIN', 'home_for_vs_away_against':[h['for_mean'],a['against_mean']], 'away_for_vs_home_against':[a['for_mean'],h['against_mean']]}
    # Starting lineups are reported only as explicit observations, never inferred.
    lineup={s:{'status':'ABSTAIN','reason':'NO_ADMISSIBLE_LINEUP'} for s in ('home','away')}
    if not isinstance(data.get('lineups',[]),list): raise ValueError('invalid lineups')
    candidates={'home':[], 'away':[]}
    for item in data.get('lineups',[]):
        if time(item['received_at'])>cutoff: continue
        strict(item, ('match_id','team','source','synthetic','observed_at','received_at','receipt_sha256','players','formation','status'))
        if item['match_id']!=target['id'] or item['source']!=source or item['synthetic'] is not synthetic: raise ValueError('lineup provenance mismatch')
        if time(item['observed_at'])>time(item['received_at']): raise ValueError('lineup chronology')
        sha(item['receipt_sha256'])
        side=next((s for s in ('home','away') if target[s]==item['team']),None)
        if side is None: raise ValueError('lineup team mismatch')
        if item['status'] not in ('CONFIRMED_BY_SOURCE','UNKNOWN','WITHDRAWN'): raise ValueError('unknown lineup status')
        if item['status']!='CONFIRMED_BY_SOURCE':
            if item['players'] != [] or item['formation'] is not None: raise ValueError('unconfirmed lineup must be empty')
            candidates[side].append((time(item['observed_at']),item)); continue
        p=item['players']
        if not isinstance(p,list) or len(p)!=11 or len(set(map(ident,p)))!=11: raise ValueError('lineup requires 11 unique players')
        f=item['formation']
        if f is not None and (not isinstance(f,str) or not re.fullmatch(r'[1-9](?:-[1-9]){1,4}',f) or sum(map(int,f.split('-')))!=10): raise ValueError('invalid formation')
        candidates[side].append((time(item['observed_at']),item))
    for s, c in candidates.items():
        if not c: continue
        latest=max(t for t,_ in c); group=[i for t,i in c if t==latest]
        signatures={(i['status'],tuple(sorted(i['players'])),i['formation']) for i in group}
        if len(signatures)!=1:
            lineup[s]={'status':'ABSTAIN','reason':'CONFLICTING_LINEUPS'}; continue
        state,players,formation=next(iter(signatures))
        if state!='CONFIRMED_BY_SOURCE':
            lineup[s]={'status':'ABSTAIN','reason':'LATEST_LINEUP_NOT_CONFIRMED'}; continue
        lineup[s]={'status':'SOURCE_REPORTED_ONLY','players':list(players),'formation':formation,'receipt_sha256':sorted({i['receipt_sha256'] for i in group})}
    if all(lineup[s]['status']=='SOURCE_REPORTED_ONLY' for s in lineup) and set(lineup['home']['players']) & set(lineup['away']['players']):
        lineup={s:{'status':'ABSTAIN','reason':'CROSS_TEAM_PLAYER_CONFLICT'} for s in lineup}
    out={'schema':'genesis-tactical-lab-v1','scope':'OFFLINE_RESEARCH_ONLY','synthetic':synthetic,'source':source,'rights_ref':data['rights_ref'],'source_rights_verified':False,'as_of':data['as_of'],'match':target,'settings':{'min_games':min_games,'venue_window':window},'status':'DESCRIPTIVE_ONLY' if any(v['status']=='DESCRIPTIVE' for v in comparison.values()) else 'ABSTAIN','home':home,'away':away,'comparison':comparison,'lineups':lineup,'unsupported':['PRESSING','TRANSITIONS','TACTICAL_CAUSAL_EFFECT','INJURY_IMPACT','PROBABILITY_ADJUSTMENT'],'monetary_permission':False}
    out['report_hash']=digest(out)
    return out

def main():
    p=argparse.ArgumentParser(description=__doc__); p.add_argument('data',type=Path); p.add_argument('--admit-source',action='append',default=[]); p.add_argument('--min-games',type=int,default=8); p.add_argument('--window',type=int,default=12); a=p.parse_args()
    print(json.dumps(build_report(json.loads(a.data.read_text()),admitted_sources=a.admit_source,min_games=a.min_games,window=a.window),ensure_ascii=False,indent=2,sort_keys=True,allow_nan=False))
if __name__=='__main__': main()
