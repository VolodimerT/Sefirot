"""Deterministic Python/data payload and aligned APK inputs; no network or signing."""
import hashlib
import io
import json
import re
import sys
import zipfile
from pathlib import Path

ABIS = ("arm64-v8a", "x86_64")
FIXED_ZIP_DATE = (1980, 1, 1, 0, 0, 0)
BOOTSTRAP = set("_bz2 _ctypes _datetime _lzma _random _opcode _struct binascii math mmap zlib".split())
PACKAGE = "org.sefirot.genesis.lab"


def require(ok, message):
    if not ok:
        raise ValueError(message)


def tree(root):
    result = {}
    for path in sorted(root.rglob("*")):
        require(not path.is_symlink(), f"symlink: {path}")
        if path.is_file():
            result[path.relative_to(root).as_posix()] = path.read_bytes()
    return result


def entries(z):
    result = {}
    for item in z.infolist():
        if not item.is_dir():
            name = item.filename
            require(name not in result, f"duplicate ZIP entry: {name}")
            require(not set(name.split("/")) & {"", ".", ".."} and "\\" not in name,
                    f"unsafe ZIP entry: {name}")
            result[name] = z.read(item)
    return result


def archive(files, output=None):
    target = output if output is not None else io.BytesIO()
    with zipfile.ZipFile(target, "w", compression=zipfile.ZIP_STORED) as z:
        for name, content in sorted(files.items()):
            info = zipfile.ZipInfo(name, date_time=FIXED_ZIP_DATE)
            info.create_system = 3
            info.external_attr = 0o100644 << 16
            z.writestr(info, content)
    if output is None:
        return target.getvalue()


def prepare(source, cache, output):
    main = source / "android/app/src/main"
    android = (source / "android/app/build.gradle").read_text(encoding="utf-8")
    for expectation in ("compileSdk 35", "minSdk 24", "targetSdk 34",
                        f"applicationId '{PACKAGE}'", "versionCode 19",
                        "versionName '0.4.5-archive-expansion-lab'",
                        "abiFilters 'arm64-v8a', 'x86_64'", "version = '3.13'",
                        "extractPackages('sefirot')", "pyc { src = false }"):
        require(expectation in android, "unexpected Android build input: " + expectation)
    xml = (main / "AndroidManifest.xml").read_text(encoding="utf-8")
    require(xml.count("<manifest ") == xml.count("<application ") == 1
            and "<uses-sdk " not in xml and not re.search(r"<manifest[^>]*\bpackage=", xml),
            "unexpected source manifest")
    xml = xml.replace("<manifest ", f'<manifest package="{PACKAGE}" android:versionCode="19" '
                      'android:versionName="0.4.5-archive-expansion-lab" ', 1)
    xml = xml.replace("<application ", '<uses-sdk android:minSdkVersion="24" '
                      'android:targetSdkVersion="34"/>\n    <application ', 1)
    (output / "AndroidManifest.xml").write_text(xml, encoding="utf-8")
    assets = {}
    native = {}
    deps = cache / "deps"
    with zipfile.ZipFile(cache / "chaquo.jar") as z:
        assets["cacert.pem"] = z.read("com/chaquo/python/cacert.pem")
    assets["bootstrap.imy"] = (deps / "bootstrap-17.2.0-3.13.imy").read_bytes()
    assets["stdlib-common.imy"] = (deps / "target-3.13.16-0-stdlib-pyc.zip").read_bytes()
    assets["app.imy"] = archive(tree(main / "python"))
    for abi in ABIS:
        boot = f"bootstrap-native/{abi}"
        assets[f"{boot}/java/chaquopy.so"] = (deps / f"chaquopy-17.2.0-3.13-{abi}.so").read_bytes()
        native[f"{abi}/libchaquopy_java.so"] = (deps / f"libchaquopy_java-17.2.0-3.13-{abi}.so").read_bytes()
        stdlib = {}
        with zipfile.ZipFile(deps / f"target-3.13.16-0-{abi}.zip") as z:
            for member, content in entries(z).items():
                name = Path(member).name
                if member.startswith(f"jniLibs/{abi}/"):
                    key = f"{abi}/{name}"
                    require(key not in native, f"duplicate native entry: {key}")
                    native[key] = content
                elif member.startswith(f"lib-dynload/{abi}/"):
                    if name.split(".")[0] in BOOTSTRAP:
                        key = f"{boot}/{name}"
                        require(key not in assets, f"duplicate bootstrap entry: {key}")
                        assets[key] = content
                    else:
                        require(name not in stdlib, f"duplicate stdlib entry: {name}")
                        stdlib[name] = content
        # Some historical target ZIPs use jniLibs/<ABI>; fail rather than silently drop CPython.
        require(f"{abi}/libpython3.13.so" in native, f"missing CPython runtime for {abi}")
        require(any(name.startswith("_sqlite3.") for name in stdlib), f"missing SQLite for {abi}")
        assets[f"stdlib-{abi}.imy"] = archive(stdlib)
    for name in (*ABIS, "common"):
        assets[f"requirements-{name}.imy"] = archive({})
    # Chaquopy's runtime uses its own SHA-1 cache format. CI provenance separately uses SHA-256.
    assets["build.json"] = (json.dumps({"python_version": "3.13", "extract_packages": ["sefirot"],
                                       "assets": {key: hashlib.sha1(content).hexdigest()
                                                  for key, content in sorted(assets.items())}},
                                      sort_keys=True, separators=(",", ":")) + "\n").encode()
    payload = {f"assets/{name}": data for name, data in tree(main / "assets").items()}
    require(not any(key.startswith("assets/chaquopy/") for key in payload), "conflicting source assets")
    payload.update({f"assets/chaquopy/{key}": data for key, data in assets.items()})
    payload.update({f"lib/{key}": data for key, data in native.items()})
    archive(payload, output / "payload.zip")


