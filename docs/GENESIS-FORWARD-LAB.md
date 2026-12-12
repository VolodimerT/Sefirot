# GENESIS: offline forward paper experiment
Exact starting commit: `e668869dc23e1a1dd44c3c932c0b8b09e7e4dba2`.
Paired data-import evidence: accepted FT90 archive SHA-256
`26f191d938836008c4fcb5f80998af50ead7dca6f7c3ffb5185a548a1ee57c56`.
The importer is not embedded or called by this CLI; an upstream operator
supplies admissible sports JSON and source receipts. Preserve original
source bytes separately. No network access, publishing or training.

## Seal and verify before the match
```sh
export PYTHONPATH=src:.
python -m research.genesis.forward seal --sports sports.json --schedule schedule.json \
  --ledger forward.sqlite3 > seal.json
python -m research.genesis.forward verify --seal seal.json --ledger forward.sqlite3
```
Each schedule JSON has exactly these top-level fields:
`synthetic` (boolean), `match` (identical to sports.match), `provider`
and `dfl`. Each source object has exactly `url`, `observed_at` (explicit
UTC), `sha256` (64 lowercase hex digits of the archived body). Both
observations must precede or equal sports.as_of. For real records, the
provider is OpenLigaDB Bundesliga matchdata and the reference is an
official DFL/Bundesliga page. The command evaluates the R4 quick mode
and accepts only a provisional probability vector. It records local
clock before kickoff and will not backdate a new seal.

Keep one ledger for the whole pilot; a second database is not part of that
pilot. The SQLite ledger stores canonical copies of each committed record;
a stdout file interrupted after commit can be recovered read-only with
`SELECT record FROM records WHERE stage='seal' AND source_id='real:<match.id>'`.
Do not repeat the write or overwrite a working seal to recover.
Hashes include exact input byte digests at seal time and canonical
object digests for deterministic local verification.

## Score only after a two-source confirmed regulation result
```sh
python -m research.genesis.forward score --seal seal.json --ft confirmed-ft.json \
  --ledger forward.sqlite3 > result.json
```
FT JSON has `synthetic`, `match` identical to the seal, `status`
set to `FINAL_REGULATION_90`, plus two objects `provider` and `dfl`.
Each object contains `url`, `observed_at`, `sha256` and
`score: [home, away]`. Each observation must be at least 90 elapsed
minutes after kickoff, after sealing, and not in the future. Both scores
must agree, be nonnegative integers, and come from two distinct URLs.
This 90-minute floor does not prove final whistle or completion: independently
check the actual source final status beforehand. It rejects late/new
pre-match seals, malformed timestamps/JSON, inconsistent bytes and
mixed fixture/synthetic identity. Ledger uniqueness rejects duplicates by
both source ID and normalized fixture (within the same ledger). Results
contain the sum-of-three-classes Brier score and natural-log loss for one
sample; they do not show calibration, model superiority or source rights.

## Verify the already sealed Cologne pilot without modifying it
```sh
python -m research.genesis.forward verify --legacy-pilot ../genesis-forward-koeln
# After both actual results are separately verified and recorded:
python -m research.genesis.forward score --legacy-pilot ../genesis-forward-koeln \
  --ft confirmed-ft.json --ledger forward.sqlite3 > koeln-result.json
```
This compatibility path accepts only the one exact original pilot receipt and
reproduces its output from hash-checked original files. It never reseals.
The CLI does not authenticate external pages, the operator's capture clock,
or a maliciously rewritten ledger; provenance is declared and must be
cross-checked against the locally archived evidence. No Cologne score is
provided or simulated in the real path.

## Regression
```sh
PYTHONPATH=src:.:tests python -m unittest discover -s tests -p 'test_genesis*.py' -v
```
