# GENESIS local research cycle

Run one poll, without network or a sportsbook, from the accepted GENESIS checkout:

```sh
mkdir -p ./research-inbox ./research-state
PYTHONPATH=src:. python -m research.genesis.cycle \
  --inbox ./research-inbox --ledger ./research-state/genesis-cycle.sqlite3
```

Use a **new dedicated ledger**. It is not an importer for the archived first pilot,
or a substitute for the forward CLI's manual evidence routes. Do not point it at
original archived or production evidence. The command starts no service and
installs no schedule. It can be invoked by an already approved local scheduler.

Use one subdirectory per accepted fixture. Place the existing forward CLI input
formats `sports.json` and `schedule.json` there before kickoff. Do not edit these
two files after a seal; retain them until after settlement. Verify lawful provenance,
cutoffs and source evidence before staging inputs. A finished match cannot be added
as a new prediction. Stage `ft.json` only after a seal and only after obtaining two
matching regulation-time confirmations with actual observation times. Final
evidence must satisfy the accepted forward CLI validation. Prefer write to a
temporary sibling and then atomic rename to its final name. Synthetic input is
disabled unless `--allow-synthetic` is supplied.

Every launch returns machine-readable JSON:

- `SEALED`, then `AWAITING_FT` on later launches: forecast is saved once.
- `WAITING_INPUT`, `WAITING_INPUT_CUTOFF`, or `WAITING_FT_OBSERVATION`: no new row.
- `SCORED`, then `ALREADY_SCORED`: one score from original forecast and admissible FT.
- `MISSED_CUTOFF`, `NEEDS_CORRECTION`, `RETRYABLE_IO`, `SYNTHETIC_DISABLED`:
  no successful operation for that job. Fix the input or retry I/O. One failed job
  does not stop the rest.
- `COMPLETED_INPUT_CHANGED`: completed record remains intact; comparison to a
  different FT cannot replace it. This workflow has no correction/re-scoring route.

A poll with declined/problem jobs exits 1 after reporting all outcomes. A global
I/O or configuration fault exits 2. Polls on one ledger are serialized via its
SQLite lock sidecar; interruption frees the OS lock. Retry against the same ledger.
Existing records and exact admitted input bytes persist in SQLite. Kept artifact
bytes written before a subsequently rejected transaction are not successful records.
Do not delete the ledger to retry a job. Preserve its stable path and lock sidecar
while a poll is running, and back up the ledger while stopped. Do not mix this
producer and the manual forward CLI as concurrent writers to the same ledger.

Run the focused independent CLI checks:

```sh
PYTHONPATH=src:.:tests python -m unittest discover -s tests -p test_genesis_cycle.py -v
```

Stage status, save/restart, replay/no duplicate, ambiguous or invalid results,
and local evidence checks do not establish predictive accuracy. Polling is
offline: trusted source acquisition, provider authentication, deployment,
and a persistent autonomous schedule are not part of this deliverable.
