#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")"
B="$PWD/sdk/build-tools/35.0.0"; A="$PWD/sdk/platforms/android-35/android.jar"; export LD_LIBRARY_PATH="$B/lib64"
test -r ../genesis-native-build/lab.jks && test -r ../genesis-native-build/labpass
rm -rf source out
mkdir -p source out/classes
cp -r ../genesis-03-intelligence/android source/
python3 package.py
java -jar ecj.jar -8 -proc:none -nowarn -cp "$A:deps/chaquopy_java-17.2.0.jar" -d out/classes $(find source/android/app/src/main/java -name '*.java')
cd out
(cd classes; zip -qr ../app.jar .)
"$B/d8" --min-api 24 --lib "$A" --output . app.jar ../deps/chaquopy_java*.jar
"$B/aapt2" link -I "$A" --manifest AndroidManifest.xml -o raw.apk
zip -q -r raw.apk classes.dex lib assets
"$B/zipalign" -f 4 raw.apk aligned.apk
umask 077
"$B/apksigner" sign --ks ../../genesis-native-build/lab.jks --ks-pass file:../../genesis-native-build/labpass --out SEFIROT-GENESIS-0.3-NATIVE-CANDIDATE.apk aligned.apk
"$B/apksigner" verify --verbose --print-certs SEFIROT-GENESIS-0.3-NATIVE-CANDIDATE.apk
"$B/aapt2" dump badging SEFIROT-GENESIS-0.3-NATIVE-CANDIDATE.apk | grep -E '^(package|native-code|minSdkVersion)'
sha256sum SEFIROT-GENESIS-0.3-NATIVE-CANDIDATE.apk
