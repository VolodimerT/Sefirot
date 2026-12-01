"""Date-only diagnostic of the installed DC optimizer, using Football-Data CSVs.

Run the same script against both checkouts using PYTHONPATH. Fixture dates
are split by UTC calendar week. This does not attest prematch availability.
"""
import argparse
import csv
from collections import Counter, defaultdict
from datetime import date, datetime, timedelta
from hashlib import sha256
import json
from pathlib import Path

from research.prediction_edge_v3.benchmark import outcome, project
from research.prediction_edge_v3.models import Config, _dc_fit, score_mass
from math import exp


def replay(paths, season):
    rows, sources, divisions, seen = [], {}, set(), set()
    for path in paths:
        raw = path.read_bytes()
        sources[path.name] = sha256(raw).hexdigest()
        for row in csv.DictReader(raw.decode('utf-8-sig').splitlines()):
            day = datetime.strptime(row['Date'], '%d/%m/%Y').date()
            divisions.add(row['Div'])
            identity = (day.isoformat(), row['HomeTeam'], row['AwayTeam'])
            if identity in seen:
                raise ValueError('duplicate fixture')
            seen.add(identity)
            goals = (int(row['FTHG']), int(row['FTAG']))
            if min(goals) < 0 or row['FTR'] != 'HDA'[outcome('1X2',goals)]:
                raise ValueError('inconsistent FT')
            rows.append(dict(id=len(rows), home=identity[1], away=identity[2],
                             home_goals=goals[0], away_goals=goals[1],
                             kickoff=day.isoformat()+'T00:00:00Z',
                             season=day.year-int(day.month < 7)))
    if len(divisions) != 1:
        raise ValueError('one competition required')
    weeks = defaultdict(list)
    for row in rows:
        if row['season'] == season:
            day = date.fromisoformat(row['kickoff'][:10])
            weeks[day-timedelta(days=day.weekday())].append(row)
    config = Config()
    cuts = []
    for week, targets in sorted(weeks.items()):
        cutoff = week.isoformat()+'T00:00:00Z'
        earliest = (week-timedelta(days=config.history_days)).isoformat()
        history = [r for r in rows if earliest <= r['kickoff'] < cutoff and 0 <= season-r['season'] <= 2]
        if len(history) < config.min_matches:
            continue
        counts = Counter(t for r in history for t in (r['home'],r['away']))
        fit = _dc_fit(history,cutoff,season,config)
        predictions = {}
        for r in targets:
            h,a = r['home'],r['away']
            if not fit['converged'] or min(counts[h],counts[a]) < config.min_team_matches:
                continue
            rates = [exp(intercept+fit['attack'][attack]+fit['defense'][defense])
                     for intercept,attack,defense in zip(fit['intercepts'],(h,a),(a,h))]
            try:
                mass,_ = score_mass(*rates,fit['rho'])
            except ValueError:
                continue
            predictions[r['id']] = [project(mass)['1X2'],outcome('1X2',(r['home_goals'],r['away_goals']))]
        cuts.append(dict(cutoff=cutoff,n=len(history),targets=len(targets),pred=predictions,
                         iterations=fit['iterations'],converged=fit['converged'],
                         gradient=fit['gradient_per_weight']))
    return dict(sources=sources, cuts=cuts)


if __name__ == '__main__':
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--season',type=int,required=True)
    parser.add_argument('csv',type=Path,nargs='+')
    args=parser.parse_args()
    print(json.dumps(replay(args.csv,args.season),allow_nan=False))
