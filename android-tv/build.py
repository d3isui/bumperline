#!/usr/bin/env python3
"""Builds Bumperline.apk (the Android TV / Google TV app) without Android Studio.

Needs Java 11+ (a JDK; --get-tools downloads a portable one if this computer has none) and these files (paths via
environment variables or the defaults below):
  ANDROID_JAR  android.jar of any API level >= 28       (e.g. from an Android SDK: platforms/android-28/android.jar)
  DX_JAR       dx-30.0.2.jar                            (ships in dex2jar's dex-tools lib folder)
  APKTOOL_JAR  apktool_2.10.0.jar                       (github.com/iBotPeaches/Apktool/releases)
  SIGNER_JAR   uber-apk-signer-1.3.0.jar                (github.com/patrickfav/uber-apk-signer/releases)

    python build.py                                   -> ../web/app/Bumperline.apk (Bumperline branding)
    python build.py --brand tv-app-branding.zip       your name, icon and banner (Appearance -> Branding ->
    python build.py --brand http://server:8420        "TV app branding kit", or straight from your server)
    python build.py --brand kit.zip --apply           also write that branding into res/ (for Android Studio builds)
    python build.py --get-tools                       download the build tools (any OS; checked against known checksums),
                                                      and a portable Java if there's no JDK here (--no-jdk: never)

Without --brand, a kit in android-tv/branding/ (folder) or android-tv/branding.zip is used if there is one.
"""
import argparse
import io
import json
import urllib.request
import zipfile
from xml.sax.saxutils import escape
import os
import re
import shutil
import subprocess
import sys
from pathlib import Path


def _open(req, timeout=30):
    """urlopen that copes with a computer whose own certificate list is missing roots (fresh VMs, the SYSTEM
    account on Windows): checks with the operating system via "truststore" when it's installed, and on a
    certificate error retries once with Mozilla's list from "certifi". Verification is never turned off."""
    import ssl
    import urllib.error
    if isinstance(req, str):
        req = urllib.request.Request(req, headers={"User-Agent": "bumperline-build"})
    ctx = None
    try:
        import truststore
        ctx = truststore.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
    except Exception:
        pass
    try:
        return urllib.request.urlopen(req, timeout=timeout, context=ctx)
    except urllib.error.URLError as e:
        reason = getattr(e, "reason", e)
        if not (isinstance(reason, ssl.SSLCertVerificationError) or "CERTIFICATE_VERIFY_FAILED" in str(reason)):
            raise
        try:
            import certifi
        except ImportError:
            raise SystemExit("HTTPS certificate check failed and the 'certifi' package isn't installed. Run "
                             "'python -m pip install certifi truststore' with the Python you're building with, "
                             "then try again.")
        return urllib.request.urlopen(req, timeout=timeout, context=ssl.create_default_context(cafile=certifi.where()))

HERE = Path(__file__).resolve().parent
OUT = HERE.parent / "web" / "app" / "Bumperline.apk"
# where your signing key lives (keystore.properties and its .keystore file): this folder, or BUMPERLINE_KEYS
# (the Docker image keeps it in its data volume, so it survives the container being replaced)
KEYS = Path(os.environ.get("BUMPERLINE_KEYS") or HERE)
def _tools():
    env = os.environ.get("BUMPERLINE_TOOLS") or os.environ.get("BTV_TOOLS")
    if env:
        return Path(env)
    new, old = Path.home() / ".cache" / "bumperline-tools", Path.home() / ".cache" / "barnes-tv-tools"
    if old.is_dir() and not new.exists():      # downloaded before the project was renamed: move them
        try:
            old.rename(new)
        except OSError:
            return old
    return new


TOOLS = _tools()
ANDROID_JAR = os.environ.get("ANDROID_JAR") or str(TOOLS / "ap" / "android-28" / "android.jar")
DX_JAR = os.environ.get("DX_JAR") or str(next(TOOLS.glob("d2j/*/lib/dx-*.jar"), ""))
APKTOOL_JAR = os.environ.get("APKTOOL_JAR", str(TOOLS / "apktool.jar"))
SIGNER_JAR = os.environ.get("SIGNER_JAR", str(TOOLS / "signer.jar"))


