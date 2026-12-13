"""Offline GENESIS R1/R3 score memory, profiles and seeded scenario sampling."""
import argparse
from bisect import bisect_right
from collections import Counter
from itertools import accumulate
import json
from math import fsum
from pathlib import Path
from random import Random

from sefirot.contracts import Policy, digest
from sefirot.evidence import eligible_history
from sefirot.probability import distribution
from research.genesis.forecast import forecast


def _profile(team, rows, prior, prior_games, minimum):
    games = [r for r in rows if team in (r["home"], r["away"])]
    counts = len(games)
    scored = sum(r["home_goals"] if r["home"] == team else r["away_goals"] for r in games)
    conceded = sum(r["away_goals"] if r["home"] == team else r["home_goals"] for r in games)
    return {
        "team": team, "games": counts,
        "status": "DESCRIPTIVE" if counts >= minimum else "INSUFFICIENT_HISTORY",
        "fixture_ids": [r["id"] for r in games],
        "goals_for": scored, "goals_against": conceded,
        "shrunk_goals_for_per_game": (scored + prior_games * prior) / (counts + prior_games)
        if counts else None,
        "shrunk_goals_against_per_game": (conceded + prior_games * prior) / (counts + prior_games)
        if counts else None,
    }


def _sample(mass, seed, draws):
    pairs = sorted(mass)
    cumulative = list(accumulate(mass[pair] for pair in pairs))
    cumulative[-1] = 1.0
    rng, counts = Random(seed), Counter()
    for _ in range(draws):
        pair = pairs[min(bisect_right(cumulative, rng.random()), len(pairs)-1)]
        counts[pair] += 1
    return {
        "1x2_counts": {"HOME": sum(n for (h, a), n in counts.items() if h > a),
                       "DRAW": sum(n for (h, a), n in counts.items() if h == a),
                       "AWAY": sum(n for (h, a), n in counts.items() if h < a)},
        "score_counts": [{"home": h, "away": a, "count": n}
                         for (h, a), n in sorted(counts.items())],
    }


def build_world(sports, *, seed=0, draws=1000):
    """Build a dated, replayable snapshot without writing a store.

    The caller owns verified origin/rights. Outputs do not admit data to A01,
    certify team identity across providers, or claim xG/tactical modeling.
    """
    if type(seed) is not int or not 0 <= seed < 2**32:
        raise ValueError("seed must be an integer in [0, 2**32)")
    if type(draws) is not int or not 1 <= draws <= 10_000:
        raise ValueError("draws must be an integer in [1, 10000]")
    if type(sports.get("synthetic")) is not bool:
        raise ValueError("world snapshot needs explicit boolean provenance")
    base = forecast(sports)  # league, evidence, prematch and identity boundaries
    result = {
        "schema": "genesis-world-v1", "scope": "OFFLINE_RESEARCH_ONLY",
        "match_id": base["match"]["id"], "as_of": base["as_of"],
        "synthetic": base["synthetic"], "source_rights_verified": False,
        "r0_report_hash": base["report_hash"], "issues": base["issues"],
        "status": "UNKNOWN", "memory": None, "profiles": None, "simulation": None,
    }

    # R0 only sets team_games after checking fixture identity, format and cutoff.
    # Missing team history still permits a dated historical memory snapshot.
    if "team_games" in base:
        policy = Policy()
        rows, excluded = eligible_history(sports, policy)
        if [row["id"] for row in rows] != base["used_history"] or excluded != base["excluded_history"]:
            raise ValueError("history eligibility mismatch against R0")
        prior_games = policy.prior_games
        home, away = (base["match"][k] for k in ("home", "away"))
        # Do not count the profiled teams' own matches toward the shrinkage prior.
        donors = [r for r in rows if not {home, away}.intersection((r["home"], r["away"]))]
        prior = (fsum(r["home_goals"] + r["away_goals"] for r in donors) + 2*prior_games*1.225
                 ) / (2*(len(donors) + prior_games))
        result["memory"] = {"rows": [dict(row) for row in rows], "history_hash": digest(rows),
                            "excluded_fixture_ids": excluded}
        h, a = (_profile(t, rows, prior, prior_games, policy.min_team_games) for t in (home, away))
        result["profiles"] = {"home": h, "away": a, "prior_mean": prior,
                              "prior_games": prior_games, "prior_donor_games": len(donors)}
        result["status"] = "PROFILE_ONLY"
        if base["status"] == "PROVISIONAL" and all(p["status"] == "DESCRIPTIVE" for p in (h, a)):
            # A simple venue-neutral independent Poisson research scenario.
            rates = {
                "home": (h["shrunk_goals_for_per_game"] + a["shrunk_goals_against_per_game"]) / 2,
                "away": (a["shrunk_goals_for_per_game"] + h["shrunk_goals_against_per_game"]) / 2,
            }
            if not all(.01 <= rate <= 12 for rate in rates.values()):
                result["issues"] = sorted(set(result["issues"]) | {"SCENARIO_RATE_OUT_OF_RANGE"})
            else:
                mass, tail = distribution(rates["home"], rates["away"])
                if tail > policy.max_tail:
                    result["issues"] = sorted(set(result["issues"]) | {"SCENARIO_SCORE_TAIL_TOO_LARGE"})
                else:
                    result["status"] = "SCENARIO_ONLY"
                    result["simulation"] = {
                        "method": "INDEPENDENT_POISSON_SHRUNK_SCORES",
                        "calibration": "UNCALIBRATED",
                        "seed": seed, "draws": draws, "rates": rates, "score_tail_bound": tail,
                        **_sample(mass, seed, draws),
                    }
    result["snapshot_hash"] = digest(result)
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("sports", type=Path)
    parser.add_argument("--seed", type=int, default=0)
    parser.add_argument("--draws", type=int, default=1000)
    args = parser.parse_args()
    sports = json.loads(args.sports.read_text(encoding="utf-8"))
    print(json.dumps(build_world(sports, seed=args.seed, draws=args.draws),
                     indent=2, sort_keys=True, allow_nan=False))


if __name__ == "__main__":
    main()
