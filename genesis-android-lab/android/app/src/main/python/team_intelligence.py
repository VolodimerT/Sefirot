"""Read-only descriptive team form, never a prediction or admission path."""

from collections import defaultdict
from datetime import date, datetime, timezone
import math
import re

SCHEMA = 'genesis-team-intelligence-v1'
MIN_OPPONENT_MATCHES = 3
PRIOR_MATCHES = 5
SOURCE_SHA = re.compile(r'[0-9a-f]{64}')


def _utc(value):
    if isinstance(value, str):
        value = datetime.fromisoformat(value)
    if not isinstance(value, datetime) or value.tzinfo is None or value.utcoffset() is None:
        raise ValueError('timezone-aware timestamp required')
    return value.astimezone(timezone.utc)


def _iso(value):
    return value.isoformat(timespec='microseconds').replace('+00:00', 'Z')


def _goals(value):
    return type(value) is int and 0 <= value <= 30


def _pts(gf, ga):
    return 3 if gf > ga else 1 if gf == ga else 0


def _tally(rows):
    count = len(rows)
    points = sum(_pts(r['gf'], r['ga']) for r in rows)
    net = sum(r['gf'] - r['ga'] for r in rows)
    return dict(matches=count, wins=sum(r['gf'] > r['ga'] for r in rows),
                draws=sum(r['gf'] == r['ga'] for r in rows),
                losses=sum(r['gf'] < r['ga'] for r in rows),
                goals_for=sum(r['gf'] for r in rows), goals_against=sum(r['ga'] for r in rows),
                points=points, points_per_match=round(points/count, 6) if count else None,
                goal_difference_per_match=round(net/count, 6) if count else None)


def _check_recent(recent):
    if type(recent) is not int or not 3 <= recent <= 20:
        raise ValueError('recent window must be between 3 and 20 matches')


def _profile(rows, team, cutoff, scope, chronology, recent):
    rows.sort(key=lambda r: (r['at'], r['id']))
    points, all_points, team_rows = defaultdict(list), [0, 0], []
    used_ids = set()
    start = 0
    while start < len(rows):
        end = start + 1
        while end < len(rows) and rows[start]['at'] == rows[end]['at']:
            end += 1
        # Do not let simultaneous/same-date matches influence each other's profiles.
        group = rows[start:end]
        for r in group:
            if r['id'] in used_ids:
                raise ValueError('duplicate fixture ID within cohort')
            used_ids.add(r['id'])
            if team not in (r['home'], r['away']):
                continue
            home = team == r['home']
            opponent = r['away'] if home else r['home']
            gf, ga = (r['hg'], r['ag']) if home else (r['ag'], r['hg'])
            n, prior = len(points[opponent]), all_points[1]
            baseline = all_points[0]/prior if prior else None
            opponent_ppg = None if n < MIN_OPPONENT_MATCHES or baseline is None else (
                sum(points[opponent]) + PRIOR_MATCHES*baseline) / (n + PRIOR_MATCHES)
            adj = _pts(gf, ga) + opponent_ppg - baseline if opponent_ppg is not None else None
            ht = r.get('ht')
            if ht is not None and not home:
                ht = ht[::-1]
            team_rows.append(dict(id=r['id'], when=r['at'], venue='HOME' if home else 'AWAY',
                                  opponent=opponent, gf=gf, ga=ga, ht=ht,
                                  opponent_prior_matches=n,
                                  opponent_prior_ppg=None if opponent_ppg is None else round(opponent_ppg, 6),
                                  league_prior_ppg=None if baseline is None else round(baseline, 6),
                                  adjusted_points=None if adj is None else round(adj, 6),
                                  source_sha256=r['source_sha256']))
        for r in group:
            ph, pa = _pts(r['hg'], r['ag']), _pts(r['ag'], r['hg'])
            points[r['home']].append(ph)
            points[r['away']].append(pa)
            all_points[0] += ph + pa
            all_points[1] += 2
        start = end
    form = team_rows[-recent:]
    comparable = [r for r in form if r['adjusted_points'] is not None]
    contexts = {k: [] for k in ('leading_at_half', 'level_at_half', 'trailing_at_half')}
    for row in team_rows:
        if row['ht'] is not None:
            h, a = row['ht']
            contexts['leading_at_half' if h > a else 'level_at_half' if h == a else 'trailing_at_half'].append(row)
    ht_n = sum(map(len, contexts.values()))
    return dict(schema=SCHEMA, scope=scope, training_eligible=False, corroborated=False,
                historical_data_complete=False, as_of=cutoff, team=team, chronology=chronology,
                overall=_tally(team_rows),
                home=_tally([r for r in team_rows if r['venue'] == 'HOME']),
                away=_tally([r for r in team_rows if r['venue'] == 'AWAY']),
                recent=dict(window=recent, **_tally(form),
                            adjusted=dict(status='DESCRIPTIVE' if len(comparable) >= 3 else 'INSUFFICIENT_HISTORY',
                                          eligible_matches=len(comparable),
                                          unadjusted_ppg_same_subset=_tally(comparable)['points_per_match'],
                                          opponent_adjusted_ppg=(round(math.fsum(r['adjusted_points'] for r in comparable)/len(comparable), 6)
                                                                 if len(comparable) >= 3 else None),
                                          method='earned points + shrinkage-adjusted opponent prior points per match - prior league points per match',
                                          adjustment_range='Unbounded descriptive index; not constrained to 0–3 or a probability.',
                                          opponent_min_matches=MIN_OPPONENT_MATCHES,
                                          shrinkage_prior_matches=PRIOR_MATCHES),
                            observations=form),
                game_context=dict(status='DESCRIPTIVE_SCORE_STATE_ONLY' if ht_n else 'MISSING_HALFTIME_SCORES',
                                  matches_with_halftime=ht_n, matches_in_profile=len(team_rows),
                                  by_halftime_state={k: _tally(v) for k,v in contexts.items()} if ht_n else {}),
                coverage=dict(match_results='PRESENT' if team_rows else 'MISSING', pressing='MISSING_EVENT_DATA',
                              counterattacks='MISSING_EVENT_DATA', possession='MISSING_EVENT_DATA',
                              formations='MISSING_FORMATION_DATA', injuries='MISSING_AVAILABILITY_DATA',
                              tactical_style='NOT_INFERRED_FROM_SCORES'),
                source_hashes=sorted({r['source_sha256'] for r in team_rows}),
                comparison_pool_hashes=sorted({r['source_sha256'] for r in rows}))


