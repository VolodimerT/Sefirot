"""One offline entry point for the four GENESIS analysis depths."""
import argparse
import json
from pathlib import Path

from sefirot.contracts import digest
from research.genesis.council import _council
from research.genesis.forecast import forecast
from research.genesis.world import build_world

MODES = ("quick", "standard", "deep", "research")
APP_MODES = {"STANDARD": "quick", "ADVANCED": "standard", "EXPERT": "deep", "GENESIS": "research"}


def run(sports, *, mode="standard", seed=None, draws=None, artifacts=(), season=None):
    """Compute the requested depth. No mode admits sources or promotes a model."""
    mode = APP_MODES.get(mode, mode)
    if mode not in MODES:
        raise ValueError("unknown analysis depth")
    if type(sports.get("synthetic")) is not bool:
        raise ValueError("GENESIS run requires explicit boolean provenance (synthetic)")
    artifacts = list(artifacts)
    if mode != "research" and (seed is not None or draws is not None or artifacts or season is not None):
        raise ValueError("seed, draws, artifact and season options require research mode")
    if bool(artifacts) != (season is not None):
        raise ValueError("matched research requires both frozen artifacts and a season")
    if season is not None and (type(season) is not int or not 1 <= season <= 9999):
        raise ValueError("season must be an integer in [1, 9999]")
    if artifacts and (len(artifacts) != 2 or {a["model"] for a in artifacts} !=
                      {"DC_DYNAMIC_V1", "SOS_LITE_V1"}):
        raise ValueError("matched research requires one frozen DC and one frozen SOS fit")
    # Canonicalize the order of two named fits for a reproducible request.
    artifacts.sort(key=lambda a: a["model"])
    r0 = forecast(sports, artifacts=artifacts, season=season, compare_models=bool(artifacts))
    council = _council(r0) if mode != "quick" else None
    world = None
    provenance = None
    if mode in ("deep", "research"):
        world = build_world(sports, seed=0 if seed is None else seed,
                            draws=1000 if draws is None else draws)
        parent_hash = r0["report_hash"]
        expected_parent = parent_hash
        if artifacts:
            # World consumes the quote-free baseline view, not frozen rivals or
            # the matched comparison. Do not relabel its simulation as research R0.
            baseline = {k: v for k, v in r0.items() if k not in {"report_hash", "comparison"}}
            baseline["challengers"] = []
            expected_parent = digest(baseline)
        if world["r0_report_hash"] != expected_parent:
            raise ValueError("World baseline provenance mismatch")
        provenance = {
            "world_r0_report_hash": world["r0_report_hash"],
            "relation": "SAME_R0_REPORT" if world["r0_report_hash"] == parent_hash
            else "BASELINE_VIEW_WITHOUT_CHALLENGERS",
        }

    comparison = {"status": "NOT_REQUESTED"}
    if mode == "research":
        if not artifacts:
            comparison = {"status": "INCOMPLETE", "reason": "NO_MATCHED_FROZEN_FITS"}
        elif "comparison" not in r0:
            comparison = {"status": "INCOMPLETE", "reason": "R0_BASELINE_UNAVAILABLE"}
        else:
            comparison = r0["comparison"]
    result = {
        "schema": "genesis-analysis-v1", "scope": "OFFLINE_RESEARCH_ONLY",
        "mode": mode, "synthetic": r0["synthetic"], "source_rights_verified": False,
        "status": r0["status"], "r0": r0, "council": council, "world": world,
        "world_provenance": provenance, "matched_comparison": comparison,
    }
    result["run_hash"] = digest(result)
    return result


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("sports", type=Path)
    parser.add_argument("--mode", choices=(*MODES, *APP_MODES), default="standard")
    parser.add_argument("--artifact", type=Path, default=[], action="append")
    parser.add_argument("--season", type=int)
    parser.add_argument("--seed", type=int)
    parser.add_argument("--draws", type=int)
    args = parser.parse_args(argv)

    def load(path):
        return json.loads(path.read_text(encoding="utf-8"))

    try:
        result = run(load(args.sports), mode=args.mode, seed=args.seed, draws=args.draws,
                     artifacts=[load(path) for path in args.artifact], season=args.season)
    except (OSError, ValueError, KeyError, TypeError) as exc:
        parser.error(str(exc))
    print(json.dumps(result, sort_keys=True, indent=2, ensure_ascii=False, allow_nan=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
