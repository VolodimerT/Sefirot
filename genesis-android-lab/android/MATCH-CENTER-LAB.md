# Match Center 0.4.1 LAB
Base: research branch GENESIS Android 0.3.9, repository HEAD
1f384ad051ac9d3d94320769572b41a0070376dc. Same package and signing certificate.
Open **Центр матчей** in the Android header. Archive uses league, season, optional
team/date filters, and paginated results. Calendar/RESEARCH uses stored exact
OpenLigaDB match IDs. Availability is indicated inside each card.

Archive replays use OpenFootball CC0 with a league-local identity, 730-day
history window and a two-calendar-day date cutoff. Scores for the selected
match and newer fixtures are not inputs. Historical receipts at the time of
the match are unknown. Goal projections share one uncalibrated Poisson score
matrix. This is a retrospective calculation, not a new prematch forecast.
It does not change the operating prediction model or join historical team IDs
to live names by guesswork.

Live cards do not calculate new predictions: only previously proven local
records with matching IDs and valid prematch chronology are shown. Legacy seals do not carry a validated joint score grid, so live
goal projections are not displayed, even when the three 1X2 marginals agree. Council roles are grouped by common evidence, not treated as votes or
additional source confirmations. Missing goal probabilities or profiles are
not reconstructed from later data. No changes to provider, schedule, tables,
freeze, verification policy, or model selection. No prices are required.

Run tests offline:
```sh
cd android
PYTHONPATH=app/src/main/python python -W error::ResourceWarning test_match_center.py
```
A physical network cycle is outside this LAB verdict. Signing material is not bundled.
