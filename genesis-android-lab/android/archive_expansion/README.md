# GENESIS 0.4.5 archive expansion (offline LAB)

OpenFootball public-domain Git pin `3b8066e9c5825a84536185b8f11482cee3c7cb97`. Pinned 30 added blobs provide 10,699 historical reported final scores across five top flights, 2017–18 through 2022–23. Together with 5,243 existing rows, 15,942 distinct fixtures across 45 league-season buckets. The 257 excluded older entries remain excluded: 155 out of strict season dates, 101 cancelled, 1 awarded. Dates are proxies, not kickoff/publishing evidence. Exact normalized club IDs are scoped by league; no fuzzy or cross-provider merge.

The expansion is read-only. Tabs use it for the league table, search, archived match cards, and chronological historical replays only. Neither the app's retrospective scorecard cohort nor live model, calendar, settlement, RESEARCH SQLite or VERIFIED policy is changed. More historical context can legitimately change archive-only replay results, e.g. the first EPL day of 2023–24 no longer abstains solely because the 0.4.4 archive started there.

## Reproduce on Python 3.12.16 and Git

From the repository root, with prior 0.4.4 commit and source objects available:
```sh
git init upstream
git -C upstream fetch --depth 1 https://github.com/openfootball/football.json.git 3b8066e9c5825a84536185b8f11482cee3c7cb97
mkdir -p base generated
old=9f3032935c37b47a776a90a0d80fc1bb79e6128e
for n in openfootball-ft.jsonl.gz openfootball-archive-summary.json; do
 git show "$old:genesis-android-lab/android/app/src/main/python/intelligence_history/$n" >"base/$n"
done
python genesis-android-lab/android/archive_expansion/build.py upstream base generated
gzip -cd generated/openfootball-ft.jsonl.gz | sha256sum
PYTHONPATH=genesis-android-lab/android/app/src/main/python:genesis-android-lab/android \
 python -W error::ResourceWarning -m unittest discover -s genesis-android-lab/android -p 'test_*.py'
```

Expected uncompressed SHA-256: `ad258596e3f66e4095c74322dc12b17453847e392aa6635cc448ecf0b2172342`.
