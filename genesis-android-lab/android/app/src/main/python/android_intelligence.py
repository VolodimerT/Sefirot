"""Private single-source research lane. Never writes the VERIFIED queue or ledger."""
from contextlib import closing
from datetime import timedelta
from hashlib import sha256
from importlib.resources import files
from math import isfinite, log
import sqlite3

from intelligence_lab import adaptive, diagnostics, memory2, simulator, tactical
from research.genesis import forward as f, openliga_bridge as ol, team_archive
from research.genesis.observed_benchmark import SOURCE
from research.genesis.forecast import forecast
from research.genesis.mind import utc_key
from research.prediction_edge_v3.benchmark import project
from sefirot.contracts import Policy
from sefirot.probability import estimate

SCOPE = 'OPENLIGADB_SINGLE_SOURCE_RESEARCH'
GATE = 'SECOND_SOURCE_REQUIRED'
ATTR = 'Data from OpenLigaDB (www.openligadb.de), ODbL 1.0'
RIGHTS_REF = sha256(b'https://www.openligadb.de/lizenz').hexdigest()
PINS = {
    2025: ('2026-12-12T17:52:52.670235Z','5824ce4138349b6f0a1fb1e2c0771cfd2bcb26ee91cad41b9a1315257a9340ff'),
    2026: ('2026-12-12T17:53:01.529972Z','3797e4eb3e569767ef976438ae58b0eeee870292c261cea17ce916534311f3e1'),
}
PENDING_SCHEMA='genesis-research-candidate-v2'
WITNESS_SCHEMA='genesis-research-after-commit-v2'
PROOF_SCHEMA='genesis-research-after-second-commit-v3'
SCHEMA = """
CREATE TABLE IF NOT EXISTS seals(id TEXT PRIMARY KEY, body TEXT NOT NULL,
    kickoff TEXT NOT NULL, home TEXT NOT NULL, away TEXT NOT NULL);
CREATE UNIQUE INDEX IF NOT EXISTS seals_identity ON seals(kickoff,min(home,away),max(home,away));
CREATE TABLE IF NOT EXISTS scores(id TEXT PRIMARY KEY REFERENCES seals(id), body TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS accepted(id TEXT PRIMARY KEY REFERENCES seals(id), body TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS proven(id TEXT PRIMARY KEY REFERENCES accepted(id), body TEXT NOT NULL);
CREATE TRIGGER IF NOT EXISTS keep_proven_u BEFORE UPDATE ON proven BEGIN SELECT RAISE(ABORT,'sealed'); END;
CREATE TRIGGER IF NOT EXISTS keep_proven_d BEFORE DELETE ON proven BEGIN SELECT RAISE(ABORT,'sealed'); END;
CREATE TABLE IF NOT EXISTS rejected(id TEXT PRIMARY KEY REFERENCES seals(id), reason TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS observations(sha TEXT NOT NULL, observed TEXT NOT NULL, season INTEGER NOT NULL,
    day INTEGER NOT NULL, raw BLOB NOT NULL, PRIMARY KEY(sha,observed));
CREATE TRIGGER IF NOT EXISTS keep_observations_u BEFORE UPDATE ON observations BEGIN SELECT RAISE(ABORT,'sealed'); END;
CREATE TRIGGER IF NOT EXISTS keep_observations_d BEFORE DELETE ON observations BEGIN SELECT RAISE(ABORT,'sealed'); END;
CREATE TRIGGER IF NOT EXISTS keep_accepted_u BEFORE UPDATE ON accepted BEGIN SELECT RAISE(ABORT,'sealed'); END;
CREATE TRIGGER IF NOT EXISTS keep_accepted_d BEFORE DELETE ON accepted BEGIN SELECT RAISE(ABORT,'sealed'); END;
CREATE TRIGGER IF NOT EXISTS keep_rejected_u BEFORE UPDATE ON rejected BEGIN SELECT RAISE(ABORT,'sealed'); END;
CREATE TRIGGER IF NOT EXISTS keep_rejected_d BEFORE DELETE ON rejected BEGIN SELECT RAISE(ABORT,'sealed'); END;
CREATE TRIGGER IF NOT EXISTS keep_seals_u BEFORE UPDATE ON seals BEGIN SELECT RAISE(ABORT,'sealed'); END;
CREATE TRIGGER IF NOT EXISTS keep_seals_d BEFORE DELETE ON seals BEGIN SELECT RAISE(ABORT,'sealed'); END;
CREATE TRIGGER IF NOT EXISTS keep_scores_u BEFORE UPDATE ON scores BEGIN SELECT RAISE(ABORT,'sealed'); END;
CREATE TRIGGER IF NOT EXISTS keep_scores_d BEFORE DELETE ON scores BEGIN SELECT RAISE(ABORT,'sealed'); END;
"""
def paths(data):
    return data/'research-intelligence', data/'research-intelligence'/'cycle.sqlite3'

