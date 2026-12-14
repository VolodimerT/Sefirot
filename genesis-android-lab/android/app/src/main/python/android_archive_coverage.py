"""Read-only archive coverage audit. Never admits a live forecast or merges club IDs."""
from datetime import date, timedelta
from android_historical_tables import archive, fold, LEAGUES, SEASONS, PIN
from sefirot.contracts import Policy


def coverage(league, cutoff, home, away, *, warning_age_days=30, exact_ids=False):
    if league not in LEAGUES or type(cutoff) is not date or type(warning_age_days) is not int or not 1 <= warning_age_days <= 365:
        raise ValueError('Некорректные параметры аудита')
    for q in (home, away):
        if type(q) is not str or not q.strip() or len(q)>160 or not q.isprintable():
            raise ValueError('Некорректный идентификатор команды')
    _, _, groups=archive()
    rows=[r for s in SEASONS for r in groups[league,s] if r[0]<=cutoff.isoformat()]
    start=(date.fromordinal(max(1,cutoff.toordinal()-Policy().history_days))).isoformat()
    teams={}
    for r in rows:
        for i in (2,4):
            x=teams.setdefault(r[i], {'names':set(),'dates':[]})
            x['names'].add(r[i+1]);x['dates'].append(r[0])
    def find(q):
        needle=fold(q.strip())
        exact=[k for k,v in teams.items() if k==q]
        if not exact and needle and not exact_ids:
            exact=[k for k,v in teams.items() if any(fold(n)==needle for n in v['names'])]
        possible=[k for k,v in teams.items() if needle and any(needle in fold(n) for n in v['names'])]
        def record(k):
            v=teams[k]; last=max(v['dates']);age=(cutoff-date.fromisoformat(last)).days
            n=sum(d>=start for d in v['dates'])
            return dict(team_id=k,names=sorted(v['names']),last_match=last,age_days=age,window_matches=n,
                        flags=(['INSUFFICIENT_HISTORY'] if n<max(8,Policy().min_team_games) else [])+(['STALE_HISTORY'] if age>warning_age_days else []))
        # Substring matches are suggestions only, not identity evidence.
        if len(exact)!=1:
            return dict(query=q,status='AMBIGUOUS_ID' if len(exact)>1 else 'UNRESOLVED_ID',suggestions=[record(k) for k in sorted(set(exact+possible))])
        info=record(exact[0]);return dict(query=q,status='EXACT_ARCHIVE_ID',**info)
    h,a=find(home),find(away)
    flags=[]
    for x in (h,a):
        if x['status']!='EXACT_ARCHIVE_ID':flags.append(x['status'])
        else:flags.extend(x['flags'])
    if h.get('team_id') and h.get('team_id')==a.get('team_id'):flags.append('SAME_TEAM')
    latest=max((r[0] for r in rows),default=None)
    return dict(scope='ARCHIVE_COVERAGE_AUDIT',league=league,cutoff=cutoff.isoformat(),archive_sha256=PIN,
                latest_league_match=latest,league_age_days=(cutoff-date.fromisoformat(latest)).days if latest else None,
                warning_age_days=warning_age_days,home=h,away=a,flags=sorted(set(flags)),
                live_admission=False,verified=False,forecast_created=False,
                note='Историческое покрытие не подтверждает свежий календарь или предматчевые данные. Порог возраста диагностический, не критерий модели.')
