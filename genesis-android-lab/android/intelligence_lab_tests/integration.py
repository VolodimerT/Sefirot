"""Synthetic-only GENESIS integration harness. No network or production writes."""
import hashlib, json, tempfile
from pathlib import Path
from contextlib import closing
from datetime import timedelta
from research.genesis import team_archive, ensemble, prospective_scorecard
from research.genesis.run import run
from research.genesis.forward import timestamp
from sefirot.contracts import digest
import memory2, tactical, simulator, adaptive, diagnostics


def need(ok, message):
    if not ok: raise ValueError(message)


def sealed(report, key='report_hash'):
    body=dict(report); h=body.pop(key,None)
    need(h==digest(body), 'report hash mismatch')
    return h


def analyze(sports, tactical_input, *, season=2026, draws=1000):
    """One match and one as-of for base, memory, tactics and scenario reports.
    Archive is constructed exclusively from synthetic eligible base history.
    Tactical statistics are optional and must match the same history identities.
    """
    need(sports.get('synthetic') is True, 'synthetic only')
    cut=timestamp(sports['as_of']); target=sports['match']
    need(cut<timestamp(target['kickoff']), 'prematch only')
    need(target['league']=='bl1' and target['competition_profile']=='MEN' and target['format']=='REGULATION_90', 'unsupported integration fixture')
    base=run(sports,mode='research'); r0=base['r0']; sealed(base,'run_hash'); sealed(r0)
    eligible=set(r0['used_history']); history={r['id']:r for r in sports['history'] if r['id'] in eligible}
    need(len(history)==len(eligible), 'history identity mismatch')
    expected_prefix=f'oldb:bl1:{season}:'
    mem={}
    with tempfile.TemporaryDirectory() as tmp:
        with closing(team_archive.open_db(Path(tmp)/'synthetic.db')) as db:
            for r in sorted(history.values(),key=lambda x:(timestamp(x['received_at']),x['id'])):
                need(r['id'].startswith(expected_prefix), 'archive ID mismatch')
                observed=timestamp(r['finished_at']); receipt=timestamp(r['received_at'])
                raw=json.dumps([dict(leagueShortcut='bl1',leagueSeason=season,matchID=int(r['id'].split(':')[-1]),team1={'teamId':int(r['home'])},team2={'teamId':int(r['away'])},matchDateTimeUTC=r['kickoff'],matchIsFinished=True,matchResults=[dict(resultTypeKind='After90Minutes',pointsTeam1=r['home_goals'],pointsTeam2=r['away_goals'])])]).encode()
                team_archive.ingest(db,[(season,observed,hashlib.sha256(raw).hexdigest(),raw)],receipt)
            for side in ('home','away'):
                mem[side]=memory2.report(db,target[side],cut,synthetic=True,season=season,now=cut)
                sealed(mem[side])
                expected={r['id'] for r in history.values() if target[side] in (r['home'],r['away'])}
                need(set(mem[side]['overall']['fixture_ids'])==expected,'memory history mismatch')
    tac=None
    if tactical_input is not None:
        t=tactical_input
        need(t.get('synthetic') is True and timestamp(t['as_of'])==cut,'tactical provenance or cutoff mismatch')
        need(t['match']=={k:(season if k=='season' else target[k]) for k in ('id','league','season','home','away','kickoff','format','competition_profile')},'tactical target mismatch')
        for row in t['history']:
            if timestamp(row['received_at'])>cut: continue
            need(row['id'] in history,'tactical fixture not in eligible history')
            r=history[row['id']]
            for k in ('home','away','league','competition_profile'):
                need(row[k]==r[k],'tactical fixture identity mismatch')
            for k in ('kickoff','finished_at','received_at'):
                need(timestamp(row[k])==timestamp(r[k]),'tactical chronology mismatch')
            need(row['season']==season and row['format']==target['format'] and row['source']==r['source_id'],'tactical source or format mismatch')
        tac=tactical.build_report(t); sealed(tac)
    sim=simulator.build(sports,draws=draws); sealed(sim)
    need(sim['r0_report_hash']==r0['report_hash'],'simulator parent mismatch')
    report=dict(schema='genesis-intelligence-integration-lab-v1',synthetic=True,scope='OFFLINE_SYNTHETIC_ONLY',status='RESEARCH_ONLY',match_id=target['id'],as_of=sports['as_of'],base=base,memory=mem,tactical=tac,simulation=sim,probability_update_permitted=False,source_rights_verified=False,monetary_permission=False,model_update_permitted=False,limitations=['Synthetic derived archive; no external receipt authentication','Modules do not override baseline or Council roles','No Android or scheduler integration'])
    report['report_hash']=digest(report); return report


def evaluate(scorecard,journal,*,expected_head=None):
    """Require an identical closed cohort before displaying paired LAB reports."""
    need(scorecard.get('synthetic') is True,'synthetic scorecard only')
    plan,members,forecasts,results,head=adaptive.replay(journal,expected_head=expected_head)
    need(plan['design']['model']==ensemble.MODELS[0],'baseline model mismatch')
    holdout={r['id']:r for r in scorecard['per_fixture'] if r['split']=='HOLDOUT'}
    need(set(holdout)==set(members)==set(forecasts)==set(results),'closed cohort mismatch')
    train={r['id']:r for r in scorecard['per_fixture'] if r['split']=='TRAIN'}
    need(set(train)=={r['id'] for r in plan['design']['training']},'training cohort mismatch')
    for r in plan['design']['training']:
        q=train[r['id']]
        need(q['outcome']==r['outcome'] and q['vectors'][ensemble.MODELS[0]]['p']==r['p'] and all(timestamp(q[k])==timestamp(r[j]) for k,j in [('kickoff','kickoff'),('cutoff','sealed_at'),('received_at','received_at')]),'training row mismatch')
    for mid,r in holdout.items():
        need(r['outcome']==results[mid]['outcome'] and r['vectors'][ensemble.MODELS[0]]['p']==forecasts[mid]['p'] and timestamp(r['kickoff'])==timestamp(members[mid]['kickoff']) and timestamp(r['cutoff'])==timestamp(forecasts[mid]['at']) and timestamp(r['received_at'])==timestamp(results[mid]['at']),'holdout row mismatch')
    d=diagnostics.evaluate(scorecard); a=adaptive.evaluate(journal,expected_head=expected_head)
    sealed(d); sealed(a)
    report=dict(schema='genesis-intelligence-evaluation-lab-v1',synthetic=True,scope='OFFLINE_SYNTHETIC_ONLY',status='REVIEW_ONLY',cohort_ids=sorted(holdout),diagnostics=d,adaptive=a,source_rights_verified=False,model_update_permitted=False,monetary_permission=False,performance_claim=False)
    report['report_hash']=digest(report); return report