# the build tools, where they go under TOOLS, and their SHA-256 (a download that doesn't match is thrown away)
TOOL_FILES = [
    ("https://raw.githubusercontent.com/Sable/android-platforms/master/android-28/android.jar", "ap/android-28/android.jar",
     "d20853d289a5161d9cf1c1268d7923076487d4fa68c970b0733e2d5a0ccfc3c5"),
    ("https://github.com/iBotPeaches/Apktool/releases/download/v2.10.0/apktool_2.10.0.jar", "apktool.jar",
     "c0350abbab5314248dfe2ee0c907def4edd14f6faef1f5d372d3d4abd28f0431"),
    ("https://github.com/patrickfav/uber-apk-signer/releases/download/v1.3.0/uber-apk-signer-1.3.0.jar", "signer.jar",
     "e1299fd6fcf4da527dd53735b56127e8ea922a321128123b9c32d619bba1d835"),
    ("https://github.com/pxb1988/dex2jar/releases/download/v2.4/dex-tools-v2.4.zip", "dex-tools.zip",
     "ee7c45eb3c1d2474a6145d8d447e651a736a22d9664b6d3d3be5a5a817dda23a"),
]


JDK_FEATURE = 21           # the Java version a portable download gets (Eclipse Temurin, LTS)


def local_jdk():
    """The bin folder of the portable JDK that --get-tools downloaded into TOOLS/jdk, or None."""
    exe = "javac.exe" if os.name == "nt" else "javac"
    d = TOOLS / "jdk"
    for b in sorted(d.glob("*/bin"), reverse=True) + sorted(d.glob("*/Contents/Home/bin"), reverse=True):
        if (b / exe).is_file():
            return b
    return None


def system_javac():
    """Is there a JDK on this computer already (javac on PATH or in JAVA_HOME)?"""
    if shutil.which("javac"):
        return True
    home = os.environ.get("JAVA_HOME")
    return bool(home and (Path(home) / "bin" / ("javac.exe" if os.name == "nt" else "javac")).is_file())


def _adoptium_platform():
    import platform
    osn = {"win32": "windows", "darwin": "mac"}.get(sys.platform, "linux" if sys.platform.startswith("linux") else "")
    m = platform.machine().lower()
    arch = "x64" if m in ("amd64", "x86_64", "x64") else "aarch64" if m in ("arm64", "aarch64") else ""
    if not osn or not arch:
        sys.exit(f"no portable Java for this computer ({sys.platform}, {m}): install a JDK yourself, e.g. from adoptium.net")
    return osn, arch


def get_jdk():
    """Download a portable JDK (Eclipse Temurin) into TOOLS/jdk: no installer, nothing changed on the system. The
    archive is checked against the SHA-256 Adoptium publishes for it before it's unpacked."""
    import hashlib
    import tarfile
    if local_jdk():
        print("+ have a portable Java in", local_jdk().parent)
        return
    osn, arch = _adoptium_platform()
    api = (f"https://api.adoptium.net/v3/assets/latest/{JDK_FEATURE}/hotspot?architecture={arch}&image_type=jdk"
           f"&os={osn}&vendor=eclipse")
    info = json.loads(_open(urllib.request.Request(api, headers={"User-Agent": "bumperline-build"}),
                                             timeout=60).read())
    pkg = info[0]["binary"]["package"]
    name, link, want = pkg["name"], pkg["link"], pkg["checksum"].lower()
    if not re.fullmatch(r"[0-9a-f]{64}", want) or not link.startswith("https://"):
        sys.exit("the Java download's details didn't look right; not using it")
    jd = TOOLS / "jdk"
    jd.mkdir(parents=True, exist_ok=True)
    arc = jd / (name + ".part")
    print(f"+ downloading Java ({pkg.get('size', 0) / 1e6:.0f} MB):", name)
    h = hashlib.sha256()
    with _open(urllib.request.Request(link, headers={"User-Agent": "bumperline-build"}), timeout=300) as r, \
            open(arc, "wb") as f:
        while True:
            chunk = r.read(1 << 20)
            if not chunk:
                break
            h.update(chunk)
            f.write(chunk)
    if h.hexdigest() != want:
        arc.unlink(missing_ok=True)
        sys.exit(f"Java: the download doesn't match its checksum (got {h.hexdigest()}); not using it")
    tmp = jd / ".unpack"
    shutil.rmtree(tmp, ignore_errors=True)
    tmp.mkdir()
    root = tmp.resolve()

    def inside(p):          # nothing in the archive may land outside the folder
        return (root / p).resolve().is_relative_to(root)
    if name.endswith(".zip"):
        with zipfile.ZipFile(arc) as z:
            if not all(inside(n) for n in z.namelist()):
                sys.exit("Java: the archive has paths outside its folder; not using it")
            z.extractall(tmp)
    else:
        with tarfile.open(arc, "r:gz") as t:
            for m in t.getmembers():
                ok = inside(m.name) and (m.isfile() or m.isdir() or
                                         (m.issym() and inside(Path(m.name).parent / m.linkname)) or
                                         (m.islnk() and inside(m.linkname)))
                if not ok:
                    sys.exit(f"Java: the archive has an entry outside its folder ({m.name}); not using it")
            if hasattr(tarfile, "data_filter"):
                t.extractall(tmp, filter="data")
            else:
                t.extractall(tmp)
    for top in tmp.iterdir():
        dest = jd / top.name
        shutil.rmtree(dest, ignore_errors=True)
        top.rename(dest)
    shutil.rmtree(tmp, ignore_errors=True)
    arc.unlink(missing_ok=True)
    if not local_jdk():
        sys.exit("Java: unpacked, but there's no javac in it")
    print("+ portable Java ready in", local_jdk().parent)


