"""Synthetic Wyscout-shaped historical adapter. No live source is authorized."""
from collections import Counter
from hashlib import sha256
import json
from math import isfinite

from sefirot.contracts import canonical, integer, time

# Synthetic catalogue entries. Review pins independently of incoming receipts.
SOURCE = 'lab://stage-i/wyscout'
USE = 'SYNTHETIC_HISTORICAL_RESEARCH'
PUBLICATION = '2000-02-01T00:00:00Z'
RECEIVED = '2000-02-02T00:00:00Z'
VERIFIED = '2000-02-03T00:00:00Z'
MATCH, HOME, AWAY, COMPETITION = 900001, 910001, 910002, 920001


def fixture_bytes():
    def event(i, team, period, seconds, kind, tags=(), positions=()):
        return dict(id=i, matchId=MATCH, teamId=team, matchPeriod=period, eventSec=seconds,
                    eventId=kind, tags=[dict(id=t) for t in tags],
                    positions=[dict(x=x,y=y) for x,y in positions])

    shot = event(3, HOME, '1H', 2701, 10, [101], [(82,42)])
    events = [event(1, HOME, '1H', 20, 8, positions=[(42,55),(55,50)]),
              shot, shot, event(4, AWAY, '2H', 31, 10, [101]),
              event(5, HOME, '2H', 60, 8, [102])]
    def team(t, side, ht, ft, subs):
        return dict(teamId=t, side=side, scoreHT=ht, score=ft,
                    formation=dict(substitutions=subs))
    match = dict(wyId=MATCH, competitionId=COMPETITION, duration='Regular',
                 teamsData={str(HOME):team(HOME,'home',1,1,[dict(minute=64,playerOut=7001,playerIn=7002)]),
                            str(AWAY):team(AWAY,'away',0,2,[])})
    return {k:canonical(v).encode() for k,v in dict(events=events,match=match).items()}


def receipt():
    return dict(source=SOURCE, revision='lab-v1', purpose=USE, match=MATCH,
                competition=COMPETITION, home=HOME, away=AWAY, market='SECOND_HALF_TOTAL_GOALS',
                published=PUBLICATION, received=RECEIVED, verified=VERIFIED,
                hashes=dict(events='6c9e9f56d8e216aeb20ed5ca533cd830d46add3774d3ad4b1d13ba15365a8291',
                            match='209964f14c275dab998eb1ce89661cfc33d936f6a899ba84d071540839966b9b'))


def historical_bundle(raw, metadata, cutoff, *, purpose=USE):
    """A02 entry point. Prevent caller self-authorization or backdating availability."""
    expected = receipt()
    if purpose != USE or not isinstance(metadata,dict) or metadata != expected:
        raise ValueError('UNREGISTERED_RECEIPT_OR_USE')
    if not isinstance(raw,dict) or raw.keys() != expected['hashes'].keys():
        raise ValueError('INCOMPLETE_BUNDLE')
    for key, pin in expected['hashes'].items():
        if not isinstance(raw[key],bytes) or sha256(raw[key]).hexdigest() != pin:
            raise ValueError('UNREGISTERED_BYTES')
    pub, received, verified, at = map(time,(metadata['published'],metadata['received'],
                                            metadata['verified'],cutoff))
    if not pub <= received <= verified <= at:
        raise ValueError('UNAVAILABLE_AT_CUTOFF')
    result = _normalize(json.loads(raw['match']), json.loads(raw['events']))
    return dict(scope='LAB_ONLY', usage=purpose, cutoff=cutoff, receipt=metadata,
                historical_only=True, **result)


