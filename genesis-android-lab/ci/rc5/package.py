from pathlib import Path as P
from zipfile import ZipFile as Zip,ZIP_DEFLATED
from hashlib import sha1
import shutil,json
s=P("source/android/app/src/main"); o=P("out"); a=o/"assets/chaquopy"; d=P("deps")
def write(p,b):
 p.parent.mkdir(exist_ok=True,parents=True);p.write_bytes(b)
t=(s/'AndroidManifest.xml').read_text()
(o/'AndroidManifest.xml').write_text(t.replace('<manifest ', '<manifest package="org.sefirot.genesis.lab" android:versionCode="1" android:versionName="0.1-native-lab" ').replace('<application ', '<uses-sdk android:minSdkVersion="24" android:targetSdkVersion="34"/>\n    <application '))
shutil.copytree(s/'assets',o/'assets')
write(a/'cacert.pem', Zip('chaquo.jar').read('com/chaquo/python/cacert.pem'))
shutil.copy(next(d.glob('*.imy')),a/'bootstrap.imy')
shutil.copy(next(d.glob('*stdlib-pyc.zip')),a/'stdlib-common.imy')
for abi in ['x86_64','arm64-v8a']:
 b=a/'bootstrap-native'/abi
 write(b/'java/chaquopy.so',next(d.glob('chaquopy-*'+abi+'.so')).read_bytes())
 write(o/'lib'/abi/'libchaquopy_java.so',next(d.glob('libchaquopy_java-*'+abi+'.so')).read_bytes())
 with Zip(next(d.glob('*'+abi+'.zip'))) as z,Zip(a/('stdlib-'+abi+'.imy'),'w',ZIP_DEFLATED) as dist:
  for p in z.namelist():
   if p.endswith('/'): continue
   name=P(p).name
   if p.startswith('jniLibs/'):write(o/'lib'/abi/name,z.read(p))
   elif p.startswith('lib-dynload/'):
    if name.split('.')[0] in '_bz2 _ctypes _datetime _lzma _random _opcode _struct binascii math mmap zlib'.split():write(b/name,z.read(p))
    else:dist.writestr(name,z.read(p))
for k in ['common','arm64-v8a','x86_64']:
 Zip(a/f'requirements-{k}.imy','w').close()
with Zip(a/'app.imy','w',ZIP_DEFLATED) as z:
 for p in sorted((s/'python').rglob('*')):
  if '__pycache__' not in str(p):z.write(p,p.relative_to(s/'python'))
# Reproduce historical RC5 manifest ordering independent of filesystem traversal.
order=['bootstrap.imy', 'cacert.pem', 'stdlib-arm64-v8a.imy', 'stdlib-common.imy', 'requirements-x86_64.imy', 'requirements-arm64-v8a.imy', 'requirements-common.imy', 'stdlib-x86_64.imy', 'app.imy', 'bootstrap-native/x86_64/binascii.cpython-313-x86_64-linux-android.so', 'bootstrap-native/x86_64/_random.cpython-313-x86_64-linux-android.so', 'bootstrap-native/x86_64/_datetime.cpython-313-x86_64-linux-android.so', 'bootstrap-native/x86_64/mmap.cpython-313-x86_64-linux-android.so', 'bootstrap-native/x86_64/_lzma.cpython-313-x86_64-linux-android.so', 'bootstrap-native/x86_64/_bz2.cpython-313-x86_64-linux-android.so', 'bootstrap-native/x86_64/_ctypes.cpython-313-x86_64-linux-android.so', 'bootstrap-native/x86_64/_struct.cpython-313-x86_64-linux-android.so', 'bootstrap-native/x86_64/math.cpython-313-x86_64-linux-android.so', 'bootstrap-native/x86_64/zlib.cpython-313-x86_64-linux-android.so', 'bootstrap-native/x86_64/_opcode.cpython-313-x86_64-linux-android.so', 'bootstrap-native/arm64-v8a/binascii.cpython-313-aarch64-linux-android.so', 'bootstrap-native/arm64-v8a/math.cpython-313-aarch64-linux-android.so', 'bootstrap-native/arm64-v8a/_struct.cpython-313-aarch64-linux-android.so', 'bootstrap-native/arm64-v8a/_random.cpython-313-aarch64-linux-android.so', 'bootstrap-native/arm64-v8a/_opcode.cpython-313-aarch64-linux-android.so', 'bootstrap-native/arm64-v8a/_lzma.cpython-313-aarch64-linux-android.so', 'bootstrap-native/arm64-v8a/zlib.cpython-313-aarch64-linux-android.so', 'bootstrap-native/arm64-v8a/mmap.cpython-313-aarch64-linux-android.so', 'bootstrap-native/arm64-v8a/_bz2.cpython-313-aarch64-linux-android.so', 'bootstrap-native/arm64-v8a/_datetime.cpython-313-aarch64-linux-android.so', 'bootstrap-native/arm64-v8a/_ctypes.cpython-313-aarch64-linux-android.so', 'bootstrap-native/x86_64/java/chaquopy.so', 'bootstrap-native/arm64-v8a/java/chaquopy.so']
actual={p.relative_to(a).as_posix() for p in a.rglob('*') if p.is_file()}
if actual != set(order):
 raise ValueError('Unexpected Chaquopy asset set: '+repr(sorted(actual.symmetric_difference(order))))
(a/'build.json').write_text(json.dumps(dict(python_version='3.13',extract_packages=['sefirot'],assets={k:sha1((a/k).read_bytes()).hexdigest() for k in order})))
