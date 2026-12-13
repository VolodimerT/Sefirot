"""Synthetic-only draw calibration experiment. No live model updates or I/O."""
from collections import Counter
from copy import deepcopy
from datetime import timedelta
from math import exp, fsum, isfinite
from research.genesis import ensemble as ens, forward as f
from research.prediction_edge_v3.benchmark import proper_scores, paired_interval, reliability
from sefirot.contracts import digest, strict, text

POLICY = dict(min_train=30, min_holdout=300, min_days=30, min_each_outcome=20,
              min_logloss_gain=.005, max_brier_increase=0.0, resamples=5000, seed=212,
              offsets=[i/20 for i in range(-10,11)], primary='1X2_LOG_LOSS')

def require(ok, msg):
    if not ok: raise ValueError(msg)

def ts(s): return f.timestamp(s)

def prob(p):
    require(isinstance(p,list) and len(p)==3 and all(type(v) in (float,int) and isfinite(v) and 0<v<1 for v in p) and abs(fsum(p)-1)<1e-9,'invalid strictly positive simplex')
    return p

def adjust(p, offset):
    p=prob(p); a=[p[0],p[1]*exp(offset),p[2]]; total=fsum(a)
    return [x/total for x in a]

def ids(values):
    require(isinstance(values,list) and all(isinstance(x,str) and x.strip() for x in values) and len(set(values))==len(values),'invalid IDs')
    return set(values)

def build_plan(design):
    strict(design,('synthetic','id','registered_at','model','training','viewed_ids','members'))
    require(design['synthetic'] is True,'synthetic LAB only'); text(design['id'],'experiment id')
    require(design['model'] in ens.MODELS,'unknown baseline model')
    registered=ts(design['registered_at']); seen=ids(design['viewed_ids']); train=design['training']; members=design['members']
    require(isinstance(train,list) and len(train)>=POLICY['min_train'],'insufficient training')
    require(isinstance(members,list) and bool(members),'empty holdout registry')
    for r in train:
        strict(r,('id','kickoff','sealed_at','received_at','p','outcome'))
        text(r['id'],'training id'); require(r['id'] not in seen,'training/viewed overlap or duplicate'); seen.add(r['id'])
        require(ts(r['sealed_at'])<ts(r['kickoff']) and ts(r['kickoff'])+timedelta(minutes=90)<=ts(r['received_at'])<registered,'training chronology')
        prob(r['p']); require(r['outcome'] in ens.OUTCOMES,'invalid outcome')
    for m in members:
        strict(m,('id','kickoff')); text(m['id'],'holdout id')
        require(m['id'] not in seen,'holdout overlap or duplicate'); seen.add(m['id'])
        require(registered<ts(m['kickoff']),'retroactive holdout')
    # Only earlier closed training data enter the fit. Tie prefers zero then smaller signed offset.
    def loss(offset):
        return fsum(proper_scores(adjust(r['p'],offset),ens.OUTCOMES.index(r['outcome']))['log_loss'] for r in train)/len(train)
    offset=min(POLICY['offsets'],key=lambda x:(loss(x),abs(x),x))
    result=dict(schema='genesis-adaptive-plan-v1',design=deepcopy(design),policy=deepcopy(POLICY),
                candidate='DRAW_LOGIT_OFFSET_V1',offset=offset,train_loss=loss(offset),train_baseline_loss=loss(0),
                source_rights_verified=False,monetary_permission=False,model_update_permitted=False)
    result['plan_hash']=digest(result); return result

def register(design):
    return dict(plan=build_plan(design),events=[])

