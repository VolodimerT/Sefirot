from pathlib import Path as P
from zipfile import ZipFile as Zip,ZIP_DEFLATED
from hashlib import sha1
import shutil,json
s=P("source/android/app/src/main"); o=P("out"); a=o/"assets/chaquopy"; d=P("deps")
def write(p,b):
 p.parent.mkdir(exist_ok=True,parents=True);p.write_bytes(b)
t=(s/'AndroidManifest.xml').read_text()
(o/'AndroidManifest.xml').write_text(t.replace('<manifest ', '<manifest package="org.sefirot.genesis.lab" android:versionCode="4" android:versionName="0.3-intelligence-lab" ').replace('<application ', '<uses-sdk android:minSdkVersion="24" android:targetSdkVersion="34"/>\n    <application '))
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
(a/'build.json').write_text(json.dumps(dict(python_version='3.13',extract_packages=['sefirot'],assets={str(p.relative_to(a)):sha1(p.read_bytes()).hexdigest() for p in a.rglob('*') if p.is_file()})))
