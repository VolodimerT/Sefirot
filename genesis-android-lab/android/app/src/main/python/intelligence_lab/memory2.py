"""Read-only descriptive team memory over the GENESIS 0.2 archive.
No predictions, model promotion, source admission or monetary decisions.
"""
import argparse
from contextlib import closing
from math import exp, log, fsum
from pathlib import Path
from research.genesis import team_archive, people
from research.genesis.forward import timestamp, clock, digest, dump, check


def window(rows):
    n = len(rows)
    if not n:
        return dict(matches=0, points_per_game=None, goals_for_per_game=None,
                    goals_against_per_game=None, goal_difference_per_game=None,
                    wins=0, draws=0, losses=0, fixture_ids=[])
    t = team_archive.tally(rows)
    return dict(**t, points_per_game=(3*t['wins']+t['draws'])/n,
                goals_for_per_game=t['goals_for']/n, goals_against_per_game=t['goals_against']/n,
                goal_difference_per_game=(t['goals_for']-t['goals_against'])/n,
                fixture_ids=[r['id'] for r in rows])


def weighted(rows, cutoff, half_life_days):
    if not rows:
        return dict(effective_matches=0.0, points_per_game=None, goal_difference_per_game=None)
    ages = [(cutoff-timestamp(r['kickoff'])).total_seconds()/86400 for r in rows]
    # Relative weights avoid underflow for old archives. No implication of current freshness.
    origin = min(ages)
    weights = [exp(-log(2)*(a-origin)/half_life_days) for a in ages]
    total = fsum(weights)
    return dict(effective_matches=total**2/fsum(w*w for w in weights),
                points_per_game=fsum(w*(3 if r['gf']>r['ga'] else 1 if r['gf']==r['ga'] else 0)
                                     for w,r in zip(weights,rows))/total,
                goal_difference_per_game=fsum(w*(r['gf']-r['ga']) for w,r in zip(weights,rows))/total)


def coach_at(db, team, cutoff, synthetic):
    if db is None:
        return dict(status='UNKNOWN', reason='NO_PERSONNEL_DB')
    report = people.profile(db, team, cutoff, synthetic)
    observations = [p for p in report['people'] if p['kind']=='COACH']
    active = [p for p in observations if p['status']=='AFFILIATED']
    if len(active)!=1 or any(p['status'] not in ('AFFILIATED','LEFT') for p in observations):
        return dict(status='UNKNOWN', reason='NO_UNAMBIGUOUS_OBSERVED_AFFILIATION')
    return dict(status='OBSERVED_AFFILIATION_ONLY', entity=active[0]['entity'],
                name=active[0]['name'], provenance=active[0]['provenance'])


def report(db, team, cutoff, *, synthetic, personnel_db=None, season=None,
           half_life_days=30, now=None):
    check(type(synthetic) is bool, 'explicit synthetic flag required')
    check(type(half_life_days) is int and 1<=half_life_days<=365, 'invalid half-life')
    check(cutoff.tzinfo is not None and cutoff.utcoffset().total_seconds()==0, 'UTC cutoff required')
    check(cutoff <= (clock() if now is None else now), 'future cutoff')
    p=team_archive.profile(db, team, cutoff, season)
    rows=p['observations']
    seen=set()
    for r in rows:
        s=p['sources'][r['receipt_sha']]
        k, observed, available=map(timestamp,(r['kickoff'],s['observed_at'],s['available_at']))
        check(k<observed<=available<=cutoff and (observed-k).total_seconds()>=5400,
              'ineligible match observation')
        check(r['id'] not in seen, 'duplicate fixture'); seen.add(r['id'])
        check(r['venue'] in ('home','away') and all(type(r[x]) is int and 0<=r[x]<=50 for x in ('gf','ga')), 'invalid match')
    rows=sorted(rows,key=lambda r:(timestamp(r['kickoff']),r['id']))
    recent, previous = window(rows[-5:]), window(rows[-10:-5])
    if recent['matches']==previous['matches']==5:
        delta={k:recent[k]-previous[k] for k in ('points_per_game','goal_difference_per_game')}
        trend=dict(status='DESCRIPTIVE_ONLY', delta=delta)
    else:
        trend=dict(status='INSUFFICIENT_HISTORY',delta=None)
    coach_now=coach_at(personnel_db,team,cutoff,synthetic)
    coach_before=coach_at(personnel_db,team,timestamp(rows[-5]['kickoff']),synthetic) if len(rows)>=5 else dict(status='UNKNOWN',reason='INSUFFICIENT_HISTORY')
    comparable=all(c['status']=='OBSERVED_AFFILIATION_ONLY' for c in (coach_now,coach_before))
    context=dict(current=coach_now, at_recent_window_start=coach_before,
                 comparison=('DIFFERENT_OBSERVED_AFFILIATIONS' if coach_now['entity']!=coach_before['entity'] else 'SAME_OBSERVED_AFFILIATION') if comparable else 'UNKNOWN',
                 causal_effect=None)
    result=dict(schema='genesis-memory-2-lab-v1', scope='DESCRIPTIVE_RESEARCH_ONLY',
                synthetic=synthetic, source_authenticated=False, source_rights_verified=False,
                corroborated=False, training_eligible=False, monetary_permission=False,
                team=team, season=season, as_of=cutoff.isoformat(),
                overall=window(rows), home=window([r for r in rows if r['venue']=='home']),
                away=window([r for r in rows if r['venue']=='away']), recent_five=recent,
                previous_five=previous, trend=trend,
                recency=dict(half_life_days=half_life_days,
                             days_since_last_match=(cutoff-timestamp(rows[-1]['kickoff'])).total_seconds()/86400 if rows else None,
                             **weighted(rows,cutoff,half_life_days)),
                coach_context=context, sources=p['sources'], observations=rows,
                attribution=p['attribution'] if not synthetic else 'Synthetic fixture; no real provider data',
                limitations=['Incomplete single-source archive; no authentication of clock or source.',
                             'Raw form is opponent-unadjusted, not a rating or forecast.',
                             'Coach observations do not establish appointment dates or causal effects.',
                             'Mode is caller declaration; use isolated synthetic databases.'])
    result['report_hash']=digest(result)
    return result


def main():
    ap=argparse.ArgumentParser(description=__doc__)
    ap.add_argument('--db',type=Path,required=True)
    ap.add_argument('--personnel-db',type=Path)
    ap.add_argument('--team',required=True)
    ap.add_argument('--as-of',required=True)
    ap.add_argument('--season',type=int)
    ap.add_argument('--half-life-days',type=int,default=30)
    ap.add_argument('--mode',choices=['synthetic','research'],required=True)
    args=ap.parse_args()
    from contextlib import ExitStack
    with ExitStack() as stack:
        db=stack.enter_context(closing(team_archive.open_db(args.db,read_only=True)))
        db.execute('BEGIN')
        pdb=stack.enter_context(closing(people.open_db(args.personnel_db,read_only=True))) if args.personnel_db else None
        if pdb is not None: pdb.execute('BEGIN')
        print(dump(report(db,args.team,timestamp(args.as_of),synthetic=args.mode=='synthetic',
                          personnel_db=pdb,season=args.season,half_life_days=args.half_life_days)))

if __name__=='__main__': main()
