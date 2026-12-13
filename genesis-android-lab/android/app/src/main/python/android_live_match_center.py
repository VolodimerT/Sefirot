"""Read-only projection of exact local calendar identities and already proven seals."""
from math import isfinite
import re
import sqlite3
from research.genesis import forward as f
from genesis_strategic import summarize
import android_research_view as view

_IDS=re.compile(r'oldb:bl1:[0-9]{4}:[1-9][0-9]{0,18}\Z')
_ROLES=dict(zip(('chief_analyst','mathematician','tactician','scout','statistician','simulator',
                 'context_analyst','critic','researcher','historian','data_inspector','football_events_expert'),
                ('Главный аналитик','Математик','Тактик','Скаут','Статистик','Симулятор',
                 'Контекст','Критик','Исследователь','Историк','Инспектор данных','Футбольные события')))
_LINEAGE=dict(chief_analyst='BASELINE',mathematician='BASELINE',statistician='BASELINE',simulator='BASELINE',
              football_events_expert='BASELINE',historian='HISTORICAL_COVERAGE',data_inspector='SOURCE_COVERAGE',
              critic='CROSS_CUTTING_DIAGNOSTIC')

def _sources(data):
    try:
        cal=view.calendar(data)
    except (ValueError,KeyError,OSError,TypeError,sqlite3.Error):
        cal=dict(status='CALENDAR_UNAVAILABLE',fixtures=[])
    try:
        j=view.research(data,cal['fixtures'])
    except (ValueError,KeyError,OSError,TypeError,sqlite3.Error):
        j=dict(status='RESEARCH_UNAVAILABLE',recent=[])
    return cal,j

def live_index(data):
    cal,j=_sources(data)
    seen={}
    for row in cal['fixtures']+j['recent']:
        m=row['match']; mid=m['id']
        if _IDS.fullmatch(mid) and mid not in seen:
            seen[mid]=dict(id=mid,title=f"{m['kickoff'][:10]} · {m['home_name']} — {m['away_name']}")
    return dict(view='MATCH_CENTER_INDEX',scope='LOCAL_RESEARCH',items=list(seen.values()),next_offset=None)

def _prob(v):
    return type(v) in (int,float) and isfinite(v) and 0<=v<=1

def build_frozen_match(mid,cal,j):
    if not isinstance(mid,str) or not _IDS.fullmatch(mid):
        raise ValueError('Нужен точный OpenLigaDB ID')
    current=[x for x in cal['fixtures'] if x['identity']['id']==mid]
    saved=[x for x in j.get('recent',[]) if x['identity']['id']==mid]
    if len(current)>1 or len(saved)>1:
        raise ValueError('Найдены конфликтующие записи матча')
    if not (saved or current):
        raise ValueError('Матч отсутствует в локальном календаре и журнале')
    chosen=(saved or current)[0]
    m=chosen['identity']; display=chosen['match']
    if any(display.get(k)!=v for k,v in m.items()):
        raise ValueError('Отображаемая и исходная идентификация матча различаются')
    out=dict(view='MATCH_CENTER',match=display,outcomes=None,archive_context=None,score_model=None,
        strategy=None,verified=False,limitations=['Один источник; независимая сверка не пройдена.',
        'Текущие составы, тактика и котировки не подтверждены.'],
        provenance=dict(scope='LOCAL_RESEARCH',source='OpenLigaDB · ODbL 1.0',prediction_status='ABSTAIN',
                        verified_gate='SECOND_SOURCE_REQUIRED',calendar_status=cal['status']))
    limits=out['limitations']
    if cal['status']=='STALE_ROUND':
        limits.append('Снимок календаря устарел; карточка не подтверждает актуальность расписания.')
    if not saved:
        limits.append('Нет предматчевого прогноза с подтверждённой локальной записью.')
        return out
    row=saved[0]
    if (current and current[0]['identity']!=m):
        limits.append('Идентификация в текущем календаре и предматчевой записи различается.')
        return out
    seen,cut,stamp,kick=map(f.timestamp,(row['source_at'],row['as_of'],row['recorded_at'],m['kickoff']))
    if not seen<=cut<=stamp<kick:
        limits.append('Нарушена хронология сохранённой записи; вероятности скрыты.')
        return out
    strategy=summarize(row); p=dict(row['probabilities']); out['outcomes']=p
    out['provenance'].update(cutoff=row['as_of'],recorded_at=row['recorded_at'],
        source_observed_at=row['source_at'],history_count=row['history_rows'],forecast_digest=row['forecast_digest'],
        prediction_status='FROZEN_RESEARCH')
    limits.append('Предматчевые вероятности показаны без пересчёта и без калибровки.')
    exact=row['intelligence'].get('simulator',{})
    if exact.get('status')=='SCENARIO_ONLY' and exact.get('method')=='BASELINE_FT_MASS':
        event=exact.get('exact',{}); k=('HOME_WIN','DRAW','AWAY_WIN','OVER_2_5','BTTS','SCORELESS_FT')
        if all(_prob(event.get(v)) for v in k) and all(abs(event[u]-p[v])<=1e-9 for u,v in zip(k[:3],('HOME','DRAW','AWAY'))) and event[k[-1]]<=p['DRAW']+1e-9:
            out['score_model']=dict(name='События из сохранённой базовой модели',over_2_5=event['OVER_2_5'],both_teams_score=event['BTTS'])
        else:
            limits.append('Сохранённые голевые оценки не согласуются с 1X2 и скрыты.')
    groups={}
    for r,v in strategy['roles'].items():
        if v['status']=='EVIDENCE':
            groups.setdefault(_LINEAGE.get(r,'UNCONFIRMED'),[]).append(r)
    out['strategy']=dict(roles=[dict(id=r,label=_ROLES[r],status=v['status']) for r,v in strategy['roles'].items()],
       evidence_groups=groups,independent_corroborations=0,conclusion=(
       'Выводы Совета используют общие данные. Группы аргументов не повышают вероятность и не считаются независимыми. '
       + ('Два ведущих исхода отличаются менее чем на 10 п.п.' if strategy['leader_gap']<.10 else
          'Межмодельное сравнение на одинаковой выборке для этой записи отсутствует.')))
    return out

def live_detail(data,mid):
    return build_frozen_match(mid,*_sources(data))
