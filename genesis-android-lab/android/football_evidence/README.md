# GENESIS historical football evidence · Bundesliga 2017/18

Read-only reconstruction. This cannot supply current player/coach facts, write forecast data, receive live data or grant pre-match/VERIFIED admission. Historical pre-kickoff availability is UNKNOWN. Wyscout IDs must not be treated as IDs from another source.

Attribution: Wyscout, published by Luca Pappalardo and Emanuele Massucco (2019); [Soccer Match Event Dataset, Figshare v2](https://doi.org/10.6084/m9.figshare.c.4415000.v2), [paper](https://doi.org/10.1038/s41597-019-0247-7), [CC BY 4.0](https://creativecommons.org/licenses/by/4.0/). This is a GENESIS-derived subset, numerical aggregate and compact roster representation; original raw bytes not included. Source DOIs: [Matches v1](https://doi.org/10.6084/m9.figshare.7770422.v1), [Players v3](https://doi.org/10.6084/m9.figshare.7765196.v3), [Events v1](https://doi.org/10.6084/m9.figshare.7770599.v1). The JSON binds all source hashes and the event range. Item-level DataCite records supply CC BY 4.0; complete matches and players were checksum validated; the full Events CRC/MD5 is not tested.

Reproduce offline with Python 3.10+:

    python build_archive.py /path/to/pinned/asc-wyscout /tmp/wyscout_bundesliga_2017_historical.json
    cmp /tmp/wyscout_bundesliga_2017_historical.json ../app/src/main/python/intelligence_history/wyscout_bundesliga_2017_historical.json
    PYTHONPATH=../app/src/main/python python -m unittest -v test_historical_people
    OPENFOOTBALL_HISTORY=/path/to/normalized/historical_ft.jsonl PYTHONPATH=../app/src/main/python python -m unittest -v test_team_intelligence

Read API: load_archive(path) and summary(archive), team_profile(archive,id), player_profile(archive,id), coach_profile(archive,id), fixture_evidence(archive,id). Returns historical-only scope and can_affect_forecast=false. Keep under archived season, not current-fixture or model inputs.

Coverage: 306 fixtures, 34 rounds, 18 teams, 612 XIs and 6,732 starters across 428 players; 4,270 bench entries and 4,268 catalogue joins; known coach on 578/612 club-fixture slots. Adjacent XI overlap, substitution counts and observed coach transitions are descriptions, not estimated substitute quality, causes of changes or causal coaching effects. Dataset directory role is not per-match position.

Events: 10,976 whole events from seven contiguous fixture groups in a checked byte range. Last group truncated and six ended within prefix; not a full archive completeness claim. Raw provider labels and descriptive sample counts only; no per-90, off-ball tracking, inferred formation, pressing/PPDA, tactical prediction or extrapolation. Unattributed IDs and unjoined player records tracked separately.