def base(status):
    return dict(status=status, scope=SCOPE, verified_gate=GATE,
                model_update_permitted=False, attribution=ATTR)

def read_verified(raw):
    body=f.read(raw)
    seal=body.pop('digest')
    f.check(seal==f.digest(body) and body['scope']==SCOPE and body['verified_gate']==GATE,
            'Research record integrity mismatch')
    return dict(body,digest=seal)

def connect(path):
    db=sqlite3.connect(path)
    try:
        db.execute('PRAGMA foreign_keys=ON')
        f.check(db.execute('PRAGMA journal_mode=DELETE').fetchone()==('delete',),
                'Research requires a durable rollback journal')
        db.execute('PRAGMA synchronous=EXTRA')
        db.executescript(SCHEMA)
        return db
    except BaseException:
        db.close()
        raise

def read_acceptance(raw, seal_raw):
    witness, seal=read_verified(raw),read_verified(seal_raw)
    seen=f.timestamp(witness['durable_before_utc'])
    cutoff=f.timestamp(seal['as_of'])
    f.check(witness['schema']==WITNESS_SCHEMA and seal['schema']==PENDING_SCHEMA and
            witness['status']=='RESEARCH_PREMATCH_ACCEPTED' and seal['status']=='RESEARCH_CANDIDATE' and
            witness['match_id']==seal['match']['id'] and witness['seal_sha256']==f.sha(seal_raw.encode()) and
            witness['seal_digest']==seal['digest'] and cutoff<=f.timestamp(seal['candidate_at'])<=seen<
            f.timestamp(seal['match']['kickoff']), 'Invalid prematch durability witness')
    return seal,witness

def read_proof(raw,witness_raw,seal_raw):
    seal,witness=read_acceptance(witness_raw,seal_raw)
    proof=read_verified(raw)
    f.check(proof['schema']==PROOF_SCHEMA and proof['status']=='RESEARCH_PREMATCH_PROVEN' and
            proof['match_id']==seal['match']['id'] and proof['witness_sha256']==f.sha(witness_raw.encode()) and
            proof['witness_digest']==witness['digest'] and proof['seal_sha256']==witness['seal_sha256'] and
            f.timestamp(witness['durable_before_utc'])<=f.timestamp(proof['accepted_durable_before_utc'])<
            f.timestamp(seal['match']['kickoff']), 'Invalid second-commit durability proof')
    return seal,witness,proof

def stage_acceptance(db,mid,*,clock):
    # Sample only after first commit. The returned receipt is provisional until
    # the second commit is independently witnessed before kickoff.
    with db:
        db.execute('BEGIN IMMEDIATE')
        found=db.execute("""SELECT s.body,a.id,r.id FROM seals s LEFT JOIN accepted a USING(id)
            LEFT JOIN rejected r USING(id) WHERE s.id=?""",(mid,)).fetchone()
        if not found or found[2] is not None:
            return False
        if found[1] is not None:
            return True
        raw=found[0]
        seal=read_verified(raw)
        if seal.get('schema')!=PENDING_SCHEMA:
            db.execute("INSERT INTO rejected VALUES(?, 'LEGACY_WITHOUT_DURABILITY_WITNESS')",(mid,))
            return False
        first=clock()
        if not f.timestamp(seal['candidate_at'])<=first<f.timestamp(seal['match']['kickoff']):
            db.execute("INSERT INTO rejected VALUES(?, 'LATE_OR_CLOCK_ROLLBACK')",(mid,))
            return False
        witness=dict(base('RESEARCH_PREMATCH_ACCEPTED'),schema=WITNESS_SCHEMA,match_id=mid,
                     durable_before_utc=f.z(first),seal_sha256=f.sha(raw.encode()),
                     seal_digest=seal['digest'])
        witness['digest']=f.digest(witness)
        witness_raw=f.dump(witness)
        read_acceptance(witness_raw,raw)
        db.execute('INSERT INTO accepted VALUES(?,?)',(mid,witness_raw))
    return True

