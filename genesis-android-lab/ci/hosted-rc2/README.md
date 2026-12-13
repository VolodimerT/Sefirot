# GENESIS 1.0 RC1 · SUPREMACY FINAL NIGHT

Base: 0.4.8 HEAD `10acc78ceab01f3384967e02de35530da155a66c`.
Research candidate only. App ID and existing LAB signer remain unchanged; APK
versionCode 23 and versionName 1.0-rc1. Not GENESIS 1.0 FINAL.

## User-visible changes

- Match Center: GENESIS CORE explanation is visible before the long match
  projections; the data groups and caveats expand on request. The dialog body
  is bounded and scrollable, with the close button outside the body.
- The existing archive score grid now yields goal percentiles, spread and
  scenarios independently of outcome labels. Dispersion is explicitly not a
  confidence interval. No new live goals/xG estimates or market actions.
- Autopilot → Local check without network: cached fixture count, local age,
  counts of still-future kickoffs and single-source reported results, and
  persisted local retry window. The screen does not download anything, write
  user state, produce a schedule, override a delay, or claim HTTPS success or
  worker execution. The same strict second-source requirement remains in place.

No changes to the working model, training or promotion policy, network
adapter, provider authorizations, settlement, VERIFIED, production,
December Quest, or Hermes. Archive base remains 15,942 matches, five leagues.
Live forecast cycles and physical Android must be verified separately;
neither a signable package nor an emulator is a substitute.

## Reproduce

```sh
cd genesis-android-lab
PYTHONPATH=android/app/src/main/python:android \
  python -W error::ResourceWarning -m unittest discover -s android -p 'test_*.py'
```

## RC2

Fresh or cleared local state shows the absence of a stored interval explicitly.
The UI does not say that missing local evidence authorizes a network request.
The display-only guard does not modify provider dates, files, or authorizations.
Android package versionCode: 24 (1.0-rc2).
