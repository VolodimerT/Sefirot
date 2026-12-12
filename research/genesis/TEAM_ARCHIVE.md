# Team archive memory (GENESIS research)
This is a durable read model for football results from one source. It does not admit data to the two-source Mind ledger, settle results, or train or change any prediction model. Community-source availability is the actual observed archive receipt; it is **not** the time the result was first published. A profile cannot see the archive before it was ingested. Profiles report totals and home, away, and latest-five splits over the known schedule, not necessarily complete history.

From the repository root, use `PYTHONPATH=src:.`. Use an isolated SQLite file; neither network access nor a second source is implied. The snapshot pin and timestamp come from a previously retained archive receipt, not a freshly recomputed trust decision:

```sh
export PYTHONPATH=src:.
E=/path/to/prior-research-capture
sha25=$(awk '/bl1-2025.json/{print $1}' "$E/SHA256SUMS")
sha26=$(awk '/bl1-2026.json/{print $1}' "$E/SHA256SUMS")
python -m research.genesis.team_archive ingest --db genesis-team-research.sqlite \
    --snapshot 2025 "$(cat "$E/bl1-2025.utc")" "$sha25" "$E/bl1-2025.json" \
    --snapshot 2026 "$(cat "$E/bl1-2026.utc")" "$sha26" "$E/bl1-2026.json"
python -m research.genesis.team_archive profile --db genesis-team-research.sqlite --team 40
python -m research.genesis.team_archive profile --db genesis-team-research.sqlite --team 16 --season 2026
python -m unittest discover -s tests -p 'test_genesis_team_archive.py'
```

The second process above is the readback. Repeat ingest for an idempotence check. Outputs label separate observation and visibility times. Use `profile --as-of <UTC ISO timestamp>` to inspect historical app visibility; the cutoff is not an option to fabricate a historical first publication. Changed scores, aliased fixtures, re-dating or pin differences are rejected; no automatic correction. Updates and deletes on archive rows are not supported.

Data attribution: [OpenLigaDB](https://www.openligadb.de), [ODbL 1.0](https://opendatacommons.org/licenses/odbl/1-0/), [provider license](https://www.openligadb.de/lizenz). Source bytes and exported databases remain private; Git changes are source code, tests and docs only.
