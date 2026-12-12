# GENESIS R3 — Hudl StatsBomb offline shot research adapter

## Use boundary

The provider's [official Open Data
repository](https://github.com/hudl/open-data) and [Public Data User
Agreement](https://github.com/hudl/open-data/blob/master/LICENSE.pdf)
(agreement PDF observed SHA-256
`a5462e69aeb71a39268b760b110c5c2190a2e0cee3015ba976f66bd71f6c2bb4`)
allow analysis and research on the selected archive; a private noncommercial
model fit is a research interpretation of §1.1, not an explicit unrestricted
ML licence. §§1.2 and 7 restrict redistribution, external provision, and
commercial use. The provider requests details before data access in §2.2; use
only an already authorized copy under the account holder's reviewed terms.
For publication of analysis, §1.4 and the README require provider
attribution including the logo. Nothing here licenses live data,
other sources, third-party uploads, or product deployment. No real match
event files were obtained or bundled for this implementation.

## Operator path (local, private)

Use `PYTHONPATH=src:. python -m research.genesis.statsbomb_xg manifest.json --events-dir /path/to/authorized/events`.
The adapter has no HTTP client. Refer to the [Open Data event specification
v1.1](https://github.com/hudl/open-data/blob/master/doc/StatsBomb%20Open%20Data%20Specification%20v1.1.pdf)
and author a manifest with:

- `schema`: `genesis-statsbomb-archive-v1`; `synthetic`: explicit boolean.
- `source`: a 40-hex official Git commit `commit`, exact official
  `terms_url` as used above, `terms_sha256` of the reviewed PDF, and
  `use_declaration` set to `AUTHORIZED_NONCOMMERCIAL_LOCAL_ANALYSIS_ONLY`.
  This is the operator's declaration, not a software legal/identity check.
- `kickoff_split`: ISO timelined cutoff used only for chronological ordering
  of matches. `captured_as_of`: actual latest inclusive archive receipt
  horizon, no later than local current clock.
- `matches`: items with string numeric `match_id`, supported
  `kickoff_utc` and HTTPS `kickoff_source_url`, pinned `events_url`
  `https://raw.githubusercontent.com/hudl/open-data/<commit>/data/events/<match_id>.json`,
  `events_sha256`, and actual `archive_observed_at`. Place the unmodified
  bytes in `<match_id>.json` in the chosen local events directory.

A single pinned snapshot cannot establish what was available at a historical
cutoff. The provider period clock is not an absolute event instant; halftime,
stoppages and receipt history cannot be reconstructed by adding it to kickoff.
This adapter preserves honest file observation times, never supplies fake
historical `shot_at` or historical receipts, and emits a **separate
retrospective report**. It reuses the native xG estimator, not the
point-in-time eligibility function. To enter the latter, first provide
verified absolute event instants, source observations and permissions; do not
relabel the output of this adapter as point-in-time input.

The adapter accepts open-play Shot events in periods 1 and 2, requires the
regulation-end event and minimum 90 elapsed minutes before archive observation,
uses the attacking 120×80 event coordinate system normalized linearly to the
estimator's 105×68 pitch, and maps Shot outcome Goal to the binary label.
It ignores provider xG and all player or freeze-frame features. Individual
shot predictions stay inside the process; the only outward JSON is the fit
summary and aggregate metrics, but even that output is private until the
publication conditions are met. Held-out labels cannot enter fit weights.
This tests shot-conditional location xG, not a pre-match forecast or team
strength. Quality on real data remains unmeasured.

Synthetic verification:
`PYTHONPATH=src:.:tests python -m unittest test_genesis_statsbomb_xg test_genesis_xg`.
