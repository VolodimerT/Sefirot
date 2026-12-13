#!/usr/bin/env bash
# Fail closed. Usage: bash run.sh <locked-source> <tool-cache> <new-evidence-dir>.
set -euo pipefail
umask 077
export LC_ALL=C.UTF-8 TZ=UTC PYTHONHASHSEED=0 PYTHONDONTWRITEBYTECODE=1
HERE="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)"
SOURCE="$(realpath -- "${1:?source root}")"
CACHE="$(realpath -m -- "${2:?tool cache}")"
OUT="$(realpath -m -- "${3:?new evidence directory}")"
BASE=2d84e13ee61a2e3ec73ee660ff1fbe35ff7a0fd8
PYTHON="${CI_PYTHON:-python3}"
if [[ "${CI_TOOLCHAIN_DOWNLOAD:-0}" == 1 && -z "${GITHUB_ACTIONS:-}" ]]; then
    printf '%s\n' 'Official toolchain network downloads enabled explicitly; no sports requests.'
fi
[[ -d "$SOURCE/android" && ! -e "$OUT" ]]
mkdir -p -- "$OUT" "$CACHE/deps"
exec > >(tee "$OUT/build.log") 2>&1
echo 'status=LAB_CI_ONLY'
echo "expected_base=$BASE"
if [[ "${GITHUB_ACTIONS:-}" == true ]]; then
    origin="$(git -C "$SOURCE" rev-parse --show-toplevel)"
    test "$(git -C "$SOURCE" rev-parse HEAD)" = "$BASE"
    test "$(realpath "$origin/genesis-android-lab")" = "$SOURCE"
    test -z "$(git -C "$origin" status --porcelain)"
    printf 'workflow_sha=%s\nrun_id=%s\nrun_attempt=%s\nrunner=%s %s\n' \
         "$GITHUB_SHA" "$GITHUB_RUN_ID" "$GITHUB_RUN_ATTEMPT" "${ImageOS:-UNKNOWN}" "${ImageVersion:-UNKNOWN}"
else
    echo 'local_source_origin=LIBRARY_EXPORT_SHA256_AND_SOURCE_LOCK'
fi
echo "started_utc=$(date -u +%FT%TZ)"
uname -srm
"$PYTHON" -VV
java -version

# Git checkout and trusted export must both match the same pinned file seals.
(cd "$SOURCE" && sha256sum --strict --quiet --check "$HERE/source.lock")
echo 'source_lock=PASS'
 "$PYTHON" -B "$HERE/test_packager.py"
(cd "$SOURCE" && "$PYTHON" -B android/verify_sources.py)
(cd "$SOURCE" && PYTHONPATH="$HERE/offline:$SOURCE/android/app/src/main/python:$SOURCE/android/app/src/main/python/intelligence_lab:$SOURCE/src:$SOURCE" \
    "$PYTHON" -B -W error::ResourceWarning "$HERE/run-tests.py")

fetch() {
    local hash="$1" file="$2" uri="$3"
    if [[ ! -f "$file" ]]; then
        [[ "${CI_TOOLCHAIN_DOWNLOAD:-0}" == 1 ]] || { echo "missing locked local input: ${file##*/}"; return 1; }
        curl --silent --show-error --fail --proto '=https' --tlsv1.2 --retry 2 \
             --connect-timeout 20 --max-time 300 "$uri" -o "$file.part"
        printf '%s  %s\n' "$hash" "$file.part" | sha256sum -c --quiet
        mv -- "$file.part" "$file"
    fi
    printf '%s  %s\n' "$hash" "$file" | sha256sum -c --quiet
    echo "locked $hash ${file##*/}"
}
while read -r hash file path; do
    fetch "$hash" "$CACHE/$file" "https://repo.maven.apache.org/maven2/$path"
done < "$HERE/maven.lock"
while read -r hash file; do
    fetch "$hash" "$CACHE/$file" "https://dl.google.com/android/repository/$file"
done < "$HERE/sdk.lock"

WORK="$(mktemp -d)"
trap 'rm -rf -- "$WORK"' EXIT
mkdir -- "$WORK/sdk-platform" "$WORK/sdk-build"
unzip -q "$CACHE/platform-35_r02.zip" -d "$WORK/sdk-platform"
unzip -q "$CACHE/build-tools_r35_linux.zip" -d "$WORK/sdk-build"
SDK="$WORK/sdk-platform/android-35/android.jar"
B="$WORK/sdk-build/android-15"
export LD_LIBRARY_PATH="$B/lib64"
"$B/aapt2" version
"$B/d8" --version
"$B/apksigner" version

