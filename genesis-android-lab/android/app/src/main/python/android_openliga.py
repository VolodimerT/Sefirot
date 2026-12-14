"""Owner-enabled OpenLigaDB observations only; never forms a seal or an FT."""
from contextlib import closing
from datetime import datetime, timedelta, timezone
from email.utils import parsedate_to_datetime
import json
from secrets import randbelow
import re
import sqlite3
from research.genesis import forward as f, openliga_bridge as bridge

CACHE_CAP = 32 * 1024 * 1024
WAIT_GATE = 'SECOND_SOURCE_REQUIRED'
ATTRIBUTION = 'Data: OpenLigaDB (ODbL 1.0) — https://www.openligadb.de/'
PERIOD = timedelta(hours=6)
NORMAL = 'NORMAL_CADENCE'
RESERVED = 'RESERVED_BEFORE_REQUEST'
SERVER = 'SERVER_BACKOFF'
TRANSPORT = 'TRANSPORT_BACKOFF'
SCOPE = 'ROUND_VALIDATION_BACKOFF'
LEGACY = 'LEGACY_COOLDOWN'
CURRENT_GROUP = 'https://api.openligadb.de/getcurrentgroup/bl1'
AUTO_SELECTION = 'openliga-current-selection.json'
AUTO_WINDOW = timedelta(days=35)
NETWORK_CODES = frozenset(("DNS","NO_ROUTE","CONNECT_FAILED","CONNECT_TIMEOUT","HEADERS_TIMEOUT",
    "READ_TIMEOUT","TLS_CERTIFICATE","TLS_HANDSHAKE","ANDROID_PERMISSION","HTTPS_PROTOCOL",
    "ENCODING","BODY_LIMIT","BODY_DEADLINE","EMPTY_BODY","NETWORK_IO","ANDROID_TRANSPORT","ANDROID_BRIDGE"))
PRECONNECT_CODES = frozenset(("DNS","NO_ROUTE"))

class NetworkFault(OSError):
    def __init__(self, code, *, preconnect=False):
        self.code=code if code in NETWORK_CODES else 'ANDROID_BRIDGE'
        self.preconnect=preconnect is True and self.code in PRECONNECT_CODES
        super().__init__(self.code)


def season_start(now):
    # July 1 starts the candidate season. Berlin is UTC+02:00 on
    # July 1 for all supported seasons; no device tzdata dependency.
    summer = now.astimezone(timezone(timedelta(hours=2)))
    return summer.year - (summer.month < 7)


def auto_selection(raw, observed):
    f.check(isinstance(raw, bytes) and 0 < len(raw) <= 2048, 'Invalid current group size')
    group = f.read(raw)
    group_id = bridge.number(group['groupID'], 1, 2**63 - 1, 'group ID')
    matchday = bridge.number(group['groupOrderID'], 1, 34, 'matchday')
    return dict(season=season_start(observed), matchday=matchday, group_id=group_id,
                observed_utc=f.z(observed), sha256=f.sha(raw), url=CURRENT_GROUP)


def auto_cached(data):
    path = data / AUTO_SELECTION
    if not path.is_file():
        return None
    with path.open('rb') as handle:
        raw = handle.read(16385)
    f.check(len(raw) <= 16384, 'Invalid current group receipt')
    selected = f.read(raw)
    body = selected.pop('body')
    f.check(isinstance(body, str), 'Invalid current group body')
    now = f.clock()
    receipt_time = f.timestamp(selected['observed_utc'])
    f.check(selected['url'] == CURRENT_GROUP and
            isinstance(selected['sha256'], str) and f.HEX.fullmatch(selected['sha256']) and
            receipt_time <= now and selected == auto_selection(body.encode('utf-8'), receipt_time),
            'Invalid current group receipt')
    bridge.number(selected['group_id'], 1, 2**63 - 1, 'group ID')
    expected = season_start(now)
    if selected['season'] != expected:
        return None
    bridge.url(selected['season'], selected['matchday'])
    return selected


def auto_rows(rows, chosen, now):
    return all(row['group'].get('groupID') == chosen['group_id']
               and type(row['group'].get('groupID')) is int for row in rows.values()) and any(
        abs(f.timestamp(row['matchDateTimeUTC']) - now) <= AUTO_WINDOW for row in rows.values())



def config(data):
    path = data / 'openliga-watch.json'
    if not path.is_file():
        return None
    with path.open('rb') as handle:
        raw=handle.read(513)
    f.check(len(raw)<=512, 'Invalid provider configuration')
    value = f.read(raw)
    if value == {'automatic': True} and value.get('automatic') is True:
        return value
    f.check(set(value)=={'season','matchday'}, 'Invalid provider configuration')
    bridge.url(value['season'],value['matchday'])
    return value