def get_tools(jdk=None):
    """Download the build tools into TOOLS (once): the same files get-tools-and-build.sh fetches, but from Python, so
    it works on Windows too. Each file is checked against its known SHA-256 before it's kept."""
    import hashlib
    TOOLS.mkdir(parents=True, exist_ok=True)
    for url, rel, sha in TOOL_FILES:
        dest = TOOLS / rel
        if dest.is_file() and hashlib.sha256(dest.read_bytes()).hexdigest() == sha:
            print("+ have", rel)
            continue
        print("+ downloading", url)
        data = _open(urllib.request.Request(url, headers={"User-Agent": "bumperline-build"}), timeout=300).read()
        got = hashlib.sha256(data).hexdigest()
        if got != sha:
            sys.exit(f"{rel}: the download doesn't match its checksum (got {got}); not using it")
        dest.parent.mkdir(parents=True, exist_ok=True)
        dest.write_bytes(data)
    dx = "dex-tools-v2.4/lib/dx-30.0.2.jar"
    if not (TOOLS / "d2j" / dx).is_file():
        with zipfile.ZipFile(TOOLS / "dex-tools.zip") as z:
            (TOOLS / "d2j" / dx).parent.mkdir(parents=True, exist_ok=True)
            (TOOLS / "d2j" / dx).write_bytes(z.read(dx))
    if jdk is True or (jdk is None and not system_javac()):
        get_jdk()
    print("build tools ready in", TOOLS)


STEP_TIMEOUT = 600          # no single step takes anywhere near this long; one that does is stuck


def run(cmd, **kw):
    """Run one build step. It gets no input (a tool that stops to ask something fails instead of waiting forever),
    no console window on Windows, and at most STEP_TIMEOUT seconds."""
    import time
    print(time.strftime("%H:%M:%S"), "+", " ".join(str(c) for c in cmd[:6]), "...", flush=True)
    t0 = time.time()
    try:
        r = subprocess.run([str(c) for c in cmd], capture_output=True, text=True, stdin=subprocess.DEVNULL,
                           timeout=kw.pop("timeout", STEP_TIMEOUT),
                           creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0) if os.name == "nt" else 0, **kw)
    except subprocess.TimeoutExpired as e:
        out = (e.stdout or b"")[-3000:] if isinstance(e.stdout, bytes) else (e.stdout or "")[-3000:]
        err = (e.stderr or b"")[-3000:] if isinstance(e.stderr, bytes) else (e.stderr or "")[-3000:]
        sys.exit(f"{out}\n{err}\nstuck: {Path(str(cmd[0])).name} {' '.join(str(c) for c in cmd[1:4])} ... "
                 f"was still running after {int(time.time() - t0)} s")
    if r.returncode != 0:
        sys.exit(r.stdout[-3000:] + "\n" + r.stderr[-3000:])
    print(f"   done in {time.time() - t0:.1f} s", flush=True)
    return r.stdout


