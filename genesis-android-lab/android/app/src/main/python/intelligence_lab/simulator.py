"""GENESIS prematch synthetic scenario audit, not a calibrated timing model."""
from bisect import bisect_right
from collections import Counter
from itertools import accumulate
from math import comb, fsum, isfinite
from random import Random
from sefirot.contracts import Policy, digest
from sefirot.probability import estimate, wilson
from research.genesis.forecast import forecast
from research.prediction_edge_v3.benchmark import project

OUTCOMES = ('HOME', 'DRAW', 'AWAY')
EVENTS = ('HOME_WIN','DRAW','AWAY_WIN','OVER_2_5','BTTS', 'HT_DRAW',
          'HOME_TRAILING_HT_WIN_FT','AWAY_TRAILING_HT_WIN_FT',
          'GOALS_IN_BOTH_HALVES','SCORELESS_HT','SCORELESS_FT')

def result(h,a):
    return 'HOME' if h>a else 'AWAY' if a>h else 'DRAW'

def events(h,a,i,j):
    return (h>a,h==a,h<a,h+a>=3,h>0 and a>0,i==j,
            i<j and h>a,j<i and a>h, i+j>0 and h+a>i+j,
            i+j==0,h+a==0)

def _validate(mass):
    project(mass)
    if any(type(g) is not int or not 0<=g<=35 for s in mass for g in s):
        raise ValueError('unsupported score range')

def _binomial(n):
    return tuple(comb(n,k)/2**n for k in range(n+1))

def exact(mass):
    """Conditional on FT score, each goal is assigned to a half independently, p=.5."""
    _validate(mass)
    bins = [_binomial(n) for n in range(36)]
    joint = {h:{f:0. for f in OUTCOMES} for h in OUTCOMES}
    totals = dict.fromkeys(EVENTS, 0.)
    # Aggregate exact probabilities, not Monte Carlo estimates.
    for (h,a),p in sorted(mass.items()):
        if not p: continue
        ft=result(h,a)
        for i,pi in enumerate(bins[h]):
            for j,pj in enumerate(bins[a]):
                w=p*pi*pj
                joint[result(i,j)][ft] += w
                for key, flag in zip(EVENTS,events(h,a,i,j)):
                    if flag: totals[key] += w
    return {'events':totals,'ht_ft':joint}

def sample(mass, *, seed, draws):
    _validate(mass)
    if type(seed) is not int or not 0<=seed<2**32: raise ValueError('invalid seed')
    if type(draws) is not int or not 1<=draws<=50_000: raise ValueError('invalid draws')
    pairs=sorted(k for k,v in mass.items() if v>0)
    cumulative=list(accumulate(mass[k] for k in pairs)); cumulative[-1]=1.
    rng=Random(seed); counts=Counter(); scores=Counter()
    for _ in range(draws):
        h,a=pairs[bisect_right(cumulative,rng.random())]
        i=sum(rng.random()<.5 for _ in range(h)); j=sum(rng.random()<.5 for _ in range(a))
        counts.update(k for k,flag in zip(EVENTS,events(h,a,i,j)) if flag)
        scores[h,a]+=1
    return {'seed':seed,'draws':draws,'events':{k:{'count':counts[k], 'frequency':counts[k]/draws,
           'mc_wilson95':wilson(counts[k],draws)} for k in EVENTS},
           'score_counts':[{'home':h,'away':a,'count':n} for (h,a),n in sorted(scores.items())]}

def build(sports, *, seed=212, draws=20000):
    if sports.get('synthetic') is not True: raise ValueError('synthetic LAB only')
    if type(seed) is not int or not 0<=seed<2**32: raise ValueError('invalid seed')
    if type(draws) is not int or not 1<=draws<=50_000: raise ValueError('invalid draws')
    base=forecast(sports); policy=Policy()
    report={'schema':'genesis-match-simulator-lab-v1','scope':'SYNTHETIC_OFFLINE_RESEARCH_ONLY',
            'synthetic':True,'source_rights_verified':False,'monetary_permission':False,
            'calibration':'UNCALIBRATED','match_id':base['match']['id'],'as_of':base['as_of'],
            'r0_report_hash':base['report_hash'],'model_code_hash':base['model_code_hash'],
            'policy_hash':base['policy_hash'],'issues':base['issues'],'status':'ABSTAIN',
            'method':'BASELINE_FT_MASS_CONDITIONAL_IID_GOAL_HALF_ASSIGNMENT',
            'timing_assumption':'EQUAL_HALVES; NO SCORE_STATE, PLAYER, TACTICAL OR STOPPAGE_EFFECTS',
            'simulation':None}
    if base['status']=='PROVISIONAL' and min(base['team_games'])>=policy.min_team_games:
        mass, variants, meta=estimate(sports,policy)
        if meta['tail_bound']>policy.max_tail or meta['used_history']!=base['used_history']:
            raise ValueError('baseline mismatch or excessive tail')
        vec=project(mass)['1X2']
        if any(abs(v-base['forecast']['outcomes'][k])>1e-10 for k,v in zip(OUTCOMES,vec)):
            raise ValueError('baseline distribution mismatch')
        central=exact(mass); stress=[exact(v)['events'] for v in variants]
        bounds={k:[min([p]+[v[k] for v in stress]),max([p]+[v[k] for v in stress])]
                for k,p in central['events'].items()}
        report['status']='SCENARIO_ONLY'
        report['simulation']={'rates':meta['rates'],'team_games':meta['team_games'],
            'used_history':meta['used_history'],'score_tail_bound':meta['tail_bound'],
            'exact':central,'rate_stress_bounds':bounds,
            'rate_stress_method':'EXISTING_POLICY_VARIANTS_NOT_CONFIDENCE_INTERVAL',
            'monte_carlo':sample(mass,seed=seed,draws=draws),
            'mc_interval_meaning':'POINTWISE_SAMPLING_ERROR_ONLY_NOT_FORECAST_UNCERTAINTY'}
    report['report_hash']=digest(report)
    return report