def watch(data, season, matchday):
    bridge.url(season, matchday)
    bridge.save(data / 'openliga-watch.json', bridge.json_bytes(dict(season=season,matchday=matchday)), overwrite=True)
    return dict(status='OPENLIGA_WATCH_ENABLED', season=season, matchday=matchday, gate=WAIT_GATE)


def watch_automatic(data):
    bridge.save(data / 'openliga-watch.json', bridge.json_bytes({'automatic': True}), overwrite=True)
    return dict(status='OPENLIGA_WATCH_ENABLED', automatic=True, gate=WAIT_GATE)


def stop(data):
    (data/'openliga-watch.json').unlink(missing_ok=True)
    return dict(status='OPENLIGA_WATCH_DISABLED', gate=WAIT_GATE)


def android_transport(endpoint, etag):
    # Use platform trust anchors and hostname verification, not Python CA guesses.
    m=re.fullmatch(r'https://api\.openligadb\.de/(getmatchdata|getlastchangedate)/bl1/([0-9]{4})/([0-9]{1,2})',endpoint)
    f.check(endpoint == CURRENT_GROUP or m is not None,'Unexpected provider endpoint')
    try:
        from java import jclass
        client=jclass('org.sefirot.genesis.OpenLigaTransport')
        result=client.currentGroup() if endpoint == CURRENT_GROUP else client.get(m[1]=='getlastchangedate',int(m[2]),int(m[3]),etag)
        diagnostic=result.diagnostic()
        if diagnostic is not None:
            raise NetworkFault(str(diagnostic),preconnect=result.preconnect())
        headers={k:v for k,v in (('ETag',result.etag()),('Retry-After',result.retryAfter())) if v is not None}
        body=result.body()
        return result.status(),headers,None if body is None else bytes(x & 255 for x in body)
    except NetworkFault:
        raise
    except Exception:
        raise NetworkFault('ANDROID_BRIDGE') from None


def rate_state(path):
    if not path.is_file():
        return {'failures':0}
    with path.open('rb') as handle:
        raw=handle.read(4097)
    f.check(len(raw)<=4096, 'Invalid provider rate state')
    state=f.read(raw)
    f.check(type(state['failures']) is int and 0<=state['failures']<=5, 'Invalid failure state')
    return state


def finish(status, cache, season, day, *, selected=None):
    result=dict(status, gate=WAIT_GATE, attribution=ATTRIBUTION, season=season, matchday=day)
    if selected is not None:
        result['selection'] = selected
    if bridge.paths(cache,season,day)[1].is_file():
        rows, receipt=bridge.load_capture(cache,season,day)
        if selected is not None and not auto_rows(rows, selected, f.clock()):
            return result
        result['source']={'url':receipt['url'],'sha256':receipt['sha256'],
                          'observed_utc':receipt['retrieved_completed_utc']}
        # Display observations only. Never write predictor or worker input from this source.
        observed = f.timestamp(receipt['retrieved_completed_utc'])
        fixtures = []
        for row in rows.values():
            fixture = bridge.match_identity(row,season)
            if selected is not None:
                for side, key in (('home', 'team1'), ('away', 'team2')):
                    name = row[key].get('teamName')
                    if isinstance(name, str) and 0 < len(name) <= 96 and name.isprintable():
                        fixture[side + '_name'] = name
                try:
                    goals = bridge.regulation(row, observed)
                except (KeyError, TypeError, ValueError, OverflowError):
                    goals = None
                if goals is not None:
                    fixture['observed_score'] = goals
                    fixture['score_status'] = 'OPENLIGADB_UNCORROBORATED'
            fixtures.append(fixture)
        result['fixtures'] = fixtures
    return result


def round_http_floor(cache, rate, now):
    """Read round checkpoints with the same provider-wide precedence as sync."""
    provider_until = None
    if cache.is_dir():
        # v0.2 may have recorded a longer Retry-After only for a round. The
        # policy is league-wide, so it must also block lightweight endpoints.
        for item in cache.glob('*/*/attempt.json'):
            with item.open('rb') as handle:
                raw = handle.read(4097)
            f.check(len(raw) <= 4096, 'Invalid matchday rate checkpoint')
            saved = f.read(raw)
            if saved.get('status') != 'WAIT_HTTP':
                continue
            until = f.timestamp(saved['next_attempt_utc'])
            if now < until and (provider_until is None or until > provider_until[0]):
                provider_until = (until, saved.get('http_status'))
    if provider_until is not None and ('next_attempt_utc' not in rate or
            provider_until[0] >= f.timestamp(rate['next_attempt_utc'])):
        return provider_until
    return None


