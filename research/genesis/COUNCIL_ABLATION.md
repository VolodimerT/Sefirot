# GENESIS · Council review-signal ablation

This executable takes a cohort of ordinary sports inputs and regenerates each
offline Council result. It applies four fixed, transparent diagnostic rules,
then repeats the review decision with one role removed at a time. The emitted
JSON shows per-role coverage/abstentions, exact changed decisions, triggered
reasons, and optional review-label confusion matrices. R0 refusal is a hard
gate and cannot be weakened. None of the rules selects or alters a forecast.

```sh
PYTHONPATH=src:.:tests python -m unittest test_genesis_council_ablation
PYTHONPATH=src:. python -m research.genesis.council_ablation cohort.json
```

The input schema is `genesis-r2-ablation-input-v1`, with a strict boolean
`synthetic` and a nonempty `cases` list. Each case contains `sports`, the same
input accepted by R0. Optionally supply matched `artifacts` plus integer
`season` for challenger comparison, and a boolean `review_expected` if an
independent annotator labeled whether the case merits review. Labels require a
cohort-level `annotation_method` documenting the protocol. Treat metrics from
toy labels as tests only. For a real review-quality claim, collect annotations
without showing judges the Council votes and pre-register thresholds.

The first four rules concern historical sample size, the probability gap,
stress sensitivity, and disagreement only with matched comparators. All other
roles are information-only in this harness. In particular, tactics/scouting/
context still abstain when verified data are missing, and the simulator/events
expert still expose only the baseline's score/football-event information. A
zero change in this binary decision is not evidence that a role has no wider
utility (signals can be redundant or a role can lack data). Match-outcome
accuracy must be tested separately; this tool neither assigns model weights nor
evaluates result probabilities.
