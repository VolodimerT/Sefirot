"""Receipt view only. Does not create state or contact providers."""
from datetime import timedelta

from research.genesis import forward as f


def audit(data):
    from android_openliga import rate_state
    from android_research_view import calendar
    clock=f.clock()
    try:
        current=calendar(data)
        status=current.get('status')
        if status=='OPENLIGA_WATCH_DISABLED':
            snap={'state':'DISABLED'}
        elif status=='NO_ROUND_SNAPSHOT':
            snap={'state':'ABSENT'}
        elif status in ('CACHED_ROUND','STALE_ROUND'):
            obtained=f.timestamp(current['observed_at'])
            if obtained>clock:
                raise ValueError('Future snapshot')
            items=current['fixtures']
            snap=dict(state='STALE' if clock-obtained>timedelta(hours=12) else 'RECENT_LOCAL',
                      observed_at=f.z(obtained),fixtures=len(items),
                      scheduled_future=sum(x['status']=='SCHEDULED' and
                                           f.timestamp(x['identity']['kickoff'])>clock for x in items),
                      finished_single_source=sum(x['status']=='FINISHED_SINGLE_SOURCE' for x in items))
        else:
            snap={'state':'UNAVAILABLE'}
    # A hash-valid cached body can still contain non-object FT entries.
    # Do not count a partial snapshot; preserve independent local rate evidence.
    except (OSError,ValueError,UnicodeError,TypeError,KeyError,OverflowError,AttributeError):
        snap={'state':'UNAVAILABLE'}
    try:
        raw=rate_state(data/'openliga-rate.json')
        rate={'state':'NO_LOCAL_RECEIPT'}
        if 'next_attempt_utc' in raw:
            until=f.timestamp(raw['next_attempt_utc'])
            rate=dict(state='WAIT_LOCAL_FLOOR' if clock<until else 'LOCAL_FLOOR_ELAPSED',not_before=f.z(until))
    except (OSError,ValueError,UnicodeError,TypeError,KeyError,OverflowError):
        rate={'state':'UNAVAILABLE'}
    return dict(view='OFFLINE_SOURCE_AUDIT',snapshot=snap,rate=rate,
                request_made=False,fresh_https_verified=False,worker_execution_verified=False,
                verified=False,second_source_required=True)