def prove_accepted(db,mid,*,clock):
    # No INSERT into proven before SQLite confirms acceptance COMMIT.
    with db:
        db.execute('BEGIN IMMEDIATE')
        row=db.execute("""SELECT s.body,a.body,p.id,r.id FROM accepted a JOIN seals s USING(id)
            LEFT JOIN proven p USING(id) LEFT JOIN rejected r USING(id) WHERE a.id=?""",(mid,)).fetchone()
        if not row or row[2] is not None or row[3] is not None:
            return False
        raw,witness_raw,_,_=row
        seal,witness=read_acceptance(witness_raw,raw)
        actual=clock()
        if not f.timestamp(witness['durable_before_utc'])<=actual<f.timestamp(seal['match']['kickoff']):
            db.execute("INSERT INTO rejected VALUES(?, 'ACCEPTANCE_NOT_DURABLE_BEFORE_KICKOFF')",(mid,))
            return False
        proof=dict(base('RESEARCH_PREMATCH_PROVEN'),schema=PROOF_SCHEMA,match_id=mid,
                   accepted_durable_before_utc=f.z(actual),seal_sha256=witness['seal_sha256'],
                   witness_sha256=f.sha(witness_raw.encode()),witness_digest=witness['digest'])
        proof['digest']=f.digest(proof)
        proof_raw=f.dump(proof)
        read_proof(proof_raw,witness_raw,raw)
        db.execute('INSERT INTO proven VALUES(?,?)',(mid,proof_raw))
    return True

def accept_committed(db,mid,*,clock=f.clock):
    return stage_acceptance(db,mid,clock=clock) and prove_accepted(db,mid,clock=clock)

def stats(db):
    scores=[]
    for seal_raw, witness_raw, proof_raw, score_raw in db.execute("""SELECT s.body,a.body,p.body,t.body FROM scores t
              JOIN proven p USING(id) JOIN accepted a USING(id) JOIN seals s USING(id) ORDER BY t.id"""):
        seal,_,_=read_proof(proof_raw,witness_raw,seal_raw)
        body=read_verified(score_raw)
        f.check(body['forecast_digest']==seal['digest'],'Research score link mismatch')
        scores.append(body)
    n=len(scores)
    return dict(scope='RESEARCH_FT_UNCORROBORATED', scored=n,
                brier=sum(r['brier'] for r in scores)/n if n else None,
                log_loss=sum(r['log_loss'] for r in scores)/n if n else None,
                calibration='NOT_ESTABLISHED', paired_diagnostics='NO_ADMITTED_FOUR_MODEL_COHORT',
                adaptive='HOLD_REQUIRES_INDEPENDENT_UNTOUCHED_HOLDOUT',
                performance_claim=False)

def status(data):
    _,path=paths(data)
    if not path.is_file():
        return base('RESEARCH_NO_RUN')
    try:
        with closing(sqlite3.connect(path.resolve().as_uri()+'?mode=ro',uri=True)) as db:
            count=db.execute('SELECT count(*) FROM proven').fetchone()[0]
            recent=[]
            for raw,witness,proof in db.execute("""SELECT s.body,a.body,p.body FROM seals s JOIN accepted a USING(id)
                  JOIN proven p USING(id) ORDER BY kickoff DESC,s.id DESC LIMIT 3"""):
                seal,_,evidence=read_proof(proof,witness,raw)
                recent.append(dict(seal,recorded_at=evidence['accepted_durable_before_utc'],status=evidence['status']))
            return dict(base('RESEARCH_JOURNAL'), recorded=count, research_stats=stats(db), recent=recent)
    except (sqlite3.Error, ValueError, KeyError, OSError):
        return base('RESEARCH_JOURNAL_UNAVAILABLE')

