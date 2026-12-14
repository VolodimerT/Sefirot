#!/bin/bash
set -euo pipefail
ROOT=$(cd "$(dirname "$0")"; pwd)
A=${ANDROID_35_JAR:?The Android 35 platform android.jar}
B=${ANDROID_BUILD_TOOLS:?Android build tools directory holding aapt2, d8, zipalign}
ECJ=${ECJ_JAR:?Eclipse compiler JAR}
CHAQUO=${CHAQUO_JAR:?Chaquopy JAR used for cacert.pem}
DEPS=${CHAQUOPY_DEPS:?Directory with pinned Chaquopy input files}
export LD_LIBRARY_PATH="$B/lib64" TZ=UTC LC_ALL=C PYTHONDONTWRITEBYTECODE=1
echo "01f5a92ac19bb2b3bf85e295a68f2c73c264369109158b566ce9b490af982948  $ECJ" | sha256sum -c -
echo "c2a057a7aaa8946400f75f9d3c7400ec92b9833c7101605c47c25af02799ed16  $CHAQUO" | sha256sum -c -
(cd "$DEPS"; sha256sum -c "$ROOT/dependencies.sha256")
W="$ROOT/$1"; mkdir -p "$W"/{out/classes,source}
ln -s "$ROOT/android" "$W/source/android"; ln -s "$DEPS" "$W/deps"; ln -s "$CHAQUO" "$W/chaquo.jar"
cd "$W"
python - "$ROOT/package.py" <<'PY'
import pathlib,re,sys,time,os,calendar
from zipfile import ZipInfo
source=pathlib.Path('source/android/app/build.gradle').read_text()
code=re.search(r"versionCode (\d+)",source)[1]
name=re.search(r"versionName '([^']+)'",source)[1]
recipe=pathlib.Path(sys.argv[1]).read_text().replace('android:versionCode="1" android:versionName="0.1-native-lab"',f'android:versionCode="{code}" android:versionName="{name}"')
assert 'versionCode="'+code+'"' in recipe
# Pin ZIP timestamps for generated entries. Original source paths keep preserved source bytes.
local=time.localtime
time.localtime=lambda t=None: local(calendar.timegm((2026,12,14,12,13,6)))
orig=ZipInfo.from_file.__func__
@classmethod
def from_file(cls, filename, arcname=None, *, strict_timestamps=True):
    info=orig(cls,filename,arcname,strict_timestamps=False); info.date_time=(2000,1,1,0,0,0); return info
ZipInfo.from_file=from_file
exec(compile(recipe,'pinned-packaging','exec'),{'__name__':'__main__'})
PY
java -jar "$ECJ" -8 -proc:none -nowarn -cp "$A:$DEPS/chaquopy_java-17.2.0.jar" -d out/classes $(find -L source/android/app/src/main/java -name '*.java' | sort)
cd out
python - <<'PY'
from pathlib import Path
from zipfile import ZipFile,ZipInfo,ZIP_DEFLATED
with ZipFile('app.jar','w') as z:
 for p in sorted(Path('classes').rglob('*.class')):
  i=ZipInfo(str(p.relative_to('classes')),(2000,1,1,0,0,0)); z.writestr(i,p.read_bytes(),ZIP_DEFLATED)
PY
"$B/d8" --min-api 24 --lib "$A" --output . app.jar "$DEPS/chaquopy_java-17.2.0.jar"
"$B/aapt2" link -I "$A" --manifest AndroidManifest.xml -o manifest.apk
python - <<'PY'
from pathlib import Path
from zipfile import ZipFile,ZipInfo,ZIP_DEFLATED,ZIP_STORED
with ZipFile('manifest.apk') as m,ZipFile('raw.apk','w') as z:
 for n in m.namelist():
  i=ZipInfo(n,(2000,1,1,0,0,0)); z.writestr(i,m.read(n),m.getinfo(n).compress_type)
 for p in sorted(Path('assets').rglob('*'))+sorted(Path('lib').rglob('*'))+[Path('classes.dex')]:
  if p.is_file():
   i=ZipInfo(str(p),(2000,1,1,0,0,0)); z.writestr(i,p.read_bytes(),ZIP_STORED if str(p).endswith('.so') else ZIP_DEFLATED)
PY
"$B/zipalign" -f 4 raw.apk unsigned.apk
sha256sum unsigned.apk
