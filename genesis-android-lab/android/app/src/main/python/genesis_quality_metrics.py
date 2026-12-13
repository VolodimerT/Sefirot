"""Descriptive 1X2 metrics, not a model-selection or promotion gate."""
from collections import Counter
from math import fsum, isfinite, log

OUTCOMES=('HOME','DRAW','AWAY')

def summarize(rows):
    """Rows: (home/draw/away probabilities, outcome index, ISO fixture date)."""
    bins=[[] for _ in range(10)]; counts=Counter(); points=[]; totals=[]
    for raw,y,day in rows:
        if (len(raw)!=3 or type(y) is not int or y not in (0,1,2) or
            any(type(p) not in (int,float) or not isfinite(p) or not 0<=p<=1 for p in raw) or
            abs(fsum(raw)-1)>1e-9 or raw[y]<=0):
            raise ValueError('Некорректное распределение 1X2')
        p=tuple(raw)
        y1=[int(y==i) for i in range(3)]
        brier=fsum((v-t)**2 for v,t in zip(p,y1))
        rps=((p[0]-y1[0])**2+(p[0]+p[1]-y1[0]-y1[1])**2)/2
        loss=-log(p[y]); peak=max(p)
        leaders=[i for i,v in enumerate(p) if abs(v-peak)<=1e-12]
        picked=len(leaders)==1
        correct=picked and leaders[0]==y
        if picked: bins[min(int(peak*10),9)].append((peak,int(correct)))
        counts.update((OUTCOMES[y],));totals.append((brier,loss,rps,peak,picked,correct,day))
    n=len(totals)
    if not n:
        return dict(n=0,brier=None,log_loss=None,rps=None,top1_accuracy=None,
                    top1_n=0,tie_n=0,ece=None,mean_confidence=None,bins=[],windows=[],outcomes={},status='NO_SCORED_MATCHES')
    m=sum(x[4] for x in totals)
    reliable=[]
    for i,b in enumerate(bins):
        if b:
            reliable.append(dict(bin=i,n=len(b),confidence=fsum(x[0] for x in b)/len(b),accuracy=fsum(x[1] for x in b)/len(b)))
    for end in range(30,n+1,30):
        group=totals[end-30:end]
        points.append(dict(n=30,until=group[-1][6],brier=fsum(x[0] for x in group)/30,
                           log_loss=fsum(x[1] for x in group)/30))
    report=dict(n=n,brier=fsum(x[0] for x in totals)/n,log_loss=fsum(x[1] for x in totals)/n,
                rps=fsum(x[2] for x in totals)/n,top1_accuracy=sum(x[5] for x in totals)/m if m else None,
                top1_n=m,tie_n=n-m,ece=fsum(x['n']*abs(x['confidence']-x['accuracy']) for x in reliable)/m if m>=30 else None,
                mean_confidence=fsum(x[3] for x in totals)/n,bins=reliable if m>=30 else [],windows=points[-12:],
                outcomes=dict(counts),status='DESCRIPTIVE' if m>=30 else 'SMALL_SAMPLE')
    return report