def captures(season, cutoff, *, skip=()):
    snapshots=[]
    for year in (season-1,season):
        if year not in PINS:
            continue
        utc,sha=PINS[year]
        obs=f.timestamp(utc)
        if obs>cutoff or sha in skip:
            continue
        raw=files('intelligence_history').joinpath(f'bl1-{year}.json').read_bytes()
        f.check(sha256(raw).hexdigest()==sha,'Historical snapshot pin mismatch')
        snapshots.append((year,obs,sha,raw))
    return snapshots


def memory_path(data):
    folder,_=paths(data)
    return folder/'memory.sqlite3'


def eligible_pins(season, cutoff):
    return {sha:(year, utc_key(f.timestamp(receipt))) for year,(receipt,sha) in PINS.items()
            if year in (season-1,season) and f.timestamp(receipt)<=cutoff}


def present_pins(db, pins):
    present=set()
    for sha,expected in pins.items():
        old=db.execute(
            'SELECT season, observed, available, parsed FROM genesis_team_archive_receipt WHERE sha=?',
            (sha,)).fetchone()
        if old is None:
            continue
        f.check(tuple(old[:2])==expected and old['available']>=old['observed'] and
                type(old['parsed']) is int and 0<old['parsed']<=306,
                'Stored OpenLigaDB history receipt mismatch')
        present.add(sha)
    return present


def seed_pins(db, season, cutoff):
    pins=eligible_pins(season,cutoff)
    found=present_pins(db,pins)
    missing=captures(season,cutoff,skip=found) if len(found)<len(pins) else []
    return team_archive.ingest(db,missing,cutoff)['inserted'] if missing else 0


def history_status(data, *, now=None):
    cutoff=f.clock() if now is None else now
    pins=eligible_pins(max(PINS),cutoff)
    path=memory_path(data)
    result=dict(base('RESEARCH_HISTORY_NOT_AVAILABLE'), matches=0, teams=0, snapshots=0,
                available_snapshots=len(pins))
    if not path.is_file():
        return result
    try:
        with closing(team_archive.open_db(path,read_only=True)) as db:
            present=present_pins(db,pins)
            key=utc_key(cutoff)
            snapshot_count=sum(db.execute(
              'SELECT available<=? FROM genesis_team_archive_receipt WHERE sha=?',(key,sha)
            ).fetchone()[0] for sha in present)
            bounds=(key,utc_key(cutoff-timedelta(days=Policy().history_days)),key)
            matches, teams=db.execute('''WITH current AS (
                SELECT m.home,m.away FROM genesis_team_archive_match m
                JOIN genesis_team_archive_receipt r ON m.receipt_sha=r.sha
                WHERE r.available<=? AND m.kickoff>=? AND m.kickoff<?)
                SELECT (SELECT COUNT(*) FROM current), (SELECT COUNT(*) FROM
                    (SELECT home FROM current UNION SELECT away FROM current))''',bounds).fetchone()
            return dict(result,status='RESEARCH_HISTORY_READY' if matches else result['status'],
                        matches=matches,teams=teams,snapshots=snapshot_count)
    except (ValueError, sqlite3.Error, KeyError, OSError):
        return dict(result,status='RESEARCH_HISTORY_UNAVAILABLE')


def seed_history(data, *, now=None):
    """Import only authentic embedded raw observations into private descriptive memory."""
    cutoff=f.clock() if now is None else now
    season=max(PINS)
    if not eligible_pins(season,cutoff):
        return dict(history_status(data,now=cutoff),added_matches=0)
    path=memory_path(data)
    path.parent.mkdir(mode=0o700,parents=True,exist_ok=True)
    with closing(team_archive.open_db(path)) as db:
        added=seed_pins(db,season,cutoff)
    return dict(history_status(data,now=cutoff),added_matches=added)


