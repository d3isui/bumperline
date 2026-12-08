"""Setup checks and the diagnostic report.

Two layers:
  * basic_checks(data_dir): what can be checked without the server running (Python, packages, ffmpeg, the data
    folder, disk space, the firewall, the clock, the internet...). Standard library only, so the launcher's control
    panel can run them when the server can't even start.
  * app_checks(app): those plus everything the running server knows (the encoder, media servers, folders, YouTube,
    every channel, the address other devices use, updates).

Each check is {"id", "group", "title", "status": ok | warn | fail | info, "detail", "help", "fix"}; "fix" is
{"action", "label"} for something a button can do (install ffmpeg, open the firewall...) or {"link", "label"} for a
page of the admin to go to.

build_report() makes the zip people send when asking for help: the checks, system details, settings and channels
with every password, key and token taken out, and the recent logs (also cleaned).
"""
import datetime
import io
import json
import logging
import os
import platform
import re
import shutil
import socket
import subprocess
import sys
import threading
import time
import zipfile
from pathlib import Path

log = logging.getLogger("diag")
NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0)
OK, WARN, FAIL, INFO = "ok", "warn", "fail", "info"
HELP_URL = "https://discord.gg/2j7YNsF9xh"
ROOT = Path(__file__).resolve().parent.parent
PACKAGES = [  # (import name, pip name, what it's for, required)
    ("PIL", "Pillow", "drawing the guide, bumpers and logos", True),
    ("pychromecast", "PyChromecast", "casting to Chromecasts", False),
    ("yt_dlp", "yt-dlp", "YouTube sources", False),
    ("yaml", "PyYAML", "programming blocks in YAML files", False),
    ("certifi", "certifi", "secure connections on computers with an old certificate list", False),
    ("truststore", "truststore", "checking secure connections the way Windows / macOS does", False),
]


def check(cid, group, title, status, detail="", help="", fix=None):
    return {"id": cid, "group": group, "title": title, "status": status, "detail": detail, "help": help, "fix": fix}


def _run(cmd, timeout=15):
    try:
        r = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout, creationflags=NO_WINDOW,
                           encoding="utf-8", errors="replace")
        return r.returncode, (r.stdout or "") + (r.stderr or "")
    except Exception as e:
        return -1, str(e)


def is_docker():
    return os.path.exists("/.dockerenv") or os.environ.get("BUMPERLINE_DOCKER") == "1"


def account():
    try:
        import getpass
        user = getpass.getuser()
    except Exception:
        user = os.environ.get("USERNAME") or os.environ.get("USER") or "?"
    if os.name == "nt" and user.upper().endswith("$") or user.upper() == "SYSTEM":
        return "SYSTEM"
    return user


def is_admin():
    try:
        if os.name == "nt":
            import ctypes
            return bool(ctypes.windll.shell32.IsUserAnAdmin())
        return os.geteuid() == 0
    except Exception:
        return False


def lan_addresses():
    out = set()
    try:
        s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        s.connect(("192.0.2.1", 80))                   # no traffic is sent; it picks the outgoing interface
        out.add(s.getsockname()[0])
        s.close()
    except OSError:
        pass
    try:
        for info in socket.getaddrinfo(socket.gethostname(), None, socket.AF_INET):
            out.add(info[4][0])
    except OSError:
        pass
    return sorted(a for a in out if not a.startswith("127."))


