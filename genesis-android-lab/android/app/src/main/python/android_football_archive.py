"""Android historical explorer; no live feed or database writes."""
from hashlib import sha256
from importlib.resources import files
import json
import historical_people as hp

def lookup(kind='overview', query=''):
    if type(kind) is not str or kind not in ('overview','team','player','coach','fixture'):
        raise ValueError('unknown archive category')
    if type(query) is not str or len(query)>64:
        raise ValueError('bad archive query')
    sources=files('intelligence_history')
    with sources.joinpath(hp.ARCHIVE_FILENAME).open('rb') as handle:
        archive=hp.read_archive(handle)
    with sources.joinpath('wyscout_club_names.json').open('rb') as fd:
        raw=fd.read(4096)
    if sha256(raw).hexdigest()!='1a12268f701c5b69adc120b88d451c08795017c96730f33da8e7ecb80861ff7b':
        raise ValueError('historical team names hash mismatch')
    clubs=json.loads(raw)
    q=query.strip()
    def club(t):
        return {'id':str(t),'name':clubs.get(str(t),'Wyscout '+str(t))}
    exact=q.isascii() and q.isdecimal()
    category=kind
    if kind=='overview':
        item=hp.summary(archive)
        choices=[club(k) for k in sorted(clubs,key=lambda t:clubs[t].casefold())]
    elif kind=='player' and not exact:
        valid=[(meta['name'].casefold(),pid,meta['name']) for pid,meta in archive['players'].items()
            if q.casefold() in meta['name'].casefold()] if q else []
        choices=[{'id':pid,'name':name} for _,pid,name in sorted(valid)[:12]]
        item=None
        if len(choices)==1:
            item=hp.player_profile(archive,choices[0]['id'])
    elif kind=='team' and not exact:
        matches=[club(k) for k,v in clubs.items() if q.casefold() in v.casefold()]
        choices=sorted(matches,key=lambda p:p['name'])
        item=hp.team_profile(archive,choices[0]['id']) if len(choices)==1 else None
    elif not exact:
        item,choices=None,[]
    else:
        f={'team':hp.team_profile,'player':hp.player_profile,'coach':hp.coach_profile,
           'fixture':hp.fixture_evidence}[kind]
        item,choices=f(archive,q),[]
    return {'scope':hp.SCOPE,'category':category,'item':item,'choices':choices,
            'club_names':clubs,'current_football_data':False,'forecast_effect':False}
