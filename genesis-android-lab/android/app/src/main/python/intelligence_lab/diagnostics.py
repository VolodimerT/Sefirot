"""Read-only GENESIS 0.2 scorecard diagnostics; never a promotion gate."""
import argparse
from pathlib import Path
from math import fsum
from collections import Counter
from research.genesis import ensemble as ens, forward as f, prospective_scorecard as sc
from research.prediction_edge_v3.benchmark import proper_scores, reliability, paired_interval
from sefirot.contracts import digest

MIN_RESEARCH_MATCHES = 300
MIN_RESEARCH_DAYS = 30
RESAMPLES = 5000
SEED = 212
BASELINE = ens.MODELS[0]

def evaluate(report):
    if report.get('schema') != 'genesis-prospective-scorecard-v1' or type(report.get('synthetic')) is not bool:
        raise ValueError('scorecard schema/provenance mismatch')
    body = dict(report)
    if body.pop('report_hash', None) != digest(body):
        raise ValueError('scorecard digest mismatch')
    rows = [{k:v for k,v in r.items() if k != 'scores'} for r in report['per_fixture']]
    # Recompute the parent scorecard: no trust in cached score or aggregate fields.
    if sc.evaluate_pairs(rows, synthetic=report['synthetic']) != report:
        raise ValueError('scorecard recomputation mismatch')
    holdout = [r for r in rows if r['split'] == 'HOLDOUT']
    dates = [f.timestamp(r['kickoff']).date().isoformat() for r in holdout]
    n, days = len(holdout), len(set(dates))
    out = dict(schema='genesis-diagnostics-lab-v1', source_report_hash=report['report_hash'],
               synthetic=report['synthetic'], scope='READ_ONLY_DIAGNOSTIC',
               performance_claim=False, monetary_permission=False, promotion_allowed=False,
               evidence_note='Parent scorecard recomputed; external evidence and registration not independently authenticated by this module.',
               holdout_n=n, holdout_days=days, excluded_pilot_train_calibration=len(rows)-n,
               target_matches=MIN_RESEARCH_MATCHES,target_days=MIN_RESEARCH_DAYS,
               research_target_met=n>=MIN_RESEARCH_MATCHES and days>=MIN_RESEARCH_DAYS,
               parent_gates=report['gates_remaining'], status='INSUFFICIENT_HOLDOUT', models=None,
               primary='1X2 log_loss; unadjusted intervals are exploratory, not multiple-testing corrected',
               interval_method='UTC kickoff-day cluster bootstrap, 5000 resamples, seed 212; dependence across days may remain')
    if not out['parent_gates'] and holdout:
        labels = [ens.OUTCOMES.index(r['outcome']) for r in holdout]
        vectors = {m:[r['vectors'][m]['p'] for r in holdout] for m in ens.MODELS}
        scores = {m:[proper_scores(p,y) for p,y in zip(vectors[m],labels)] for m in ens.MODELS}
        out['models'] = {}
        for m in ens.MODELS:
            metrics = {}
            for metric in ('log_loss','brier'):
                diffs = [a[metric]-b[metric] for a,b in zip(scores[m],scores[BASELINE])]
                interval = paired_interval(list(zip(dates,diffs)),resamples=RESAMPLES,seed=SEED)
                metrics[metric] = dict(mean=fsum(s[metric] for s in scores[m])/n,
                                       delta_vs_baseline=fsum(diffs)/n, exploratory_95_interval=interval,
                                       includes_zero=interval[0]<=0<=interval[1] if interval else None)
            out['models'][m] = dict(metrics=metrics, reliability=reliability(list(zip(vectors[m],labels))))
        out['status'] = 'EXPLORATORY_DIAGNOSTIC_ONLY'
        out['outcome_counts'] = dict(Counter(r['outcome'] for r in holdout))
    out['report_hash'] = digest(out)
    return out

def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('scorecard',type=Path)
    args=p.parse_args()
    try: print(f.dump(evaluate(f.read(args.scorecard.read_bytes()))))
    except (OSError, ValueError, KeyError, TypeError, OverflowError) as exc: p.exit(2,f'diagnostics rejected: {exc}\n')
if __name__=='__main__': main()