def replay(journal, *, expected_head=None):
    strict(journal,('plan','events')); plan=journal['plan']; require(build_plan(plan['design'])==plan,'plan changed')
    require(isinstance(journal['events'],list),'events must be list')
    members={m['id']:m for m in plan['design']['members']}; forecasts={}; results={}
    head=plan['plan_hash']; last=ts(plan['design']['registered_at'])
    for e in journal['events']:
        strict(e,('previous','payload','hash')); require(e['previous']==head and digest({'previous':head,'payload':e['payload']})==e['hash'],'journal chain mismatch')
        a=e['payload']; kind=a['kind']; at=ts(a['at']); mid=a['id']; require(mid in members and at>=last,'unregistered fixture or reversed journal clock'); kickoff=ts(members[mid]['kickoff'])
        if kind=='FORECAST':
            strict(a,('kind','at','id','p')); require(mid not in forecasts and mid not in results and at<kickoff,'duplicate or late forecast'); prob(a['p']); forecasts[mid]=a
        elif kind=='RESULT':
            strict(a,('kind','at','id','finished_at','outcome')); require(mid not in results and kickoff+timedelta(minutes=90)<=ts(a['finished_at'])<=at,'duplicate or premature result'); require(a['outcome'] in ens.OUTCOMES or a['outcome']=='VOID','invalid result'); results[mid]=a
        else: raise ValueError('unsupported event')
        head=e['hash']; last=at
    if expected_head is not None: require(head==expected_head,'external head mismatch')
    return plan,members,forecasts,results,head

def append(journal, payloads, *, expected_head=None):
    """Return new journal; caller persists it. A failed batch never mutates input."""
    require(isinstance(payloads,list),'payloads must be list')
    *_,head=replay(journal,expected_head=expected_head); new=deepcopy(journal)
    for payload in deepcopy(payloads):
        e=dict(previous=head,payload=payload); head=digest(e); e['hash']=head; new['events'].append(e)
    replay(new); return new

def evaluate(journal, *, expected_head=None):
    plan,members,forecasts,results,head=replay(journal,expected_head=expected_head)
    rows=[]; void=0; missing=0
    for mid,m in members.items():
        if mid not in results: continue
        outcome=results[mid]['outcome']
        if outcome=='VOID': void+=1; continue
        if mid not in forecasts: missing+=1; continue
        y=ens.OUTCOMES.index(outcome); p=forecasts[mid]['p']; q=adjust(p,plan['offset'])
        rows.append((ts(m['kickoff']).date().isoformat(),y,p,q,proper_scores(p,y),proper_scores(q,y)))
    n=len(rows); days=len({r[0] for r in rows}); counts=Counter(r[1] for r in rows); gates=[]
    if len(results)!=len(members): gates.append('UNRESOLVED_MEMBERS')
    if missing: gates.append('MISSING_FORECASTS')
    if n<POLICY['min_holdout']: gates.append('MIN_MATCHES')
    if days<POLICY['min_days']: gates.append('MIN_DAYS')
    if any(counts[i]<POLICY['min_each_outcome'] for i in range(3)): gates.append('MIN_OUTCOME_COUNT')
    metrics=None; status='INCOMPLETE' if gates else 'NO_IMPROVEMENT'
    # No interim scores: avoid repeatedly peeking at the ongoing holdout.
    if not gates:
        metrics={}
        for metric in ('log_loss','brier'):
            delta=[r[5][metric]-r[4][metric] for r in rows]
            metrics[metric]=dict(baseline=fsum(r[4][metric] for r in rows)/n,candidate=fsum(r[5][metric] for r in rows)/n,
                delta=fsum(delta)/n,interval95=paired_interval([(r[0],d) for r,d in zip(rows,delta)],resamples=POLICY['resamples'],seed=POLICY['seed']))
        metrics['reliability']={'baseline':reliability([(r[2],r[1]) for r in rows]),'candidate':reliability([(r[3],r[1]) for r in rows])}
        l=metrics['log_loss']; b=metrics['brier']
        if l['delta']<=-POLICY['min_logloss_gain'] and l['interval95'][1]<0 and b['delta']<=POLICY['max_brier_increase']:
            status='SYNTHETIC_REVIEW_CANDIDATE'
    report=dict(schema='genesis-adaptive-report-v1',synthetic=True,scope='OFFLINE_SYNTHETIC_LAB',plan_hash=plan['plan_hash'],journal_head=head,
        status=status,gates=gates,metrics=metrics,registered=len(members),resolved=len(results),paired=n,void=void,missing_forecasts=missing,
        holdout_days=days,outcome_counts={k:counts[i] for i,k in enumerate(ens.OUTCOMES)},offset=plan['offset'],
        performance_claim=False,source_rights_verified=False,monetary_permission=False,model_update_permitted=False,independent_review_required=True)
    report['report_hash']=digest(report); return report
