"""The launcher: keeps the server running and gives it a control panel.

broadcast.py runs this first. It starts the real server as a child process, captures everything it prints, starts it
again if it crashes (waiting a little longer each time), and serves a small control panel on
http://127.0.0.1:<port + 1>/ (8421 normally) for people who'd rather not touch a command line:

  * start / stop / restart, with what the server is printing right now,
  * the setup checks and one-click fixes (install ffmpeg, install missing packages, start with Windows, open the
    firewall),
  * "Save a diagnostic report" to send when asking for help,
  * what to do when the port is taken (another program, or another copy of Bumperline).

It only uses the standard library, so it works even when the server can't start at all (a missing package, a broken
settings file, a port that's taken), which is exactly when people need it.

The panel listens on this computer only (127.0.0.1). Buttons need a random token that's only in the page itself, and
requests for any other host name are refused, so web pages in a browser can't press them.

With --open (the desktop shortcut, start.bat), the panel opens in its own app window (Edge or Chrome in app mode,
else the default browser); if a launcher is already running, its panel is opened instead of starting another copy.
"""
import collections
import json
import logging
import os
import re
import secrets
import shutil
import socket
import subprocess
import sys
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

from . import __version__

ROOT = Path(__file__).resolve().parent.parent
WEB = ROOT / "web"
RESTART_CODE = 3        # the server asks for a fresh start (Settings -> Restart server)
STARTUP_FAILED = 4      # the server couldn't start (details in data/logs/startup-error.log)
PORT_BUSY = 5           # the server's port is taken
BACKOFF = [2, 5, 15, 30, 60]
NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0)
log = logging.getLogger("launcher")


# ------------------------------------------------------------------------------------------------ helpers
def settings_file(data_dir):
    return Path(data_dir) / "launcher.json"


def load_prefs(data_dir):
    try:
        return json.loads(settings_file(data_dir).read_text("utf-8"))
    except (OSError, ValueError):
        return {}


def save_prefs(data_dir, **kw):
    p = load_prefs(data_dir)
    p.update(kw)
    try:
        Path(data_dir).mkdir(parents=True, exist_ok=True)
        settings_file(data_dir).write_text(json.dumps(p, indent=1), "utf-8")
    except OSError:
        pass


def port_open(port, host="127.0.0.1"):
    try:
        with socket.create_connection((host, port), timeout=1):
            return True
    except OSError:
        return False


def http_json(url, timeout=3, auth=None):
    req = urllib.request.Request(url, headers={"User-Agent": "Bumperline launcher"})
    if auth:
        import base64
        req.add_header("Authorization", "Basic " + base64.b64encode(f"admin:{auth}".encode()).decode())
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))      # never through a proxy: it's local
    with opener.open(req, timeout=timeout) as r:
        return json.loads(r.read().decode("utf-8"))


def port_owner(port):
    """"" (free), "bumperline" (a Bumperline server answers there) or "other" (another program)."""
    if not port_open(port):
        return ""
    try:
        d = http_json(f"http://127.0.0.1:{port}/api/status", 2)
        return "bumperline" if isinstance(d, dict) and "version" in d else "other"
    except urllib.error.HTTPError as e:
        return "bumperline" if e.code == 401 and "Bumperline" in (e.headers.get("Server") or "") else "other"
    except Exception:
        return "other"


def other_panel(panel_port):
    try:
        d = http_json(f"http://127.0.0.1:{panel_port}/panel-api/ping", 2)
        return d if d.get("app") == "bumperline-panel" else None
    except Exception:
        return None


def free_port(start):
    for p in range(start, start + 50):
        if not port_open(p) and not port_open(p + 1):
            return p
    return start


def child_python():
    """python.exe rather than pythonw.exe for the server on Windows, so it has somewhere to print (no window shows:
    it's started without one)."""
    exe = sys.executable
    if os.name == "nt" and exe.lower().endswith("pythonw.exe"):
        alt = exe[:-len("pythonw.exe")] + "python.exe"
        if os.path.isfile(alt):
            return alt
    return exe


