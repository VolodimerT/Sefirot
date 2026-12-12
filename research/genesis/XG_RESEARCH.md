# GENESIS R3 · Shot-location xG benchmark

An executable fit-and-score component, independent of the Poisson score simulator
and the production application. Given event coordinates, it assigns an open-play
shot the training cohort's empirical scoring probability for its distance/angle
bucket, shrunk towards the training global rate. Unseen geometry falls back to
that same frozen rate. It estimates **the goal probability conditional on a shot
that occurred**. It does not estimate pre-match team chances, forecast the
number of shots, adjust for lineups, or learn the effect of tactical systems.

## Run locally

```sh
PYTHONPATH=src:. python -m research.genesis.xg tests/fixtures/genesis-xg-synthetic.json
PYTHONPATH=src:.:tests python -m unittest test_genesis_xg
```

The fixture intentionally has a goal/location relationship. Its deterministic
50-training-shot/30-holdout-shot run verifies the method and exclusions, **not
effectiveness on football data**. The report includes Brier and log loss for
both geometry xG and the global-rate baseline, cohort/fit digests, counts and
the frozen probability for each evaluated shot. Holdout labels only score those
probabilities. Dependence among shots in the same match is why this small report
does not provide shot-independent confidence intervals or claim superiority.

## Contract for an authorized provider

Use schema `genesis-r3-shot-cohort-v1` with an explicit boolean `synthetic`,
`training_cutoff`, `evaluation_cutoff`, `source`, and `shots`. The source has
`name`, `terms_url`, `evidence_sha256`, and `declared_use` (expected:
`RESEARCH_MODEL_FIT_AND_EVALUATION`). This declaration links to evidence that
must be independently reviewed for real data: the code cannot verify a licence,
authority, access rights or the historical publication timestamp.

Each row supplies stable provider match/shot IDs, explicitly time-zoned kickoff,
shot instant, feature-observation and label-observation instants; open-play
kind; attacking-normalized x,y metres on a 105 m × 68 m pitch with the opposing
goal centred at (105,34); and boolean goal and synthetic. Labels and coordinates
must come from shot-time information and recorded outcome respectively; do not
use post-shot outcomes as features or conflate archive download time with an
earlier observed receipt. Shots in the same match stay on the same side of the
training boundary. Late training labels/features are excluded, not recategorized
as holdout. The evaluation cut-off excludes receipts at or beyond it. Penalties
and other shots are not evaluated by this fixed model.

For a real performance claim, first establish provider permission for private
training and validation, source chronology and event coverage, then use a
larger match-grouped evaluation with match-level uncertainty and comparisons
against baselines. No real event feed, xG superiority, live integration,
lineup/tactical support, or A01/B01/E02 completion is asserted here.
