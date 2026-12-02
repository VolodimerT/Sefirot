"""Offline Stage I interfaces. The only trusted source is a generated LAB fixture."""
from hashlib import sha256
from math import fsum
import json

from sefirot.contracts import Policy, canonical, time
from sefirot.goal_model import estimate
from research.prediction_edge_v3.benchmark import project

IDENTITY = dict(match='LAB-M1', home='LAB-H', away='LAB-A', tournament='LAB-L',
                market='SECOND_HALF_TOTAL_GOALS')
SOURCE = 'synthetic-generator/v1'
RIGHTS = 'LAB_ONLY'
PUBLISHED = '2000-01-01T12:00:00Z'
TTL_SECONDS = 900


def original():
    """Immutable original bytes in this synthetic provider's wire format."""
    return canonical(dict(**IDENTITY, source=SOURCE, published=PUBLISHED,
                          ht_home=0, ht_away=0)).encode()


def example():
    return dict(**IDENTITY, source=SOURCE, rights=RIGHTS, published=PUBLISHED,
                received='2000-01-01T12:01:00Z', verified='2000-01-01T12:02:00Z',
                sha256=sha256(original()).hexdigest())


ALIASES = dict(fixture_id='match', competition='tournament', source_id='source',
               published_at='published', received_at='received', verified_at='verified',
               rights_scope='rights', hash='sha256')
QUALIFIERS = dict(period='2H', line=None, side=None, book_id=None)


def canonical_example(cutoff):
    legacy = example()
    return {key: legacy[alias] for key, alias in ALIASES.items()} | QUALIFIERS | {
        'market': legacy['market'], 'cutoff': cutoff}


def _normalize_record(record, cutoff, reasons):
    expected = canonical_example(cutoff)
    canonical_input = any(key in record for key in expected if key != 'market')
    normalized = dict(record)
    if canonical_input:
        for key, value in expected.items():
            if key not in record or record[key] != value:
                reasons.append('INVALID_CANONICAL_' + key.upper())
        for key, alias in ALIASES.items():
            if alias in record and record.get(key) != record[alias]:
                reasons.append('ALIAS_CONFLICT_' + key.upper())
            normalized[alias] = record.get(key)
        # Ordered team IDs are bound by the pinned original and fixture registry.
        for key in ('home', 'away'):
            normalized.setdefault(key, IDENTITY[key])
    return normalized


def validate(records, cutoff):
    """Validate (metadata, original bytes) pairs at one trusted caller cutoff."""
    at = time(cutoff)
    seen = set()
    results = []
    for record, raw in records:
        reasons = []
        if not isinstance(record, dict):
            record = {}
        record = _normalize_record(record, cutoff, reasons)
        for field, expected in {**IDENTITY, 'source': SOURCE, 'rights': RIGHTS}.items():
            if record.get(field) != expected:
                reasons.append('INVALID_' + field.upper())
        if raw is None:
            reasons.append('MISSING_ORIGINAL')
        elif not isinstance(raw, bytes) or raw != original():
            reasons.append('UNREGISTERED_ORIGINAL')
        elif sha256(raw).hexdigest() != record.get('sha256'):
            reasons.append('HASH_MISMATCH')
        stamps = []
        for key in ('published', 'received', 'verified'):
            try:
                stamps.append(time(record.get(key)))
            except ValueError:
                reasons.append('UNKNOWN_' + key.upper())
        if len(stamps) == 3:
            if stamps[0] != time(PUBLISHED):
                reasons.append('PUBLICATION_MISMATCH')
            if stamps[1:] != [time(example()[k]) for k in ('received','verified')]:
                reasons.append('UNREGISTERED_AVAILABILITY')
            if stamps != sorted(stamps):
                reasons.append('CHRONOLOGY')
            if max(stamps) > at:
                reasons.append('FUTURE_LEAKAGE')
            if (at-stamps[0]).total_seconds() > TTL_SECONDS:
                reasons.append('STALE')
        required = tuple(example())
        missing = [key for key in required if record.get(key) in (None, '')]
        if not reasons and record['sha256'] in seen:
            reasons.append('DUPLICATE')
        claims = []
        if not reasons:
            seen.add(record['sha256'])
            payload = json.loads(raw)
            goals = [payload['ht_home'], payload['ht_away']]
            claims = [dict(status='FACT', field='ht_score', value=goals),
                      dict(status='INFERENCE', field='scoreless_at_ht', value=goals == [0, 0])]
        else:
            claims.append(dict(status='UNKNOWN', field='ht_score', value=None))
        results.append(dict(evidence=canonical_example(cutoff) if not reasons else None, accepted=not reasons, reasons=reasons, claims=claims,
                            sha256=record.get('sha256'), cutoff=cutoff, scope=RIGHTS,
                            metadata_coverage=dict(required=len(required), missing=missing),
                            age_seconds=(at-stamps[0]).total_seconds() if len(stamps)==3 else None))
    return results


def scenario(name):
    """Closed scenario interface with no external data input, clock, IO or journal."""
    if name == 'S2':
        return dict(scope=RIGHTS, scenario=name, status='PROTOCOL_ONLY',
                    target='second_half_total_given_scoreless_ht', probabilities=None)
    if name != 'S1':
        raise ValueError('UNSUPPORTED_SCENARIO')
    mass, _, summary = estimate(synthetic_sports(), Policy())
    outcomes = project(mass)['1X2']
    totals = {}
    for line in (1.5, 2.5, 3.5):
        totals[str(line)] = dict(over=fsum(p for (h,a),p in mass.items() if h+a > line),
                                 under=fsum(p for (h,a),p in mass.items() if h+a < line))
    return dict(markets={'1X2': outcomes, 'TOTAL': totals},
                scope=RIGHTS, scenario=name, status='STATIC_FT', rates=summary['rates'],
                outcomes=outcomes,
                scores=[[h, a, p] for (h,a),p in sorted(mass.items())])


def synthetic_sports():
    return dict(as_of=PUBLISHED, sources=[dict(id=SOURCE, enabled=True, reliability=1)],
                match=dict(id=IDENTITY['match'], home='LAB-H', away='LAB-A',
                           league='LAB-L', competition_profile='MEN'),
                history=[dict(id='LAB-PREV', home='LAB-H', away='LAB-A', league='LAB-L',
                              competition_profile='MEN', kickoff='1999-12-01T12:00:00Z',
                              finished_at='1999-12-01T14:00:00Z', received_at='1999-12-01T14:01:00Z',
                              home_goals=1, away_goals=2, source_id=SOURCE)])


if __name__ == '__main__':
    print(canonical(dict(evidence=validate([(example(), original())], '2000-01-01T12:03:00Z'),
                         scenarios=[scenario('S1'), scenario('S2')])))
