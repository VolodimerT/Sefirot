# Stage I • A02 / C01 • LAB_ONLY

Work baseline: PR #94 at 1a2aad6189889a1e682ea2efa14c75f227bda2e6. Requirements traced to the Stage I instruction; the authoritative MASTER-ROADMAP, TASK-REGISTRY and ACCEPTANCE-MATRIX were unavailable for reconciliation. Independent sign-off pending.

## Operator reproduction

    PYTHONPATH=.:src python -m research.football_intelligence_v7.stage_i
    PYTHONPATH=src:.:tests python -m unittest test_stage_i test_football_intelligence_v7 test_prediction_edge_v3

First command emits one JSON object containing evidence and both scenario responses. Both commands work offline. No ingest, fitting, journal or database operation is required.

## A02 input and output schema v1

validate(records, cutoff) evaluates one batch for one fixture at a caller-supplied timezone-aware instant. Each input is a pair of metadata (below) and original bytes or None. One immutable lab observation is registered by original(). This closed allowlist intentionally excludes arbitrary feeds until A01. Record metadata cannot authorize its own source or refresh its publication time.

| Required metadata | Type and binding |
|---|---|
| match, home, away, tournament, market | Strings matching the independent fixture registry including team order and market period |
| source, rights | Exact synthetic source identifier and LAB_ONLY scope |
| published, received, verified | ISO instants with offsets, in ascending order through cutoff. Publication is pinned to the lab original. Reception and verification are operator-supplied lab metadata |
| sha256 | Lowercase hexadecimal SHA-256 over exact original bytes |

One result per input in input order: accepted (bool), scope, cutoff, sha256, age_seconds (number or null), metadata_coverage {required: count, missing: field names}, reasons (codes), claims (field, value, status). The age limit of 900 seconds is a synthetic boundary fixture. Incomplete, mismatched, stale, future or duplicate evidence emits UNKNOWN with explicit reasons. The first valid occurrence contributes evidence. Deduplication is scoped to the batch and compares original bytes by digest. FACT denotes the original lab HT score. INFERENCE denotes the deterministic scoreless predicate. External rights verification and persistent cross-batch identity are outside this lab contract.

## C01 interface and preregistration proposal

scenario(name) accepts S1 or S2. S1 calls the existing goal_model.estimate with Policy defaults on fixed synthetic history and emits scope, scenario, status, rates, outcomes (H/D/A) and scores (home goals, away goals, probability). The regression compares every score cell against #94's estimator. S2 emits scope, scenario, target, status PROTOCOL_ONLY and null probabilities. An unknown scenario raises ValueError.

For independent review before any use of real data:

1. Estimand: distribution of total regulation second-half goals conditional on observed HT 0:0. Freeze categories 0, 1, 2, 3+ and derive the secondary endpoint at least one goal. Exclude extra time, shootouts, abandoned matches, conflicting IDs or scores, missing period definition and duplicate matches. Labels use confirmed regulation FT minus HT. No inference about the minute of the first goal.
2. At prediction time freeze fixture identity, observed HT and receipt before play resumes. Verify that any team-strength inputs were available before kickoff. Retrospective HT/FT pairs lacking halftime receipt can assess an offline conditional distribution only. Keep unverifiable records out of an operational replay. Corrections after cutoff are versioned labels only.
3. Baseline: within the same competition use counts of the four categories in earlier eligible scoreless-HT matches, with add-one smoothing per category. Freeze the baseline at the split. For a future challenger use the identical eligible fixture IDs. The existing S1 FT distribution cannot be used directly as a conditional second-half forecast.
4. Once A01 authorizes use, choose the competition and freeze source hashes, time boundaries and exclusions before inspecting outcomes. Use the earliest 70% of eligible fixture dates as TRAIN and the remaining contiguous 30% as untouched HOLDOUT. Split dates atomically. Admit training labels only if already received by the split. No tuning on HOLDOUT and no pooling competitions to meet a quota.
5. Proposed lab floor per competition: 100 eligible TRAIN fixtures, 300 paired HOLDOUT fixtures and 30 distinct HOLDOUT dates. At n=300 the independent binary proportion's worst-case approximate 95% margin is ±5.7 percentage points. This is a planning floor, not power for multiclass superiority; clustering can widen uncertainty. Insufficient coverage yields INSUFFICIENT_SAMPLE. Revisit design only in a separately preregistered study.
6. Score primary multiclass Log Loss and sum-of-squares multiclass Brier. For the binary endpoint report calibration by five fixed equal-width probability bins with counts, mean prediction and observed frequency. Report coverage and exclusions, and paired differences with 95% date-cluster bootstrap intervals (resample dates together, 2000 draws, seed 20261202). Report sparse bins explicitly. No promotion from synthetic parity or underpowered holdout.

