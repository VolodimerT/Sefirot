"""Archive-only dispersion of an existing normalized score grid."""
from collections import defaultdict
from math import fsum, isfinite, log2, sqrt

def summarize_score_risk(mass, *, tail_bound=None):
    if not isinstance(mass,dict) or not 1<=len(mass)<=2601:
        raise ValueError('bounded score grid required')
    if tail_bound is not None and (type(tail_bound) not in (int,float) or
                                   not isfinite(tail_bound) or not 0<=tail_bound<=1):
        raise ValueError('invalid omitted mass bound')
    totals,margins=defaultdict(list),defaultdict(list)
    cells=[]
    for score,p in mass.items():
        if type(score) is not tuple or len(score)!=2 or any(type(g) is not int or not 0<=g<=50 for g in score):
            raise ValueError('invalid score pair')
        if type(p) not in (int,float) or not isfinite(p) or not 0<=p<=1:
            raise ValueError('invalid cell probability')
        h,a=score;cells.append(p);totals[h+a].append(p);margins[h-a].append(p)
    if abs(fsum(cells)-1)>1e-10:
        raise ValueError('score grid must sum to one')
    def collapse(bins):
        return {v:total for v,vals in sorted(bins.items()) if (total:=fsum(vals))>0}
    tot,diff=collapse(totals),collapse(margins)
    def summarize(dist):
        mean=fsum(n*p for n,p in dist.items())
        out=dict(mean=mean,sd=sqrt(fsum((n-mean)**2*p for n,p in dist.items())))
        for label,p in (('q10',.1),('median',.5),('q90',.9)):
            prefix=[]
            for n,m in dist.items():
                prefix.append(m)
                if fsum(prefix)>=p:
                    out[label]=n
                    break
        return out
    def grab(dist,condition):
        return min(1.,fsum(p for n,p in dist.items() if condition(n)))
    spread=dict(away_by_two_plus=grab(diff,lambda n:n<=-2),away_by_one=diff.get(-1,0.),
                draw=diff.get(0,0.),home_by_one=diff.get(1,0.),home_by_two_plus=grab(diff,lambda n:n>=2))
    outcomes=[grab(diff,lambda n:n>0),spread['draw'],grab(diff,lambda n:n<0)]
    return dict(scope='PAPER_SCORE_GRID',verified=False,model_dispersion_only=True,
        omitted_score_mass_upper_bound=tail_bound,total_goals=summarize(tot),home_minus_away=summarize(diff),
        goal_bands=dict(zero_or_one=grab(tot,lambda n:n<=1),two_or_three=grab(tot,lambda n:2<=n<=3),
                        four_or_more=grab(tot,lambda n:n>=4)),
        margin_bands=spread,outcome_entropy_bits=fsum(-p*log2(p) for p in outcomes if p),
        quantile_method='FIRST_INTEGER_CDF_REACHES_LEVEL')