# where each file of a branding kit goes inside res/
KIT_FILES = {
    "ic_launcher_foreground.png": ["drawable-nodpi/ic_launcher_foreground.png"],
    "ic_launcher_monochrome.png": ["drawable-nodpi/ic_launcher_monochrome.png"],
    "ic_launcher.png": ["mipmap-xxxhdpi/ic_launcher.png", "drawable/icon.png"],
    "banner.png": ["drawable-xhdpi/banner.png", "drawable/banner.png"],
    "banner-xxhdpi.png": ["drawable-xxxhdpi/banner.png"],
}


def load_kit(src):
    """{filename: bytes} from a branding kit: a zip file, a folder, or a server address (http://host:8420)."""
    if not src:
        for cand in (HERE / "branding", HERE / "branding.zip"):
            if cand.exists():
                src = str(cand)
                break
        else:
            return None
    if src.startswith(("http://", "https://")):
        url = src.rstrip("/")
        if not url.endswith(".zip"):
            url += "/api/brand/tvapp-kit.zip"
        print("+ downloading branding from", url)
        data = _open(url, timeout=30).read()
        z = zipfile.ZipFile(io.BytesIO(data))
        return {n: z.read(n) for n in z.namelist()}
    p = Path(src)
    if p.is_dir():
        return {f.name: f.read_bytes() for f in p.iterdir() if f.is_file()}
    with zipfile.ZipFile(p) as z:
        return {n.split("/")[-1]: z.read(n) for n in z.namelist() if not n.endswith("/")}


def apply_kit(kit, res):
    """Write a branding kit into a res/ folder: app name, icon background colour, icon layers and banner."""
    info = json.loads(kit.get("branding.json", b"{}") or b"{}")
    if info.get("name"):
        (res / "values" / "strings.xml").write_text(
            '<?xml version="1.0" encoding="utf-8"?>\n<resources>\n    <string name="app_name">'
            + escape(info["name"]).replace("'", "\\'") + '</string>\n</resources>\n', encoding="utf-8")
    if re.fullmatch(r"#[0-9a-fA-F]{6}", info.get("color") or ""):
        (res / "values" / "colors.xml").write_text(
            '<?xml version="1.0" encoding="utf-8"?>\n<resources>\n    <color name="ic_launcher_background">'
            + info["color"] + '</color>\n</resources>\n', encoding="utf-8")
    for name, targets in KIT_FILES.items():
        if name in kit:
            for t in targets:
                (res / t).parent.mkdir(parents=True, exist_ok=True)
                (res / t).write_bytes(kit[name])
    print(f"+ branding: {info.get('name') or '(name unchanged)'}  colour {info.get('color') or '(unchanged)'}")


def signing_key():
    """Your app-signing key, described by android-tv/keystore.properties (both stay on your computer: they're in
    .gitignore). Made on the first build with the JDK's keytool and a random password. Keep them safe: an app
    update has to be signed with the same key to install over the old version."""
    KEYS.mkdir(parents=True, exist_ok=True)
    props = KEYS / "keystore.properties"
    if not props.exists():
        legacy = KEYS / "barnes-tv.keystore"     # builds before 1.14 used this fixed key: keep using it if it's here
        if legacy.exists():
            info = {"storeFile": legacy.name, "storePassword": "barnestv", "keyAlias": "barnes", "keyPassword": "barnestv"}
        else:
            import secrets
            pw = secrets.token_urlsafe(18)
            info = {"storeFile": "release.keystore", "storePassword": pw, "keyAlias": "tvapp", "keyPassword": pw}
            print(f"+ creating your signing key ({KEYS / info['storeFile']})")
            run(["keytool", "-genkeypair", "-keystore", KEYS / info["storeFile"], "-storetype", "PKCS12",
                 "-alias", info["keyAlias"], "-keyalg", "RSA", "-keysize", "3072", "-validity", "10000",
                 "-storepass", pw, "-keypass", pw, "-dname", "CN=TV app, O=Self-built"])
        props.write_text("".join(f"{k}={v}\n" for k, v in info.items()))
    info = {}
    for line in props.read_text().splitlines():
        if "=" in line and not line.lstrip().startswith("#"):
            k, v = line.split("=", 1)
            info[k.strip()] = v.strip()
    return info