def history(db, cutoff):
    after=utc_key(cutoff-timedelta(days=Policy().history_days))
    before=utc_key(cutoff)
    items=[]
    for r in db.execute("""SELECT m.*,r.observed,r.available FROM genesis_team_archive_match m
      JOIN genesis_team_archive_receipt r ON m.receipt_sha=r.sha
      WHERE r.available<=? AND m.kickoff>=? AND m.kickoff<? ORDER BY m.kickoff,m.id""",
      (before,after,before)):
        items.append(dict(id=r['id'],home=r['home'],away=r['away'],league='bl1',
                          competition_profile='MEN',kickoff=r['kickoff'],finished_at=r['observed'],
                          received_at=r['available'],home_goals=r['hg'],away_goals=r['ag'],
                          source_id=SOURCE))
    return items

def insights(db, sport, b, cutoff):
    match=sport['match']
    memory={side:memory2.report(db,match[side],cutoff,synthetic=False,now=cutoff)
            for side in ('home','away')}
    # No event or lineup feed is admitted. Call the tactical engine with
    # verified match identity but optional inputs absent, never inferred from goals.
    season=int(match['id'].split(':')[2])
    tr=tactical.build_report(dict(synthetic=False,source=SOURCE,rights_ref=RIGHTS_REF,
        as_of=f.z(cutoff), match={**{k:v for k,v in match.items() if k!='sport'}, 'season':season},
        history=[]),admitted_sources=(SOURCE,))
    mass,_,meta=estimate(sport,Policy())
    f.check(meta['used_history']==b['used_history'],'Scenario history mismatch')
    vector=project(mass)['1X2']
    f.check(all(abs(p-b['forecast']['outcomes'][k])<1e-10 for p,k in zip(vector,simulator.OUTCOMES)),
            'Scenario baseline mismatch')
    return dict(memory={k:{'overall':v['overall'],'trend':v.get('trend'),'hash':v['report_hash']}
                       for k,v in memory.items()},
                tactical={'status':tr['status'],'reason':'NO_ADMITTED_EVENT_OR_LINEUP_DATA',
                          'hash':tr['report_hash']},
                simulator={'status':'SCENARIO_ONLY','method':'BASELINE_FT_MASS',
                           'assumptions':'Uncalibrated equal-half goal allocation; not a timing model',
                           'exact':simulator.exact(mass)['events']},
                diagnostics={'status':'WAIT_FOR_COHORT','schema':diagnostics.__name__},
                adaptive={'status':'HOLD_REQUIRES_INDEPENDENT_UNTOUCHED_HOLDOUT','schema':adaptive.__name__,
                          'model_update_permitted':False})

def regulation(row, observed):
    try:
        return ol.regulation(row,observed)
    except (ValueError, KeyError, TypeError, OverflowError):
        return None

def lab(payload):
    kind=payload.get('kind')
    if kind=='diagnostics' and payload['scorecard'].get('synthetic') is True:
        return diagnostics.evaluate(payload['scorecard'])
    if kind=='adaptive' and f.HEX.fullmatch(payload.get('expected_head','')):
        return adaptive.evaluate(payload['journal'],expected_head=payload['expected_head'])
    raise ValueError('Synthetic LAB diagnostic scorecard or anchored adaptive journal required')

def evaluate_score(seal, goals, observed, round_sha):
    winner='HOME' if goals[0]>goals[1] else 'AWAY' if goals[1]>goals[0] else 'DRAW'
    prob=seal['outcomes']
    f.check(set(prob)==set(simulator.OUTCOMES) and
            all(type(v) in (int,float) and 0<v<1 and isfinite(v) for v in prob.values()) and
            abs(sum(prob.values())-1)<1e-10, 'Invalid frozen research probabilities')
    report=dict(base('RESEARCH_FT_UNCORROBORATED'),match_id=seal['match']['id'],goals=list(goals),
        brier=sum((v-(k==winner))**2 for k,v in prob.items()),
        log_loss=-log(prob[winner]),source_sha256=round_sha,source_observed=f.z(observed),
        forecast_digest=seal['digest'])
    report['digest']=f.digest(report)
    return report

