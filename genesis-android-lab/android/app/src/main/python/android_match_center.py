"""Unified read-only cards. Historical date proxy, never a live or VERIFIED admission."""
from datetime import date, timedelta
from math import exp, log, isfinite
import re

from android_archive_coverage import coverage
from android_historical_tables import LEAGUES, SEASONS, add, archive, fold
from research.genesis.forecast import _summary
from research.genesis import forward as f
from sefirot.contracts import Policy
from sefirot.probability import distribution, goal_thresholds
from paper_score_projection import project_paper
from score_risk import summarize_score_risk

_DAY = re.compile(r'\d{4}-\d{2}-\d{2}\Z')
_BASE_LIMITS = [
    'Ретроспектива, не сохранённый до игры прогноз. Время публикации архивных результатов неизвестно.',
    'Составы, травмы, тренер и тактика этой встречи не подтверждены.',
    'Без коэффициентов и оценки по Policy v21.2. В VERIFIED не записывается.',
]

def _query(value):
    if not isinstance(value,str) or len(value)>80 or not all(c.isprintable() for c in value):
        raise ValueError('Некорректный поисковый запрос')
    return fold(value.strip())

def archive_index(league,season,query='',offset=0):
    if league not in LEAGUES or season not in SEASONS or type(offset) is not int or not 0<=offset<=400:
        raise ValueError('Некорректный фильтр архива')
    needle=_query(query)
    catalog,meta,groups=archive()
    rows=[r for r in reversed(groups[league,season]) if not needle or needle in fold(' '.join((r[0],r[3],r[5])))]
    return dict(view='MATCH_CENTER_INDEX', scope='HISTORICAL',league=league,season=season,query=query,total=len(rows),offset=offset,
                next_offset=offset+45 if len(rows)>offset+45 else None,
                items=[dict(id=r[1],title=f'{r[0]} · {r[3]} — {r[5]}') for r in rows[offset:offset+45]])

def opponents(rows,tid):
    x=dict(total=[0]*6,home=[0]*6,away=[0]*6,recent=[])
    for day,_,hid,hn,aid,an,h,a in rows:
        if tid not in (hid,aid):
            continue
        gf,ga,side,opp=(h,a,'home',an) if tid==hid else (a,h,'away',hn)
        add(x['total'],gf,ga)
        add(x[side],gf,ga)
        x['recent'].append(dict(date=day,opponent=opp,gf=gf,ga=ga))
    x['recent']=list(reversed(x['recent'][-5:]))
    return x

def calculation(eligible,cutoff,home,away):
    """Same rate formula as the base Poisson; historical proxy, distinct from runtime."""
    policy=Policy()
    # Guard the numerical entry point too, not just the archive card caller.
    # Never produce a prior-only forecast for an unknown or undersampled club.
    if type(cutoff) is not date or not isinstance(home, str) or not isinstance(away, str) or not home or not away or home == away:
        raise ValueError('Недопустимая пара или дата отсечения')
    eligible=tuple(eligible)
    counts={home:0,away:0}
    seen=set()
    fixtures=set()
    date_min=date.fromordinal(max(1,cutoff.toordinal()-policy.history_days))
    for r in eligible:
        day=date.fromisoformat(r[0])
        # Only the deduplication key is unordered; model inputs keep home and away.
        fixture=(day,*sorted((r[2],r[4])))
        if not date_min<=day<=cutoff or r[1] in seen or fixture in fixtures or r[2]==r[4]:
            raise ValueError('Дубли или матч за пределами исторического окна')
        seen.add(r[1])
        fixtures.add(fixture)
        for team in counts:
            counts[team]+=team in (r[2],r[4])
    if min(counts.values())<max(8,policy.min_team_games):
        raise ValueError('Недостаточно архивных матчей одной из команд')
    w=[exp(-log(2)*(cutoff-date.fromisoformat(r[0])).days/policy.half_life_days) for r in eligible]
    prior=policy.prior_games
    total=sum(w)
    lh=(sum(p*r[6] for p,r in zip(w,eligible))+prior*1.35)/(total+prior)
    la=(sum(p*r[7] for p,r in zip(w,eligible))+prior*1.10)/(total+prior)
    avg=(lh+la)/2
    def rate(t):
        sub=[(p,r[6],r[7]) if t==r[2] else (p,r[7],r[6])
             for p,r in zip(w,eligible) if t in (r[2],r[4])]
        weight=sum(p for p,_,_ in sub)+prior
        return ((sum(p*h for p,h,_ in sub)+prior*avg)/weight,
                (sum(p*a for p,_,a in sub)+prior*avg)/weight)
    h_att,h_def=rate(home); a_att,a_def=rate(away)
    rates=(min(12.,max(.05,(h_att+a_def)/2*lh/avg)),min(12.,max(.05,(a_att+h_def)/2*la/avg)))
    mass,tail=distribution(*rates)
    if tail>policy.max_tail:
        raise ValueError('Хвост распределения превышает допустимый предел')
    a=_summary(mass)
    p=a.pop('outcomes')
    a.update(name='Poisson · историческая проверка',tail_bound=tail,individual_totals=goal_thresholds(mass),paper=project_paper(mass),
             risk=summarize_score_risk(mass,tail_bound=tail))
    return p,a

