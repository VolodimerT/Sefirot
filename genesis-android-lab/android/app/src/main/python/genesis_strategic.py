"""Read-only explanation of an already saved RESEARCH prediction.

The strategy never reads current/future context for a frozen record and does
not produce, rerank, recalibrate, score or admit any prediction.
"""
from math import fsum, isfinite, log2

OUTCOMES=('HOME','DRAW','AWAY')
ROLES=('chief_analyst','mathematician','tactician','scout','statistician',
       'simulator','context_analyst','critic','researcher','historian',
       'data_inspector','football_events_expert')

def _whole(value):
    return type(value) is int and value>=0

def _prob(value):
    return type(value) in (int,float) and isfinite(value) and 0<=value<=1

def summarize(record):
    saved,raw=record['intelligence'],record['probabilities']
    if set(raw)!=set(OUTCOMES) or not all(map(_prob,raw.values())) or abs(fsum(raw.values())-1)>1e-9:
        raise ValueError('invalid sealed RESEARCH probabilities')
    probabilities={k:raw[k] for k in OUTCOMES}
    peak=max(probabilities.values())
    leader=[k for k,v in probabilities.items() if abs(v-peak)<1e-12]
    gap=sorted(probabilities.values(),reverse=True)[0]-sorted(probabilities.values(),reverse=True)[1]
    entropy=-fsum(p*log2(p) for p in probabilities.values() if p)
    output={r:{'status':'ABSTAIN','reason':'MISSING_ADMITTED_EVIDENCE'} for r in ROLES}
    def seen(r, **details):
        output[r]={'status':'EVIDENCE','metrics':details}
    seen('chief_analyst',leader=leader,policy='PRESERVE_FROZEN_BASELINE')
    seen('mathematician',model=record['model'],normalized=True)
    seen('statistician',entropy_bits=entropy,leader_gap=gap,calibrated=False)
    seen('data_inspector',source_count=1,independent_confirmation=False)
    if _whole(record.get('history_rows')):
        seen('historian',fixture_count=record['history_rows'])
    sim=saved.get('simulator',{})
    if sim.get('status')=='SCENARIO_ONLY' and sim.get('method')=='BASELINE_FT_MASS':
        seen('simulator',method='BASELINE_FT_MASS',independent=False)
        p00=sim.get('exact',{}).get('SCORELESS_FT')
        if _prob(p00):
            seen('football_events_expert',scoreless_probability=p00,observed_events=False)
    # Source and model risks are different from demonstrated contradictions.
    limits=['SINGLE_SOURCE','BASELINE_UNCALIBRATED']
    if gap<.10:
        limits.append('TOP_TWO_WITHIN_10_POINTS')
    if output['tactician']['status']=='ABSTAIN':
        limits.append('NO_ADMITTED_TACTICAL_OR_LINEUP_EVIDENCE')
    seen('critic',limitations=list(limits))
    return {'schema':'genesis-strategic-read-v1','status':'RESEARCH_ONLY',
            'as_of':record['as_of'],'analysis_policy':'NO_MODEL_OR_GATE_CHANGE',
            'roles':output,'roles_with_evidence':sum(x['status']=='EVIDENCE' for x in output.values()),
            'leader':leader,'leader_gap':gap,'entropy_bits':entropy,
            'disagreement':'NOT_MEASURABLE_NO_MATCHED_MODEL_COMPARISON',
            'limitations':limits}


def model_disagreement(models, *, comparable):
    """Compare only forecasts calculated with the current request's shared history."""
    valid={}
    if comparable:
        for model in models:
            p=model.get('outcomes')
            if (p is not None and set(p)==set(OUTCOMES) and all(map(_prob,p.values()))
                    and abs(fsum(p.values())-1)<1e-9):
                valid[model['model']]=p
    main=valid.get('BASELINE_V1')
    comparisons=[]
    if main is not None:
        def leader(p):
            peak=max(p.values())
            return [k for k in OUTCOMES if abs(p[k]-peak)<1e-12]
        for name,p in valid.items():
            if name=='BASELINE_V1':
                continue
            tv=fsum(abs(p[k]-main[k]) for k in OUTCOMES)/2
            changed=leader(p)!=leader(main)
            comparisons.append({'model':name,'leader_changed':changed,'total_variation':tv,
                                'material':changed or tv>=.10})
    return {'status':'COMPUTED' if comparisons else 'NO_COMPARABLE_FORECASTS',
            'threshold_tv':.10,'comparisons':comparisons,'baseline_replaced':False}
