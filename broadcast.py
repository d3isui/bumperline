#!/usr/bin/env python3
"""Bumperline - 24/7 cable-style TV channels from folders of videos, YouTube, Jellyfin, Emby and Plex.

    python broadcast.py                 # serve on port 8420, data in ./data, control panel on 127.0.0.1:8421
    python broadcast.py --open          # ... and open the control panel in its own window
    python broadcast.py --port 9000 --data D:\\Broadcast\\data

Started normally, this runs the launcher (jfbroadcast/launcher.py), which runs the server as a child process, keeps it
running and serves the control panel. The child (BTV_CHILD=1) is the server itself.
"""
import argparse
import logging
import logging.handlers
import os
import platform
import signal
import sys
import threading
import time
import traceback

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)

STARTUP_FAILED, PORT_BUSY, RESTART_CODE = 4, 5, 3


def parse_args():
    ap = argparse.ArgumentParser(description="Bumperline")
    env = lambda name, dflt: os.environ.get("BUMPERLINE_" + name) or os.environ.get("JFB_" + name) or dflt   # noqa: E731
    ap.add_argument("--host", default=env("HOST", "0.0.0.0"))
    ap.add_argument("--port", type=int, default=int(env("PORT", 0)) or None, help="the server's port (8420)")
    ap.add_argument("--data", default=env("DATA", os.path.join(HERE, "data")))
    ap.add_argument("--debug", action="store_true")
    ap.add_argument("--open", action="store_true", help="open the control panel in its own window")
    ap.add_argument("--panel-port", type=int, default=None, help="the control panel's port (the server's + 1)")
    ap.add_argument("--no-supervise", action="store_true", help="run the server directly, without the launcher")
    ap.add_argument("--make-shortcuts", action="store_true", help=argparse.SUPPRESS)      # (start.bat)
    return ap.parse_args()


def startup_failed(data_dir, what, detail=""):
    """The server can't start: say so where the launcher, the control panel and the diagnostic report look."""
    text = f"{time.strftime('%Y-%m-%d %H:%M:%S')} {what}\n{detail}".rstrip() + "\n"
    try:
        os.makedirs(os.path.join(data_dir, "logs"), exist_ok=True)
        with open(os.path.join(data_dir, "logs", "startup-error.log"), "w", encoding="utf-8") as f:
            f.write(text)
    except OSError:
        pass
    if sys.stdout:
        print(f"ERROR: {what}" + (f"\n{detail}" if detail else ""), flush=True)
    logging.getLogger("main").error("%s %s", what, detail)
    sys.exit(STARTUP_FAILED)


def setup_logging(data_dir, debug):
    handlers = [logging.StreamHandler(sys.stdout)] if sys.stdout else []     # pythonw: no console
    try:
        handlers.append(logging.handlers.RotatingFileHandler(os.path.join(data_dir, "broadcast.log"), maxBytes=5 << 20,
                                                             backupCount=5, encoding="utf-8"))
    except OSError:
        pass
    logging.basicConfig(level=logging.DEBUG if debug else logging.INFO,
                        format="%(asctime)s %(levelname)-7s %(name)s: %(message)s", handlers=handlers)
    crash = logging.getLogger("crash")

    def excepthook(kind, value, tb):
        if issubclass(kind, KeyboardInterrupt):
            return sys.__excepthook__(kind, value, tb)
        crash.critical("unexpected error: %s", "".join(traceback.format_exception(kind, value, tb)).rstrip())
    sys.excepthook = excepthook

    def thread_hook(a):
        if a.exc_type is SystemExit:
            return
        crash.error("unexpected error in %s: %s", a.thread.name if a.thread else "a thread",
                    "".join(traceback.format_exception(a.exc_type, a.exc_value, a.exc_traceback)).rstrip())
    threading.excepthook = thread_hook


def log_environment(app, args):
    """Everything worth knowing when someone asks for help, once at the top of each start."""
    from jfbroadcast import BRAND, __version__
    from jfbroadcast import diagnostics
    log = logging.getLogger("main")
    log.info("=" * 72)
    log.info("%s %s starting", BRAND, __version__)
    log.info("system: %s · Python %s (%s) · account %s%s%s", platform.platform(), sys.version.split()[0], sys.executable,
             diagnostics.account(), " (admin)" if diagnostics.is_admin() else "", " · Docker" if diagnostics.is_docker() else "")
    log.info("folders: app %s · data %s · time zone %s", HERE, os.path.abspath(args.data), time.strftime("%Z (UTC%z)"))
    try:
        from jfbroadcast import tuner
        log.info("hardware: %s, %s threads, %s GB memory · graphics: %s", tuner.cpu_name(), os.cpu_count(), tuner.ram_gb(),
                 ", ".join(g["name"] for g in tuner.gpus()) or "none found")
    except Exception as e:
        log.info("hardware: couldn't be read (%s)", e)
    st = app.store.settings
    log.info("settings: encoder %s (%s), %s @ %s fps · sources: %s · %d channels", st.get("video_encoder"),
             st.get("encoder_preset"), st.get("resolution"), st.get("framerate"),
             ", ".join(app.media.configured()) or "none (YouTube only, or not set up yet)", len(app.store.channels()))