def sync_locked(data, transport):
    chosen=config(data)
    if chosen is None:
        return dict(status='OPENLIGA_WATCH_DISABLED',gate=WAIT_GATE)
    automatic = chosen.get('automatic') is True
    bad_cache = False
    try:
        selected = auto_cached(data) if automatic else None
    except (OSError,ValueError,KeyError,TypeError,AttributeError,OverflowError):
        selected = None
        bad_cache = True
    cache=data/'openliga-cache'
    path=data/'openliga-rate.json'
    rate=rate_state(path)
    now=f.clock()
    def make(status, **extra):
        if automatic and selected is None:
            return dict(status=status, **extra, gate=WAIT_GATE, attribution=ATTRIBUTION,
                        automatic=True, **({'cache_status':'UNAVAILABLE'} if bad_cache else {}))
        entry = selected if automatic else chosen
        try:
            answer = finish(dict(status=status, **extra), cache, entry['season'], entry['matchday'],
                            selected=selected)
        except (OSError,ValueError,KeyError,TypeError,AttributeError,OverflowError):
            if status != 'WAIT_COOLDOWN':
                raise
            # An unreadable display cache must not hide the independent rate floor.
            answer = dict(status=status, **extra, gate=WAIT_GATE, attribution=ATTRIBUTION,
                          cache_status='UNAVAILABLE')
        if automatic:
            answer['automatic'] = True
        return answer
    provider_until = round_http_floor(cache, rate, now)
    if provider_until is not None:
        until, http = provider_until
        return make('WAIT_COOLDOWN',next_attempt_utc=f.z(until),cooldown_reason=SERVER,
                    last_stage='matchday_snapshot',http_status=http)
    if 'next_attempt_utc' in rate and now < f.timestamp(rate['next_attempt_utc']):
        return make('WAIT_COOLDOWN', next_attempt_utc=rate['next_attempt_utc'],
                    cooldown_reason=rate.get('reason', LEGACY),
                    **{name:rate[name] for name in ('last_stage','http_status','last_attempt_utc','network_diagnostic','failure_count')
                       if name in rate})
    if bad_cache:
        return make('OPENLIGA_UNAVAILABLE')
    # Preserve observed evidence; pause rather than silently deleting it.
    size=sum(p.stat().st_size for p in cache.rglob('*.json') if p.is_file())
    if size+bridge.MAX_BYTES+8192> CACHE_CAP:
        return make('OPENLIGA_CACHE_LIMIT')
    stage = initial_stage = 'current_group' if automatic else 'change_marker'
    previous_route=rate.get('round_route','current')
    route=previous_route if automatic else 'manual'
    network_diagnostic=None
    preconnect=False

    def measured_request(endpoint, etag):
        nonlocal network_diagnostic,preconnect
        try:
            return transport(endpoint,etag)
        except NetworkFault as exc:
            network_diagnostic=exc.code
            preconnect=exc.preconnect
            raise

    def save_rate(failures=0, retry=None, *, reason=NORMAL, http_status=None, floor=None):
        # A first connection failure can retry only in the next normal six-hour
        # window. Server responses and repeated failures keep their backoff.
        exponent = max(0, failures-1) if reason == TRANSPORT else failures
        # If this attempt never resolved a route on the first request, it
        # cannot have produced an HTTP response. Do not compound the local
        # outage beyond normal six-hour pacing. Existing saved/server floors
        # are not erased; other failures retain their original policy.
        if reason == TRANSPORT and stage == initial_stage and preconnect and network_diagnostic in PRECONNECT_CODES:
            exponent=0
        delay = PERIOD*(2**min(exponent,4))+timedelta(seconds=randbelow(901))
        stamped = f.clock()
        if isinstance(retry, str) and retry:
            try:
                when = (stamped+timedelta(seconds=int(retry))) if retry.isascii() and 0<len(retry)<=12 and retry.isdecimal() else parsedate_to_datetime(retry)
                if when.tzinfo is not None:
                    delay=max(delay,when-stamped)
            except (ValueError,TypeError,OverflowError): pass
        next_time = stamped + delay
        if floor is not None:
            next_time = max(next_time, f.timestamp(floor))
        checkpoint=dict(failures=failures, next_attempt_utc=f.z(next_time), reason=reason,
                        last_stage=stage, last_attempt_utc=f.z(now), round_route=route)
        if http_status is not None:
            checkpoint['http_status'] = http_status
        if reason == TRANSPORT and network_diagnostic is not None:
            checkpoint['network_diagnostic']=network_diagnostic
        checkpoint['failure_count']=failures
        bridge.save(path, bridge.json_bytes(checkpoint), overwrite=True)
        return checkpoint['next_attempt_utc']

    def fail(status,http_status=None,retry=None,floor=None,reason=None):
        if reason is None:
            reason = SERVER if http_status is not None else SCOPE
        next_at=save_rate(min(rate['failures']+1,5),retry,reason=reason,
                          http_status=http_status,floor=floor)
        info={'next_attempt_utc':next_at,'cooldown_reason':reason,
              'last_stage':stage,'last_attempt_utc':f.z(now)}
        if http_status is not None:
            info['http_status']=http_status
        if reason == TRANSPORT and network_diagnostic is not None:
            info['network_diagnostic']=network_diagnostic
        info['failure_count']=min(rate['failures']+1,5)
        return make(status,**info)

    next_at=save_rate(rate['failures'],reason=RESERVED)
    try:
        if automatic:
            code, headers, raw = measured_request(CURRENT_GROUP, None)
            if code != 200:
                return fail('WAIT_HTTP', code, headers.get('Retry-After'))
            observed = f.clock()
            selected = auto_selection(raw, observed)
            # Bounded receipt plus exact raw body. Keep one selection snapshot only.
            selection = dict(selected, body=raw.decode('utf-8'))
            bridge.save(data / AUTO_SELECTION, bridge.json_bytes(selection), overwrite=True)
        entry = selected if automatic else chosen
        season, day = entry['season'], entry['matchday']
        settlement=None
        settlement_unavailable=False
        if automatic:
            from android_late_ft import choose,due_rounds,mark_selected
            current=(season,day)
            try:
                late=due_rounds(data,current,f.clock()) if previous_route!='settlement' else {}
                pick=choose(data,late,f.clock())
            except (ValueError,KeyError,TypeError,OverflowError,OSError,sqlite3.Error):
                # Damaged work in one lane cannot stop the current calendar.
                pick=None
                settlement_unavailable=True
            route='settlement' if pick else 'current'
            if pick:
                season,day=pick
                settlement=late[pick]
            # Persist target choice before dispatching the marker, retaining original reservation deadline.
            reserved=rate_state(path)
            reserved.update(round_route=route)
            bridge.save(path,bridge.json_bytes(reserved),overwrite=True)
            if pick:
                mark_selected(data,pick,f.clock())
        def successful(status, **extra):
            if settlement is not None:
                # The visible round remains the provider's current round; no forecast work is triggered.
                return make('SETTLEMENT_REFRESHED', round_route='settlement',
                            settlement_round={'season':season,'matchday':day,'status':status},**extra)
            if settlement_unavailable:
                extra['settlement_status']='RESEARCH_SETTLEMENT_UNAVAILABLE'
            return make(status,**extra)
        stage = 'change_marker'
        marker_file=cache/str(season)/str(day)/'change-marker.json'
        endpoint=bridge.url(season,day).replace('/getmatchdata/','/getlastchangedate/')
        code, headers, raw=measured_request(endpoint,None)
        if code!=200:
            return fail('WAIT_HTTP',code,headers.get('Retry-After'))
        f.check(isinstance(raw,bytes) and 0<len(raw)<=256,'Invalid change marker size')
        marker=json.loads(raw)
        f.check(isinstance(marker,str) and re.fullmatch(
            r'[0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9]{2}:[0-9]{2}:[0-9]{2}(?:\.[0-9]{1,7})?(?:Z|[+-][0-9]{2}:[0-9]{2})?',
            marker) is not None, 'Invalid provider change marker')
        datetime.fromisoformat(marker)
        if marker_file.is_file() and bridge.paths(cache,season,day)[1].is_file():
            with marker_file.open('rb') as handle:
                prior=f.read(handle.read(513))['marker']
            if marker==prior:
                rows=bridge.load_capture(cache,season,day)[0]
                if settlement is not None:
                    from android_late_ft import validate_round
                    validate_round(rows,settlement['group'])
                elif automatic and not auto_rows(rows, selected, f.clock()):
                    return fail('WAIT_CURRENT_GROUP_MATCH')
                return successful('PROVIDER_UNCHANGED', next_attempt_utc=save_rate())
        rejected_scope = False
        def checked_transport(endpoint, etag):
            nonlocal rejected_scope
            code, headers, raw = measured_request(endpoint, etag)
            if automatic and code == 200:
                f.check(isinstance(raw, bytes) and 0 < len(raw) <= bridge.MAX_BYTES,
                        'Invalid current matchday body')
                rows=bridge.parse_matches(raw,season,day)
                if settlement is not None:
                    from android_late_ft import validate_round
                    validate_round(rows,settlement['group'])
                else:
                    rejected_scope=not auto_rows(rows,selected,f.clock())
                f.check(not rejected_scope, 'Current group, season and fixtures do not agree')
            if automatic and code == 304:
                rows, _ = bridge.load_capture(cache, season, day)
                if settlement is not None:
                    from android_late_ft import validate_round
                    validate_round(rows,settlement['group'])
                else:
                    rejected_scope=not auto_rows(rows,selected,f.clock())
                f.check(not rejected_scope, 'Current group and stored fixtures do not agree')
            return code, headers, raw

        stage = 'matchday_snapshot'
        attempt=bridge.capture(cache,season,day,transport=checked_transport)
        if rejected_scope:
            return fail('WAIT_CURRENT_GROUP_MATCH')
        status=attempt['status']
        if status in {'CAPTURED','REVALIDATED_CACHE'}:
            bridge.save(marker_file,bridge.json_bytes({'marker':marker}),overwrite=True)
            return successful(status,next_attempt_utc=save_rate())
        if status=='WAIT_COOLDOWN':
            # The per-round bridge may have a longer Retry-After.
            until = max(f.timestamp(next_at), f.timestamp(attempt['next_attempt_utc']))
            return fail(status, attempt.get('http_status'), floor=f.z(until),
                        reason=SERVER if attempt.get('http_status') is not None else RESERVED)
        return fail(status, attempt.get('http_status'), floor=attempt.get('next_attempt_utc'),
                    reason=TRANSPORT if status=='WAIT_TRANSPORT' else None)
    except OSError:
        return fail('OPENLIGA_UNAVAILABLE',reason=TRANSPORT)
    except (ValueError, KeyError, TypeError, AttributeError, OverflowError, sqlite3.Error):
        return fail('OPENLIGA_UNAVAILABLE',reason=SCOPE)