def system_info(data_dir=None):
    info = {"os": platform.platform(), "machine": platform.machine(), "python": sys.version.split()[0],
            "python_path": sys.executable, "venv": sys.prefix != getattr(sys, "base_prefix", sys.prefix),
            "account": account(), "admin": is_admin(), "docker": is_docker(), "hostname": socket.gethostname(),
            "addresses": lan_addresses(), "cpus": os.cpu_count(), "time": datetime.datetime.now().astimezone().isoformat(),
            "timezone": time.strftime("%Z"),
            "utc_offset_minutes": int(datetime.datetime.now().astimezone().utcoffset().total_seconds() // 60),
            "app_folder": str(ROOT), "data_folder": str(data_dir or "")}
    try:
        from . import __version__
        info["version"] = __version__
    except Exception:
        pass
    try:
        from . import tuner
        info.update(cpu=tuner.cpu_name(), physical_cores=tuner.physical_cores(), ram_gb=tuner.ram_gb(), gpus=tuner.gpus())
    except Exception:
        pass
    return info


# ------------------------------------------------------------------------------------------------ basic checks
def _check_python():
    v = sys.version_info
    ver = ".".join(map(str, v[:3]))
    if v < (3, 8):
        return check("python", "Computer", "Python", FAIL, f"Python {ver} is too old.",
                     "Install Python 3.12 from python.org, then run start.bat / start.sh again.")
    if v < (3, 10):
        return check("python", "Computer", "Python", WARN, f"Python {ver} works, but some features need 3.10 or newer.",
                     "Install Python 3.12 from python.org and run start.bat / start.sh again.")
    return check("python", "Computer", "Python", OK, f"Python {ver}" + (" (in Bumperline's own environment)"
                                                                        if sys.prefix != sys.base_prefix else ""))


def _check_packages():
    import importlib.util
    missing_req, missing_opt = [], []
    for mod, pip, why, req in PACKAGES:
        if importlib.util.find_spec(mod) is None:
            (missing_req if req else missing_opt).append(f"{pip} ({why})")
    fix = {"action": "install_packages", "label": "Install them"}
    if missing_req:
        return check("packages", "Computer", "Python packages", FAIL, "Missing: " + ", ".join(missing_req + missing_opt),
                     "Bumperline can't run without them. Click Install them, or run start.bat / start.sh again.", fix)
    if missing_opt:
        return check("packages", "Computer", "Python packages", WARN, "Missing: " + ", ".join(missing_opt),
                     "Everything else works without them. Click Install them, or run start.bat / start.sh again.", fix)
    return check("packages", "Computer", "Python packages", OK, "All installed.")


def _find_ffmpeg(data_dir, settings):
    try:
        from .config import find_ffmpeg, ffmpeg_usable
    except Exception:
        return shutil.which("ffmpeg") or ""
    mem = Path(data_dir) / "state" / "ffmpeg-path.txt"
    try:
        remembered = mem.read_text("utf-8").strip() if mem.exists() else ""
    except OSError:
        remembered = ""
    found = find_ffmpeg(settings.get("ffmpeg_path", ""), remembered)
    if not ffmpeg_usable(found):
        from . import ffinstall
        found = ffinstall.installed(data_dir) or ""
    return found


def _check_ffmpeg(path):
    from . import ffinstall
    fix = {"action": "install_ffmpeg", "label": "Install ffmpeg"} if ffinstall.can_install() else None
    st = ffinstall.state
    if st.get("running"):
        pct = f" ({st['done'] * 100 // st['total']}%)" if st.get("total") else ""
        return check("ffmpeg", "Video", "ffmpeg", WARN, f"Being installed now: {st.get('phase')}{pct}",
                     "Channels play as soon as it's done.")
    if not path:
        return check("ffmpeg", "Video", "ffmpeg", FAIL, "ffmpeg isn't installed, so channels can't play." +
                     (f" (The last automatic install failed: {st['error']})" if st.get("error") else ""),
                     ffinstall.how_to_install(), fix)
    code, out = _run([path, "-hide_banner", "-version"], 20)
    if code != 0 or not out.strip():
        return check("ffmpeg", "Video", "ffmpeg", FAIL, f"{path} is there but doesn't run: {out.strip()[-200:]}",
                     "Install it again, or point Settings → Media access & tools → ffmpeg path at another one. " +
                     ffinstall.how_to_install(), fix)
    ver = out.splitlines()[0]
    m = re.search(r"version\s+n?(\d+)\.(\d+)", ver)
    note = ""
    if m and (int(m.group(1)), int(m.group(2))) < (5, 0):
        return check("ffmpeg", "Video", "ffmpeg", WARN, f"{ver} is old ({path}).",
                     "Version 5 or newer is recommended. " + ffinstall.how_to_install(), fix)
    if "tools" in Path(path).parts and "ffmpeg" in Path(path).parts:
        note = " (downloaded by Bumperline)"
    return check("ffmpeg", "Video", "ffmpeg", OK, f"{ver}{note}", path)


def _check_data(data_dir):
    d = Path(data_dir)
    out = []
    try:
        d.mkdir(parents=True, exist_ok=True)
        probe = d / f".write-test-{os.getpid()}"
        probe.write_text("ok")
        probe.unlink()
        free = shutil.disk_usage(d).free / (1 << 30)
        if free < 0.5:
            out.append(check("disk", "Computer", "Free disk space", FAIL, f"Only {free:.1f} GB free where Bumperline "
                             f"keeps its data ({d}).", "Free up some space: schedules, logs and YouTube downloads need room."))
        elif free < 3:
            out.append(check("disk", "Computer", "Free disk space", WARN, f"{free:.1f} GB free ({d}).",
                             "Fine for now. YouTube downloads and backups need a few GB."))
        else:
            out.append(check("disk", "Computer", "Free disk space", OK, f"{free:.0f} GB free ({d})."))
        out.append(check("datadir", "Computer", "Data folder", OK, str(d)))
    except OSError as e:
        out.append(check("datadir", "Computer", "Data folder", FAIL, f"Bumperline can't write to {d}: {e.strerror or e}",
                         "Move the Bumperline folder somewhere your account can write to (not Program Files), or "
                         "give this account permission to change it."))
    cfg = d / "config.json"
    if cfg.exists():
        try:
            json.loads(cfg.read_text("utf-8"))
        except ValueError as e:
            out.append(check("config", "Computer", "Settings file", FAIL, f"config.json is damaged: {e}",
                             "Restore a backup (Settings → Backup), or rename config.json to start fresh. Automatic "
                             "backups are in the data/backups folder."))
        except OSError as e:
            out.append(check("config", "Computer", "Settings file", FAIL, f"config.json can't be read: {e}"))
    return out


def _check_firewall(port):
    if os.name != "nt" or is_docker():
        return None
    code, out = _run(["netsh", "advfirewall", "firewall", "show", "rule", "name=Bumperline"], 15)
    if code == 0 and "Bumperline" in out:
        return check("firewall", "Network", "Windows Firewall", OK, "Other devices on your network are allowed in.")
    return check("firewall", "Network", "Windows Firewall", WARN,
                 "There's no firewall rule for Bumperline, so TVs, phones and other computers may not reach it.",
                 "Click Allow other devices (Windows asks for permission), or run scripts\\open-firewall.ps1 as "
                 "administrator.", {"action": "firewall", "label": "Allow other devices"})


def _check_startup():
    if is_docker():
        return check("startup", "Computer", "Starts automatically", OK, "Docker restarts it (restart: unless-stopped).")
    if os.name == "nt":
        code, out = _run(["schtasks", "/query", "/tn", "Bumperline"], 15)
        if code == 0 and "Bumperline" in out:
            return check("startup", "Computer", "Starts with Windows", OK, "Bumperline starts when the computer does.")
        return check("startup", "Computer", "Starts with Windows", INFO, "Bumperline only runs while it's open.",
                     "Turn this on so channels are there whenever the computer is on, even before anyone signs in.",
                     {"action": "startup", "label": "Start with Windows"})
    if shutil.which("systemctl"):
        code, out = _run(["systemctl", "is-enabled", "bumperline"], 10)
        if code == 0:
            return check("startup", "Computer", "Starts automatically", OK, "The bumperline service is enabled.")
        return check("startup", "Computer", "Starts automatically", INFO, "No bumperline service is set up.",
                     "To start it with the computer, see scripts/jellyfin-broadcast.service and the guide (Getting started).")
    return None


def _check_internet():
    """(check for the internet, check for the clock)."""
    started = time.time()
    try:
        import urllib.request
        import urllib.error
        req = urllib.request.Request("https://api.github.com/zen", headers={"User-Agent": "Bumperline"})
        try:
            try:
                from . import net
                r = net.urlopen(req, timeout=8)
            except ImportError:
                r = urllib.request.urlopen(req, timeout=8)
        except urllib.error.HTTPError as he:      # an answer, even a refusal, means the connection works
            r = he
        date = r.headers.get("Date")
        r.close()
    except Exception as e:
        reason = str(getattr(e, "reason", e))
        if "CERTIFICATE" in reason.upper():
            return (check("internet", "Network", "Internet", WARN, f"Secure connections fail: {reason}",
                          "The computer's certificate list is out of date, its clock is wrong, or antivirus / a proxy "
                          "inspects secure connections. Run start.bat / start.sh again to update the certificate "
                          "packages, and check the clock."), None)
        return (check("internet", "Network", "Internet", WARN, f"GitHub can't be reached: {reason}",
                      "Updates, YouTube, weather and installing ffmpeg need the internet. Local folders and media "
                      "servers on your network still work."), None)
    inet = check("internet", "Network", "Internet", OK, f"Reachable ({(time.time() - started) * 1000:.0f} ms).")
    clock = None
    if date:
        try:
            from email.utils import parsedate_to_datetime
            skew = time.time() - parsedate_to_datetime(date).timestamp()
            clock = clock_check(skew, _utc_offset_minutes(), time.strftime("%Z"))
        except Exception:
            pass
    return inet, clock


def _utc_offset_minutes():
    return int(datetime.datetime.now().astimezone().utcoffset().total_seconds() // 60)


def _fmt_offset(minutes):
    sign = "+" if minutes >= 0 else "−"
    return f"UTC{sign}{abs(minutes) // 60:02d}:{abs(minutes) % 60:02d}"


def clock_check(skew, offset_min, tzname):
    """The clock check, from how far this computer's clock (its UTC time) is from a server's (skew, seconds; positive =
    ahead), its time zone's UTC offset and name. A clock that's off by whole hours (or quarter hours) while the time
    on screen looks right is almost always a wrong time zone: the screen shows UTC + time zone, so a clock moved to
    "fix" the shown time under the wrong zone ends up hours off underneath."""
    if abs(skew) <= 120:
        return check("clock", "Computer", "Clock", OK, f"Correct (within {abs(skew):.0f} s). Time zone: {tzname} "
                     f"({_fmt_offset(offset_min)}).")
    mins = skew / 60
    nearest = round(mins / 15) * 15
    implied = offset_min + nearest              # the UTC offset at which the time on screen would be right
    real_zone = nearest % 60 == 0 or implied in (-570, -210, 210, 270, 330, 345, 390, 525, 570, 630, 765, 825)
    tz_like = nearest and abs(mins - nearest) <= 3 and real_zone and -12 * 60 <= implied <= 14 * 60
    whole = abs(nearest) if tz_like else int(round(abs(mins)))
    if whole >= 90 or (tz_like and whole >= 60):
        h, m = divmod(whole, 60)
        amount = f"{h} hour{'s' if h != 1 else ''}" + (f" {m} minutes" if m else "")
    else:
        amount = f"{abs(mins):.0f} minutes"
    ahead = "ahead" if skew > 0 else "behind"
    if tz_like:
        return check("clock", "Computer", "Clock and time zone", WARN,
                     f"This computer's clock is {amount} {ahead}, though the time it shows may look right: the time "
                     f"zone is probably wrong. It's set to {tzname} ({_fmt_offset(offset_min)}); the time on screen "
                     f"matches {_fmt_offset(implied)}.",
                     "Schedules, the guide and secure connections go by the real time, so everything would be "
                     f"{amount} off. In the computer's date and time settings, set the time zone to the one you're "
                     "in (or turn on “Set time zone automatically”), and turn on “Set time automatically”. On a "
                     "virtual machine, check its time zone and the host's time sync too.")
    return check("clock", "Computer", "Clock", WARN, f"This computer's clock is {amount} {ahead}.",
                 "Schedules and the guide go by it, and secure connections fail when it's far off. Turn on "
                 "“Set time automatically” in the computer's date and time settings.")


def _check_timezone():
    # (the image sets TZ=Etc/UTC so the container has a zone at all: that one means nobody chose)
    if is_docker() and (os.environ.get("TZ") or "").strip() in ("", "Etc/UTC", "UTC", "Etc/UCT", "UCT"):
        return check("timezone", "Computer", "Time zone", WARN, "No time zone set for the container, so schedules run "
                     "on UTC.", "Set TZ in docker-compose.yml (for example TZ=America/Chicago) and recreate the container.")
    return None


def _check_crashes(data_dir):
    logs = Path(data_dir) / "logs"
    out = []
    err = logs / "startup-error.log"
    if err.is_file() and time.time() - err.stat().st_mtime < 7 * 86400:
        tail = err.read_text("utf-8", "replace").strip().splitlines()[-6:]
        out.append(check("startup_error", "Computer", "Last start", WARN, "The server failed to start on " +
                         time.strftime("%b %d %H:%M", time.localtime(err.stat().st_mtime)) + ": " + " / ".join(tail)[-400:],
                         "If it's running now, this was fixed since. Otherwise send the diagnostic report."))
    try:
        crashes = json.loads((logs / "crashes.json").read_text("utf-8"))
        recent = [c for c in crashes if time.time() - c.get("at", 0) < 86400]
        if recent:
            out.append(check("crashes", "Computer", "Crashes", WARN, f"The server stopped unexpectedly {len(recent)} time"
                             f"{'s' if len(recent) > 1 else ''} in the last day (it was started again each time). Last: "
                             + (recent[-1].get("why") or f"exit code {recent[-1].get('code')}")[:300],
                             "Send the diagnostic report so it can be fixed."))
    except (OSError, ValueError):
        pass
    return out


def _check_log_errors(data_dir):
    p = Path(data_dir) / "broadcast.log"
    if not p.is_file():
        return None
    ack = load_acks(data_dir).get("log") or {}
    since = max(time.time() - 86400, float(ack.get("at") or 0))
    errors = []
    for line in tail_lines(p, 20000):
        m = re.match(r"(\d{4}-\d\d-\d\d \d\d:\d\d:\d\d),\d+ (ERROR|CRITICAL)\s+(\S+): (.*)", line)
        if not m or m.group(4).startswith("setup check: "):    # (a setup check's own line: it's a check of its own)
            continue
        try:
            if time.mktime(time.strptime(m.group(1), "%Y-%m-%d %H:%M:%S")) >= since:
                errors.append(f"{m.group(3)}: {m.group(4)}"[:200])
        except ValueError:
            pass
    if not errors:
        if ack:
            c = check("log", "Computer", "Errors in the log", OK, "None since you dismissed them.")
            c["dismissed"] = True
            return c
        return check("log", "Computer", "Errors in the log", OK, "None in the last day.")
    when = "since you dismissed the last ones" if ack and since > time.time() - 86400 else "in the last day"
    # one or two now and then is normal (a show that couldn't be read, a server that was down for a moment): say so
    # quietly; only a run of them is worth a yellow light
    return check("log", "Computer", "Errors in the log", WARN if len(errors) >= 3 else INFO,
                 f"{len(errors)} {when}. Latest: {errors[-1]}",
                 "Some are harmless (a show that couldn't be read, a server that was down for a moment). If something "
                 "isn't working, send the diagnostic report. Dismiss hides these until a new one comes.",
                 {"link": "#/help/log", "label": "Show the log"})


# ------------------------------------------------------------------------------------------------ dismissed checks
def _acks_file(data_dir):
    return Path(data_dir) / "state" / "dismissed.json"


def load_acks(data_dir):
    """Checks the user dismissed: {check id: {"at": time, "detail": what it said then}}."""
    try:
        d = json.loads(_acks_file(data_dir).read_text("utf-8"))
        return d if isinstance(d, dict) else {}
    except (OSError, ValueError):
        return {}


def save_ack(data_dir, cid, detail="", undo=False):
    cid = str(cid or "")[:80]
    if not cid:
        raise ValueError("which check?")
    acks = load_acks(data_dir)
    if undo:
        acks.pop(cid, None)
    else:
        acks[cid] = {"at": time.time(), "detail": str(detail or "")[:2000]}
    f = _acks_file(data_dir)
    f.parent.mkdir(parents=True, exist_ok=True)
    tmp = f.with_suffix(".tmp")
    tmp.write_text(json.dumps(acks, indent=1), "utf-8")
    os.replace(tmp, f)
    log.info("setup check %s %s", cid, "shown again" if undo else "dismissed")
    return acks


def apply_acks(data_dir, checks):
    """A dismissed warning shows as fine (with Undo) for as long as it says the same thing; if what it says changes,
    it's back. Problems (red) can't be dismissed. The log check keeps its own count (see _check_log_errors)."""
    acks = load_acks(data_dir)
    for c in checks:
        a = acks.get(c.get("id"))
        if a and c["id"] != "log" and c["status"] in (WARN, INFO) and a.get("detail") == c.get("detail"):
            c.update(status=OK, dismissed=True, was=c["status"], fix=None)
    return checks


def _check_memory():
    try:
        from . import tuner
        gb = tuner.ram_gb()
    except Exception:
        return None
    if gb and gb < 2:
        return check("memory", "Computer", "Memory", WARN, f"{gb} GB of memory.",
                     "Enough for one or two channels at a time. Use 720p or 480p in Settings → Video.")
    return check("memory", "Computer", "Memory", OK, f"{gb} GB.") if gb else None


def _settings(data_dir):
    try:
        return (json.loads((Path(data_dir) / "config.json").read_text("utf-8")).get("settings") or {})
    except (OSError, ValueError):
        return {}


def _parallel(funcs, timeout=20):
    """Run checks side by side; anything slower than the timeout is reported as such."""
    results = [None] * len(funcs)

    def runner(i, f):
        try:
            results[i] = f()
        except Exception as e:
            log.exception("check failed")
            results[i] = check(getattr(f, "__name__", "check"), "Computer", getattr(f, "__name__", "check"), WARN,
                               f"The check itself failed: {e}")
    threads = [threading.Thread(target=runner, args=(i, f), daemon=True) for i, f in enumerate(funcs)]
    for t in threads:
        t.start()
    end = time.time() + timeout
    for t in threads:
        t.join(max(0.1, end - time.time()))
    out = []
    for r in results:
        if r is None:
            continue
        out += r if isinstance(r, list) else [r]
    return [x for x in out if x]


def basic_checks(data_dir, port=8420, settings=None):
    settings = settings if settings is not None else _settings(data_dir)
    def internet():
        inet, clock = _check_internet()
        return [inet, clock]
    funcs = [_check_python, _check_packages, lambda: _check_ffmpeg(_find_ffmpeg(data_dir, settings)),
             lambda: _check_data(data_dir), lambda: _check_firewall(port), _check_startup, internet, _check_timezone,
             lambda: _check_crashes(data_dir), lambda: _check_log_errors(data_dir), _check_memory]
    return apply_acks(data_dir, _parallel(funcs))


# ------------------------------------------------------------------------------------------------ server checks
def app_checks(app):
    st = app.store.settings
    funcs = [lambda: basic_checks(app.store.data_dir, app.port, st)]
    funcs += [lambda: _check_encoder(app), lambda: _check_address(app), lambda: _check_update(app),
              lambda: _check_youtube(app), lambda: _check_channels(app), lambda: _check_pictures(app),
              lambda: _check_password(app)]
    for kind in app.media.configured():
        funcs.append(lambda kind=kind: _check_server(app, kind))
    if not app.media.configured():
        funcs.append(lambda: _check_nothing(app))
    out = apply_acks(app.store.data_dir, _parallel(funcs, timeout=25))
    order = ["Video", "Shows", "Channels", "Network", "Computer"]
    out.sort(key=lambda c: (order.index(c["group"]) if c["group"] in order else 9,
                            {FAIL: 0, WARN: 1, INFO: 2, OK: 3}[c["status"]]))
    app.diag_last = {"at": time.time(), **summary(out)}
    return out


def _check_encoder(app):
    out = []
    try:
        use, problem = app.encoder_check()
    except Exception as e:
        use, problem = "libx264", str(e)
    want = app.store.settings.get("video_encoder") or "libx264"
    if problem:
        out.append(check("encoder", "Video", "Video encoder", WARN, f"{want} can't start on this computer, so channels "
                         f"use the processor (libx264) instead: {problem}",
                         "Pick an encoder this computer has, or let Tune for this computer choose.",
                         {"link": "#/settings/video_encoder", "label": "Video settings"}))
    else:
        out.append(check("encoder", "Video", "Video encoder", OK, f"{use} works."))
    try:
        if not app.ffmpeg_has_filter("subtitles"):
            out.append(check("libass", "Video", "Subtitles", WARN, "This ffmpeg can't draw text subtitles (it was built "
                             "without libass).", "Use Jellyfin's ffmpeg, or let Bumperline install its own: clear the "
                             "ffmpeg path in Settings and click Install ffmpeg."))
    except Exception:
        pass
    return out


def _check_server(app, kind):
    from .mediaservers import LABELS
    label = LABELS.get(kind, kind)
    if kind == "files":
        return _check_folders(app)
    box = {}

    def run():
        try:
            box["r"] = app.media.client(kind).test()
        except Exception as e:
            box["e"] = e
    t = threading.Thread(target=run, daemon=True)
    t.start()
    t.join(12)
    link = {"link": "#/settings/servers", "label": "Media servers"}
    if t.is_alive():
        return check(f"server_{kind}", "Shows", label, FAIL, f"{label} didn't answer within 12 seconds.",
                     "Check it's running and that this computer can reach its address.", link)
    if "e" in box:
        return check(f"server_{kind}", "Shows", label, FAIL, f"{box['e']}",
                     "Check the address and key in Settings → Media servers, and that the server is running.", link)
    r = box.get("r") or {}
    return check(f"server_{kind}", "Shows", label, OK, f"Connected to {r.get('server') or label}"
                 + (f" {r.get('version')}" if r.get("version") else "") + ".")


def _check_folders(app):
    out = []
    try:
        cli = app.media.client("files")
    except Exception as e:
        return check("folders", "Shows", "Folders", FAIL, str(e))
    link = {"link": "#/settings/folders", "label": "Folders"}
    for f in cli.folders:
        name = f.get("name") or f["path"]
        st = cli.status.get(f["id"]) or {}
        if not st:
            try:
                if cli._load(f["id"]) is not None:
                    st = {"state": "done", "items": len(cli._items.get(f["id"], []))}
            except Exception as e:
                st = {"state": "error", "error": str(e)}
        if st.get("state") == "error":
            out.append(check(f"folder_{f['id']}", "Shows", f"Folder “{name}”", FAIL, st.get("error") or "can't be read",
                             "Check the path in Settings → Folders, and that the account Bumperline runs as can open it.", link))
        elif st.get("state") in ("queued", "listing", "reading"):
            out.append(check(f"folder_{f['id']}", "Shows", f"Folder “{name}”", INFO, "Being read now."))
        elif not st:
            out.append(check(f"folder_{f['id']}", "Shows", f"Folder “{name}”", INFO, "Not read yet.", "", link))
        elif not st.get("items"):
            out.append(check(f"folder_{f['id']}", "Shows", f"Folder “{name}”", WARN, "No videos found there.",
                             "Check it's the right folder; videos in folders inside it count too.", link))
        else:
            bad = f", {st['failed']} couldn't be read" if st.get("failed") else ""
            out.append(check(f"folder_{f['id']}", "Shows", f"Folder “{name}”", OK, f"{st['items']} videos{bad}."))
        if os.name == "nt" and re.match(r"^[A-Za-z]:", f["path"]) and account() == "SYSTEM":
            drive = f["path"][:2].upper()
            if drive not in ("C:",) and not os.path.isdir(drive + "\\"):
                out.append(check(f"folder_{f['id']}_drive", "Shows", f"Folder “{name}”", FAIL,
                                 f"Drive {drive} doesn't exist for the account Bumperline runs as (a mapped network "
                                 "drive only exists for the user who mapped it).",
                                 "Use the share's \\\\server\\share address instead, with the share's user name and password.", link))
    return out


def _check_nothing(app):
    from .server import ch_uses_youtube
    if any(ch_uses_youtube(c) for c in app.store.channels()):
        return check("sources", "Shows", "Where shows come from", OK, "YouTube (no folders or media servers set up).")
    return check("sources", "Shows", "Where shows come from", WARN, "No folders or media servers are set up yet.",
                 "Add a folder of videos, connect Jellyfin, Emby or Plex, or use YouTube links on a channel.",
                 {"link": "#/settings/folders", "label": "Add a folder"})


def _check_youtube(app):
    from .server import ch_uses_youtube
    if not any(ch_uses_youtube(c) for c in app.store.channels()):
        return None
    from . import youtube
    ver, rt = youtube.installed()
    fix = {"action": "update_youtube", "label": "Update YouTube support"}
    if not ver:
        return check("youtube", "Shows", "YouTube", FAIL, "A channel uses YouTube, but yt-dlp isn't installed.",
                     "Click Update YouTube support.", fix)
    if not rt:
        return check("youtube", "Shows", "YouTube", WARN, f"yt-dlp {ver} is installed, but no JavaScript runtime "
                     "(Deno), so some videos may not play.", "Click Update YouTube support.", fix)
    return check("youtube", "Shows", "YouTube", OK, f"yt-dlp {ver}, {rt[0] if isinstance(rt, (list, tuple)) else rt}.")


def _check_pictures(app):
    """Pictures channels: the folders are there and have pictures in them."""
    from .pictures import config
    out = []
    for ch in app.store.channels():
        if ch.get("type") != "pictures" or not ch.get("enabled", True):
            continue
        cfg = config(ch)
        name = f"Channel {ch.get('number')} {ch.get('name')}"
        link = {"link": f"#/channel/{ch['id']}", "label": "Open the channel"}
        if not cfg["paths"]:
            out.append(check(f"pictures_{ch['id']}", "Channels", name, WARN, "No folders or pictures chosen yet.",
                             "Add folders on the channel's Pictures tab.", link))
            continue
        items = app.pictures.items(cfg, wait=True)
        missing = app.pictures.status(cfg).get("missing") or []
        if missing:
            out.append(check(f"pictures_{ch['id']}", "Channels", name, WARN, "Can't find: " + ", ".join(missing),
                             "Check the path (in Docker: the folder has to be mounted into the container, and the path is "
                             "the one inside it).", link))
        elif not items:
            out.append(check(f"pictures_{ch['id']}", "Channels", name, WARN, "No pictures found in " + ", ".join(cfg["paths"]),
                             "JPEG, PNG, WebP, GIF, BMP and TIFF pictures are shown (not HEIC, RAW or videos).", link))
        else:
            out.append(check(f"pictures_{ch['id']}", "Channels", name, OK, f"{len(items)} pictures."))
    return out


def _check_channels(app):
    chans = [c for c in app.store.channels() if c.get("type") not in ("guide", "weather", "pictures")]
    if not chans:
        return check("channels", "Channels", "Channels", INFO, "No channels yet.",
                     "Click New channel on the Channels page.", {"link": "#/channels", "label": "Channels"})
    out = []
    for ch in chans:
        if not ch.get("enabled", True):
            continue
        name = f"{ch.get('number')} {ch.get('name')}"
        link = {"link": f"#/channel/{ch['id']}", "label": "Open the channel"}
        if not (ch.get("sources") or ch.get("slots") or ch.get("blocks")):
            out.append(check(f"ch_{ch['id']}", "Channels", f"Channel {name}", WARN, "Nothing is chosen to play on it.",
                             "Open it and add something under Scheduling → What plays on this channel.", link))
            continue
        errs = (app.sched.source_errors.get(ch["id"]) or [])
        pool = app.sched.pools.get(ch["id"])
        if errs:
            out.append(check(f"ch_{ch['id']}", "Channels", f"Channel {name}", WARN, "; ".join(errs)[:400],
                             "One of its sources couldn't be read.", link))
        elif pool is not None and not pool.items and not getattr(pool, "slots", None) and not getattr(pool, "sets", None):
            out.append(check(f"ch_{ch['id']}", "Channels", f"Channel {name}", WARN, "Its sources have nothing that can "
                             "play (check the item types and length limits).", "", link))
        s = app.sessions.active.get(ch["id"])
        err = getattr(s, "last_error", "") if s else ""
        if err:
            out.append(check(f"chplay_{ch['id']}", "Channels", f"Channel {name}", WARN, f"Playback problem: {err[:300]}",
                             "The channel's Log has the details.", link))
    if not out:
        out.append(check("channels", "Channels", "Channels", OK, f"{len(chans)} channel{'s' if len(chans) != 1 else ''}, "
                         "no problems found."))
    return out


def _check_address(app):
    try:
        base = app.default_base()
    except Exception:
        return None
    host = re.sub(r"^https?://", "", base).split("/")[0].rsplit(":", 1)[0]
    if host in ("localhost", "127.0.0.1", "::1") and not is_docker():
        return check("address", "Network", "Address for other devices", WARN, f"Other devices are told to use {base}, "
                     "which only works on this computer.", "Set the address in Settings → Station (this computer's "
                     "network address, like http://192.168.1.10:8420).", {"link": "#/settings/public_url", "label": "Settings"})
    if is_docker() and not app.public_url() and docker_internal(host):
        return check("address", "Network", "Address for other devices", WARN, f"Other devices are told to use {base}, "
                     "which is an address inside Docker: TVs, phones, Jellyfin and Plex on your network can't reach it, "
                     "and Chromecasts can't be found.", "Use host networking (network_mode: host in docker-compose.yml), "
                     "or set BUMPERLINE_URL to this machine's address, like http://192.168.1.10:8420 (or Settings → "
                     "Station → Address Jellyfin uses to reach this app).", {"link": "#/settings/public_url", "label": "Settings"})
    others = [f"http://{a}:{app.port}" for a in lan_addresses() if a != host][:3]
    return check("address", "Network", "Address for other devices", OK, base + (f" (also: {', '.join(others)})" if others else ""))


def docker_internal(host):
    """An address Docker gives a container on its own network (bridge: 172.17-31.x by default), or Docker Desktop's
    own (192.168.65.x): it works inside the machine only. A real home network in those ranges is rare."""
    try:
        import ipaddress
        ip = ipaddress.ip_address(host)
    except ValueError:
        return False
    return ip in ipaddress.ip_network("172.16.0.0/12") or ip in ipaddress.ip_network("192.168.65.0/24")


def _check_update(app):
    try:
        u = app.updater.status()
    except Exception:
        return None
    if u.get("error"):
        return check("update", "Computer", "Updates", WARN, f"The last update check failed: {u['error']}",
                     "Usually a temporary internet problem.", {"link": "#/settings/updates", "label": "Updates"})
    lt = u.get("latest") or {}
    if u.get("available"):
        return check("update", "Computer", "Updates", INFO, f"Version {lt.get('version')} is ready (you have "
                     f"{u.get('version')}).", "", {"link": "#/settings/updates", "label": "Update"})
    return check("update", "Computer", "Updates", OK, f"Version {u.get('version')}, the newest.")


def _check_password(app):
    if app.store.settings.get("admin_password"):
        return None
    return check("password", "Network", "Admin password", INFO, "Anyone on your network can open this admin page.",
                 "Set an admin password in Settings → Station if that matters in your home.",
                 {"link": "#/settings/admin_password", "label": "Settings"})


def summary(checks):
    return {"fail": sum(1 for c in checks if c["status"] == FAIL), "warn": sum(1 for c in checks if c["status"] == WARN)}


# ------------------------------------------------------------------------------------------------ logs
def tail_lines(path, n=400):
    """The last n lines of a text file, without reading all of a big one."""
    try:
        with open(path, "rb") as f:
            f.seek(0, 2)
            size = f.tell()
            f.seek(max(0, size - max(65536, n * 300)))
            data = f.read()
        return data.decode("utf-8", "replace").splitlines()[-n:]
    except OSError:
        return []


class Redactor:
    """Takes passwords, keys and tokens out of text before it goes into a report."""
    SECRET_KEY = re.compile(r"(?i)(api_key|apikey|token|password|secret|hash|salt|cookie|_key)$")

    def __init__(self, settings):
        vals = set()

        def walk(o, key=""):
            if isinstance(o, dict):
                for k, v in o.items():
                    walk(v, k)
            elif isinstance(o, list):
                for v in o:
                    walk(v, key)
            elif isinstance(o, str) and len(o) >= 4 and self.SECRET_KEY.search(key or ""):
                vals.add(o)
        walk(settings or {})
        self.values = sorted(vals, key=len, reverse=True)

    def text(self, s):
        s = str(s)
        for v in self.values:
            s = s.replace(v, "[hidden]")
        s = re.sub(r"(?i)(https?://)[^/@\s\"']+@", r"\1[hidden]@", s)
        s = re.sub(r"(?i)((?:api_key|apikey|x-plex-token|x-emby-token|token|password|access_token)=)[^&\s\"']+", r"\1[hidden]", s)
        s = re.sub(r"(?i)((?:X-Plex-Token|X-Emby-Token|Authorization|Cookie)\s*:\s*)[^\r\n\"']+", r"\1[hidden]", s)
        return s

    def obj(self, o, key=""):
        if isinstance(o, dict):
            return {k: self.obj(v, k) for k, v in o.items()}
        if isinstance(o, list):
            return [self.obj(v, key) for v in o]
        if isinstance(o, str):
            if o and self.SECRET_KEY.search(key or ""):
                return "[hidden]"
            return self.text(o)
        return o


def recent_log(data_dir, lines=400, level="INFO", settings=None):
    """The end of broadcast.log, cleaned, optionally only warnings and errors."""
    red = Redactor(settings if settings is not None else _settings(data_dir))
    rows = tail_lines(Path(data_dir) / "broadcast.log", lines * (4 if level != "INFO" else 1))
    if level in ("WARNING", "ERROR"):
        keep = ("WARNING", "ERROR", "CRITICAL") if level == "WARNING" else ("ERROR", "CRITICAL")
        out, inside = [], False
        for r in rows:
            m = re.match(r"\d{4}-\d\d-\d\d \d\d:\d\d:\d\d,\d+ (\w+)", r)
            if m:
                inside = m.group(1) in keep
            if inside:
                out.append(r)
        rows = out[-lines:]
    return [red.text(r) for r in rows]


# ------------------------------------------------------------------------------------------------ the report
def _ffmpeg_details(path):
    if not path:
        return "ffmpeg: not found\n"
    out = [f"ffmpeg: {path}"]
    for args in (["-version"], ["-hwaccels"]):
        code, text = _run([path, "-hide_banner"] + args, 20)
        out.append(f"\n$ ffmpeg {' '.join(args)}\n{text.strip()[:4000]}")
    code, text = _run([path, "-hide_banner", "-encoders"], 20)
    out.append("\n$ ffmpeg -encoders (video, H.264/HEVC)\n" +
               "\n".join(ln for ln in text.splitlines() if re.search(r"264|265|hevc", ln)))
    code, text = _run([path, "-hide_banner", "-filters"], 20)
    out.append("\n$ ffmpeg -filters (the ones Bumperline uses)\n" +
               "\n".join(ln for ln in text.splitlines()
                         if re.search(r"\b(subtitles|ass|zscale|tonemap|tonemap_opencl|scale_cuda|scale_vaapi|bwdif|loudnorm|overlay)\b", ln)))
    return "\n".join(out) + "\n"


def _packages():
    try:
        from importlib import metadata
        return sorted(f"{d.metadata['Name']}=={d.version}" for d in metadata.distributions() if d.metadata.get("Name"))
    except Exception:
        return []


def build_report(data_dir, checks, app=None, extra_files=None):
    """(file name, zip bytes): what to send when asking for help."""
    data_dir = Path(data_dir)
    try:
        cfg = json.loads((data_dir / "config.json").read_text("utf-8"))
    except (OSError, ValueError):
        cfg = {}
    settings = cfg.get("settings") or {}
    red = Redactor(settings)
    sysinfo = system_info(data_dir)
    ff = ""
    try:
        ff = app.ffmpeg_path() if app else _find_ffmpeg(data_dir, settings)
    except Exception:
        pass
    now = datetime.datetime.now()
    host = re.sub(r"[^A-Za-z0-9-]", "", socket.gethostname())[:30] or "server"
    name = f"bumperline-diagnostics-{host}-{now:%Y%m%d-%H%M}.zip"
    marks = {OK: "OK  ", WARN: "WARN", FAIL: "FAIL", INFO: "INFO"}
    lines = [f"Bumperline diagnostic report — {now:%Y-%m-%d %H:%M} ({sysinfo.get('timezone')})",
             f"Version {sysinfo.get('version')} · {sysinfo['os']} · Python {sysinfo['python']} · "
             f"{'Docker · ' if sysinfo['docker'] else ''}account {sysinfo['account']}{' (admin)' if sysinfo['admin'] else ''}",
             f"CPU: {sysinfo.get('cpu')} ({sysinfo.get('physical_cores')} cores, {sysinfo.get('cpus')} threads) · "
             f"memory {sysinfo.get('ram_gb')} GB · graphics: {', '.join(g.get('name', '?') if isinstance(g, dict) else str(g) for g in sysinfo.get('gpus') or []) or 'none found'}",
             f"Addresses: {', '.join(sysinfo['addresses']) or '?'} · app folder {sysinfo['app_folder']} · data folder {data_dir}",
             "", "SETUP CHECKS", "------------"]
    for c in checks:
        lines.append(f"[{marks.get(c['status'], c['status'])}] {c['group']} / {c['title']}: {red.text(c['detail'])}")
        if c["status"] in (WARN, FAIL) and c.get("help"):
            lines.append(f"        → {red.text(c['help'])}")
    if app:
        try:
            lines += ["", "SOURCES", "-------", "Media servers / folders: " + (", ".join(app.media.configured()) or "none")]
            for f in settings.get("folders") or []:
                lines.append(f"  folder {f.get('name')!r}: {red.text(f.get('path'))} ({f.get('kind')})")
            lines += ["", "CHANNELS", "--------"]
            for ch in app.store.channels():
                pool = app.sched.pools.get(ch["id"])
                s = app.sessions.active.get(ch["id"])
                srcs = [f"{x.get('server') or ('youtube' if x.get('type') == 'youtube' else 'jellyfin')}:{x.get('type')}"
                        for x in ch.get("sources") or []]
                lines.append(f"  {ch.get('number')} {ch.get('name')} [{ch.get('type') or 'normal'}]"
                             f"{'' if ch.get('enabled', True) else ' (off)'}: sources {', '.join(srcs) or 'none'}; "
                             f"pool {len(pool.items) if pool else '?'} items"
                             + (f"; errors: {'; '.join(app.sched.source_errors.get(ch['id']) or [])}" if app.sched.source_errors.get(ch["id"]) else "")
                             + (f"; streaming, last error: {s.last_error}" if s and getattr(s, 'last_error', '') else
                                ("; streaming" if s else "")))
        except Exception as e:
            lines.append(f"(couldn't list channels: {e})")
    lines += ["", "WHAT'S IN THIS FILE", "-------------------",
              "This report, the setup checks, system details, settings and channel setups with every password, API key and "
              "token replaced by [hidden], the recent logs (cleaned the same way) and ffmpeg's capabilities. No videos, "
              "pictures, YouTube sign-in or backups. Send it to the developer on Discord: " + HELP_URL]
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as z:
        z.writestr("report.txt", red.text("\n".join(lines)) + "\n")
        z.writestr("checks.json", red.text(json.dumps(checks, indent=1)))
        z.writestr("system.json", red.text(json.dumps(sysinfo, indent=1, default=str)))
        z.writestr("settings.json", json.dumps(red.obj(settings), indent=1, default=str))
        chans = [{k: v for k, v in c.items() if k not in ("logo_png",)} for c in cfg.get("channels") or []]
        z.writestr("channels.json", json.dumps(red.obj(chans), indent=1, default=str))
        z.writestr("ffmpeg.txt", red.text(_ffmpeg_details(ff)))
        z.writestr("packages.txt", "\n".join(_packages()) + "\n")
        logs = [data_dir / "broadcast.log"] + sorted(data_dir.glob("broadcast.log.[0-9]"))[:2]
        for p in logs:
            if p.is_file():
                z.writestr(f"logs/{p.name}", red.text("\n".join(tail_lines(p, 30000))) + "\n")
        ld = data_dir / "logs"
        for p in sorted(ld.glob("channel-*.log"), key=lambda p: p.stat().st_mtime, reverse=True)[:20] if ld.is_dir() else []:
            z.writestr(f"logs/{p.name}", red.text("\n".join(tail_lines(p, 3000))) + "\n")
        for nm in ("launcher.log", "startup-error.log", "crashes.json", "ai-runner.log"):
            p = ld / nm
            if p.is_file():
                z.writestr(f"logs/{nm}", red.text("\n".join(tail_lines(p, 5000))) + "\n")
        if app and getattr(app, "ai", None):                # the AI writer: how it's set up and what it wrote lately
            try:
                st = app.ai.status()
                z.writestr("ai.json", red.text(json.dumps({"status": st, "log": app.ai.log_entries()[-150:]}, indent=1,
                                                          default=str)))
            except Exception:
                pass
        for fn, data in (extra_files or {}).items():
            z.writestr(fn, red.text(data))
        if app:
            try:
                from .server import folder_status
                z.writestr("folders.json", red.text(json.dumps(folder_status(app), indent=1, default=str)))
            except Exception:
                pass
    return name, buf.getvalue()
