# GENESIS personnel memory (local LAB)

This additive command tracks explicit observations about identified players and coaches.
It can use the same SQLite file as Mind but does not alter Mind tables. It does not
look up people, infer lineups, assert a complete squad, or change probabilities.
Use only public/otherwise authorized sports data and retain the original evidence.

Record one observation from a local source file:
```sh
PYTHONPATH=src:. python -m research.genesis.people record --db people.sqlite3 \
  --observation observation.json --source-file saved-source.bin
```
For real imports, explicitly add `--admit-host` with the exact authorized DNS
hostname. This is an operator assertion, not proof that the host authorized an
import, the URL matches the saved file, or the data was first published then.
Never include access tokens in URLs. No network connections are made.

Specify exactly these fields (the example is synthetic and its hash is a placeholder):
```json
{
  "team":"BL1:T1", "kind":"COACH", "entity":"C1", "name":"Demo Coach",
  "status":"AFFILIATED", "source_url":"https://example.test/fixture",
  "source_sha256":"<SHA-256 of the exact source file>",
  "observed_at":"2025-01-01T12:00:00Z", "synthetic":true
}
```
`PLAYER` and `COACH` are the supported roles. `AFFILIATED`, `LEFT`, and
`UNKNOWN` are the supported observation statuses. Use JSON null for unknown
names. Do not assign IDs from names alone. Conflicting latest observations with
the same observation timestamp produce `UNKNOWN_CONFLICT`, not a guessed winner.

```sh
PYTHONPATH=src:. python -m research.genesis.people team --db people.sqlite3 \
  --team BL1:T1 --as-of 'ACTUAL_UTC_CUTOFF' --synthetic
```
Use the returned `available_at` or a subsequent real UTC cutoff. Omit
`--synthetic` to read the real partition. The local time sampled at write lock
is the retrospective visibility gate: entering a historic observation cannot
make it appear in older slices. The ledger retains URL, hash and normalized
observation time, not the original evidence bytes. Keep source files alongside
the operator's artifact register. SQLite and local clocks are not external trust
anchors.

Checks: `PYTHONPATH=src:.:tests python -m unittest test_genesis_people`.