def open_app_window(url):
    """The panel in its own window: Edge or Chrome in app mode (no tabs or address bar), else the default browser."""
    cands = []
    if os.name == "nt":
        for base in (os.environ.get("ProgramFiles(x86)"), os.environ.get("ProgramFiles"), os.environ.get("LOCALAPPDATA")):
            if base:
                cands += [Path(base) / "Microsoft" / "Edge" / "Application" / "msedge.exe",
                          Path(base) / "Google" / "Chrome" / "Application" / "chrome.exe"]
    elif sys.platform.startswith("linux"):
        cands += [shutil.which(n) for n in ("google-chrome", "chromium", "chromium-browser", "microsoft-edge")]
    for c in cands:
        if c and Path(c).is_file():
            try:
                subprocess.Popen([str(c), f"--app={url}", "--window-size=1060,860"], stdout=subprocess.DEVNULL,
                                 stderr=subprocess.DEVNULL)
                return True
            except OSError:
                continue
    try:
        import webbrowser
        return webbrowser.open(url)
    except Exception:
        return False


def make_shortcuts(data_dir, local_only=False):
    """Windows: a "Bumperline" shortcut on the desktop and in the Start menu that opens the control panel (once;
    if they're deleted they stay deleted), and one in the data folder, which start.bat opens through Explorer."""
    if os.name != "nt":
        return False
    first = not load_prefs(data_dir).get("shortcuts") and not local_only
    pyw = sys.executable if sys.executable.lower().endswith("pythonw.exe") else \
        str(Path(sys.executable).with_name("pythonw.exe"))
    icon = Path(data_dir) / "bumperline.ico"
    try:
        from PIL import Image
        Image.open(WEB / "icon-512.png").save(icon, sizes=[(16, 16), (24, 24), (32, 32), (48, 48), (64, 64), (128, 128), (256, 256)])
    except Exception:
        icon = Path(pyw)
    q = lambda v: str(v).replace("'", "''")          # noqa: E731  (a quote inside a PowerShell '...' string)
    extra = "" if Path(data_dir).resolve() == (ROOT / "data").resolve() else f' --data "{Path(data_dir).resolve()}"'
    ps = (
        "$w = New-Object -ComObject WScript.Shell;"
        f"$dirs = @('{q(Path(data_dir).resolve())}');"
        + ("$dirs += @([Environment]::GetFolderPath('Desktop'), [Environment]::GetFolderPath('Programs'));" if first else "") +
        "foreach ($dir in $dirs) {"
        "  if (-not $dir) { continue };"
        "  $s = $w.CreateShortcut((Join-Path $dir 'Bumperline.lnk'));"
        f"  $s.TargetPath = '{q(pyw)}'; $s.Arguments = '\"{q(ROOT / 'broadcast.py')}\" --open{q(extra)}';"
        f"  $s.WorkingDirectory = '{q(ROOT)}'; $s.IconLocation = '{q(icon)}';"
        "  $s.Description = 'Bumperline control panel'; $s.Save() }")
    try:
        subprocess.run(["powershell", "-NoProfile", "-ExecutionPolicy", "Bypass", "-Command", ps], capture_output=True,
                       timeout=60, creationflags=NO_WINDOW)
        if first:
            save_prefs(data_dir, shortcuts=True)
        return (Path(data_dir) / "Bumperline.lnk").is_file()
    except Exception as e:
        log.warning("couldn't make the desktop shortcut: %s", e)
        return False