def _normalize(match, events):
    if (match['wyId'],match['competitionId'],match['duration']) != (MATCH,COMPETITION,'Regular'):
        raise ValueError('MATCH_IDENTITY_OR_DURATION')
    teams = match['teamsData']
    periods = ('1H','2H')
    if set(teams) != {str(HOME),str(AWAY)}:
        raise ValueError('TEAM_IDENTITY')
    seen = {}
    duplicates = 0
    timeline = []
    substitutions = []
    counts = Counter()
    for team,side in ((HOME,'home'),(AWAY,'away')):
        data = teams[str(team)]
        if (data['teamId'],data['side']) != (team,side):
            raise ValueError('TEAM_IDENTITY')
        subs = data.get('formation',{}).get('substitutions')
        if subs is None or subs == 'null':
            substitutions.append(dict(team=team,status='UNKNOWN',reason='MISSING_SUBSTITUTIONS'))
            continue
        known_subs = set()
        for sub in subs:
            minute = integer(sub['minute'],'substitution minute',0)
            incoming = integer(sub['playerIn'],'incoming',1)
            outgoing = integer(sub['playerOut'],'outgoing',1)
            if incoming == outgoing:
                raise ValueError('INVALID_SUBSTITUTION')
            identity = (minute,incoming,outgoing)
            if identity in known_subs:
                continue
            known_subs.add(identity)
            substitutions.append(dict(team=team,minute=minute,player_in=incoming,
                                      player_out=outgoing,precision='MINUTE'))
    for event in events:
        eid = integer(event['id'],'event id',1)
        if eid in seen:
            if seen[eid] != canonical(event):
                raise ValueError('CONFLICTING_EVENT_ID')
            duplicates += 1
            continue
        seen[eid] = canonical(event)
        team,period,sec = event['teamId'],event['matchPeriod'],event['eventSec']
        if event['matchId'] != MATCH or team not in (HOME,AWAY) or period not in periods:
            raise ValueError('EVENT_IDENTITY_OR_PERIOD')
        if type(sec) not in (int,float) or not isfinite(sec) or sec < 0:
            raise ValueError('INVALID_PERIOD_TIME')
        positions = event.get('positions')
        for point in positions or []:
            for axis in ('x','y'):
                val = point[axis]
                if type(val) not in (int,float) or not isfinite(val) or not 0 <= val <= 100:
                    raise ValueError('INVALID_COORDINATE')
        tags = {t['id'] for t in event['tags']}
        if {101,102} <= tags:
            raise ValueError('AMBIGUOUS_GOAL')
        goal = None
        if 102 in tags:
            goal = AWAY if team == HOME else HOME
        elif 101 in tags and event['eventId'] in (3,10):  # free kick/penalty or shot
            goal = team
        elif 101 in tags and event['eventId'] != 9:  # mirrored goalkeeper observation
            raise ValueError('UNSUPPORTED_GOAL_ENCODING')
        timeline.append(dict(id=eid,team=team,period=period,period_second=sec,
                             minute=(45 if period=='2H' else 0)+int(sec//60)+1,
                             positions=positions or None,kind=event['eventId'],goal_for=goal))
    timeline.sort(key=lambda r:(periods.index(r['period']),r['period_second'],r['id']))
    times = Counter((r['period'],r['period_second']) for r in timeline)
    outcomes = []
    for period in periods:
        for r in (r for r in timeline if r['period']==period):
            if r['goal_for'] and times[period,r['period_second']] > 1:
                raise ValueError('AMBIGUOUS_SCORE_ORDER')
            r['score_before'] = [counts[HOME],counts[AWAY]]
            if r['goal_for']:
                counts[r['goal_for']] += 1
            r['score_after'] = [counts[HOME],counts[AWAY]]
        key = 'scoreHT' if period=='1H' else 'score'
        actual = [counts[HOME],counts[AWAY]]
        if actual != [integer(teams[str(t)][key],key,0) for t in (HOME,AWAY)]:
            raise ValueError('SCORE_RECONCILIATION_FAILED')
        outcomes.append(actual)
    vector = {}
    for t in (HOME,AWAY):
        own = [r for r in timeline if r['team']==t]
        observed = dict(observed_events=own, passes=[r for r in own if r['kind']==8],
                        shots_event10=[r for r in own if r['kind']==10],
                        located_events=[r for r in own if r['positions'] is not None])
        features = {}
        for name, rows in observed.items():
            features[name] = dict(value=len(rows), unit='events', sample_n=len(own),
                                  period='REGULATION_1H_2H', source_id=SOURCE,
                                  source_hash=receipt()['hashes']['events'],
                                  event_ids=[r['id'] for r in rows],
                                  completeness=dict(known=len(rows) if name=='located_events' else len(own),
                                                    denominator=len(own), stream='UNKNOWN'))
        vector[str(t)] = {name:len(rows) for name,rows in observed.items()} | {
            'evidence_ids':[r['id'] for r in own], 'features':features}
    return dict(events=timeline,substitutions=substitutions,ht=outcomes[0],ft=outcomes[1],
                duplicates=duplicates,match_vector=vector)
