# GENESIS: descriptive replays from later OpenLigaDB snapshots

This executable does not create a seal or write a ledger. Supply the original
pre-match input, untouched, and the exact captured OpenLigaDB bytes plus
capture timestamps. For 2026 the capture directory contains
`bl1-2025.json`, `bl1-2025.utc`, `bl1-2026.json`, `bl1-2026.utc`.
An optional persisted historical score is read only **after** all four model
vectors have returned.

```sh
PYTHONPATH=src:. python -m research.genesis.retrospective_replay \
  --captures /path/to/captures --target /path/to/immutable-input.json \
  --settled-score /path/to/score.json
```

The caller must authenticate capture receipts against independently archived
evidence. No CLI input or later archive proves as-of availability. The provider's
latest-update proxy is not a verified final whistle or first publication.
The outcome and all other same-day/future matches are excluded before reading
result fields. A conservative embargo and a second 24-hour sensitivity run
help reveal sensitivity only; this does not remove all hindsight risk nor
permit prospective scoring or model adoption. Read the output label and
preserve the original pre-match artifact. No external LLM or bookmaker input.
