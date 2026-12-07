"""Installing ffmpeg for people who don't have it.

When no ffmpeg can be found (Jellyfin's, one on the PATH, one set in Settings), Bumperline downloads a ready-made
static build into data/tools/ffmpeg and uses that. The builds are BtbN's (github.com/BtbN/FFmpeg-Builds), the ones
many projects point Windows users to: one file with everything Bumperline uses (libass for subtitles, x264, and the
NVIDIA, AMD, Intel and VAAPI hardware encoders). The newest numbered release is taken (not the nightly "master"), and
the download must match the checksum BtbN publishes with it before anything is unpacked.

Windows (x64, ARM64) and Linux (x64, ARM64) are covered. On macOS there's no such build: the page says how to install
it with Homebrew instead.

Only the standard library is used (plus net.py when it's there), so the launcher's control panel can install ffmpeg
even when the server itself can't start.
"""
import hashlib
import json
import logging
import os
import platform
import re
import shutil
import subprocess
import sys
import tarfile
import threading
import time
import urllib.request
import zipfile
from pathlib import Path

log = logging.getLogger("ffmpeg-install")

API = os.environ.get("BUMPERLINE_FFMPEG_API") or "https://api.github.com/repos/BtbN/FFmpeg-Builds/releases/latest"
NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0)
EXE = "ffmpeg.exe" if os.name == "nt" else "ffmpeg"

state = {"running": False, "phase": "", "done": 0, "total": 0, "error": "", "path": "", "version": "", "finished": 0}
_lock = threading.Lock()


def _open(url, timeout=60):
    req = urllib.request.Request(url, headers={"User-Agent": "Bumperline", "Accept": "application/octet-stream, */*"})
    try:
        from . import net                       # the operating system's certificates, with a certifi fallback
        return net.urlopen(req, timeout=timeout)
    except ImportError:
        return urllib.request.urlopen(req, timeout=timeout)


def platform_tag():
    """BtbN's name for this computer (win64, winarm64, linux64, linuxarm64), or None."""
    m = platform.machine().lower()
    arm = m in ("arm64", "aarch64", "armv8", "armv8l")
    x64 = m in ("amd64", "x86_64", "x64")
    if sys.platform.startswith("win"):
        return "winarm64" if arm else "win64" if x64 or not m else None
    if sys.platform.startswith("linux"):
        return "linuxarm64" if arm else "linux64" if x64 else None
    return None


def folder(data_dir):
    return Path(data_dir) / "tools" / "ffmpeg"


def installed(data_dir):
    """The ffmpeg this module installed, or None."""
    try:
        info = json.loads((folder(data_dir) / "installed.json").read_text("utf-8"))
        p = Path(info.get("path") or "")
        if p.is_file():
            return str(p)
    except (OSError, ValueError):
        pass
    for p in sorted(folder(data_dir).glob(f"*/bin/{EXE}"), key=lambda p: p.stat().st_mtime, reverse=True):
        return str(p)
    return None


def how_to_install():
    """Plain-language steps for installing ffmpeg by hand on this computer."""
    if sys.platform.startswith("win"):
        return ("Click “Install ffmpeg” and Bumperline downloads it for you. To install it yourself instead: open "
                "PowerShell and run  winget install Gyan.FFmpeg  — or, if Jellyfin is installed on this computer, "
                "Bumperline uses Jellyfin's ffmpeg automatically.")
    if sys.platform == "darwin":
        return ("Install Homebrew from https://brew.sh, then run  brew install ffmpeg  in Terminal, and restart "
                "Bumperline.")
    if platform_tag():
        return ("Click “Install ffmpeg” and Bumperline downloads it for you. To install it yourself instead: "
                "sudo apt install ffmpeg  (Debian, Ubuntu, Mint), sudo dnf install ffmpeg  (Fedora) or "
                "sudo pacman -S ffmpeg  (Arch). If Jellyfin is installed, its jellyfin-ffmpeg is used automatically.")
    return "Install ffmpeg with your system's package manager (for example  sudo apt install ffmpeg ) and restart."


def can_install():
    return platform_tag() is not None and not os.path.exists("/.dockerenv")