def sync(data, transport=android_transport):
    try:
        with closing(sqlite3.connect(data/'openliga-operation.sqlite3',timeout=0)) as db:
            db.execute('BEGIN IMMEDIATE')
            return sync_locked(data,transport)
    except (OSError, ValueError, KeyError, TypeError, AttributeError, OverflowError, sqlite3.Error):
        return dict(status='OPENLIGA_UNAVAILABLE',gate=WAIT_GATE)


def research_observation(data, response):
    """Read-only resume under an existing provider cooldown, never transport."""
    state = response.get('status')
    if state not in {'CAPTURED','PROVIDER_UNCHANGED','REVALIDATED_CACHE','WAIT_COOLDOWN'}:
        return None
    chosen = config(data)
    if chosen is None:
        return None
    current = auto_cached(data) if chosen.get('automatic') is True else chosen
    if current is None or (response.get('season'),response.get('matchday')) != (
            current['season'],current['matchday']):
        return None
    season,day = current['season'],current['matchday']
    cache = data/'openliga-cache'
    rows, receipt = bridge.load_capture(cache,season,day)
    if chosen.get('automatic') and not auto_rows(rows,current,f.clock()):
        return None
    if response.get('source',{}).get('sha256') != receipt['sha256']:
        return None
    if state == 'WAIT_COOLDOWN':
        rate = rate_state(data/'openliga-rate.json')
        if rate.get('reason') not in {NORMAL, RESERVED} or response.get('cooldown_reason') != rate['reason'] or (
                f.clock() >= f.timestamp(rate['next_attempt_utc'])):
            return None
        _, _, attempt_path = bridge.paths(cache,season,day)
        with attempt_path.open('rb') as handle:
            raw=handle.read(4097)
        f.check(len(raw)<=4096,'Invalid research resume receipt')
        attempt = f.read(raw)
        at = f.timestamp(receipt['retrieved_started_utc'])
        if rate['reason'] == RESERVED and at < f.timestamp(rate['last_attempt_utc']):
            return None  # Do not resurrect a round that predates an interrupted request.
        committed = attempt.get('status') in {'CAPTURED','REVALIDATED_CACHE'} and (
            attempt.get('sha256')==receipt['sha256'])
        pointer_committed_only = attempt.get('status')=='ATTEMPT_PENDING' and (
            f.timestamp(attempt['attempted_utc'])==at)
        if not (committed or pointer_committed_only):
            return None
    return dict(season=season,matchday=day,source={'sha256':receipt['sha256']})
