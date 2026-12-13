"""Projection of admitted Match Center evidence. No data fetch, fit or write."""
from math import fsum, isfinite

_KEYS = ('HOME', 'DRAW', 'AWAY')
_ROLES = {
    'chief_analyst':'Главный аналитик', 'mathematician':'Математик',
    'statistician':'Статистик', 'simulator':'Симулятор',
    'football_events_expert':'Футбольные события', 'historian':'Историк',
    'data_inspector':'Инспектор данных', 'critic':'Критик',
}
_LINEAGE = {
    'BASELINE': ('Сохранённая модель', frozenset(('chief_analyst','mathematician','statistician','simulator','football_events_expert'))),
    'HISTORICAL_COVERAGE': ('Охват истории', frozenset(('historian',))),
    'SOURCE_COVERAGE': ('Статус источника', frozenset(('data_inspector',))),
    'CROSS_CUTTING_DIAGNOSTIC': ('Ограничения вывода', frozenset(('critic',))),
}

def _group(label, roles, predictive=False):
    return dict(label=label, roles=list(roles), count=len(roles), predictive=predictive)

def _gap(v):
    if (type(v) is not dict or set(v)!=set(_KEYS) or
            not all(type(x) in (int,float) and isfinite(x) and 0<=x<=1 for x in v.values())
            or abs(fsum(v.values())-1)>1e-9):
        return None
    first,second,*_ = sorted(v.values(), reverse=True)
    return round((first-second)*100, 2)

def explain(card):
    """Read only the previous card's accepted projection, never its result label."""
    p=card['provenance']
    archive=p['scope']=='ARCHIVE_REPLAY'
    live=p['scope']=='LOCAL_RESEARCH'
    if not (archive or live) or card.get('verified') is not False:
        raise ValueError('Неизвестный контур GENESIS CORE')
    gap=_gap(card.get('outcomes'))
    expected='RETROSPECTIVE' if archive else 'FROZEN_RESEARCH'
    modeled=gap is not None and p['prediction_status']==expected
    status=('ARCHIVE_CALCULATED' if archive else 'SEALED_RESEARCH') if modeled else 'ABSTAIN'
    basis=('ARCHIVE_DATE_PROXY' if archive else 'FROZEN_LOCAL_RECORD') if modeled else 'NO_ADMITTED_PREDICTION'
    caption={
        'ARCHIVE_CALCULATED':'Ретроспективный расчёт по архиву; отсечка за два календарных дня.',
        'SEALED_RESEARCH':'Исходные вероятности из сохранённой предматчевой записи; без пересчёта.',
        'ABSTAIN':'В этом контуре нет расчёта, который карточка может показать.',
    }[status]
    n=p.get('history_count')
    n=n if type(n) is int and n>=0 else None
    groups=[]
    limitations=[]
    if archive:
        if modeled:
            groups.append(_group('Голевая модель Poisson', ('Распределение счёта и 1X2',), True))
        if n:
            groups.append(_group('Контекст из того же архива', ('Статистика команд','История встреч')))
        limitations.append('Один архив; время первой публикации результатов неизвестно.')
        if not modeled:
            limitations.append('Не выполнен порог истории одной из команд: модель не строилась.')
    elif modeled:
        strategy=card.get('strategy')
        lineages=strategy.get('evidence_groups') if isinstance(strategy,dict) else None
        lineages=lineages if isinstance(lineages,dict) else {}
        for code,(label,allowed) in _LINEAGE.items():
            role_ids=lineages.get(code,[])
            if type(role_ids) is not list: continue
            names=tuple(label for key,label in _ROLES.items() if key in allowed and key in role_ids)
            if names:
                groups.append(_group(label, names, code=='BASELINE'))
        if not any(x['predictive'] for x in groups):
            groups.insert(0,_group('Сохранённая модель',('Исходный вектор 1X2',),True))
        limitations.append('Аргументы Совета не являются отдельными прогнозами и не изменяют вероятности.')
    else:
        limitations.append('Без допустимой предматчевой записи вероятности не показаны.')
    if live:
        limitations.append('Второй независимый источник не подтверждён; VERIFIED не присваивается.')
    return dict(view='GENESIS_CORE',status=status,basis=basis,basis_text=caption,history_count=n,
                source=p['source'], cutoff=p.get('cutoff') if modeled or archive else None,
                leader_gap_pp=gap if modeled else None,
                evidence_groups=groups, independent_corroborations=0,
                model_changed=False,limitations=limitations)
