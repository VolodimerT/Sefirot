# GENESIS CORE 0.4.6 LAB

Based on 2d84e13ee61a2e3ec73ee660ff1fbe35ff7a0fd8. The match card now displays
which data yielded its existing probabilities, counts history, shows the point
gap between leading outcomes, and distinguishes shared evidence lineages from
independent confirmation. Historical replay and saved single-source RESEARCH
remain distinct. Without a usable calculation the explanation abstains. The
existing Council and working probability vectors remain unchanged; the metadata
does not add confirmation, confidence, a predicted outcome, or a new model.
The quality screen distinguishes the 15,942 archived matches from the 1,681
actually evaluated in its historical benchmark. The archive is not reclassified.

The module adds only a read-only projection. It imports no transport or
persistence. The app never uses this display projection to admit data, weaken
VERIFIED, settle matches, train, or activate a model. The ordinary user route
is Center of Matches; in archived mode choose league/season then match. A
sealed local match continues to show its original probabilities.

Test (Python stdlib, from genesis-android-lab):

```sh
PYTHONPATH=android/app/src/main/python:android python -W error::ResourceWarning \
   -m unittest discover -s android -p 'test_*.py'
```

## 0.4.7 hardening

The opener constructs a strict allowlist at the CORE boundary. Archived scores,
result data, match identity, and non-allowlisted provenance or Council fields
are not passed to the explainer even if the legacy display receives them. The
bridge regression intercepts the precise call input, not merely its output.

0.4.8 additionally rejects non-boolean or VERIFIED input *before* invoking the
explainer and validates scalar provenance; malformed types cannot cross CORE.