def archive_profile(db, team, cutoff, *, recent=8):
    """Use ingested OpenLigaDB receipts available at cutoff. Never creates/mutates tables."""
    _check_recent(recent)
    asof = _utc(cutoff)
    if not isinstance(team, str) or re.fullmatch(r'[1-9][0-9]{0,11}', team) is None:
        raise ValueError('OpenLigaDB numeric team ID required')
    data = db.execute('''
        SELECT m.id,m.kickoff,m.home,m.away,m.hg,m.ag,m.receipt_sha,r.observed,r.available,
               m.season,r.season
        FROM genesis_team_archive_match m
        JOIN genesis_team_archive_receipt r ON m.receipt_sha=r.sha
    ''')
    rows = []
    for mid, kickoff, home, away, hg, ag, sha, observed, available, season, receipt_season in data:
        kt, seen, ready = _utc(kickoff), _utc(observed), _utc(available)
        if season != receipt_season or kt >= seen or seen > ready:
            raise ValueError('archive chronology integrity error')
        if not _goals(hg) or not _goals(ag) or home == away or SOURCE_SHA.fullmatch(sha) is None:
            raise ValueError('archive data integrity error')
        if ready <= asof and kt < asof:
            rows.append(dict(id=mid, at=_iso(kt), home=home, away=away,
                             hg=hg, ag=ag, source_sha256=sha))
    return _profile(rows, team, _iso(asof), 'OPENLIGADB_RECEIPT_RESEARCH_ONLY',
                    'Eligible at report cutoff by local receipt; opponent history uses earlier kickoff order within that eligible archive, not proof of earlier publication.', recent)


def date_proxy_profile(rows, team, cutoff, *, recent=8):
    """Offline CC0 historical date proxy; never fabricates kickoff/receipt timestamps."""
    _check_recent(recent)
    if type(cutoff) is not date or not isinstance(team, str):
        raise ValueError('OpenFootball team ID and date cutoff required')
    seg = team.split(':')
    if len(seg) != 3 or seg[0] != 'openfootball' or not seg[1] or not seg[2]:
        raise ValueError('OpenFootball league-scoped team ID required')
    league = seg[1]
    result = []
    for src in rows:
        if src.get('league') != league:
            continue
        if src.get('scope') != 'CC0_HISTORICAL_RESEARCH_ONLY' or src.get('status') != 'HISTORICAL_FT_AS_REPORTED':
            continue
        dt = date.fromisoformat(src['match_date'])
        if dt >= cutoff:
            continue
        home, away, mid = (src[k] for k in ('home_team_id','away_team_id','match_id'))
        ft, ht, sha = src['ft'], src.get('ht'), src['source_sha256']
        if any(not isinstance(x, str) or not x.startswith('openfootball:'+league+':') for x in (home, away, mid)):
            raise ValueError('mixed identifier population')
        if home == away or len(ft) != 2 or not all(_goals(g) for g in ft) or SOURCE_SHA.fullmatch(sha) is None:
            raise ValueError('invalid historical result')
        safe_ht = None
        if isinstance(ht, (list, tuple)) and len(ht) == 2 and all(_goals(x) and x <= y for x,y in zip(ht, ft)):
            safe_ht = tuple(ht)
        result.append(dict(id=mid, at=str(dt), home=home, away=away, hg=ft[0], ag=ft[1],
                           ht=safe_ht, source_sha256=sha))
    return _profile(result, team, str(cutoff), 'CC0_HISTORICAL_DATE_PROXY_ONLY',
                    'Strictly earlier calendar dates; historic receipt and confirmed FT90 unknown.', recent)
