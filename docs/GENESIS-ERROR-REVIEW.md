# GENESIS error review (research only)

From the repository root:

```sh
PYTHONPATH=src python -m research.genesis.error_review path/to/batch.json
```

The command accepts the same manifest as `research.genesis.prospective_scorecard`:
`{"entries":[{"forecast":"forecast.json","ft":"ft.json","provider_capture":"provider.json","official_extract":"official.txt"}]}`.
Files stay in the manifest directory. The command revalidates the frozen comparison pins and both exact result receipts, without network or persistence writes. It preserves scorecard evidence hashes, including the limit that the league extract is manually attested.

A pilot gives match-level Brier/Log Loss, probability of the actual outcome, and top-outcome misses, without an aggregate claim or an experiment proposal. Synthetic data stays in LAB. No real hypothesis is selected until the existing TRAIN/CALIBRATION/HOLDOUT coverage and chronology gates clear. The current real registry pins only two pilot forecasts; prospective new split registrations are required before this CLI can produce a real experiment proposal. An empty manifest safely reports `WAIT_COHORT`.

For a sufficient real cohort, the screen measures raw draw-probability residuals on CALIBRATION only; PILOT and HOLDOUT do not choose its hypothesis. A detectable signal triggers an offline proposal for a training-only draw-logit offset versus the unchanged model, using a new preregistered holdout, paired proper scores and matchday-clustered uncertainty. The screen is descriptive, not causal. The CLI does not tune a candidate, modify configurations, approve a change or deploy anything. Independent review and explicit authorization of a new candidate remain mandatory.