def pick(assets, tag):
    """(archive asset, checksum asset) from a release's assets: the newest numbered GPL build for this platform,
    else the nightly one."""
    best, best_v = None, None
    for a in assets:
        m = re.fullmatch(rf"ffmpeg-n(\d+)\.(\d+)-latest-{tag}-gpl-\1\.\2\.(zip|tar\.xz)", a.get("name") or "")
        if m and (best_v is None or (int(m.group(1)), int(m.group(2))) > best_v):
            best, best_v = a, (int(m.group(1)), int(m.group(2)))
    if not best:
        best = next((a for a in assets if re.fullmatch(rf"ffmpeg-master-latest-{tag}-gpl\.(zip|tar\.xz)", a.get("name") or "")), None)
    sums = next((a for a in assets if a.get("name") == "checksums.sha256"), None)
    return best, sums


def _safe_members_zip(z, dest):
    root = dest.resolve()
    for info in z.infolist():
        target = (dest / info.filename).resolve()
        if not (target == root or root in target.parents):
            raise RuntimeError(f"the download has a file outside its folder ({info.filename}); not using it")
        mode = (info.external_attr >> 16) & 0o170000
        if mode == 0o120000:
            raise RuntimeError(f"the download has a link in it ({info.filename}); not using it")


def _extract(archive, dest):
    dest.mkdir(parents=True, exist_ok=True)
    if archive.name.endswith(".zip"):
        with zipfile.ZipFile(archive) as z:
            _safe_members_zip(z, dest)
            z.extractall(dest)
        return
    root = dest.resolve()
    with tarfile.open(archive, "r:xz") as t:
        members = []
        for m in t.getmembers():
            target = (dest / m.name).resolve()
            if not (target == root or root in target.parents):
                raise RuntimeError(f"the download has a file outside its folder ({m.name}); not using it")
            if m.issym() or m.islnk():
                link = (target.parent / m.linkname).resolve() if m.issym() else (dest / m.linkname).resolve()
                if not (root in link.parents):
                    raise RuntimeError(f"the download has a link pointing outside its folder ({m.name}); not using it")
            if not (m.isfile() or m.isdir() or m.issym() or m.islnk()):
                continue                                  # devices, fifos: never in an ffmpeg build
            members.append(m)
        if hasattr(tarfile, "data_filter"):
            t.extractall(dest, members=members, filter="data")
        else:
            t.extractall(dest, members=members)


def _version(exe):
    try:
        r = subprocess.run([exe, "-hide_banner", "-version"], capture_output=True, text=True, timeout=30,
                           creationflags=NO_WINDOW)
        return (r.stdout or "").splitlines()[0] if r.returncode == 0 and r.stdout else ""
    except Exception:
        return ""


