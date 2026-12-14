#!/usr/bin/env bash
set -euo pipefail
export TZ=UTC LC_ALL=C PYTHONDONTWRITEBYTECODE=1
base=5f25a1538555149e257be98f973252e85b70a240
source=$(realpath "$1")
recipe=$(realpath "$2")
[[ $(git -C "$source" rev-parse HEAD) == "$base" && -z $(git -C "$source" status --porcelain) ]]
tmp=$(mktemp -d)
trap 'rm -rf -- "$tmp"' EXIT
mkdir "$tmp/deps"
fetch() {
  curl --silent --show-error --fail --proto '=https' --tlsv1.2 --retry 2 --connect-timeout 20 --max-time 300 "$3" -o "$tmp/$2"
  printf '%s  %s\n' "$1" "$tmp/$2" | sha256sum --strict -c
}
while read -r hash file path; do
  fetch "$hash" "$file" "https://repo.maven.apache.org/maven2/$path"
done <<'LOCK'
01f5a92ac19bb2b3bf85e295a68f2c73c264369109158b566ce9b490af982948 ecj.jar org/eclipse/jdt/ecj/3.39.0/ecj-3.39.0.jar
c2a057a7aaa8946400f75f9d3c7400ec92b9833c7101605c47c25af02799ed16 chaquo.jar com/chaquo/python/gradle/17.2.0/gradle-17.2.0.jar
7f9baf492f6f55ffaf92de492e239b7d4e8e5ca7a0ab3a07698a35f413495276 deps/bootstrap-17.2.0-3.13.imy com/chaquo/python/runtime/bootstrap/17.2.0/bootstrap-17.2.0-3.13.imy
24fdece46f44d5a0037191235d33f700d65cd6761742b747dd7594c5bc0924ad deps/chaquopy-17.2.0-3.13-arm64-v8a.so com/chaquo/python/runtime/chaquopy/17.2.0/chaquopy-17.2.0-3.13-arm64-v8a.so
ca04e62c2d78faadec4eded08c199f35cf62bfaf4fddf226df240c22de72efba deps/chaquopy-17.2.0-3.13-x86_64.so com/chaquo/python/runtime/chaquopy/17.2.0/chaquopy-17.2.0-3.13-x86_64.so
9cf6f66ba74f89e334f9da3ffade49cfd3f48ed06030557299087216d7054c35 deps/chaquopy_java-17.2.0.jar com/chaquo/python/runtime/chaquopy_java/17.2.0/chaquopy_java-17.2.0.jar
afc927a07bb62edd108315ed062fe5276029e7bebe692465fa95ae17fff1e3a2 deps/libchaquopy_java-17.2.0-3.13-arm64-v8a.so com/chaquo/python/runtime/libchaquopy_java/17.2.0/libchaquopy_java-17.2.0-3.13-arm64-v8a.so
e0d0ae844e67d971546cb598186f36693981fab491a6db7fe23f0b54ea385af9 deps/libchaquopy_java-17.2.0-3.13-x86_64.so com/chaquo/python/runtime/libchaquopy_java/17.2.0/libchaquopy_java-17.2.0-3.13-x86_64.so
fae8cfd4d3910b6f978b22279fe820c0c6ba49d0ea20f7b106aa6130f1c8f355 deps/target-3.13.16-0-arm64-v8a.zip com/chaquo/python/target/3.13.16-0/target-3.13.16-0-arm64-v8a.zip
170942687a810350589202a65b4ee3b4b4c6344c5ddd750cdef35ab6cb727066 deps/target-3.13.16-0-stdlib-pyc.zip com/chaquo/python/target/3.13.16-0/target-3.13.16-0-stdlib-pyc.zip
77a6a3325aff0a171c36c11c8c3b2204a53783a3d42c29cff10a5ddecee5bfb6 deps/target-3.13.16-0-x86_64.zip com/chaquo/python/target/3.13.16-0/target-3.13.16-0-x86_64.zip
LOCK
while read -r hash file; do
  fetch "$hash" "$file" "https://dl.google.com/android/repository/$file"
done <<'LOCK'
0988cacad01b38a18a47bac14a0695f246bc76c1b06c0eeb8eb0dc825ab0c8e0 platform-35_r02.zip
bd3a4966912eb8b30ed0d00b0cda6b6543b949d5ffe00bea54c04c81e1561d88 build-tools_r35_linux.zip
LOCK
unzip -q "$tmp/platform-35_r02.zip" -d "$tmp/platform"
unzip -q "$tmp/build-tools_r35_linux.zip" -d "$tmp/tools"
export ANDROID_35_JAR="$tmp/platform/android-35/android.jar" ANDROID_BUILD_TOOLS="$tmp/tools/android-15" ECJ_JAR="$tmp/ecj.jar" CHAQUO_JAR="$tmp/chaquo.jar" CHAQUOPY_DEPS="$tmp/deps"
cp "$recipe"/{run_build.sh,package.py,dependencies.sha256} "$tmp/"
ln -s "$source/genesis-android-lab/android" "$tmp/android"
bash "$tmp/run_build.sh" cleanA
bash "$tmp/run_build.sh" cleanB
cmp "$tmp/cleanA/out/unsigned.apk" "$tmp/cleanB/out/unsigned.apk"
printf '%s  %s\n' e10c95c2538697d298339760b67ed08f053abc5d5ec6f718d1a9b8a0f8184683 "$tmp/cleanA/out/unsigned.apk" | sha256sum --strict -c
printf 'source=%s\nunsigned_sha256=%s\n' "$base" e10c95c2538697d298339760b67ed08f053abc5d5ec6f718d1a9b8a0f8184683 >> "${GITHUB_STEP_SUMMARY:-/dev/stdout}"
