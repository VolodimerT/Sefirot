# GENESIS: OpenLigaDB → approved local inbox

This bridge can fetch one public Bundesliga matchday from OpenLigaDB, preserve
raw observations, and stage the exact input formats used by the accepted offline
`research.genesis.cycle` command. It does not fetch from a site pretending to be an
independent verifier. This staging code does not deploy a schedule or service.

## Capture and verify

```sh
export PYTHONPATH=src:.
python -m research.genesis.openliga_bridge capture \
  --cache ./capture --season SEASON_START_YEAR --matchday MATCHDAY
```

Substitute real integer values in the command. Requests are GET to the fixed
public HTTPS Bundesliga endpoint by season and matchday; no redirects, keys or
unapproved providers. At most one request per invocation with a per-matchday
persistent cooldown (five minutes normally; at least one hour for HTTP 429/503,
honoring a longer valid Retry-After). Request socket timeout is eight seconds;
response size limit 2 MiB plus an elapsed-time read guard. Concurrent attempts
for the same matchday get a diagnostic rather than another request. Honor any
more restrictive provider terms/quotas; do not use this command to sweep seasons.

`CAPTURED`: raw body and receipt Content SHA-256 and UTC request/read times
persist under the cache. `REVALIDATED_CACHE`: an ETag was rechecked, but the saved
200 observation and eligibility time are not rewritten. `WAIT_*`: no replacement
observation; do not treat stale cache as a fresh observation. No clock is externally
authenticated. This adapter uses equivalent strict fixture/FT semantics; it does
not automatically bless A01/B01/E02 or the benchmark history.

[OpenLigaDB](https://www.openligadb.de/) supplies data under
[ODbL](https://www.openligadb.de/lizenz); recheck its
[terms](https://www.openligadb.de/nutzungsbedingungen) and suitable authorization
before real captures. No images are requested or republished by the bridge.

## Stage approved evidence

```sh
python -m research.genesis.openliga_bridge stage --cache ./capture --inbox ./inbox \
  --season YEAR --matchday DAY --match-id OPENLIGADB_ID --history-day EARLIER_DAY \
  --dfl-schedule ./dfl-schedule.json --dfl-history ./dfl-history.json
python -m research.genesis.cycle --inbox ./inbox --ledger ./genesis-cycle.sqlite3
```

Use multiple `--history-day` options when needed, up to 12 specified days.
Capture each permitted earlier day independently and retain its observation.
The bridge only uses history independently attested by the operator, and requires
at least one corroborated match per target team. This lower technical threshold is
not a demonstration of statistical adequacy. Preserve corroboration originals.
The bridge's JSON inputs describe officer/operator-verified facts; they are not
provider signatures. In the pre-match schedule file use:

```json
{
  "synthetic": false,
  "match": {
    "id": "oldb:bl1:2026:999999999", "home": "1", "away": "2", "league": "bl1",
    "kickoff": "2026-12-31T14:30:00Z", "sport": "football",
    "format": "REGULATION_90", "competition_profile": "MEN"
  },
  "dfl": {
    "url": "https://www.bundesliga.com/example",
    "observed_at": "2026-12-30T12:34:56Z",
    "sha256": "0000000000000000000000000000000000000000000000000000000000000000"
  }
}
```

**Example shape only:** replace every placeholder with an actually verified
match, correct local UTC observation, allowed DFL URL, and SHA-256 of saved original
or explicitly described capture/extract. Do not copy the example as evidence.
For history use an object with `"fixtures"` containing this shape by provider
fixture ID; add integer `"score": [home, away]` inside each `dfl` object.
The calculated observation bound is when the FT is known to have been observed
by both sources; it is not a whistle time or first publication.

After kickoff, re-capture when authorized and rerun `stage` with `--dfl-ft` and
the same cache, inbox and match ID. The DFL FT attestation uses the same per-fixture
shape with `"score": [home, away]`. It must agree with exactly one OpenLigaDB
`After90Minutes` result, `matchIsFinished=true`, and both observation times at
least 90 minutes after kickoff. Run the unchanged cycle command. It will score
only if a valid prior seal exists. The bridge stages no new pre-match job after
kickoff; it does not mutate existing source files. Legacy December 12–13 pilot IDs
83270, 83268, 83267, and 83266 are reserved for their separate journal and never
staged by this command. Wait states, stale provenance and missing real evidence
are not successful forecasts or completed cycles.

```sh
PYTHONPATH=src:.:tests python -m unittest discover -s tests -p test_genesis_openliga_bridge.py -v
```

Tests use mocked provider payloads and DFL declarations. They verify technical
composition, not external authentication, sporting accuracy or approval to run
against actual targets. No unchanged GENESIS decisions advance into production.
