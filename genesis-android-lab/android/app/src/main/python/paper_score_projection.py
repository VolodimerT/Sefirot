"""Read-only regulation projections; never changes a forecast or writes a journal."""
from math import fsum,isfinite
STATES=('WIN','HALF_WIN','PUSH','HALF_LOSS','LOSS')
def _sign(n):
    return int(n>0)-int(n<0)

def project_paper(mass):
    if not isinstance(mass,dict) or not 1<=len(mass)<=2601:
        raise ValueError('bounded score grid required')
    grid=[]
    for score,p in mass.items():
        if type(score) is not tuple or len(score)!=2 or any(type(g) is not int or not 0<=g<=50 for g in score):
            raise ValueError('invalid score cell')
        if type(p) not in (int,float) or not isfinite(p) or not 0<=p<=1:
            raise ValueError('invalid score probability')
        grid.append((*score,p))
    if abs(fsum(p for _,_,p in grid)-1)>1e-10:
        raise ValueError('score grid must sum to one')
    def agg(predicate):
        return min(1.,fsum(p for h,a,p in grid if predicate(h,a)))
    def three(shift):
        return dict(zip(('HOME','DRAW','AWAY'),(agg(lambda h,a:_sign(h-a+shift)==v) for v in (1,0,-1))))
    def ah(side,q):
        legs=(q-1,q+1) if q%2 else (q,q)
        buckets={s:[] for s in STATES}
        for h,a,p in grid:
            v=sum(_sign(4*(h-a)*side+l) for l in legs)
            buckets[STATES[2-v]].append(p)
        return {s:min(1.,fsum(v)) for s,v in buckets.items()}
    p=three(0)
    return dict(scope='PAPER_RESEARCH',verified=False,one_x_two=p,
        double_chance={'1X':agg(lambda h,a:h>=a),'X2':agg(lambda h,a:h<=a),'12':agg(lambda h,a:h!=a)},
        draw_no_bet={s:{'WIN':p[s],'PUSH':p['DRAW'],'LOSS':p[t]} for s,t in (('HOME','AWAY'),('AWAY','HOME'))},
        clean_sheet={'HOME':agg(lambda h,a:a==0),'AWAY':agg(lambda h,a:h==0)},
        win_to_nil={'HOME':agg(lambda h,a:h>0 and a==0),'AWAY':agg(lambda h,a:a>0 and h==0)},
        european_handicap={str(i):three(i) for i in range(-2,3)},
        asian_handicap={s:{str(q):ah(v,q) for q in range(-8,9)} for s,v in (('HOME',1),('AWAY',-1))})
