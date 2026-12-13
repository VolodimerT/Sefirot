# GENESIS 0.4.5 reproducibility gate

Build target 2d84e13ee61a2e3ec73ee660ff1fbe35ff7a0fd8, checked by full source
manifest. Run locally with locked cached inputs:

```sh
CI_PYTHON=python3.13 bash genesis-android-lab/ci/hosted-045/run.sh EXACT_APP_SOURCE LOCK_CACHE NEW_EVIDENCE_DIR
```

The source path is the exact `genesis-android-lab` directory. Lock filenames,
hashes and download sources are in `sdk.lock`, `maven.lock`, and the runner.
Locally 173 checks (3+60+110), dual byte-equal unsigned builds with differing
paths/mtimes, 133 exact Python/data files, Android metadata (SDK24, target34,
code 19), two ABIs and disposable v2/v3 passed. Unsigned SHA-256
d198afda1394cff7dba1a4cf16d0ffa5718f84f4518d71327ffcf1c17e3895f2.
It is not the released signed APK digest. No owner key, unverified rollout,
sports data request, production write or shared APK storage is part of this workflow.

The GitHub workflow is bound only to a distinct research CI branch and uses the
standard public runner. The workflow writes a receipt in the run summary and
does not publish fallible artifacts to Actions storage. Two independent hosted
images/runs would still be needed to claim reproducibility across runners.
