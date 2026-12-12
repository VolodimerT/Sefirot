"""Read-only model error review and prospective experiment proposal for GENESIS."""
from argparse import ArgumentParser
from math import fsum
from pathlib import Path

from research.genesis import ensemble as ens
from research.genesis import forward as f
from research.genesis import prospective_scorecard as sc
from sefirot.contracts import digest

DRAW_RESIDUAL_THRESHOLD = 0.08


def _fixture_errors(fixture):
    actual = fixture["outcome"]
    index = ens.OUTCOMES.index(actual)
    errors = {}
    for model in ens.MODELS:
        p = fixture["vectors"][model]["p"]
        top = [outcome for outcome, prob in zip(ens.OUTCOMES, p) if prob == max(p)]
        errors[model] = dict(probability_of_actual=p[index], top_outcomes=top,
                             top_miss=actual not in top, scores=fixture["scores"][model])
    return dict(id=fixture["id"], split=fixture["split"], outcome=actual,
                forecast_sha256=fixture["forecast_sha256"], ft_sha256=fixture["ft_sha256"],
                models=errors)


def _calibration_draw_signal(fixtures):
    """Calibration split only: HOLDOUT and PILOT outcomes cannot steer this hypothesis."""
    cohort = [r for r in fixtures if r["split"] == "CALIBRATION"]
    n = len(cohort)
    observed = sum(r["outcome"] == "DRAW" for r in cohort) / n
    metrics = {}
    for model in ens.MODELS:
        predicted = fsum(r["vectors"][model]["p"][ens.OUTCOMES.index("DRAW")] for r in cohort) / n
        metrics[model] = dict(observed=observed, predicted=predicted, residual=observed - predicted)
    # Retain MODELS order for exact ties; no holdout-driven selection.
    model = max(ens.MODELS, key=lambda m: abs(metrics[m]["residual"]))
    residual = metrics[model]["residual"]
    hypothesis = ("DRAW_UNDERPREDICTION" if residual > 0 else "DRAW_OVERPREDICTION") if (
        abs(residual) >= DRAW_RESIDUAL_THRESHOLD) else "NO_SCREENING_SIGNAL"
    return dict(sample_size=n, model=model, hypothesis=hypothesis, threshold=DRAW_RESIDUAL_THRESHOLD,
                residuals=metrics, calibration_only=True, causal_claim=False)


def review_pairs(rows, *, synthetic=False):
    """Analyze already paired rows; use the CLI for verification from source bytes."""
    card = sc.evaluate_pairs(rows, synthetic=synthetic)
    fixtures = card["per_fixture"]
    status = "LAB_ONLY" if synthetic else "WAIT_COHORT"
    signal = proposal = None
    if not synthetic and not card["gates_remaining"]:
        signal = _calibration_draw_signal(fixtures)
        if signal["hypothesis"] == "NO_SCREENING_SIGNAL":
            status = "MONITOR_ONLY"
        else:
            status = "PROPOSAL_REVIEW_REQUIRED"
            proposal = dict(
                intervention="TRAIN_ONLY_DRAW_LOGIT_OFFSET_AND_RENORMALIZE",
                candidate_model=signal["model"], baseline="FROZEN_UNADJUSTED_SAME_MODEL",
                preregister_before="Reading any outcomes from the future evaluation cohort.",
                data_split="Fit on earlier closed data. Compare only on a new, paired, untouched holdout; never reuse this report's fixtures.",
                metrics=["LOG_LOSS_PRIMARY", "MULTICLASS_BRIER_SECONDARY", "SIGNED_DRAW_RESIDUAL_SECONDARY"],
                analysis="Report paired uncertainty by matchday, coverage, exclusions, and all three metrics; no auto-promotion.",
                min_holdout=sc.MINIMUM["HOLDOUT"], min_holdout_days=sc.MIN_HOLDOUT_DAYS,
                min_per_outcome=sc.MIN_PER_OUTCOME,
                next_gate="INDEPENDENT_REVIEW_AND_EXPLICIT_APPROVAL_REQUIRED")
    ret = dict(schema="genesis-error-review-v1", synthetic=synthetic, status=status,
               scorecard_hash=card["report_hash"], counts=card["counts"],
               gates_remaining=card["gates_remaining"], evidence_scope=card["evidence_scope"],
               errors=[_fixture_errors(r) for r in fixtures],
               signal=signal, experiment_proposal=proposal, performance_claim=False,
               model_update_permitted=False, independent_review_required=True)
    ret["report_hash"] = digest(ret)
    return ret


def main(argv=None):
    parser = ArgumentParser(description=__doc__)
    parser.add_argument("batch", type=Path, help="same immutable evidence manifest as prospective_scorecard")
    args = parser.parse_args(argv)
    try:
        rows = sc.load_batch(args.batch, now=f.clock())
        result = review_pairs(rows)
        print(f.dump(result))
    except (OSError, ValueError, KeyError, TypeError, OverflowError) as exc:
        parser.exit(2, f"GENESIS error review rejected: {exc}\n")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