## Work checks and rollback

A02: mutate each identity field, revoke rights, alter bytes/hash, omit timestamps, reverse receipt order, submit a future observation, cross TTL by one second and submit a repeated receipt. C01: reproduce every S1 probability cell, check normalization and verify that S2 returns no forecast. Both lab paths are read-only. Rollback consists of discarding the research branch. A01 rights and review against the three governing documents remain gates for further use.

## Stage I.2 — Work handoff

From the PR root run:

    PYTHONPATH=src:.:tests python -m unittest test_wyscout_lab test_stage_i test_football_intelligence_v7 test_prediction_edge_v3
    PYTHONPATH=src:. python -c "from research.football_intelligence_v7 import wyscout_lab as w; print(w.historical_bundle(w.fixture_bytes(), w.receipt(), w.VERIFIED))"

Input is a pair of generated Wyscout-shaped JSON byte arrays (events and match), a separately pinned lab receipt and an explicit cutoff. Receipt fields bind revision, match, ordered teams, competition, market, research purpose, publication, receipt and verification. Real Wyscout and Figshare bytes have no entry. Even a valid historical receipt confers no prematch availability or model training rights. Original Stage I HT receipts now also reject a caller-modified availability timestamp.

Expected: HT 1–0, FT 1–2, four unique events, one duplicate. First-half stoppage time and second-half time can both display minute 46. Sort by period and relative seconds. Coordinates retain source 0–100 axes and missing positions are null. No conversion to metres or inferred position. Synthetic fixture exercises a home goal, away goal and own goal. Unsupported periods and ambiguous simultaneous goal sequences fail closed. Reconcile HT and FT against the separate match record. Substitutions come from formation data with minute precision. They are not assigned invented seconds or a score state. Fixture scope covers the listed encodings; support for real provider revisions requires review of A01 assets and provider conventions.

B01 reports observed event, pass, shot-event (type 10) and positioned-event counts for each team with event IDs. These are counts in the supplied stream; completeness of real streams and interpretation as tactical style are unvalidated.

### Unresolved acceptance dependencies

| Item | Available basis | Work action before real use |
|---|---|---|
| A02 | Synthetic register with independently pinned hashes and restricted purpose | Supply original A01 dataset/file allowlist, revision, license evidence and allowed use. Reconcile against TASK-REGISTRY and ACCEPTANCE-MATRIX. |
| C01 / S2 | C01 proposal: 100 TRAIN, 300 paired HOLDOUT, 30 holdout dates per competition, 70/30 date split | Supply versioned MASTER-ROADMAP criteria. Compare units (all HT/FT vs scoreless HT), tournament pooling, dates, TRAIN/HOLDOUT and metric precision. Work must record one approved rule before cohort selection. No automatic choice of threshold. |
| D01 → D02 | No ZIP bytes available for inspection | Supply original SEFIROT-D01-LAB.zip. Record SHA-256, inventory and inspect its evidence contracts and dependencies before deciding D02 compatibility. |

Acceptance of E01 reported by Work does not change these gates. No new deployment step or data migration. To revert Stage I.2 alone, revert its commit on the research branch.

## Stage I.3 targeted Work checks

A02 accepts a complete canonical record or the previous legacy-only record. canonical_example(cutoff) exposes the canonical input schema. Accepted evidence exposes all fourteen canonical fields. Mixed records must agree exactly with the lab pins and all supplied aliases. Timestamp strings in the synthetic receipt are pinned representations. The externally supplied cutoff governs admission. period=2H describes the target second-half count market; the observed HT score is the input evidence. line, side and book_id are required JSON null because this count observation has no quoted threshold, selected side or bookmaker. Deduplication is local to a single validate call, one fixture and one cutoff; the same verified original SHA-256 contributes at most once across both representations. Invalid records do not consume a key.

C01 scenario('S1').markets contains 1X2 in H/D/A order and TOTAL indexed by 1.5, 2.5, 3.5 with over and under. Work regression compares the underlying Python score cells and total market projections and invokes the existing JS CORE at the identical rate pair. JS publishes five-decimal aggregates from a truncated grid, with a comparison tolerance of 0.0000051 on this fixture. S2 remains PROTOCOL_ONLY.

B01 match_vector[team].features contains the value, unit, number of observed unique team events, regulation period, source identifier, original events hash and contributing event IDs for each counter. Completeness gives the number of rows with usable feature inputs over the observed team sample; for location it counts available positions. Whole-stream coverage is UNKNOWN. No tactical style label is inferred.

Run the Stage I.2 command above with Node available on PATH for the cross-runtime check.
