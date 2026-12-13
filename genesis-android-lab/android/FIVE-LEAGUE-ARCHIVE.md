# Android Five-League Archive — 0.3.9 LAB
0.3.8 delivered source ZIP SHA-256: 9d71872d51b0a7fe0713337581bb2e135088c9ebea602b6335ee404791b79dbe.

Memory → Archive of leagues → league, season, optional team. Offline, no
database changes and no admission to live research or VERIFIED. Results are
historical scores as reported, not a chronological proof of availability, official
standings or independently verified regulation-time scores. The UI shows missing
results, calculated points without sanctions, and provenance.

OpenFootball CC0 1.0: https://github.com/openfootball/football.json
Pinned source 3b8066e9c5825a84536185b8f11482cee3c7cb97. Exact imported
normalized stream SHA-256
547de3393f05c679bc96802f366ea91b76fa86ebfbe77a7184b336b650bf4d40.
Existing OpenLigaDB ODbL and Wyscout CC BY attribution are unchanged.

Run offline from the source root:
```sh
cd android
PYTHONPATH=app/src/main/python python -W error::ResourceWarning test_historical_tables.py
```

APK: package `org.sefirot.genesis.lab`, versionCode 13, Android 7 or later.
The original signing key is not distributed. No network or model changes.