def main():
    ap = argparse.ArgumentParser(description="Build the Android TV app (web/app/Bumperline.apk)")
    ap.add_argument("--brand", help="branding kit: .zip, folder, or your server's address")
    ap.add_argument("--apply", action="store_true", help="also save the branding into res/ (for Android Studio)")
    ap.add_argument("--keystore-only", action="store_true", help="just create the signing key (for Android Studio)")
    ap.add_argument("--get-tools", action="store_true", help="download the build tools (any OS)")
    ap.add_argument("--jdk", action="store_true", help="with --get-tools: also download a portable Java, even if there's one")
    ap.add_argument("--no-jdk", action="store_true", help="with --get-tools: never download Java")
    args = ap.parse_args()
    if args.get_tools:
        get_tools(True if args.jdk else False if args.no_jdk else None)
        return
    if not system_javac() and local_jdk():         # no JDK installed: use the portable one --get-tools downloaded
        os.environ["PATH"] = str(local_jdk()) + os.pathsep + os.environ.get("PATH", "")
        os.environ["JAVA_HOME"] = str(local_jdk().parent)
    if args.keystore_only:
        print("signing key:", KEYS / signing_key()["storeFile"])
        return
    kit = load_kit(args.brand)
    if kit and args.apply:
        apply_kit(kit, HERE / "res")
    gradle = (HERE / "build.gradle").read_text()
    code = re.search(r"versionCode\s+(\d+)", gradle).group(1)
    target = re.search(r"targetSdk\s+(\d+)", gradle).group(1)
    name = re.search(r'versionName\s+"([^"]+)"', gradle).group(1)
    build = HERE / "build"
    shutil.rmtree(build, ignore_errors=True)
    classes, apkdir = build / "classes", build / "apk"
    classes.mkdir(parents=True)
    apkdir.mkdir(parents=True)
    sources = [str(p) for p in (HERE / "src").rglob("*.java")]
    run(["javac", "-source", "8", "-target", "8", "-bootclasspath", ANDROID_JAR, "-cp", ANDROID_JAR,
         "-Xlint:-options", "-d", classes] + sources)
    run(["java", "-cp", DX_JAR, "com.android.dx.command.Main", "--dex", "--min-sdk-version=21",
         f"--output={apkdir / 'classes.dex'}", classes])
    manifest = (HERE / "AndroidManifest.xml").read_text().replace(
        "<manifest xmlns:android=\"http://schemas.android.com/apk/res/android\">",
        f'<manifest xmlns:android="http://schemas.android.com/apk/res/android" package="tv.bumperline.app" '
        f'android:versionCode="{code}" android:versionName="{name}">')
    (apkdir / "AndroidManifest.xml").write_text(manifest)
    shutil.copytree(HERE / "res", apkdir / "res")
    if kit:
        apply_kit(kit, apkdir / "res")
    (apkdir / "apktool.yml").write_text(f"""!!brut.androlib.meta.MetaInfo
apkFileName: Bumperline.apk
compressionType: false
doNotCompress:
- resources.arsc
- png
isFrameworkApk: false
packageInfo:
  forcedPackageId: '127'
  renameManifestPackage: null
sdkInfo:
  minSdkVersion: '21'
  targetSdkVersion: '{target}'
sharedLibrary: false
sparseResources: false
usesFramework:
  ids:
  - 1
  tag: null
version: 2.10.0
versionInfo:
  versionCode: '{code}'
  versionName: {name}
""")
    unsigned = build / "unsigned.apk"
    run(["java", "-jar", APKTOOL_JAR, "b", apkdir, "-o", unsigned, "-f"])
    ks = signing_key()
    run(["java", "-jar", SIGNER_JAR, "-a", unsigned, "-o", build / "signed", "--ks", KEYS / ks["storeFile"],
         "--ksAlias", ks["keyAlias"], "--ksPass", ks["storePassword"], "--ksKeyPass", ks["keyPassword"]])
    signed = next((build / "signed").glob("*.apk"))
    OUT.parent.mkdir(parents=True, exist_ok=True)
    shutil.copy(signed, OUT)
    print("built", OUT, OUT.stat().st_size, "bytes")


if __name__ == "__main__":
    main()