def combine(output):
    with zipfile.ZipFile(output / "manifest.apk") as z:
        files = entries(z)
    with zipfile.ZipFile(output / "payload.zip") as z:
        payload = entries(z)
    require(not set(files) & set(payload) and "classes.dex" not in files and "classes.dex" not in payload,
            "conflicting APK entries")
    files.update(payload)
    files["classes.dex"] = (output / "classes.dex").read_bytes()
    require(not (output / "classes2.dex").exists(), "unexpected multidex output")
    archive(files, output / "raw.apk")


def verify(source, apk):
    expected = tree(source / "android/app/src/main/python")
    require(len(expected) == 133, f"incorrect source Python/data count ({len(expected)})")
    with zipfile.ZipFile(apk) as z:
        apk_files = entries(z)
        with zipfile.ZipFile(io.BytesIO(apk_files["assets/chaquopy/app.imy"])) as embedded:
            actual = entries(embedded)
    require(expected.keys() == actual.keys(), "embedded Python/data file inventory mismatch")
    for key in expected:
        require(expected[key] == actual[key], f"embedded Python/data bytes mismatch: {key}")
    assets = tree(source / "android/app/src/main/assets")
    actual_assets = {key.removeprefix("assets/"): data for key, data in apk_files.items()
                     if key.startswith("assets/") and not key.startswith("assets/chaquopy/")}
    require(assets == actual_assets, "compiled APK asset inventory or bytes mismatch")
    require({key.split("/")[1] for key in apk_files if key.startswith("lib/")} == set(ABIS),
            "compiled APK ABI inventory mismatch")
    digest = {key: hashlib.sha256(data).hexdigest() for key, data in sorted(actual.items())}
    print(json.dumps({"python_data_files": len(digest), "app_assets": sorted(assets), "abis": list(ABIS),
                      "sha256_by_python_asset": digest}, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    command, *args = sys.argv[1:]
    {"prepare": prepare, "combine": combine, "verify": verify}[command](*map(Path, args))