def archived_match(mid):
    if not isinstance(mid,str) or len(mid)>160:
        raise ValueError('Некорректный ID матча')
    fields=mid.split(':')
    if len(fields)!=5 or fields[0]!='openfootball' or fields[1] not in LEAGUES or fields[2] not in SEASONS:
        raise ValueError('ID не относится к архиву OpenFootball')
    _,lg,season,_,_=fields
    catalog,meta,groups=archive()
    target=next((r for r in groups[lg,season] if r[1]==mid),None)
    if target is None:
        raise ValueError('Матч отсутствует в архиве')
    day,mid,home,hn,away,an,h,a=target
    cutoff=date.fromisoformat(day)-timedelta(days=2)
    date_min=cutoff-timedelta(days=730)
    rows=sorted(r for s in SEASONS for r in groups[lg,s] if date_min.isoformat()<=r[0]<=cutoff.isoformat())
    hp=opponents(rows,home);ap=opponents(rows,away)
    prior_meetings=[dict(date=r[0],home_name=r[3],away_name=r[5],home=r[6],away=r[7])
                    for r in reversed(rows) if {r[2],r[4]}=={home,away}][:5]
    n=min(hp['total'][0],ap['total'][0])
    p=model=None
    why=list(_BASE_LIMITS)
    if n>=max(8,Policy().min_team_games):
        p,model=calculation(rows,cutoff,home,away)
    else:
        why.append('Недостаточно архивных матчей одной из команд: расчёт не выполнен.')
    strategy=dict(conclusion=('Домашние/выездные показатели, история встреч и модель получены из одного архива, '
                               'их нельзя считать независимыми подтверждениями.'),
                  independent_corroborations=0,roles=[],event_status='NO_MATCH_EVENT_EVIDENCE')
    return dict(view='MATCH_CENTER',match=dict(id=mid,league=lg,home_name=hn,away_name=an,date=day),
                outcomes=p,score_model=model,archive_context=dict(home=hp,away=ap,meetings=prior_meetings),
                archive_coverage=coverage(lg,cutoff,home,away,exact_ids=True),
                strategy=strategy,provenance=dict(scope='ARCHIVE_REPLAY',source='OpenFootball · CC0 1.0',
                    cutoff=cutoff.isoformat(),history_count=len(rows),prediction_status='RETROSPECTIVE' if p else 'ABSTAIN',
                    snapshot_sha256=meta[lg,season]['sha256'],source_commit=catalog['source_commit']),
                limitations=why,archived_score=[h,a],verified=False)

def index(data,payload):
    if payload.get('scope')=='archive':
        return archive_index(payload.get('league'),payload.get('season'),payload.get('query',''),payload.get('offset',0))
    from android_live_match_center import live_index
    return live_index(data)

def detail(data,mid):
    if isinstance(mid,str) and mid.startswith('openfootball:'):
        card=archived_match(mid)
    else:
        from android_live_match_center import live_detail
        card=live_detail(data,mid)
    from android_genesis_core import explain
    # The explainer must not even receive a completed score, raw fixture,
    # target identity, current results, or arbitrary metadata.
    raw=card['provenance']
    if card.get('verified') is not False or type(raw) is not dict:
        raise ValueError('Недопустимый вход GENESIS CORE')
    channel=raw.get('scope')
    if type(channel) is not str or channel not in ('ARCHIVE_REPLAY','LOCAL_RESEARCH'):
        raise ValueError('Неизвестный контур GENESIS CORE')
    archived=channel=='ARCHIVE_REPLAY'
    admitted='RETROSPECTIVE' if archived else 'FROZEN_RESEARCH'
    status=raw.get('prediction_status')
    if type(status) is not str or status not in ('ABSTAIN',admitted):
        raise ValueError('Неизвестный статус GENESIS CORE')
    expected_source='OpenFootball · CC0 1.0' if archived else 'OpenLigaDB · ODbL 1.0'
    if type(raw.get('source')) is not str or raw['source']!=expected_source:
        raise ValueError('Неизвестный источник GENESIS CORE')
    scope=dict(scope=channel,source=expected_source,prediction_status=status)
    if 'history_count' in raw:
        n=raw['history_count']
        if type(n) is not int or not 0<=n<=1_000_000:
            raise ValueError('Недопустимый размер истории GENESIS CORE')
        scope['history_count']=n
    if 'cutoff' in raw:
        cutoff=raw['cutoff']
        if type(cutoff) is not str or len(cutoff)>32:
            raise ValueError('Недопустимая дата отсечения GENESIS CORE')
        if archived:
            if not _DAY.fullmatch(cutoff) or date.fromisoformat(cutoff).isoformat()!=cutoff:
                raise ValueError('Недопустимая архивная дата отсечения GENESIS CORE')
        else:
            f.timestamp(cutoff)
        scope['cutoff']=cutoff
    outcomes=card.get('outcomes')
    vector_keys=('HOME','DRAW','AWAY')
    vector=({key:outcomes[key] for key in vector_keys}
            if type(outcomes) is dict and set(outcomes)==set(vector_keys)
            and all(type(v) in (int,float) and isfinite(v) and 0<=v<=1 for v in outcomes.values()) else None)
    strategy=card.get('strategy')
    raw_groups=strategy.get('evidence_groups') if isinstance(strategy,dict) else None
    allowed_groups=dict(BASELINE=('chief_analyst','mathematician','statistician','simulator','football_events_expert'),
                        HISTORICAL_COVERAGE=('historian',),SOURCE_COVERAGE=('data_inspector',),CROSS_CUTTING_DIAGNOSTIC=('critic',))
    groups={k:[r for r in allowed if r in raw_groups[k]] for k,allowed in allowed_groups.items()
            if isinstance(raw_groups,dict) and type(raw_groups.get(k)) is list}
    safe=dict(provenance=scope,outcomes=vector,verified=False,
              strategy=dict(evidence_groups=groups))
    return dict(card,core=explain(safe))
