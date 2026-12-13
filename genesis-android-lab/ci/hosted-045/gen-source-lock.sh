#!/usr/bin/env bash
# Run only on a trusted, exact, fresh checkout of genesis-android-lab.
set -euo pipefail
export LC_ALL=C
cd -- "${1:?genesis-android-lab source directory}"
find android/app/src/main android/app/build.gradle android/verify_sources.py android/test_data \
     android/intelligence_lab_tests src research -type f ! -path '*/__pycache__/*' ! -name '*.pyc' -print0 \
    | sort -z | xargs -0 sha256sum
find android -maxdepth 1 -name 'test_*.py' -type f -print0 | sort -z | xargs -0 sha256sum