def install(data_dir, progress=None):
    """Download, check, unpack and test ffmpeg. Returns the path of ffmpeg. Raises RuntimeError with a message for
    people (no internet, checksum mismatch, not enough space...)."""
    say = progress or (lambda **kw: None)
    tag = platform_tag()
    if not tag:
        raise RuntimeError("there's no ready-made ffmpeg for this computer. " + how_to_install())
    base = folder(data_dir)
    base.mkdir(parents=True, exist_ok=True)
    say(phase="Finding the newest ffmpeg…")
    try:
        with _open(API, 30) as r:
            rel = json.loads(r.read().decode("utf-8"))
    except Exception as e:
        raise RuntimeError(f"couldn't reach GitHub to download ffmpeg ({e}). Check this computer's internet "
                           "connection. " + how_to_install()) from e
    asset, sums = pick(rel.get("assets") or [], tag)
    if not asset or not sums:
        raise RuntimeError("couldn't find an ffmpeg download for this computer on GitHub. " + how_to_install())
    name, size = asset["name"], int(asset.get("size") or 0)
    free = shutil.disk_usage(base).free
    if size and free < size * 3 + (200 << 20):
        raise RuntimeError(f"not enough free space: ffmpeg needs about {size * 3 // (1 << 20)} MB and the drive with "
                           f"{base} has {free // (1 << 20)} MB free")
    with _open(sums["browser_download_url"], 60) as r:
        text = r.read(1 << 20).decode("utf-8", "replace")
    want = next((ln.split()[0].lower() for ln in text.splitlines()
                 if len(ln.split()) >= 2 and ln.split()[-1].lstrip("*") == name), None)
    if not want or not re.fullmatch(r"[0-9a-f]{64}", want):
        raise RuntimeError("the ffmpeg download has no published checksum, so it wasn't used")
    part = base / (name + ".part")
    h = hashlib.sha256()
    done = 0
    say(phase=f"Downloading {name}…", done=0, total=size)
    try:
        with _open(asset["browser_download_url"], 120) as r, open(part, "wb") as f:
            while True:
                chunk = r.read(1 << 20)
                if not chunk:
                    break
                f.write(chunk)
                h.update(chunk)
                done += len(chunk)
                say(done=done)
    except Exception as e:
        part.unlink(missing_ok=True)
        raise RuntimeError(f"the ffmpeg download stopped ({e}). Try again.") from e
    if h.hexdigest() != want:
        part.unlink(missing_ok=True)
        raise RuntimeError("the ffmpeg download didn't match its published checksum (it may have been damaged on the "
                           "way), so it wasn't used. Try again.")
    archive = base / name
    part.replace(archive)
    say(phase="Unpacking…")
    tmp = base / (".unpack-" + str(int(time.time())))
    try:
        _extract(archive, tmp)
        exe = next(iter(tmp.glob(f"*/bin/{EXE}")), None) or next(iter(tmp.glob(f"**/{EXE}")), None)
        if not exe:
            raise RuntimeError("the download has no ffmpeg in it")
        top = exe.parent.parent if exe.parent.name == "bin" else exe.parent
        final = base / re.sub(r"\.(zip|tar\.xz)$", "", name)
        if final.exists():
            shutil.rmtree(final, ignore_errors=True)
        top.replace(final)
    finally:
        shutil.rmtree(tmp, ignore_errors=True)
        archive.unlink(missing_ok=True)
    exe = final / "bin" / EXE if (final / "bin" / EXE).is_file() else next(final.glob(f"**/{EXE}"))
    if os.name != "nt":
        for p in exe.parent.iterdir():
            if p.is_file():
                p.chmod(p.stat().st_mode | 0o755)
    say(phase="Testing it…")
    ver = _version(str(exe))
    if not ver:
        raise RuntimeError(f"the downloaded ffmpeg doesn't run on this computer ({exe}). " + how_to_install())
    for old in base.iterdir():                     # earlier downloads
        if old.is_dir() and old != final and not old.name.startswith("."):
            shutil.rmtree(old, ignore_errors=True)
    (base / "installed.json").write_text(json.dumps({"asset": name, "path": str(exe), "version": ver,
                                                     "installed": time.time()}, indent=1), "utf-8")
    log.info("installed %s at %s", ver, exe)
    return str(exe)


def start(data_dir, on_done=None):
    """Install in the background (once at a time); progress is in `state`. Returns False if already running."""
    with _lock:
        if state["running"]:
            return False
        state.update(running=True, phase="Starting…", done=0, total=0, error="", path="", version="")

    def progress(**kw):
        state.update({k: v for k, v in kw.items() if k in state})

    def run():
        lock = folder(data_dir) / ".installing"
        try:
            folder(data_dir).mkdir(parents=True, exist_ok=True)
            try:                                   # another process (the launcher, the server) may be at it already
                if lock.exists() and time.time() - lock.stat().st_mtime < 3600:
                    raise RuntimeError("ffmpeg is already being installed (by the other Bumperline window); "
                                       "check again in a minute")
                lock.write_text(str(os.getpid()))
            except OSError:
                pass
            path = install(data_dir, progress)
            state.update(path=path, version=_version(path), phase="Done")
            if on_done:
                try:
                    on_done(path)
                except Exception:
                    log.exception("after installing ffmpeg")
        except Exception as e:
            log.warning("installing ffmpeg failed: %s", e)
            state.update(error=str(e), phase="")
        finally:
            try:
                if lock.read_text().strip() == str(os.getpid()):
                    lock.unlink()
            except OSError:
                pass
            state.update(running=False, finished=time.time())
    threading.Thread(target=run, daemon=True, name="ffmpeg-install").start()
    return True
