"""Receipt view only. Does not create state or contact providers."""
from datetime import timedelta

from research.genesis import forward as f

def _last_failure(raw, clock):
    """Allowlisted facts from the local receipt; never infer a root cause."""
    from android_openliga import NETWORK_CODES, SERVER, SCOPE, TRANSPORT
    reason=raw.get('reason')
    count=raw['failures']
    if count<=0 or reason not in (SERVER,SCOPE,TRANSPORT):
        return None
    details=dict(reason=reason, failure_count=count)
    stage=raw.get('last_stage')
    if type(stage) is str and stage in ('current_group','change_marker','matchday_snapshot'):
        details['last_stage']=stage
    status=raw.get('http_status')
    if reason==SERVER and type(status) is int and 100<=status<=599:
        details['http_status']=status
    code=raw.get('network_diagnostic')
    if reason==TRANSPORT and type(code) is str and code in NETWORK_CODES:
        details['network_diagnostic']=code
    try:
        at=f.timestamp(raw.get('last_attempt_utc'))
        if at<=clock:
            details['last_attempt_utc']=f.z(at)
            details['elapsed_since_attempt_seconds']=int((clock-at).total_seconds())
    except (TypeError,ValueError,OverflowError):
        pass
    return details


def audit(data):
    from android_openliga import SERVER, rate_state, round_http_floor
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
        receipt = round_http_floor(data/'openliga-cache', raw, clock)
        if receipt is not None:
            until, http = receipt
            failure = dict(reason=SERVER, last_stage='matchday_snapshot')
            if type(http) is int and 100<=http<=599:
                failure['http_status'] = http
            rate = dict(state='WAIT_LOCAL_FLOOR', not_before=f.z(until), last_failure=failure)
        elif 'next_attempt_utc' in raw:
            until=f.timestamp(raw['next_attempt_utc'])
            rate=dict(state='WAIT_LOCAL_FLOOR' if clock<until else 'LOCAL_FLOOR_ELAPSED',not_before=f.z(until))
            failure=_last_failure(raw,clock)
            if failure is not None:
                rate['last_failure']=failure
    except (OSError,ValueError,UnicodeError,TypeError,KeyError,OverflowError):
        rate={'state':'UNAVAILABLE'}
    return dict(view='OFFLINE_SOURCE_AUDIT',snapshot=snap,rate=rate,
                request_made=False,fresh_https_verified=False,worker_execution_verified=False,
                verified=False,second_source_required=True)
