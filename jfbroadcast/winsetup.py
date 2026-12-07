"""One-click versions of the Windows setup scripts (start with Windows, open the firewall) and a few other things
the control panel and the admin page offer as buttons. Standard library only.

The scripts need administrator rights. When Bumperline already has them (the startup task runs as SYSTEM) they run
straight away; otherwise Windows shows its "Do you want to allow this app to make changes?" prompt and the script runs
in its own window, which says what it did and waits for Enter.
"""
import os
import subprocess
import sys
import threading
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SCRIPTS = ROOT / "scripts"
NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0)
installing = {"running": False, "output": "", "ok": None}


def powershell():
    sysroot = os.environ.get("SystemRoot", r"C:\Windows")
    p = Path(sysroot) / "System32" / "WindowsPowerShell" / "v1.0" / "powershell.exe"
    return str(p) if p.is_file() else "powershell.exe"


def is_admin():
    try:
        import ctypes
        return bool(ctypes.windll.shell32.IsUserAnAdmin())
    except Exception:
        return False


def run_script(name, args=(), port=None):
    """Run scripts\\<name> as administrator. Returns (ok, message)."""
    if os.name != "nt":
        return False, "That's only for Windows."
    script = SCRIPTS / name
    if not script.is_file():
        return False, f"{script} is missing; download Bumperline again."
    args = list(args) + (["-Port", str(int(port))] if port else [])
    if is_admin():
        r = subprocess.run([powershell(), "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", str(script)] + args,
                           capture_output=True, text=True, timeout=300, creationflags=NO_WINDOW, cwd=str(ROOT),
                           encoding="utf-8", errors="replace")
        out = ((r.stdout or "") + (r.stderr or "")).strip()
        return r.returncode == 0, out[-1500:] or "Done."
    import ctypes
    params = " ".join(['-NoProfile', '-ExecutionPolicy', 'Bypass', '-File', f'"{script}"'] +
                      [f'"{a}"' if " " in a else a for a in args] + ["-Pause"])
    rc = ctypes.windll.shell32.ShellExecuteW(None, "runas", powershell(), params, str(ROOT), 1)
    if rc <= 32:
        return False, ("Windows didn't give permission (the prompt was declined or couldn't be shown). Try again and "
                       "click Yes, or run the script yourself as administrator: " + str(script))
    return True, ("Windows asked for permission. Click Yes, and a window shows what's happening; press Enter in it "
                  "when it says it's done.")


def startup_task_state():
    """"" (not installed) or the task's status ("Running", "Ready", ...)."""
    if os.name != "nt":
        return ""
    try:
        r = subprocess.run(["schtasks", "/query", "/tn", "Bumperline", "/fo", "csv", "/nh"], capture_output=True,
                           text=True, timeout=15, creationflags=NO_WINDOW)
        if r.returncode != 0:
            return ""
        parts = [p.strip('"') for p in (r.stdout.strip().splitlines() or [""])[-1].split('","')]
        return parts[-1].strip('"') if parts else "Ready"
    except Exception:
        return ""


def install_packages():
    """pip install -r requirements.txt into the Python that's running this, in the background."""
    if installing["running"]:
        return False

    def run():
        installing.update(running=True, output="Installing…", ok=None)
        cmd = [sys.executable, "-m", "pip", "install", "--disable-pip-version-check", "-r", str(ROOT / "requirements.txt")]
        if sys.executable.lower().endswith("pythonw.exe"):
            cmd[0] = sys.executable[:-5] + ".exe"           # pythonw has no console to give pip
        try:
            r = subprocess.run(cmd, capture_output=True, text=True, timeout=1800, creationflags=NO_WINDOW,
                               encoding="utf-8", errors="replace")
            ok = r.returncode == 0
            out = ((r.stdout or "") + (r.stderr or "")).strip()
            if ok:
                try:
                    (ROOT / ".venv" / "requirements.installed").write_bytes((ROOT / "requirements.txt").read_bytes())
                except OSError:
                    pass
            installing.update(ok=ok, output=("Installed. Restart Bumperline to use them." if ok else
                                             "Some couldn't be installed:\n" + out[-1500:]))
        except Exception as e:
            installing.update(ok=False, output=f"pip couldn't run: {e}")
        finally:
            installing["running"] = False
    threading.Thread(target=run, daemon=True, name="pip-install").start()
    return True


def open_folder(path):
    try:
        if os.name == "nt":
            os.startfile(str(path))                       # noqa: S606 (a folder in Explorer)
        elif sys.platform == "darwin":
            subprocess.Popen(["open", str(path)])
        else:
            subprocess.Popen(["xdg-open", str(path)])
        return True
    except Exception:
        return False