def advance(data, observed, *, clock=f.clock):
    season,day=observed['season'],observed['matchday']
    cache=data/'openliga-cache'
    rows,receipt=ol.load_capture(cache,season,day)
    obs=f.timestamp(receipt['retrieved_completed_utc'])
    cutoff=clock()
    if receipt['sha256']!=observed.get('source',{}).get('sha256') or not (
            timedelta(0)<=cutoff-obs<=timedelta(hours=12)):
        return base('RESEARCH_STALE_CAPTURE')
    folder,path=paths(data)
    folder.mkdir(mode=0o700,exist_ok=True)
    new=settled=conflicts=0
    with closing(team_archive.open_db(folder/'memory.sqlite3')) as mem, closing(connect(path)) as db:
        seed_pins(mem,season,cutoff)
        folder_data,_,_=ol.paths(cache,season,day)
        round_sha=receipt['sha256']
        raw=(folder_data/'bodies'/(round_sha+'.json')).read_bytes()
        f.check(f.sha(raw)==round_sha,'Round changed during research dispatch')
        # Keep independent exact raw inputs for backup verification, not just a claimed digest.
        with db:
            db.execute('INSERT OR IGNORE INTO observations VALUES(?,?,?,?,?)',(round_sha,f.z(obs),season,day,raw))
        if any(regulation(r,obs) is not None for r in rows.values()):
            try:
                team_archive.ingest(mem,[(season,obs,round_sha,raw)],cutoff)
            except ValueError:
                return base('RESEARCH_HISTORY_CONFLICT')
        cohort=history(mem,cutoff)
        for row in rows.values():
            match=ol.match_identity(row,season)
            mid=match['id']
            kick=f.timestamp(match['kickoff'])
            prior=db.execute('''SELECT s.body,a.body,p.body FROM seals s LEFT JOIN accepted a USING(id)
                LEFT JOIN proven p USING(id) WHERE id=?''',(mid,)).fetchone()
            if prior:
                if read_verified(prior[0])['match']!=match:
                    conflicts+=1
                    continue
                if not prior[2]:
                    if clock()>=kick or (row['matchIsFinished'] is False and not row['matchResults']):
                        new+=accept_committed(db,mid,clock=clock)
                    continue
                p,_,_=read_proof(prior[2],prior[1],prior[0])
                goals=regulation(row,obs)
                if goals is None or kick>obs-timedelta(minutes=90):
                    continue
                saved=db.execute('SELECT body FROM scores WHERE id=?',(mid,)).fetchone()
                if saved:
                    if read_verified(saved[0])['goals']!=list(goals): conflicts+=1
                    continue
                score=evaluate_score(p,goals,obs,round_sha)
                with db:
                    settled+=db.execute('INSERT OR IGNORE INTO scores VALUES(?,?)',(mid,f.dump(score))).rowcount
                continue
            if row['matchIsFinished'] is not False or row['matchResults'] or not cutoff<kick:
                continue
            pair={match['home'],match['away']}
            used=[r for r in cohort if r['id']!=mid and not (r['kickoff']==match['kickoff'] and {r['home'],r['away']}==pair)]
            sport=dict(match=match,as_of=f.z(cutoff),synthetic=False,evidence=[],history=used,
                sources=[dict(id=SOURCE,independence_group='OpenLigaDB-single-source',
                                reliability=Policy().min_source_reliability,enabled=True)])
            report=forecast(sport)
            if report['status']!='PROVISIONAL' or report['forecast']['model']!='BASELINE_V1':
                continue
            intel=insights(mem,sport,report,cutoff)
            with db:
                db.execute('BEGIN IMMEDIATE')
                now=clock()
                if not cutoff<=now<kick:
                    continue
                seal=dict(base('RESEARCH_CANDIDATE'),schema=PENDING_SCHEMA,match=match,candidate_at=f.z(now),
                    as_of=f.z(cutoff),source_sha256=round_sha,source_observed=f.z(obs),history_rows=len(used),
                    model='BASELINE_V1',outcomes=report['forecast']['outcomes'],model_report_hash=report['report_hash'],
                    intelligence=intel)
                seal['digest']=f.digest(seal)
                inserted=db.execute('INSERT OR IGNORE INTO seals VALUES(?,?,?,?,?)',
                                    (mid,f.dump(seal),match['kickoff'],match['home'],match['away'])).rowcount
            # No publish before SQLite confirms the first commit; cutoff measured later.
            if inserted:
                new+=accept_committed(db,mid,clock=clock)
        return dict(base('RESEARCH_PROCESSED'), new_forecasts=new, new_scores=settled, conflicts=conflicts,
                    research_stats=stats(db))