def control_thread(shutdown):
    """Under the launcher: "stop" on stdin (or the launcher going away) shuts the server down cleanly.
    The launcher's pipe is kept to ourselves: standard input becomes "nothing" for everything this server starts
    (ffmpeg, yt-dlp, the TV app build...), so a program that stops to read input gets an end instead of waiting
    on a pipe that never closes (that hung the TV app build), and none of them can read the launcher's words."""
    try:
        ctrl = os.fdopen(os.dup(0), "r", encoding="utf-8", errors="replace")   # (a dup isn't inherited by children)
        null = os.open(os.devnull, os.O_RDONLY)
        os.dup2(null, 0)
        os.close(null)
        if os.name == "nt":       # (the C runtime only updates the process's standard handle in console programs)
            import ctypes
            import msvcrt
            ctypes.windll.kernel32.SetStdHandle(-10, msvcrt.get_osfhandle(0))      # STD_INPUT_HANDLE
        sys.stdin = open(os.devnull, "r")
    except OSError:
        ctrl = sys.stdin

    def run():
        try:
            for line in ctrl:
                if line.strip() == "stop":
                    break
        except Exception:
            pass
        shutdown()
    threading.Thread(target=run, daemon=True, name="launcher-control").start()


def main(args):
    os.makedirs(args.data, exist_ok=True)
    setup_logging(args.data, args.debug)
    log = logging.getLogger("main")
    if sys.version_info < (3, 8):
        startup_failed(args.data, f"Bumperline needs Python 3.10 or newer; this is {sys.version.split()[0]}.",
                       "Install Python 3.12 from python.org, then run start.bat / start.sh again.")
    try:
        import PIL  # noqa: F401
    except ImportError:
        startup_failed(args.data, "A required Python package (Pillow) isn't installed.",
                       "Run start.bat / start.sh again, or click Install them in the control panel.")
    try:
        from jfbroadcast.app import App
        from jfbroadcast.server import serve
        from jfbroadcast import backup
    except Exception:
        startup_failed(args.data, "Bumperline's files couldn't be loaded (an update may have been interrupted).",
                       traceback.format_exc())
    port = args.port or 8420
    try:
        backup.apply_pending(args.data)       # a restore chosen in the admin page: swap the files in before loading
    except Exception:
        log.exception("restoring the backup failed")
    try:
        from jfbroadcast import updater
        updater.apply_pending(args.data)      # files an update couldn't replace while they were in use (Windows)
    except Exception:
        log.exception("finishing the update failed")
    try:
        app = App(args.data, port)
    except Exception:
        startup_failed(args.data, "Bumperline couldn't load its settings and channels.", traceback.format_exc() +
                       "\nIf config.json is damaged, restore a backup from the data/backups folder.")
    app.bind_host = args.host
    try:
        log_environment(app, args)
    except Exception:
        log.exception("couldn't describe this computer")
    httpd = None
    for attempt in range(20):      # after a restart the old process may still hold the port for a moment
        try:
            httpd = serve(app, args.host, port)
            break
        except OSError as e:
            if attempt == 0:
                log.info("port %d busy (%s); waiting for it", port, e)
            time.sleep(0.5)
    if httpd is None:
        log.error("port %d is used by another program (or another copy of Bumperline). Close it, or choose another "
                  "port in the control panel (or start with --port).", port)
        sys.exit(PORT_BUSY)
    app.start_maintenance()
    ff = app.ffmpeg_info()
    log.info("ffmpeg: %s (%s)", ff["path"], ff["version"] or "NOT FOUND - " + ("downloading it now" if ff["install"].get("running")
                                                                          else ff["how"]))
    base = app.default_base()
    log.info("Admin page:   %s/", base)
    log.info("Watch in browser: %s/tv", base)
    log.info("M3U tuner:    %s/iptv/channels.m3u", base)
    log.info("XMLTV guide:  %s/iptv/xmltv.xml", base)
    try:
        os.remove(os.path.join(args.data, "logs", "startup-error.log"))      # started fine: the old failure is history
    except OSError:
        pass

    done = threading.Event()

    def shutdown(*_):
        if done.is_set():
            return
        done.set()
        log.info("restarting" if app.restart_requested else "shutting down")
        app.stop_evt.set()
        try:
            app.hls.stop_all()
        except Exception:
            pass
        try:
            app.ai.stop_runner()                # (the language model, if the AI writer had one loaded)
        except Exception:
            pass
        app.sessions.stop_all()
        app.cast.shutdown()
        threading.Thread(target=httpd.shutdown, daemon=True).start()

    app.shutdown_hook = shutdown
    signal.signal(signal.SIGINT, shutdown)
    if hasattr(signal, "SIGTERM"):
        signal.signal(signal.SIGTERM, shutdown)
    if hasattr(signal, "SIGBREAK"):
        signal.signal(signal.SIGBREAK, shutdown)
    if os.environ.get("BTV_CONTROL"):
        control_thread(shutdown)
    try:
        httpd.serve_forever(poll_interval=0.5)
    finally:
        httpd.server_close()
    if app.restart_requested:
        sys.exit(RESTART_CODE)


if __name__ == "__main__":
    a = parse_args()
    if os.environ.get("BTV_CHILD") or a.no_supervise:
        main(a)
    else:
        from jfbroadcast import launcher
        passthrough = ["--data", a.data, "--host", a.host] + (["--debug"] if a.debug else [])
        sys.exit(launcher.main(a, passthrough))