build() {
    local root="$1"
    mkdir -p -- "$root/src" "$root/classes"
    local hash name destination
    # Different physical directories, different mtime, deliberately no Gradle/build cache.
    while read -r hash name; do
        case "$name" in
            android/app/src/main/*|android/app/build.gradle)
                destination="$root/src/$name"
                mkdir -p -- "$(dirname -- "$destination")"
                cp -- "$SOURCE/$name" "$destination"
                touch -d "$2" "$destination"
                ;;
        esac
    done < "$HERE/source.lock"
    mapfile -d '' JAVA < <(find "$root/src/android/app/src/main/java" -type f -name '*.java' -print0 | sort -z)
    (("${#JAVA[@]}">0))
    java -jar "$CACHE/ecj.jar" -8 -proc:none -nowarn -encoding UTF-8 \
         -classpath "$SDK:$CACHE/deps/chaquopy_java-17.2.0.jar" -d "$root/classes" "${JAVA[@]}"
    "$PYTHON" -B "$HERE/package_apk.py" prepare "$root/src" "$CACHE" "$root"
    "$PYTHON" -B -c 'from pathlib import Path; import sys; p=Path(sys.argv[1]); sys.path.insert(0,sys.argv[2]); from package_apk import archive,tree; archive(tree(p/"classes"),p/"app.jar")' "$root" "$HERE"
    "$B/d8" --min-api 24 --lib "$SDK" --output "$root" "$root/app.jar" "$CACHE/deps/chaquopy_java-17.2.0.jar"
    "$B/aapt2" link -I "$SDK" --manifest "$root/AndroidManifest.xml" -o "$root/manifest.apk"
    "$PYTHON" -B "$HERE/package_apk.py" combine "$root"
    "$B/zipalign" -P 16 -f 4 "$root/raw.apk" "$root/unsigned.apk"
    "$B/zipalign" -P 16 -c 4 "$root/unsigned.apk"
}
build "$WORK/first" '2001-02-03 UTC'
build "$WORK/a-different-path/second" '2015-06-07 UTC'
cmp "$WORK/first/unsigned.apk" "$WORK/a-different-path/second/unsigned.apk"
echo 'double_clean_unsigned_byte_comparison=PASS'
"$PYTHON" -B "$HERE/package_apk.py" verify "$SOURCE" "$WORK/first/unsigned.apk" > "$OUT/payload-parity.json"
"$B/aapt2" dump badging "$WORK/first/unsigned.apk" > "$OUT/apk-badging.txt"
grep -E "^(minSdkVersion|sdkVersion):'24'$" "$OUT/apk-badging.txt"
grep -Fx "targetSdkVersion:'34'" "$OUT/apk-badging.txt"
grep -E "^package: name='org\.sefirot\.genesis\.lab' versionCode='19' versionName='0\.4\.5-archive-expansion-lab' " "$OUT/apk-badging.txt"

# Per-job disposable key: never read or export owner/production key; no signed artifact leaves.
keytool -genkeypair -alias ci-throwaway -keyalg RSA -keysize 2048 -validity 1 \
        -dname 'CN=GENESIS CI disposable, O=TEST ONLY' -storetype PKCS12 \
        -keystore "$WORK/throwaway.p12" -storepass ci-test-only -keypass ci-test-only
"$B/apksigner" sign --ks "$WORK/throwaway.p12" --ks-pass pass:ci-test-only \
        --v1-signing-enabled false --v2-signing-enabled true --v3-signing-enabled true \
        --v4-signing-enabled false --out "$WORK/test-only.apk" "$WORK/first/unsigned.apk"
"$B/apksigner" verify --min-sdk-version 24 --verbose --print-certs "$WORK/test-only.apk" > "$OUT/disposable-signature.txt"
grep -Fx 'Verified using v2 scheme (APK Signature Scheme v2): true' "$OUT/disposable-signature.txt"
grep -Fx 'Verified using v3 scheme (APK Signature Scheme v3): true' "$OUT/disposable-signature.txt"
"$B/zipalign" -P 16 -c 4 "$WORK/test-only.apk"
"$PYTHON" -B "$HERE/package_apk.py" verify "$SOURCE" "$WORK/test-only.apk" > "$WORK/test-parity.json"
cmp "$OUT/payload-parity.json" "$WORK/test-parity.json"
cp -- "$WORK/first/unsigned.apk" "$OUT/GENESIS-0.4.5-ci-UNSIGNED.apk"
(cd "$OUT" && sha256sum GENESIS-0.4.5-ci-UNSIGNED.apk payload-parity.json apk-badging.txt disposable-signature.txt > SHA256SUMS)
cat "$OUT/SHA256SUMS"
echo "completed_utc=$(date -u +%FT%TZ)"
echo 'CI_LAB_PASS: No production signing, install/telemetry, sports request, rollout, or release approval'