def detach(argv):
    """Windows: start this launcher again on its own, away from the console window (and any job) it was started
    from, so closing that window, or the terminal tidying up after it, doesn't take Bumperline with it."""
    pyw = sys.executable if sys.executable.lower().endswith("pythonw.exe") else str(Path(sys.executable).with_name("pythonw.exe"))
    if not os.path.isfile(pyw):
        pyw = sys.executable
    cmd = [pyw, str(ROOT / "broadcast.py")] + argv
    env = dict(os.environ, BTV_DETACHED="1")
    base = 0x00000008 | 0x00000200            # DETACHED_PROCESS | CREATE_NEW_PROCESS_GROUP
    for flags in (base | 0x01000000, base):   # ... | CREATE_BREAKAWAY_FROM_JOB (refused if the job doesn't allow it)
        try:
            subprocess.Popen(cmd, env=env, cwd=str(ROOT), creationflags=flags, close_fds=True,
                             stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
            return True
        except OSError:
            continue
    return False


# ------------------------------------------------------------------------------------------------ the supervisor
class Supervisor:
    def __init__(self, child_args, data_dir, port, panel_port, interactive, open_window):
        self.child_args = child_args
        self.data_dir = Path(data_dir)
        self.port = port
        self.panel_port = panel_port
        self.interactive = interactive          # a console someone is looking at (start.bat, start.sh)
        self.open_window = open_window
        self.token = secrets.token_urlsafe(24)
        self.instance = secrets.token_hex(6)
        self.child = None
        self.lock = threading.RLock()
        self.wanted = True                      # whether the server should be running
        self.quit_evt = threading.Event()
        self.quit_reason = ""
        self.wake = threading.Event()
        self.status, self.message = "starting", "Starting…"
        self.started = 0
        self.restarts = 0
        self.crash_times = []
        self.retry_at = 0
        self.lines = collections.deque(maxlen=4000)
        self.seq = 0
        self.last_code = None
        self.httpd = None
        self._startup = ("", 0)
        self._stopping = None
        (self.data_dir / "logs").mkdir(parents=True, exist_ok=True)
        self.logfile = self.data_dir / "logs" / "launcher.log"

    # ---- output
    def say(self, text, echo=True):
        text = text.rstrip("\r\n")
        with self.lock:
            self.seq += 1
            self.lines.append((self.seq, text))
        if echo and sys.stdout:
            try:
                print(text, flush=True)
            except Exception:
                pass
        try:
            if self.logfile.exists() and self.logfile.stat().st_size > 2 << 20:
                self.logfile.replace(self.logfile.with_suffix(".log.1"))
            with open(self.logfile, "a", encoding="utf-8") as f:
                f.write(time.strftime("%Y-%m-%d %H:%M:%S ") + text + "\n")
        except OSError:
            pass

    def note(self, text):
        self.say(f"[launcher] {text}")

    def _reader(self, proc):
        for raw in iter(proc.stdout.readline, b""):
            self.say(raw.decode("utf-8", "replace"))

    # ---- the server process
    def start_child(self):
        with self.lock:
            if self.child and self.child.poll() is None:
                return
            owner = port_owner(self.port)
            if owner:
                self.status = "elsewhere" if owner == "bumperline" else "port_busy"
                self.message = (f"Bumperline is already running on port {self.port} (another copy, maybe the one that "
                                "starts with Windows)." if owner == "bumperline" else
                                f"Port {self.port} is used by another program.")
                self.retry_at = time.time() + 10
                return
            env = dict(os.environ, BTV_CHILD="1", BTV_CONTROL="1", PYTHONUNBUFFERED="1", PYTHONIOENCODING="utf-8",
                       BUMPERLINE_PORT=str(self.port))
            cmd = [child_python(), str(ROOT / "broadcast.py")] + self.child_args + ["--port", str(self.port)]
            kw = {}
            if os.name == "nt":
                kw["creationflags"] = NO_WINDOW | 0x00000200       # + CREATE_NEW_PROCESS_GROUP: no console Ctrl events
            elif sys.platform.startswith("linux"):
                kw["preexec_fn"] = _die_with_parent
            self.note(f"starting the server on port {self.port}")
            self.child = subprocess.Popen(cmd, env=env, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                                          stdin=subprocess.PIPE, cwd=str(ROOT), **kw)
            _job_add(self.child)
            threading.Thread(target=self._reader, args=(self.child,), daemon=True, name="server-output").start()
            self.status, self.message, self.started = "starting", "Starting…", time.time()

    def stop_child(self, why="stopping the server"):
        with self.lock:
            p = self.child
        if not p or p.poll() is not None:
            return
        self._stopping = p
        self.note(why)
        try:                                   # ask nicely (it stops its channels and ffmpegs), then insist
            p.stdin.write(b"stop\n")
            p.stdin.flush()
            p.wait(timeout=25)
        except Exception:
            try:
                p.terminate()
                p.wait(timeout=5)
            except Exception:
                p.kill()

    def _record_crash(self, code):
        tail = [t for _, t in list(self.lines)[-40:]]
        why = next((t for t in reversed(tail) if re.search(r"Error|Exception|error:", t)), f"exit code {code}")
        p = self.data_dir / "logs" / "crashes.json"
        try:
            crashes = json.loads(p.read_text("utf-8")) if p.exists() else []
        except (OSError, ValueError):
            crashes = []
        crashes = (crashes + [{"at": time.time(), "code": code, "why": why[-400:], "tail": tail[-25:]}])[-30:]
        try:
            p.write_text(json.dumps(crashes, indent=1), "utf-8")
        except OSError:
            pass
        return why

    def run(self):
        """The main loop (in the main thread). Returns the exit code for the launcher."""
        threading.Thread(target=self._serve_panel, daemon=True, name="panel").start()
        if self.open_window:
            threading.Thread(target=self._open_when_ready, daemon=True).start()
        self.start_child()
        try:
            while not self.quit_evt.is_set():
                with self.lock:
                    p = self.child
                if p is None or p.poll() is not None and self.status in ("elsewhere", "port_busy", "stopped", "crashed"):
                    # not running: wait for a button, or try the port again
                    self.wake.wait(1)
                    self.wake.clear()
                    if self.wanted and not (p and p.poll() is None) and self.retry_at and time.time() >= self.retry_at:
                        self.retry_at = 0
                        self.start_child()
                    continue
                if p.poll() is None:
                    if self.status == "starting" and port_open(self.port):
                        self.status, self.message = "running", ""
                    try:
                        p.wait(timeout=1)
                    except subprocess.TimeoutExpired:
                        continue
                code = p.returncode
                with self.lock:
                    if self.child is not p:                    # replaced already (Restart, a new port): not news
                        continue
                    self.child = None
                    on_purpose = p is self._stopping
                self.last_code = code
                if on_purpose:                                 # stopped from the panel
                    if self.status not in ("running", "starting"):
                        self.status, self.message = "stopped", "Bumperline is stopped."
                    continue
                if code == RESTART_CODE and not self.quit_evt.is_set():
                    self.note("restarting the server")
                    self.restarts += 1
                    self.start_child()
                    continue
                if not self.wanted or self.quit_evt.is_set():
                    self.status, self.message = "stopped", "Bumperline is stopped."
                    continue
                if code == 0:                                   # shut down on purpose (Ctrl+C, the service stopping)
                    self.status, self.message = "stopped", "The server shut down."
                    if self.interactive or not self.httpd:
                        return 0
                    continue
                if code == PORT_BUSY:
                    self.status = "port_busy"
                    self.message = f"Port {self.port} is used by another program."
                    self.retry_at = time.time() + 10
                    continue
                why = self._record_crash(code)
                recent = [t for t in self.crash_times if time.time() - t < 600] + [time.time()]
                self.crash_times = recent
                wait = BACKOFF[min(len(recent) - 1, len(BACKOFF) - 1)]
                self.status = "crashed"
                self.message = (("The server couldn't start" if code == STARTUP_FAILED else "The server stopped unexpectedly")
                                + f": {why[-300:]}. Trying again in {wait} s.")
                self.note(self.message)
                self.retry_at = time.time() + wait
        except KeyboardInterrupt:
            self.quit_reason = self.quit_reason or "Ctrl+C"
            self.quit_evt.set()
        finally:
            self.wanted = False
            self.note(f"launcher stopping ({self.quit_reason or 'the server shut down'})")
            self.stop_child("shutting down")
            if self.httpd:
                threading.Thread(target=self.httpd.shutdown, daemon=True).start()
        return 0

    # ---- actions from the panel
    def action(self, act, body):
        from . import ffinstall, winsetup
        if act == "start":
            self.wanted, self.retry_at = True, 0
            self.crash_times = []
            self.start_child()
        elif act == "stop":
            self.wanted = False
            self.stop_child()
            self.status, self.message = "stopped", "Bumperline is stopped."
        elif act == "restart":
            self.wanted = True
            self.stop_child("restarting the server")
            with self.lock:
                if self.child and self.child.poll() is not None:
                    self.child = None
            self.crash_times = []
            self.start_child()
        elif act == "quit":
            self.wanted = False
            self.quit_reason = "Quit in the control panel"
            self.quit_evt.set()
        elif act == "handover":                      # the startup task has its own launcher now
            self.note("handing over to the copy that starts with Windows")
            self.wanted = False
            self.quit_reason = "handed over to the startup task"
            self.quit_evt.set()
        elif act == "port":
            try:
                port = int(body.get("port") or 0)
            except ValueError:
                port = 0
            if not 1024 <= port <= 65000:
                return {"ok": False, "message": "Choose a port between 1024 and 65000."}
            save_prefs(self.data_dir, port=port)
            self.stop_child("changing the port")
            with self.lock:
                if self.child and self.child.poll() is not None:
                    self.child = None
            self.port = port
            self.wanted, self.retry_at = True, 0
            self.start_child()
            return {"ok": True, "message": f"Bumperline now uses port {port}. The control panel stays at this address "
                                           "until Bumperline is started again."}
        elif act == "free_port":
            return {"ok": True, "port": free_port(self.port + 2)}
        elif act == "install_ffmpeg":
            ffinstall.start(self.data_dir, on_done=lambda path: self.note(f"ffmpeg installed: {path}") or
                            (self.action("restart", {}) if self.child else None))
            return {"ok": True, "message": "Downloading ffmpeg (about 100 MB)…"}
        elif act == "install_packages":
            winsetup.install_packages()
            return {"ok": True, "message": "Installing the missing Python packages…"}
        elif act in ("firewall", "startup", "startup_off"):
            script = "open-firewall.ps1" if act == "firewall" else "install-windows-startup.ps1"
            ok, msg = winsetup.run_script(script, ["-Uninstall"] if act == "startup_off" else [], port=self.port)
            self._startup = ("", 0)
            return {"ok": ok, "message": msg}
        elif act == "open_data":
            winsetup.open_folder(self.data_dir)
        elif act == "open_logs":
            winsetup.open_folder(self.data_dir / "logs")
        else:
            return {"ok": False, "message": "unknown action"}
        self.wake.set()
        return {"ok": True}

    def startup_state(self):
        from . import winsetup
        if os.name != "nt":
            return ""
        if time.time() - self._startup[1] > 10:
            self._startup = (winsetup.startup_task_state(), time.time())
        return self._startup[0]

    def admin_password(self):
        try:
            return (json.loads((self.data_dir / "config.json").read_text("utf-8")).get("settings") or {}).get("admin_password") or ""
        except (OSError, ValueError):
            return ""

    def state(self, since=0):
        from . import diagnostics, ffinstall, winsetup
        with self.lock:
            lines = [[s, t] for s, t in self.lines if s > since]
            running = self.child is not None and self.child.poll() is None
        addrs = diagnostics.lan_addresses()
        return {"status": self.status, "message": self.message, "running": running, "port": self.port,
                "version": __version__, "started": self.started, "restarts": self.restarts, "seq": self.seq,
                "retry_in": max(0, int(self.retry_at - time.time())) if self.retry_at else 0,
                "admin": f"http://localhost:{self.port}/", "tv": f"http://localhost:{self.port}/tv",
                "lan": [f"http://{a}:{self.port}/" for a in addrs], "lines": lines[-1500:],
                "ffmpeg": dict(ffinstall.state), "packages": dict(winsetup.installing),
                "windows": os.name == "nt", "startup": self.startup_state(), "account": diagnostics.account(),
                "docker": diagnostics.is_docker(), "data": str(self.data_dir), "instance": self.instance}

    def checks(self):
        from . import diagnostics
        if self.status == "running":
            try:
                d = http_json(f"http://127.0.0.1:{self.port}/api/diag/checks", 40, self.admin_password())
                return {"checks": d["checks"], "from": "server"}
            except Exception as e:
                self.note(f"couldn't ask the server for its checks ({e}); checking from here")
        return {"checks": diagnostics.basic_checks(self.data_dir, self.port), "from": "launcher"}

    def report(self):
        from . import diagnostics
        if self.status == "running":
            try:
                req = urllib.request.Request(f"http://127.0.0.1:{self.port}/api/diag/report")
                pw = self.admin_password()
                if pw:
                    import base64
                    req.add_header("Authorization", "Basic " + base64.b64encode(f"admin:{pw}".encode()).decode())
                opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
                with opener.open(req, timeout=120) as r:
                    cd = r.headers.get("Content-Disposition") or ""
                    m = re.search(r'filename="([^"]+)"', cd)
                    return (m.group(1) if m else "bumperline-diagnostics.zip"), r.read()
            except Exception as e:
                self.note(f"the server couldn't make the report ({e}); making it here")
        checks = diagnostics.basic_checks(self.data_dir, self.port)
        extra = {"logs/launcher-now.txt": "\n".join(t for _, t in list(self.lines)[-3000:]),
                 "launcher.json": json.dumps({"status": self.status, "message": self.message, "port": self.port,
                                              "last_exit": self.last_code, "restarts": self.restarts}, indent=1)}
        return diagnostics.build_report(self.data_dir, checks, None, extra)

    # ---- the panel's web server
    def _serve_panel(self):
        sup = self
        if os.environ.get("BUMPERLINE_NO_PANEL") or os.path.exists("/.dockerenv"):
            return

        class Panel(BaseHTTPRequestHandler):
            server_version = "Bumperline-panel"
            protocol_version = "HTTP/1.1"

            def log_message(self, *a):
                pass

            def send(self, code, body, ctype="application/json", headers=None):
                if isinstance(body, str):
                    body = body.encode("utf-8")
                self.send_response(code)
                self.send_header("Content-Type", ctype)
                self.send_header("Content-Length", str(len(body)))
                self.send_header("Cache-Control", "no-store")
                self.send_header("X-Frame-Options", "DENY")
                self.send_header("Referrer-Policy", "no-referrer")
                for k, v in (headers or {}).items():
                    self.send_header(k, v)
                self.end_headers()
                self.wfile.write(body)

            def json(self, obj, code=200):
                self.send(code, json.dumps(obj))

            def ok_host(self):
                host = (self.headers.get("Host") or "").rsplit(":", 1)[0].strip("[]").lower()
                if host not in ("127.0.0.1", "localhost", "::1"):
                    self.send(403, "This page only opens on the computer Bumperline runs on.", "text/plain")
                    return False
                return True

            def do_GET(self):
                if not self.ok_host():
                    return
                url = urllib.parse.urlparse(self.path)
                qs = dict(urllib.parse.parse_qsl(url.query))
                if url.path in ("/", "/index.html"):
                    try:
                        html = (WEB / "panel.html").read_text("utf-8")
                    except OSError:
                        html = "<h1>web/panel.html is missing</h1>"
                    from . import i18n
                    cookie = next((urllib.parse.unquote(p.strip().partition("=")[2]) for p in (self.headers.get("Cookie") or "").split(";")
                                   if p.strip().startswith("bumperline_lang=")), "")
                    lang, choice, browser = i18n.choose(cookie, self.headers.get("Accept-Language"))
                    data = json.dumps(i18n.page_data(lang, choice, browser), ensure_ascii=False).replace("</", "<\\/")
                    return self.send(200, html.replace("%%TOKEN%%", sup.token).replace("%%VERSION%%", __version__)
                                     .replace("%%I18N%%", data).replace('<html lang="en">', f'<html lang="{lang}">'),
                                     "text/html; charset=utf-8")
                if url.path == "/i18n.js":
                    return self.send(200, (WEB / "i18n.js").read_bytes(), "text/javascript; charset=utf-8")
                if url.path in ("/icon.png", "/mark.png", "/name.png"):
                    p = WEB / {"/icon.png": "icon-192.png", "/mark.png": "brand/mark.png", "/name.png": "brand/name.png"}[url.path]
                    return self.send(200, p.read_bytes() if p.is_file() else b"", "image/png")
                if url.path == "/panel-api/ping":
                    return self.json({"app": "bumperline-panel", "version": __version__, "instance": sup.instance,
                                      "port": sup.port})
                if url.path == "/panel-api/state":
                    return self.json(sup.state(int(qs.get("since") or 0)))
                if url.path == "/panel-api/checks":
                    return self.json(sup.checks())
                if url.path == "/panel-api/report":
                    if qs.get("t") != sup.token:
                        return self.send(403, "forbidden", "text/plain")
                    name, data = sup.report()
                    sup.note(f"diagnostic report saved as {name} ({len(data) // 1024} KB)")
                    return self.send(200, data, "application/zip", {"Content-Disposition": f'attachment; filename="{name}"'})
                self.send(404, "not found", "text/plain")

            def do_POST(self):
                if not self.ok_host():
                    return
                if self.headers.get("X-Panel-Token") != sup.token:
                    return self.send(403, "forbidden", "text/plain")
                n = int(self.headers.get("Content-Length") or 0)
                try:
                    body = json.loads(self.rfile.read(min(n, 65536)) or b"{}")
                except ValueError:
                    body = {}
                if self.path.startswith("/panel-api/action"):
                    try:
                        return self.json(sup.action(str(body.get("action") or ""), body))
                    except Exception as e:
                        log.exception("panel action failed")
                        return self.json({"ok": False, "message": str(e)}, 500)
                self.send(404, "not found", "text/plain")

        announced = False
        while not self.quit_evt.is_set():
            try:
                httpd = ThreadingHTTPServer(("127.0.0.1", self.panel_port), Panel)
                httpd.daemon_threads = True
                self.httpd = httpd
                self.note(f"control panel: http://127.0.0.1:{self.panel_port}/ (on this computer)")
                httpd.serve_forever(poll_interval=0.5)
                httpd.server_close()
                return
            except OSError:
                if not announced:
                    self.note(f"the control panel's port {self.panel_port} is taken (another Bumperline window?); "
                              "trying again every few seconds")
                    announced = True
                self.quit_evt.wait(5)

    def _open_when_ready(self):
        for _ in range(100):
            if self.httpd or self.quit_evt.is_set():
                break
            time.sleep(0.1)
        if self.httpd:
            make_shortcuts(self.data_dir)
            open_app_window(f"http://127.0.0.1:{self.panel_port}/")


# ------------------------------------------------------------------------------------------------ process plumbing
_JOB = None


def windows_kill_job():
    """A Windows "job object" that kills everything in it when this process ends, however it ends (Task Scheduler
    "End", Task Manager, closing the window). The server and its ffmpeg processes are put in it, so they never outlive
    the launcher. (Python's own launcher lets them slip out of its job, which is why they used to keep running.)"""
    if os.name != "nt":
        return None
    try:
        import ctypes
        from ctypes import wintypes

        class BASIC(ctypes.Structure):
            _fields_ = [("PerProcessUserTimeLimit", ctypes.c_int64), ("PerJobUserTimeLimit", ctypes.c_int64),
                        ("LimitFlags", wintypes.DWORD), ("MinimumWorkingSetSize", ctypes.c_size_t),
                        ("MaximumWorkingSetSize", ctypes.c_size_t), ("ActiveProcessLimit", wintypes.DWORD),
                        ("Affinity", ctypes.c_size_t), ("PriorityClass", wintypes.DWORD), ("SchedulingClass", wintypes.DWORD)]

        class IOC(ctypes.Structure):
            _fields_ = [(n, ctypes.c_uint64) for n in ("ReadOps", "WriteOps", "OtherOps", "ReadBytes", "WriteBytes", "OtherBytes")]

        class EXTENDED(ctypes.Structure):
            _fields_ = [("Basic", BASIC), ("Io", IOC), ("ProcessMemoryLimit", ctypes.c_size_t),
                        ("JobMemoryLimit", ctypes.c_size_t), ("PeakProcessMemoryUsed", ctypes.c_size_t),
                        ("PeakJobMemoryUsed", ctypes.c_size_t)]

        k32 = ctypes.WinDLL("kernel32", use_last_error=True)
        k32.CreateJobObjectW.restype = wintypes.HANDLE
        k32.CreateJobObjectW.argtypes = [ctypes.c_void_p, wintypes.LPCWSTR]
        k32.SetInformationJobObject.argtypes = [wintypes.HANDLE, ctypes.c_int, ctypes.c_void_p, wintypes.DWORD]
        k32.AssignProcessToJobObject.argtypes = [wintypes.HANDLE, wintypes.HANDLE]
        job = k32.CreateJobObjectW(None, None)
        if not job:
            return None
        info = EXTENDED()
        info.Basic.LimitFlags = 0x2000          # JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE
        if not k32.SetInformationJobObject(job, 9, ctypes.byref(info), ctypes.sizeof(info)):   # ExtendedLimitInformation
            return None
        return (k32, job)
    except Exception:
        return None


def _job_add(proc):
    """Windows: the server (and its ffmpegs) die with the launcher, however it ends."""
    global _JOB
    if os.name != "nt":
        return
    try:
        if _JOB is None:
            _JOB = windows_kill_job() or False
        if _JOB:
            _JOB[0].AssignProcessToJobObject(_JOB[1], int(proc._handle))
    except Exception:
        pass


def _die_with_parent():
    try:
        import ctypes
        import signal
        ctypes.CDLL("libc.so.6", use_errno=True).prctl(1, signal.SIGTERM)
    except Exception:
        pass


def main(args, child_args):
    """Run the launcher. args: the parsed command line (port, data, open, panel_port)."""
    data_dir = Path(args.data)
    data_dir.mkdir(parents=True, exist_ok=True)
    prefs = load_prefs(data_dir)
    port = args.port or int(prefs.get("port") or 8420)
    panel_port = args.panel_port or int(os.environ.get("BUMPERLINE_PANEL_PORT") or 0) or port + 1
    if getattr(args, "make_shortcuts", False):        # start.bat: make the shortcut it then opens through Explorer
        return 0 if make_shortcuts(data_dir, local_only=False) else 1
    # the control-panel window (shortcut, start.bat) is the GUI: never tied to a console, even if one is around
    interactive = not args.open and bool(sys.stdout) and hasattr(sys.stdout, "isatty") and sys.stdout.isatty()
    if args.open and os.name == "nt" and not os.environ.get("BTV_DETACHED") and not other_panel(panel_port):
        argv = [a for a in sys.argv[1:]]
        if detach(argv):
            return 0
    if args.open or interactive:
        other = other_panel(panel_port)
        if other:                                   # already running: show that one instead of starting another
            url = f"http://127.0.0.1:{panel_port}/"
            if args.open:
                open_app_window(url)
            if sys.stdout:
                print(f"Bumperline is already running (control panel: {url}, admin page: http://localhost:{other.get('port')}/).")
            return 0
    sup = Supervisor(child_args, data_dir, port, panel_port, interactive, args.open)
    sup.note(f"launcher {__version__} started ({'control panel window' if args.open else 'console' if interactive else 'in the background'}"
             f"{', detached' if os.environ.get('BTV_DETACHED') else ''}; pid {os.getpid()})")
    import signal

    def stop(signum, _frame):
        sup.quit_reason = f"signal {signal.Signals(signum).name}"
        sup.quit_evt.set()
    if hasattr(signal, "SIGTERM"):
        signal.signal(signal.SIGTERM, stop)
    if os.name == "nt":
        # a console closing (CTRL_CLOSE / Ctrl+Break) only stops a launcher someone runs in that console
        for name in ("SIGBREAK", "SIGINT"):
            if hasattr(signal, name):
                signal.signal(getattr(signal, name), stop if interactive else signal.SIG_IGN)
    return sup.run()
