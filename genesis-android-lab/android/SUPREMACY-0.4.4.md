# GENESIS SUPREMACY · 0.4.4 LAB candidate
Base: 0.4.1 research commit 9149904afce6cf4a7bfb5bf33e492cc2eb7582f5.
No provider, scheduler, active model, or database migration changes.
**Статистика** opens the quality panels without a dialog. The retrospective
section compares six methods on the same 1,681 match IDs. The class order for
RPS is HOME/DRAW/AWAY, Brier is a sum over three classes. Exact ties between top
outcomes are excluded from top-one and ECE (with separate counts). Confidence
and accuracy have ten fixed bins; diagrams require at least 30 unambiguous
outcomes. Listed trends are disjoint blocks of 30, not a significance claim.
ECE is top-label only, not full multiclass calibration.

RESEARCH revalidates the stored prematch proof, match identity, archive bytes,
original prematch snapshot with no published score and final score at regulation time and recomputed score before counting it. It does
not mutate local state. VERIFIED is a separate local receipt-derived view;
synthetic examples are counted separately and excluded. No promotion.

Archived Match Center derives the displayed PAPER event probabilities from one
score grid. DNB draw is a push; European handicap draw is a distinct outcome;
Asian quarter lines split equally into adjacent half lines. No odds, EV, sizing,
tactical claims or bets. Legacy live seals expose neither unsupported goal
events nor these archived PAPER projections.

Run from android/:
```sh
PYTHONPATH=app/src/main/python python -W error::ResourceWarning test_quality_center.py
PYTHONPATH=app/src/main/python python -W error::ResourceWarning test_match_center.py
```
