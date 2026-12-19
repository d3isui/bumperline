"""HTTP server: admin API + UI, the TV web player, live streams, M3U/XMLTV and HDHomeRun endpoints."""
import base64
import gzip
import hashlib
import hmac
import io
import json
import logging
import mimetypes
import os
import queue
import re
import sys
import random
import subprocess
import threading
import time
import urllib.parse
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

from . import __version__, branding, epg, fontlib, themes, ytrelay
from .config import NO_WINDOW, SCHEDULE_KEYS
from .graphics import default_logo, normalize_logo, program_label
from .jellyfin import Jellyfin, JellyfinError

log = logging.getLogger("http")
WEB = Path(__file__).resolve().parent.parent / "web"
MASK = "••••••••"
mimetypes.add_type("application/javascript", ".js")
mimetypes.add_type("text/css", ".css")
mimetypes.add_type("application/manifest+json", ".webmanifest")


def entry_json(e):
    if not e:
        return None
    title, sub = program_label(e.get("i")) if e["k"] == "program" or e["k"] == "filler" else (
        "No programming" if e.get("msg") == "nocontent" else "Station Break", "")
    it = e.get("i") or {}
    return {"start": e["s"], "end": e["s"] + e["d"], "kind": e["k"], "title": title, "subtitle": sub,
            "overview": it.get("overview", ""), "image": f"/img/{it['image_id']}.jpg" if it.get("image_id") else None,
            "type": it.get("type"), "rating": it.get("rating", ""), "year": it.get("year"), "slot": e.get("slot")}


_SHRUNK = {}


def shrink_png(data, size):
    """A small copy of a PNG for places that show it small (?s=128): the browser then doesn't decode an 800-pixel
    logo and scale it down every time that part of the page is drawn, which is what made long lists scroll badly."""
    try:
        px = max(16, min(512, int(size)))
    except (TypeError, ValueError):
        return data
    key = (hashlib.md5(data).hexdigest(), px)
    if key not in _SHRUNK:
        from io import BytesIO
        from PIL import Image
        try:
            im = Image.open(BytesIO(data))
            if max(im.size) <= px:
                return data
            im = im.convert("RGBA")
            im.thumbnail((px, px), Image.LANCZOS)
            out = BytesIO()
            im.save(out, "PNG", optimize=True)
        except Exception:
            return data
        if len(_SHRUNK) > 400:
            _SHRUNK.clear()
        _SHRUNK[key] = out.getvalue()
    return _SHRUNK[key]


def ch_uses_youtube(ch):
    srcs = list(ch.get("sources") or []) + [x for b in ch.get("blocks") or [] for g in b.get("segments") or []
                                            for x in g.get("sources") or []]
    return any((src or {}).get("type") == "youtube" for src in srcs)


def clean_folders(folders, old):
    """(the folder settings tidied up, or None + what's wrong). A masked password keeps the saved one."""
    from . import localfiles
    import secrets
    was = {f.get("id"): f for f in old if isinstance(f, dict)}
    out, seen = [], set()
    for n, f in enumerate(folders if isinstance(folders, list) else []):
        if not isinstance(f, dict):
            continue
        path = str(f.get("path") or "").strip()
        if not path:
            continue
        name = str(f.get("name") or "").strip()[:80]
        bad = localfiles.check_path(path)
        if bad:
            return None, f"Folder {name or n + 1}: {bad}"
        fid = str(f.get("id") or "")
        if not re.fullmatch(r"[a-z0-9]{4,16}", fid) or fid in seen:
            fid = secrets.token_hex(4)
        seen.add(fid)
        pw = f.get("password") or ""
        if pw == MASK:
            pw = (was.get(fid) or {}).get("password") or ""
        if not name:
            name = re.split(r"[\\/]", path.rstrip("\\/"))[-1] or path
        out.append({"id": fid, "name": name, "path": path,
                    "kind": f.get("kind") if f.get("kind") in localfiles.KINDS else "auto",
                    "username": str(f.get("username") or "").strip()[:120], "password": str(pw)[:200]})
    return out, None


_folder_threads = {}


def start_folder_scan(app, fid, force=False):
    """Read a folder in the background (Settings → Folders shows how it's going)."""
    if "files" not in app.media.configured():
        return
    cli = app.media.client("files")
    if not any(f["id"] == fid for f in cli.folders):
        return
    t = _folder_threads.get(fid)
    if t and t.is_alive():
        return

    def run():
        try:
            cli.scan(fid, force=force, walk=True)
        except Exception as e:
            log.warning("reading folder %s failed: %s", fid, e)
    cli.status[fid] = dict(cli.status.get(fid) or {}, state="queued")
    _folder_threads[fid] = threading.Thread(target=run, daemon=True, name=f"folder-{fid}")
    _folder_threads[fid].start()


def folder_status(app):
    out = []
    cli = app.media.client("files") if "files" in app.media.configured() else None
    for f in app.store.settings.get("folders") or []:
        st = dict((cli.status.get(f["id"]) if cli else None) or {})
        if not st and cli:
            try:                                          # read before (this run or the last): what's known
                data = cli._load(f["id"])
            except Exception:
                data = None
            if data is not None:
                its = cli._items.get(f["id"], [])
                st = {"state": "known", "items": len(its),
                      "shows": len({i["series_id"] for i in its if i["type"] == "Episode"}),
                      "episodes": sum(1 for i in its if i["type"] == "Episode"),
                      "movies": sum(1 for i in its if i["type"] == "Movie"),
                      "other": sum(1 for i in its if i["type"] not in ("Episode", "Movie")),
                      "hours": round(sum(i["duration"] for i in its) / 3600, 1),
                      "minutes": round(sum(i["duration"] for i in its) / 60)}
        out.append({"id": f["id"], "name": f.get("name"), "path": f.get("path"), **st})
    return {"folders": out}


class _BlockLookup:
    """What a schedule file's validation asks the media servers (blocks.build)."""

    def __init__(self, app):
        self.app = app

    def find_source(self, server, kind, name):
        return self.app.media.source_client({"server": server}).list_sources(kind, name)

    def items(self, sources):
        from . import youtube
        out = []
        for src in sources:
            if src.get("type") == "youtube":
                out += youtube.list_source(src["id"], youtube.source_limit(src))[1]
            else:
                out += [it for it, _ in self.app.media.resolve(src, ["Movie", "Episode", "MusicVideo", "Video", "Trailer"])]
        return out

    def servers(self):
        return self.app.media.configured()


# What a request may carry. The body is read into memory before anything looks at it, so a viewer (who needs no
# password) can't be allowed to send much: a profile picture is the biggest thing a TV page sends.
BODY_VIEWER = 256 * 1024
BODY_PICTURE = 16 * 1024 * 1024
BODY_ADMIN = 1024 * 1024 * 1024 + 4096          # a backup (backup.MAX_UPLOAD)
# Wrong admin passwords: after this many different ones from an address, that address waits.
PW_FAILS, PW_WINDOW, PW_COOLDOWN = 10, 300, 60
# Channel settings that say where things are on this computer or the media server: for the admin page only.
CHANNEL_PRIVATE = ("sources", "exclude", "filler_sources", "slots", "blocks", "regular_block", "music_path", "pool",
                   "error", "session", "balance")
IMAGE_HEIGHTS = (120, 180, 240, 360, 480, 720, 1080)
# Text that's sent smaller (gzip) to anything that says it can read it: the pages' scripts, styles and translations
# shrink to about a quarter, which is most of what a page load sends. (Not pictures, video or playlists.)
GZIP_TYPES = ("text/", "application/json", "application/javascript", "application/xml", "application/manifest+json")
_GZ_FILES = {}          # (path, modified, size) -> the file, compressed once


class Handler(BaseHTTPRequestHandler):
    server_version = f"Bumperline/{__version__}"
    protocol_version = "HTTP/1.1"
    app = None  # set by serve()
    timeout = 120       # a connection that sends nothing for two minutes is closed (browsers just open another);
                        # without it each idle or half-open connection held a thread for good
    _pw_fails, _pw_lock = {}, threading.Lock()      # address -> {"times": [...], "last": hash, "until": time}
    _clog = {}                                      # address -> [minute, lines] (the TV page's error reports)

    def log_message(self, fmt, *args):
        log.debug("%s %s", self.address_string(), fmt % args)

    # ------------------------------------------------------------------ helpers
    @property
    def base(self):
        pub = self.app.public_url()
        if pub:
            return pub
        host = self.headers.get("Host")
        return f"http://{host}" if host else self.app.default_base()

    def send(self, code, body=b"", ctype="application/json", headers=None, etag=None, gz_key=None):
        """etag: True (made from the body) or a string: a browser that already has this copy is told so (304) instead
        of being sent it again. gz_key: a name for a file's compressed copy, so it's compressed once."""
        if isinstance(body, str):
            body = body.encode("utf-8")
        headers = dict(headers or {})
        if etag and code == 200:
            tag = 'W/"%s"' % (hashlib.md5(body).hexdigest()[:20] if etag is True else etag)
            have = [t.strip().removeprefix("W/") for t in (self.headers.get("If-None-Match") or "").split(",")]
            if tag[2:] in have:
                self.send_response(304)
                self.send_header("ETag", tag)
                self.send_header("Cache-Control", headers.get("Cache-Control", "no-cache"))
                self.end_headers()
                return
            headers["ETag"] = tag
        if (code == 200 and len(body) >= 1400 and ctype.startswith(GZIP_TYPES) and "Content-Encoding" not in headers
                and "gzip" in (self.headers.get("Accept-Encoding") or "").lower()):
            if gz_key is not None:
                small = _GZ_FILES.get(gz_key)
                if small is None:
                    if len(_GZ_FILES) > 200:
                        _GZ_FILES.clear()
                    small = _GZ_FILES[gz_key] = gzip.compress(body, 6, mtime=0)
            else:
                small = gzip.compress(body, 3, mtime=0)
            body = small
            headers["Content-Encoding"] = "gzip"
        if ctype.startswith(GZIP_TYPES):
            headers["Vary"] = "Accept-Encoding"
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(body)))
        if "Cache-Control" not in headers:
            self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        for k, v in headers.items():
            self.send_header(k, v)
        self.end_headers()
        if self.command != "HEAD":
            if len(body) > 1 << 20:      # a big download (a backup, the TV app) to a slow link gets the time it needs
                try:
                    self.connection.settimeout(self.timeout + len(body) / 32768)
                    self.wfile.write(body)
                finally:
                    try:
                        self.connection.settimeout(self.timeout)
                    except OSError:
                        pass
            else:
                self.wfile.write(body)

    def json(self, obj, code=200):
        self.send(code, json.dumps(obj, default=str))

    def error(self, code, msg):
        self.json({"error": msg}, code)

    def body(self):
        # cached, and always read before any reply: an unread body would corrupt the next request on a kept-alive
        # connection (e.g. a refused save followed by the unlock request)
        if not hasattr(self, "_body"):
            n = self.body_length()
            self._body = self.rfile.read(n) if n > 0 else b""
        return self._body

    def body_length(self):
        """Content-Length as a number; -1 when it isn't one."""
        try:
            n = int(self.headers.get("Content-Length") or 0)
        except ValueError:
            return -1
        return n if n >= 0 else -1

    def body_json(self):
        raw = self.body()
        return json.loads(raw) if raw else {}

    def given_password(self):
        """The admin password this request carries (None when it carries none)."""
        h = self.headers.get("Authorization", "")
        if not h.startswith("Basic "):
            return None
        try:
            return base64.b64decode(h[6:]).decode("utf-8", "replace").partition(":")[2]
        except Exception:
            return ""

    def is_admin(self):
        """Does this request carry the admin password (or is none set)? Sends nothing."""
        pw = self.app.store.settings.get("admin_password") or ""
        if not pw:
            return True
        given = self.given_password()
        return given is not None and hmac.compare_digest(given.encode("utf-8"), pw.encode("utf-8"))

    def client_key(self):
        """Who's asking, for counting wrong passwords: the address, or the one a proxy on this computer passes on."""
        ip = self.client_address[0]
        fwd = (self.headers.get("X-Forwarded-For") or "").split(",")[-1].strip()
        return fwd[:60] if fwd and self.app.is_local_client(ip) else ip

    def authorized(self):
        pw = self.app.store.settings.get("admin_password") or ""
        if not pw:
            return True
        key, now = self.client_key(), time.time()
        with self._pw_lock:
            f = self._pw_fails.get(key)
            if f and f.get("until", 0) > now:
                wait = int(f["until"] - now) + 1
                self.send(429, f"Too many wrong passwords. Try again in {wait} seconds.", "text/plain",
                          {"Retry-After": str(wait)})
                return False
        given = self.given_password()
        if given is not None and hmac.compare_digest(given.encode("utf-8"), pw.encode("utf-8")):
            if f:
                with self._pw_lock:
                    self._pw_fails.pop(key, None)
            return True
        if given is not None:
            # a browser repeats the password it remembers on every request: only a different one is a new guess
            h = hashlib.sha256(given.encode("utf-8")).hexdigest()
            with self._pw_lock:
                if len(self._pw_fails) > 2000:
                    self._pw_fails.clear()
                f = self._pw_fails.setdefault(key, {"times": [], "last": ""})
                if f["last"] != h:
                    f["last"] = h
                    f["times"] = [t for t in f["times"] if now - t < PW_WINDOW] + [now]
                    if len(f["times"]) >= PW_FAILS:
                        f["until"], f["times"] = now + PW_COOLDOWN, []
                        log.warning("%d wrong admin passwords from %s: it waits %d s", PW_FAILS, key, PW_COOLDOWN)
        self.send(401, "Login required", "text/plain",
                  {"WWW-Authenticate": f'Basic realm="{branding.short().replace(chr(34), "")}"'})
        return False

    def same_site(self):
        """False when a browser says this request was made by a page of another website. Without this, any page
        open in a browser on the home network could quietly change settings (or, with no admin password, point the
        updater somewhere else). Programs that aren't browsers send no Origin and are unaffected."""
        origin = self.headers.get("Origin")
        if not origin or self.headers.get("Sec-Fetch-Site") == "same-origin":
            return True

        def host(v):
            v = (v or "").split(",")[0].strip()
            try:
                return (urllib.parse.urlsplit(v if "//" in v else "//" + v).hostname or "").lower()
            except ValueError:
                return ""
        mine = {host(self.headers.get("Host")), host(self.headers.get("X-Forwarded-Host")), host(self.app.public_url())}
        return bool(host(origin)) and host(origin) in mine - {""}

    def static(self, rel):
        p = (WEB / rel).resolve()
        if WEB not in p.parents and p != WEB or not p.is_file():
            return self.error(404, "not found")
        ctype = mimetypes.guess_type(str(p))[0] or "application/octet-stream"
        st = p.stat()
        # the browser asks each time (so an update shows at once) but only downloads a file that has changed
        self.send(200, p.read_bytes(), ctype + ("; charset=utf-8" if ctype.startswith("text") else ""),
                  {"Cache-Control": "no-cache"}, etag=f"{st.st_mtime_ns:x}-{st.st_size:x}",
                  gz_key=(str(p), st.st_mtime_ns, st.st_size))

    # ------------------------------------------------------------------ routing
    def do_HEAD(self):
        self.do_GET()

    def do_GET(self):
        self.__dict__.pop("_body", None)
        try:
            self.route("GET")
        except (BrokenPipeError, ConnectionResetError, ConnectionAbortedError):
            pass
        except Exception as e:
            log.exception("GET %s failed", self.path)
            try:
                self.error(500, str(e))
            except Exception:
                pass

    def do_OPTIONS(self):
        # other sites' pages (a Chromecast's player, a web player) may read the streams; nothing may be changed
        self.send_response(204)
        self.send_header("Access-Control-Allow-Origin", "*")
        self.send_header("Access-Control-Allow-Methods", "GET, HEAD, OPTIONS")
        self.send_header("Access-Control-Allow-Headers", "Range, Content-Type, X-Unlock, X-Profile")
        self.send_header("Content-Length", "0")
        self.end_headers()

    def do_POST(self):
        self._mut("POST")

    def do_PUT(self):
        self._mut("PUT")

    def do_DELETE(self):
        self._mut("DELETE")

    def unlock_token(self, qs=None):
        return self.headers.get("X-Unlock") or (qs or {}).get("unlock") or ""

    def locked_response(self, msg="This channel is locked"):
        self.json({"error": msg, "locked": True}, 403)

    def _mut(self, method):
        try:
            self.__dict__.pop("_body", None)    # one handler serves every request on a kept-alive connection
            open_paths = ("/api/cast/", "/api/lock/", "/api/tvprofiles/", "/api/tv/", "/api/client-log", "/lineup.post")
            viewer = self.path.startswith(open_paths)
            # how much may come with it: little from viewers and from anyone without the admin password
            n = self.body_length()
            limit = (BODY_PICTURE if self.path.startswith("/api/tvprofiles/me/avatar") else BODY_VIEWER) if viewer \
                else BODY_ADMIN if self.is_admin() else BODY_VIEWER
            if n < 0 or n > limit:
                self.close_connection = True         # (the body isn't read, so this connection can't be used again)
                self._body = b""
                return self.error(400 if n < 0 else 413, "That's too big to send here." if n > limit else "Bad request")
            self.body()
            if self.path.startswith("/lineup.post"):
                return self.json({})
            if self.path.startswith("/api/client-log"):
                return self.client_log()
            if not viewer:
                if not self.authorized():
                    return
                if not self.same_site():
                    log.warning("refused %s %s from %s: asked by a page of another site (%s)", method,
                                self.path.split("?")[0], self.client_address[0], str(self.headers.get("Origin"))[:80])
                    return self.error(403, "This was asked for by a page of another website, so it was refused. If you "
                                           "open Bumperline under another name (a reverse proxy), have the proxy pass "
                                           "the Host header on, or put that address in Settings → Station.")
                # with the channel lock on and no admin password, changing anything needs the lock code
                lk = self.app.lock
                if (lk.enabled and not self.app.store.settings.get("admin_password") and not lk.valid(self.unlock_token())
                        and not self.path.startswith(("/api/themes/preview", "/api/themes/derive", "/api/bumpers/render"))
                        and not (self.path.startswith("/api/channels/") and self.path.split("?")[0].endswith(("/preview.jpg", "/crt.jpg")))):
                    # previews change nothing
                    return self.locked_response("Enter the channel lock code to change settings")
            self.route(method)
        except (BrokenPipeError, ConnectionResetError, ConnectionAbortedError):
            # the browser went away before the answer (a page closed or reloaded mid-request): nothing went wrong
            log.debug("%s %s: the client left before the answer", method, self.path)
        except JellyfinError as e:
            self.error(502, str(e))
        except Exception as e:
            log.exception("%s %s failed", method, self.path)
            try:
                self.error(500, str(e))
            except OSError:
                pass

    def route(self, method):
        url = urllib.parse.urlparse(self.path)
        path, qs = url.path, {k: v[-1] for k, v in urllib.parse.parse_qs(url.query).items()}
        app = self.app
        if method == "GET":
            m = re.fullmatch(r"/ytrelay/([\w-]+)/([\w-]+)", path)
            if m:
                # the YouTube relay: only for this computer's own ffmpeg
                if not app.is_local_client(self.client_address[0]):
                    return self.error(403, "only for this server's own use")
                self.connection.settimeout(None)       # this computer's own ffmpeg reads at its own pace
                return ytrelay.serve(self, m.group(1), m.group(2), qs.get("ch", ""), app.channel_say(qs.get("ch", "")))
            if path in ("/", "/index.html"):
                return self.authorized() and self.page("index.html", frame=False)
            if path in ("/tv", "/tv/", "/watch", "/remote", "/remote/"):
                mode = "remote" if path.startswith("/remote") else "tv"
                return self.page("tv.html", mode)
            # branding: the artwork and icons follow Appearance -> Branding (the Bumperline files are the default)
            if path in ("/favicon.ico", "/favicon.png", "/favicon.svg"):
                return self.brand_file("favicon")
            m = re.fullmatch(r"/(?:static/)?brand/(wordmark|mark)\.png", path)
            if m:
                return self.brand_file(m.group(1), small=qs.get("s"))
            m = re.fullmatch(r"/static/icon-(192|512)\.png", path)
            if m:
                return self.brand_file("icon", int(m.group(1)))
            m = re.fullmatch(r"/static/(tv|remote)\.webmanifest", path)
            if m:
                return self.manifest(m.group(1))
            if path == "/api/brand/tvapp-kit.zip":
                return self.send(200, branding.tvapp_kit(), "application/zip",
                                 {"Content-Disposition": 'attachment; filename="tv-app-branding.zip"', "Cache-Control": "no-cache"})
            if path.startswith("/static/"):
                return self.static(path[len("/static/"):])
            if path in ("/app", "/app/"):
                return self.send(200, self.app_page(), "text/html; charset=utf-8", {"Cache-Control": "no-cache"})
            if path in ("/app/Bumperline.apk", "/Bumperline.apk", "/app.apk"):
                apk = WEB / "app" / "Bumperline.apk"
                if not apk.is_file():
                    return self.error(404, "The TV app hasn't been built yet - see /app")
                return self.send(200, apk.read_bytes(), "application/vnd.android.package-archive",
                                 {"Content-Disposition": 'attachment; filename="Bumperline.apk"', "Cache-Control": "no-cache"})
            if path == "/api/tvapp/latest":     # the TV app asks whether this server has a newer APK for it
                return self.json(app.updater.tvapp_latest())
            if path == "/api/tvapp/hello":      # how the TV app finds this server on the network
                # "compat" lets TV apps installed before the rename (which look for their old id) still find it
                return self.json({"app": "bumperline", "compat": "barnes-tv", "name": branding.name(),
                                  "version": __version__, "tv": "/tv?app=1"})
            if path == "/theme.css":
                T = themes.get(qs.get("theme") or app.store.settings.get("theme"))
                css = themes.css(T, qs.get("font") or app.store.settings.get("ui_font"))
                if not branding.recolor():      # full-colour logos: never tint or darken them
                    css += "\n.brandart { filter: none !important; }\n"
                return self.send(200, css, "text/css; charset=utf-8", {"Cache-Control": "no-cache"}, etag=True)
            m = re.fullmatch(r"/fonts/custom/([^/\\]+\.(?:ttf|otf|TTF|OTF))", path)
            if m:
                f = (app.store.data_dir / "fonts" / urllib.parse.unquote(m.group(1)))
                if f.is_file() and f.parent == app.store.data_dir / "fonts":
                    return self.send(200, f.read_bytes(), "font/ttf", {"Cache-Control": "max-age=3600"})
                return self.error(404, "not found")
            m = re.fullmatch(r"/fonts/([A-Za-z0-9_.-]+\.ttf)", path)
            if m:
                f = WEB / "fonts" / m.group(1)
                if f.is_file():
                    return self.send(200, f.read_bytes(), "font/ttf", {"Cache-Control": "max-age=604800"})
                return self.error(404, "not found")
            if path in ("/iptv/channels.m3u", "/channels.m3u", "/playlist.m3u", "/iptv.m3u"):
                return self.send(200, epg.m3u(app, self.base), "audio/x-mpegurl; charset=utf-8")
            if path in ("/iptv/xmltv.xml", "/xmltv.xml", "/epg.xml"):
                return self.send(200, epg.xmltv(app, self.base), "application/xml; charset=utf-8")
            if path == "/discover.json":
                return self.json(epg.hdhr_discover(app, self.base))
            if path == "/lineup.json":
                return self.json(epg.hdhr_lineup(app, self.base))
            if path == "/lineup_status.json":
                return self.json({"ScanInProgress": 0, "ScanPossible": 1, "Source": "Cable", "SourceList": ["Cable"]})
            if path == "/device.xml":
                return self.send(200, epg.hdhr_device_xml(app, self.base), "application/xml")
            m = re.fullmatch(r"/stream/([^/]+?)(?:\.ts)?", path)
            if m:
                return self.stream(m.group(1), qs)
            m = re.fullmatch(r"/hls/([^/]+)/([A-Za-z0-9_.-]+)", path)
            if m:
                return self.hls(m.group(1), m.group(2), qs)
            m = re.fullmatch(r"/avatars/a(\d+)\.svg", path)
            if m:
                from .profiles import avatar_svg
                return self.send(200, avatar_svg(int(m.group(1))), "image/svg+xml", {"Cache-Control": "max-age=86400"})
            m = re.fullmatch(r"/avatars/u/([a-f0-9]{12})\.png", path)
            if m:
                data = app.profiles.picture(m.group(1))
                return self.send(200, data, "image/png", {"Cache-Control": "max-age=86400"}) if data else self.error(404, "no picture")
            m = re.fullmatch(r"/logos/([^/]+?)\.png", path)
            if m:
                return self.logo(m.group(1), bool(qs.get("v")), qs.get("s"))
            m = re.fullmatch(r"/img/([0-9a-fA-F-]+|(?:emby|plex|files):[A-Za-z0-9_-]{1,64}|yt-[A-Za-z0-9_-]{11})\.jpg", path)
            if m:
                try:
                    h = int(qs.get("h", 360))
                except ValueError:
                    h = 360
                return self.image(m.group(1), h)
        if path.startswith("/api/"):
            return self.api(method, path[5:], qs)
        self.error(404, "not found")

    # ------------------------------------------------------------------ streaming
    def stream(self, key, qs=None):
        ch = self.app.store.channel(key)
        if not ch or not ch.get("enabled", True):
            return self.error(404, "no such channel")
        if not self.app.lock.allowed(ch, self.unlock_token(qs), (qs or {}).get("k")):
            return self.locked_response()
        prof = self.viewer_profile(qs)
        if prof is False:
            return
        if not self.app.profiles.can_watch(prof, ch):
            return self.json({"error": "This channel isn't on your profile", "hidden": True}, 403)
        if self.command == "HEAD":
            self.send_response(200)
            self.send_header("Content-Type", "video/mp2t")
            self.end_headers()
            return
        vid = (qs or {}).get("live") or ""
        if vid:                                   # a viewer switched to a YouTube live stream (live alert)
            if not self.app.ytlive.allowed(vid):
                return self.error(404, "That live stream isn't on any more")
            session = self.app.sessions.get_live(ch, vid)
        else:
            session = self.app.sessions.get(ch)
        from .viewers import describe
        hosts = {d.get("host"): d.get("name") for d in self.app.sessions._cast_devices()}   # Google TVs by name
        who = describe(self.client_address[0], self.headers.get("User-Agent"), qs,
                       self.app.store.settings.get("jellyfin_url", ""), hosts)
        if prof:
            who["profile"] = prof["name"]
            who["label"] += f" · {prof['name']}"
        q = session.broadcast.subscribe(who=who)
        self.close_connection = True
        # a viewer that stops reading (TV switched off, Wi-Fi gone) is let go after 45 s instead of hanging on
        try:
            self.connection.settimeout(45)
        except OSError:
            pass
        try:
            self.send_response(200)
            self.send_header("Content-Type", "video/mp2t")
            self.send_header("Cache-Control", "no-cache")
            self.send_header("Connection", "close")
            self.send_header("Access-Control-Allow-Origin", "*")
            self.end_headers()
            log.info("viewer %s (%s) tuned to %s %s", self.client_address[0], who["label"], ch["number"], ch["name"])
            while True:
                try:
                    chunk = q.get(timeout=4)
                except queue.Empty:
                    # nothing to send (the channel is stalled or starting): notice a viewer that hung up meanwhile,
                    # instead of counting it until the next write fails
                    if not session.is_alive() or self._client_gone():
                        break
                    continue
                if chunk is None:
                    break
                self.wfile.write(chunk)
                q.who["bytes"] += len(chunk)
                q.who["last"] = time.time()
        except (BrokenPipeError, ConnectionResetError, ConnectionAbortedError, OSError):
            pass
        finally:
            session.broadcast.unsubscribe(q)
            log.info("viewer %s left %s", self.client_address[0], ch["name"])

    def _client_gone(self):
        """True when the other end has closed the connection (it's readable, and reading gives nothing)."""
        import select
        import socket as _socket
        try:
            r, _, _ = select.select([self.connection], [], [], 0)
            if not r:
                return False
            return self.connection.recv(1, _socket.MSG_PEEK) == b""
        except (OSError, ValueError):
            return True

    def client_log(self):
        """The browser TV page reports player errors here so they show up in broadcast.log."""
        try:
            d = self.body_json()
        except Exception:
            d = {}
        if not isinstance(d, dict):
            d = {}
        # anyone on the network can send these: one line each (no made-up log lines), and 40 a minute per address
        ip, minute = self.client_address[0], int(time.time() // 60)
        if len(self._clog) > 500:
            self._clog.clear()
        c = self._clog.setdefault(ip, [minute, 0])
        if c[0] != minute:
            c[0], c[1] = minute, 0
        c[1] += 1
        if c[1] <= 40:
            def one(v, n):
                return re.sub(r"[\x00-\x1f\x7f]+", " ", str(v))[:n]
            level = log.info if d.get("type") == "note" else log.warning
            level("%s (%s) on channel %s: %s", "TV app" if d.get("app") else "browser player", ip,
                  one(d.get("channel", "?"), 20), " | ".join(one(d.get(k, ""), 300) for k in ("type", "detail", "info") if d.get(k)))
        self.json({"ok": True})

    HLS_TYPES = {".m3u8": "application/vnd.apple.mpegurl", ".m4s": "video/mp4", ".mp4": "video/mp4",
                 ".ts": "video/mp2t"}

    def hls(self, key, name, qs=None):
        ch = self.app.store.channel(key)
        if not ch or not ch.get("enabled", True):
            return self.error(404, "no such channel")
        cors = {"Access-Control-Allow-Origin": "*", "Access-Control-Expose-Headers": "Content-Length"}
        qs = qs or {}
        lk = self.app.lock
        token, key = self.unlock_token(qs), qs.get("k")
        if not lk.allowed(ch, token, key):
            return self.send(403, json.dumps({"error": "This channel is locked", "locked": True}), "application/json", cors)
        # carry the credential on to the playlist / segment links (they're relative)
        cred = ("?k=" + urllib.parse.quote(key)) if lk.key_ok(key) else ("?unlock=" + urllib.parse.quote(token)) if token else ""
        ext = name[name.rfind("."):].lower() if "." in name else ""
        if ext not in self.HLS_TYPES:
            return self.error(404, "not found")
        self.app.hls.note(self.client_address[0], ch["id"], name)
        if name in ("index.m3u8", "master.m3u8"):
            self.app.hls.ensure(ch)
            from .hls import master_playlist
            sess = self.app.sessions.active.get(ch["id"])
            video = (sess.video if sess is not None and not sess.stop_evt.is_set() else None) or self.app.channel_video(ch)
            return self.send(200, master_playlist(self.app.store.settings, video).replace("live.m3u8", "live.m3u8" + cred),
                             self.HLS_TYPES[".m3u8"], dict(cors, **{"Cache-Control": "no-cache"}))
        if name == "live.m3u8":
            stream = self.app.hls.ensure(ch)
            deadline = time.time() + 25
            while not stream.ready() and time.time() < deadline and stream.alive:
                time.sleep(0.25)
            if not stream.ready():
                return self.send(503, "stream is starting, try again", "text/plain", cors)
        else:
            stream = self.app.hls.get(ch["id"])
            if not stream:
                return self.send(404, "no such segment", "text/plain", cors)
            stream.touch()
        p = stream.dir / name
        data = None
        for _ in range(8):   # the playlist is replaced atomically every couple of seconds; retry a brief clash
            try:
                data = p.read_bytes()
                break
            except FileNotFoundError:
                break
            except OSError:
                time.sleep(0.05)
        if data is None:
            return self.send(404, "no such segment", "text/plain", cors)
        if name == "live.m3u8":
            from .hls import hold_back
            text = hold_back(data.decode("utf-8", "replace"))
            if cred:
                text = "\n".join((l + cred) if l and not l.startswith("#") else
                                  l.replace('URI="init.mp4"', f'URI="init.mp4{cred}"') for l in text.splitlines()) + "\n"
            data = text.encode("utf-8")
        cache = "no-cache" if ext == ".m3u8" else "max-age=60"
        self.send(200, data, self.HLS_TYPES[ext], dict(cors, **{"Cache-Control": cache}))

    def cast_api(self, method, action):
        cm = self.app.cast
        if action == "devices" and method == "GET":
            return self.json({"available": cm.available, "error": cm.error, "devices": cm.devices(),
                              "base_url": cm.base_url()})
        data = self.body_json() if method == "POST" else {}
        dev = data.get("device") or ""
        try:
            if action == "play" and method == "POST":
                ch = self.app.store.channel(str(data.get("channel", "")))
                if not ch:
                    return self.error(404, "no such channel")
                if not self.app.lock.allowed(ch, self.unlock_token()):
                    return self.locked_response()
                prof = self.viewer_profile()
                if prof is False:
                    return
                if not self.app.profiles.can_watch(prof, ch):
                    return self.error(403, "This channel isn't on your profile")
                return self.json(cm.play(dev, ch))
            if action == "stop" and method == "POST":
                return self.json(cm.stop(dev))
            if action == "reload" and method == "POST":
                return self.json(cm.reload(dev))
            if action == "volume" and method == "POST":
                return self.json(cm.volume(dev, data.get("delta"), data.get("mute"), data.get("level")))
        except Exception as e:
            log.warning("cast %s failed: %s", action, e)
            return self.error(502, str(e))
        self.error(404, "unknown cast action")

    def logo_version(self, ch):
        """Changes only when the logo does (the address used to change every 30 s, so every channel's logo was
        fetched, and the generated ones drawn, again and again)."""
        p = self.app.store.data_dir / "logos" / f"{ch['id']}.png"
        if (ch.get("logo") or {}).get("file"):
            try:
                return str(int(p.stat().st_mtime))
            except OSError:
                pass
        return "g" + hashlib.md5(f"{ch.get('number')}|{ch.get('name')}".encode()).hexdigest()[:8]

    def logo(self, key, versioned=False, small=None):
        ch = self.app.store.channel(key)
        if not ch:
            return self.error(404, "no such channel")
        p = self.app.store.data_dir / "logos" / f"{ch['id']}.png"
        # an address with ?v= (logo_version) changes when the logo does, so it can be kept for a day
        cache = {"Cache-Control": "max-age=86400" if versioned else "max-age=60"}
        if (ch.get("logo") or {}).get("file") and p.exists():
            data = p.read_bytes()
            return self.send(200, shrink_png(data, small) if small else data, "image/png", cache)
        key = (ch["id"], self.logo_version(ch))
        memo = self.app.__dict__.setdefault("_default_logos", {})
        if key not in memo:
            if len(memo) > 300:
                memo.clear()
            memo[key] = default_logo(self.app.fonts(), ch)
        self.send(200, shrink_png(memo[key], small) if small else memo[key], "image/png", cache)

    def image(self, item_id, h):
        h = next((x for x in IMAGE_HEIGHTS if x >= h), IMAGE_HEIGHTS[-1])
        from .mediaservers import fs_name
        p = self.app.store.data_dir / "images" / f"{fs_name(item_id)}-{h}.jpg"
        if not p.exists():
            try:
                data = self.app.fetch_image(item_id, h)
                p.parent.mkdir(parents=True, exist_ok=True)
                p.write_bytes(data)
            except Exception:
                return self.error(404, "no image")
        self.send(200, p.read_bytes(), "image/jpeg", {"Cache-Control": "max-age=86400"})

    # ------------------------------------------------------------------ API
    def api(self, method, path, qs):
        app, store, sched = self.app, self.app.store, self.app.sched
        public_get = method == "GET" and (path in ("channels", "guide") or path.startswith("channels/")
                                          and path.endswith("/schedule"))
        if path.startswith("cast/"):
            return self.cast_api(method, path[5:])
        if path.startswith("lock/"):
            return self.lock_api(method, path[5:])
        if path.startswith("tvprofiles/"):
            return self.tvprofile_api(method, path[len("tvprofiles/"):])
        if path.startswith("tv/"):
            return self.tv_api(method, path[3:], qs)
        if not public_get and not self.authorized():
            return
        if path == "brand" and method == "GET":
            return self.json(branding.public())
        m = re.fullmatch(r"brand/(wordmark|mark|icon)", path)
        if m and method in ("POST", "DELETE"):
            try:
                if method == "POST":
                    branding.save_upload(m.group(1), self.body())
                else:
                    branding.remove(m.group(1))
            except Exception as e:
                return self.error(400, f"That doesn't look like an image ({e})")
            app.brand_changed()
            return self.json(branding.public())
        if path == "brand/reset" and method == "POST":
            for k in branding.KINDS:
                branding.remove(k)
            store.update_settings({"station_name": "", "station_short": "", "brand_color": "", "brand_recolor": None})
            app.brand_changed()
            return self.json(branding.public())
        if path == "backup.zip" or path == "backups" or path.startswith("backups/"):
            return self.backup_api(method, path, qs)
        if path == "profiles" or path.startswith("profiles/"):
            return self.profile_admin_api(method, path[len("profiles"):].strip("/"))
        if path == "status" and method == "GET":
            st = store.settings
            return self.json({"version": __version__, "brand": branding.public(), "started": app.started, "ffmpeg": app.ffmpeg_info(), "fonts": app.font_paths(),
                              "base_url": self.base, "configured": app.media.any(), "servers": app.media.servers(),
                              "problems": getattr(app, "diag_last", None), "folders": len(app.media.folders()),
                              "sessions": app.sessions.status(), "time": time.time(),
                              "encoder": dict(zip(("using", "problem"), app.encoder_check()),
                                              wanted=st.get("video_encoder") or "libx264"),
                              "update": {"available": bool(app.updater.available()),
                                         "latest": (app.updater.available() or {}).get("version"),
                                         "busy": app.updater.busy}})
        m = re.fullmatch(r"commercials/([A-Za-z0-9_:-]+)/(rescan|mode|thumb\.jpg)", path)
        if m:
            return self.commercial_api(method, m.group(1), m.group(2), qs)
        if path == "update" and method == "GET":
            return self.json(app.updater.status())
        if path == "update/check" and method == "POST":
            return self.json(app.updater.check())
        if path == "update/install" and method == "POST":
            log.info("update requested from %s", self.client_address[0])
            return self.json(app.updater.install(background=True))
        if path == "update/rollback" and method == "POST":
            log.info("roll back requested from %s", self.client_address[0])
            res = app.updater.rollback()
            return self.json(res, 200 if res.get("ok") else 409)
        if path == "update/tvapp-tools" and method == "POST":
            return self.json(app.updater.get_tools())
        if path == "update/tvapp-key" and method == "POST":
            res = app.updater.make_key()
            return self.json(res, 200 if res.get("ok") else 409)
        if path == "update/tvapp-build" and method == "POST":
            res = app.updater.maybe_rebuild_tvapp(force=True)
            return self.json(res, 200 if res.get("ok") else 409)
        if path == "server/restart" and method == "POST":
            log.info("restart requested from %s", self.client_address[0])
            app.restart()
            return self.json({"ok": True, "started": app.started})
        if path == "themes" and method == "GET":
            from .graphics import CLOCK_FORMATS
            st = store.settings
            return self.json({"themes": themes.public_list(), "fonts": fontlib.public_list(),
                              "clock_formats": CLOCK_FORMATS, "current": st.get("theme"), "ui_font": st.get("ui_font"),
                              "fonts_folder": str(store.data_dir / "fonts")})
        if path == "themes/quick" and method == "GET":         # the builder's quick start: palettes and font pairings
            return self.json(themes.quick_options())
        if path == "themes/derive" and method == "POST":       # every colour, worked out from four
            q = self.body_json() or {}
            return self.json(themes.derive(q.get("bg"), q.get("main"), q.get("accent"), q.get("accent2")))
        m = re.fullmatch(r"themes/([a-z0-9_-]+)/(guide|slate|recap|weather)\.jpg", path)
        if m and method == "GET":
            return self.theme_preview(m.group(1), m.group(2), qs)
        m = re.fullmatch(r"themes/([a-z0-9_-]+)/spec", path)
        if m and method == "GET":       # a theme in the builder's format (built-in ones as a starting point, or with
            if m.group(1) in themes.CUSTOM:                # ?edit=1 to change the built-in one itself)
                return self.json(themes.CUSTOM[m.group(1)])
            return self.json(themes.builtin_spec(m.group(1), original=qs.get("original") == "1", edit=qs.get("edit") == "1"))
        if path == "themes/banner" and method == "POST":       # a picture for the guide's header (theme builder)
            if len(self.body()) > 40 * 1024 * 1024:
                return self.error(400, "Pick a picture smaller than 40 MB")
            try:
                return self.json(themes.save_banner(self.body()))
            except Exception as e:
                return self.error(400, f"That doesn't look like an image ({e})")
        m = re.fullmatch(r"themes/banner/([a-f0-9]{16}\.(?:jpg|png))", path)
        if m and method == "GET":
            f = themes.banner_path(m.group(1))
            if not f:
                return self.error(404, "no such picture")
            return self.send(200, f.read_bytes(), "image/png" if f.suffix == ".png" else "image/jpeg",
                             {"Cache-Control": "max-age=86400"})
        m = re.fullmatch(r"themes/([a-z0-9_-]+)/export", path)
        if m and method == "GET":       # a theme as a file to share or keep
            from . import themeshare
            try:
                doc = themeshare.export(m.group(1), __version__)
            except themeshare.ShareError as e:
                return self.error(404, str(e))
            return self.send(200, json.dumps(doc, indent=1), "application/json", {
                "Content-Disposition": f'attachment; filename="{themeshare.file_name(doc)}"', "Cache-Control": "no-store"})
        if path == "themes/import" and method == "POST":
            from . import themeshare
            try:
                if len(self.body()) > 24 * 1024 * 1024:
                    raise themeshare.ShareError("That isn't a Bumperline theme file.")
                spec = themeshare.import_theme(store, self.body())
            except themeshare.ShareError as e:
                return self.error(400, str(e))
            log.info("imported the theme %s from a file", spec["name"])
            return self.json(spec)
        m = re.fullmatch(r"themes/([a-z0-9_-]+)/(hide|show|reset)", path)
        if m and method == "POST":      # built-in themes: out of the lists / back in / back to how they came
            if m.group(1) not in themes.THEMES:
                return self.error(404, "not a built-in theme")
            if m.group(2) == "reset":
                store.reset_theme(m.group(1))
            else:
                store.hide_theme(m.group(1), m.group(2) == "hide")
            return self.json({"ok": True})
        m = re.fullmatch(r"themes/preview/(guide|slate|recap|weather)\.jpg", path)
        if m and method == "POST":      # live preview of an unsaved theme from the builder
            return self.theme_preview(None, m.group(1), qs, themes.normalize(self.body_json()))
        if path == "themes/preview.css" and method == "POST":
            T = themes.Theme(spec=themes.normalize(self.body_json()))
            return self.send(200, themes.css(T, store.settings.get("ui_font")), "text/css; charset=utf-8")
        if path == "themes/custom" and method == "POST":
            spec = store.save_theme(self.body_json())
            if self.body_json().get("use"):
                store.update_settings({"theme": spec["id"]})
            return self.json(spec)
        m = re.fullmatch(r"themes/custom/([a-z0-9_-]+)", path)
        if m and method == "DELETE":
            store.delete_theme(m.group(1))
            return self.json({"ok": True})
        if path == "defaults" and method == "GET":       # what an untouched setting is (the admin's simple view)
            from .config import BUMPER_STYLE_DEFAULT, CHANNEL_DEFAULT, DEFAULT_SETTINGS
            # (plus what the channel editor saves for settings that are only defaulted where they're read)
            chd = {**CHANNEL_DEFAULT, "guide_listing": "auto", "guide_block_title": "", "guide_block_minutes": 30,
                   "subtitles": {**CHANNEL_DEFAULT["subtitles"], "youtube": "auto"}}
            return self.json({"settings": {k: v for k, v in DEFAULT_SETTINGS.items() if "key" not in k and "password" not in k
                                           and "token" not in k}, "channel": chd, "bumper_style": BUMPER_STYLE_DEFAULT})
        if path == "settings":
            if method == "GET":
                st = store.settings
                for k in ("jellyfin_api_key", "emby_api_key", "plex_token"):
                    if st.get(k):
                        st[k] = MASK
                if st.get("admin_password"):
                    st["admin_password"] = MASK
                if st.get("map_api_key"):
                    st["map_api_key"] = MASK
                for f in st.get("folders") or []:
                    if f.get("password"):
                        f["password"] = MASK
                st["lock_has_code"] = bool(st.pop("lock_code_hash", ""))
                for k in ("lock_salt", "tuner_key"):
                    st.pop(k, None)
                return self.json(st)
            patch = self.body_json()
            for k in ("jellyfin_api_key", "emby_api_key", "plex_token", "admin_password", "map_api_key"):
                if patch.get(k) == MASK:
                    patch.pop(k)
            for k in ("lock_code_hash", "lock_salt", "tuner_key", "lock_has_code"):
                patch.pop(k, None)
            new_code = str(patch.pop("lock_new_code", "") or "").strip()
            if new_code:
                try:
                    app.lock.set_code(new_code)
                except ValueError as e:
                    return self.error(400, str(e))
            if patch.get("lock_enabled") and not store.settings.get("lock_code_hash"):
                return self.error(400, "Choose a lock code before turning the channel lock on")
            if "folders" in patch:
                cleaned, bad = clean_folders(patch["folders"], store.settings.get("folders") or [])
                if bad:
                    return self.error(400, bad)
                patch["folders"] = cleaned
            if "youtube_cache_dir" in patch:
                from . import youtube
                patch["youtube_cache_dir"] = str(patch["youtube_cache_dir"] or "").strip()
                bad = youtube.check_folder(patch["youtube_cache_dir"])
                if bad:
                    return self.error(400, "YouTube download folder: " + bad)
                was = store.settings.get("youtube_cache_dir") or ""
                if patch["youtube_cache_dir"] != was:      # the old folder's downloads aren't needed any more
                    threading.Timer(2, youtube.sweep_folder, args=(was or None,)).start()
            old = store.settings
            store.update_settings(patch)
            if any(old.get(k) != store.settings.get(k) for k in ("station_name", "station_short", "brand_color", "brand_recolor")):
                app.brand_changed()
            if old.get("map_api_key") != store.settings.get("map_api_key"):
                app.weather.reset_radar()
            if bool(old.get("ai_enabled")) != bool(store.settings.get("ai_enabled")):
                self._reschedule_bumper_channels()               # (AI bumpers with a line range change length)
            if old.get("folders") != store.settings.get("folders"):     # read new or changed folders right away
                was = {f["id"]: f for f in old.get("folders") or []}
                now = {f["id"] for f in store.settings.get("folders") or []}
                for fid in set(was) - now:                     # a removed folder's cache isn't needed any more
                    (store.data_dir / "cache" / "folders" / f"{fid}.json").unlink(missing_ok=True)
                for f in store.settings.get("folders") or []:
                    o = was.get(f["id"]) or {}
                    if any(o.get(k) != f.get(k) for k in ("path", "kind", "username", "password")):
                        start_folder_scan(app, f["id"])
            if any(old.get(k) != store.settings.get(k) for k in ("resolution", "framerate", "video_encoder", "auto_resolution_max",
                                                                  "encoder_preset", "video_bitrate_kbps", "hw_decode")):
                app.sessions.stop_all()  # encoder changes need a fresh stream
            return self.json({"ok": True})
        if path == "settings/encoders" and method == "GET":
            from . import hwenc
            return self.json({"nodes": hwenc.render_nodes(), "platform": sys.platform})
        if path == "settings/tune":           # "Tune for this computer": hardware, encoder speed tests, a recommendation
            from . import tuner
            if method == "POST":
                body = self.body_json() or {}
                started = tuner.start(app, body.get("channels") or 2, body.get("fps"))
                return self.json(dict(tuner.status(), started=started))
            return self.json(tuner.status())
        if path == "settings/encoders" and method == "POST":         # try every encoder this computer might have
            from . import hwenc
            return self.json({"results": hwenc.find_working(app.ffmpeg_path(), store.settings),
                              "nodes": hwenc.render_nodes()})
        if path == "settings/test" and method == "POST":         # test a media server with what's typed in (not saved yet)
            from .mediaservers import Emby, Plex
            data = self.body_json()
            st = store.settings
            kind = data.get("server") or "jellyfin"
            secret = "plex_token" if kind == "plex" else f"{kind}_api_key"
            key = data.get(secret) or ""
            if not key or key == MASK:
                key = st.get(secret)
            url = data.get(f"{kind}_url") or st.get(f"{kind}_url")
            if kind == "plex":
                cli = Plex(url, key, timeout=15)
            else:
                cli = (Emby if kind == "emby" else Jellyfin)(url, key, data.get(f"{kind}_user_id") or "", timeout=15)
            return self.json(dict(cli.test(), ok=True, kind=kind))
        if path.startswith("diag/"):
            return self.diag_api(method, path[5:], qs)
        if path == "files/browse" and method == "GET":         # folder picker: folders on this computer
            from . import localfiles
            return self.json(localfiles.browse(qs.get("path", "")))
        if path == "files/status" and method == "GET":
            return self.json(folder_status(app))
        if path == "files/scan" and method == "POST":
            body = self.body_json() or {}
            start_folder_scan(app, str(body.get("id") or ""), force=bool(body.get("force")))
            return self.json(folder_status(app))
        if path in ("jellyfin/sources", "media/sources"):
            return self.json(app.media.source_client({"server": qs.get("server") or "jellyfin"})
                             .list_sources(qs.get("type", "library"), qs.get("q", "")))
        if path == "media/servers":
            return self.json(app.media.servers())
        if path.startswith("youtube/"):
            return self.youtube_api(method, path[len("youtube/"):], qs)
        if path in ("jellyfin/episodes", "media/episodes"):     # what a source holds, in order (marathon "start with")
            from .scheduler import _ep_label, sort_key
            its = [it for it, _ in app.media.resolve({"type": qs.get("type", "series"), "id": qs.get("id", ""),
                                                      "name": qs.get("name") or "", "server": qs.get("server") or "jellyfin"},
                                                     ["Movie", "Episode", "MusicVideo", "Video"])]
            its = [i for i in its if i["duration"] >= 5 and i["location"] != "Virtual"]
            if qs.get("type") != "playlist":
                its.sort(key=sort_key)
            return self.json([{"id": i["id"], "label": (f"{_ep_label(i)} · {i.get('episode_title') or i['title']}"
                                                         if i["type"] == "Episode" else i["title"]),
                               "minutes": round(i["duration"] / 60)} for i in its[:3000]])
        if path == "guide":
            hours = min(12.0, float(qs.get("hours", 3)))
            now = time.time()
            t0 = float(qs.get("start") or now - ((now + time.localtime(now).tm_gmtoff) % 1800))
            out = []
            for ch in store.channels():
                if not ch.get("enabled", True):
                    continue
                entries = epg.guide_entries(app, ch, t0, t0 + hours * 3600, wait=False)
                if entries is None:              # hidden from the guide
                    continue
                out.append({"id": ch["id"], "number": ch["number"], "name": ch["name"], "type": ch["type"],
                            "locked": app.lock.is_locked(ch),
                            "logo": f"/logos/{ch['id']}.png", "entries": [entry_json(e) for e in entries]})
            return self.json({"start": t0, "end": t0 + hours * 3600, "now": now, "channels": out})
        if path == "bumpers" or path.startswith("bumpers/"):
            return self.bumper_api(method, path[len("bumpers"):].strip("/"), qs)
        if path == "ai" or path.startswith("ai/"):
            return self.ai_api(method, path[len("ai"):].strip("/"), qs)
        if path == "channels":
            if method == "GET":
                prof = self.viewer_profile(qs)
                if prof is False:
                    return
                running = app.sessions.status()
                out = [self.channel_summary(c, status=running) for c in store.channels() if app.profiles.can_watch(prof, c)]
                if not self.is_admin():          # a viewer (an admin password is set and this isn't the admin)
                    out = [self.viewer_summary(c) for c in out]
                return self.json(out)
            if method == "POST":
                ch = store.add_channel(self.body_json())
                return self.json(self.channel_summary(ch, deep=False))
        if path in ("channel-import", "channel-import/inspect") and method == "POST":
            from . import channelshare
            try:
                doc = channelshare.parse(self.body())
                if path.endswith("/inspect"):
                    return self.json(channelshare.inspect(app, doc))
                num = qs.get("number")
                try:
                    num = float(num) if num else None
                    num = int(num) if num is not None and num == int(num) else num
                except ValueError:
                    num = None
                ch = channelshare.import_channel(app, doc, youtube_only=qs.get("youtube_only") == "1", number=num)
            except channelshare.ShareError as e:
                return self.error(400, str(e))
            log.info("imported channel %s %s from a file", ch["number"], ch["name"])
            sched.rebuild_async(ch["id"])
            return self.json(self.channel_summary(ch, deep=False))
        m = re.fullmatch(r"channels/([^/]+)(?:/(.+))?", path)
        if m:
            return self.channel_api(method, m.group(1), m.group(2) or "", qs)
        self.error(404, "unknown endpoint")

    # ------------------------------------------------------------------ profiles
    def profile_token(self, qs=None):
        return self.headers.get("X-Profile") or (qs or {}).get("profile") or ""

    def viewer_profile(self, qs=None):
        """The profile the TV page is signed in as: None (no profiles / not sent) or the profile. False means a
        profile sign-in was sent but has gone (profile deleted or signed out): a 401 has been sent."""
        token = self.profile_token(qs)
        pr = self.app.profiles
        if not token or not pr.enabled:
            return None
        p = pr.resolve(token)
        if not p:
            self.json({"error": "Signed out of the profile", "profile_expired": True}, 401)
            return False
        return p

    def tvprofile_api(self, method, action):
        """The TV page's side: pick a profile, sign in, add one, change your own."""
        from .profiles import ProfileError
        pr, ip = self.app.profiles, self.client_address[0]
        try:
            if action == "list" and method == "GET":
                return self.json(pr.tv_info())
            if not pr.enabled:
                return self.error(403, "Profiles are turned off")
            token = self.profile_token()
            if action == "login" and method == "POST":
                d = self.body_json()
                tok, p = pr.login(str(d.get("id", "")), str(d.get("code") or ""), ip)
                return self.json({"token": tok, "profile": dict(pr.mine(p), exit_locked=pr.exit_locked(p))})
            if action == "create" and method == "POST":
                d = self.body_json()
                p = pr.create({k: d[k] for k in ("name", "avatar", "kind", "lock", "code") if k in d}, admin=False, ip=ip)
                tok, p = pr.login(p["id"], str(d.get("code") or ""), ip)
                return self.json({"token": tok, "profile": dict(pr.mine(p), exit_locked=pr.exit_locked(p))})
            if action == "logout" and method == "POST":
                pr.logout(token, str(self.body_json().get("code") or ""), ip)
                return self.json({"ok": True})
            p = pr.resolve(token)
            if not p:
                return self.json({"error": "Signed out of the profile", "profile_expired": True}, 401)
            if action == "me" and method == "GET":
                return self.json(dict(pr.mine(p), exit_locked=pr.exit_locked(p)))
            if action == "me" and method == "PUT":
                d = self.body_json()
                p = pr.update(p["id"], {k: d[k] for k in ("name", "avatar", "hidden", "lock", "code") if k in d},
                              admin=False, current=str(d.get("current") or ""), ip=ip, token=token)
                return self.json(dict(pr.mine(p), exit_locked=pr.exit_locked(p)))
            if action == "me/avatar" and method == "POST":
                ref = pr.save_picture(self.body())
                p = pr.update(p["id"], {"avatar": ref}, admin=False, ip=ip, token=token)
                return self.json(dict(pr.mine(p), exit_locked=pr.exit_locked(p)))
            if action == "me" and method == "DELETE":
                pr.delete(p["id"], admin=False, current=str(self.body_json().get("current") or ""), ip=ip)
                return self.json({"ok": True})
        except ProfileError as e:
            return self.json({"error": str(e)}, e.status)
        return self.error(404, "unknown profile action")

    def tv_api(self, method, rest, qs):
        """What viewers can do from the TV page / TV app / phone remote: skip (within the allowance set in Settings)
        and pick subtitles for what's on. Not the admin's skip, which never counts."""
        from .tvremote import SkipRefused
        app = self.app
        prof = self.viewer_profile(qs)
        if prof is False:
            return
        if rest == "remote" and method == "GET":
            return self.json({"skip": app.skips.status(prof), "nerds": bool(app.store.settings.get("stats_for_nerds"))})
        m = re.fullmatch(r"(skip|subtitles|subload|audio|stats|live)/([^/]+)", rest)
        if not m:
            return self.error(404, "unknown action")
        ch = app.store.channel(m.group(2))
        if not ch or not ch.get("enabled", True):
            return self.error(404, "no such channel")
        if not app.lock.allowed(ch, self.unlock_token(qs)):
            return self.locked_response()
        if not app.profiles.can_watch(prof, ch):
            return self.error(403, "This channel isn't on your profile")
        if m.group(1) == "stats" and method == "GET":
            return self.tv_stats(ch)
        if m.group(1) == "live" and method == "GET":         # YouTube live alerts (ytlive.py)
            on, every, dismiss = app.ytlive.settings()
            live = app.ytlive.for_channel(ch["id"]) if on else None
            action, remind = app.ytlive.after_timeout()
            return self.json({"enabled": on, "dismiss_seconds": dismiss, "check_minutes": round(every / 60, 1),
                              "after_timeout": action, "remind_minutes": remind, "live": live, "now": time.time()})
        if ch.get("type") == "pictures" and m.group(1) == "skip" and method == "POST":
            def do():                          # new pictures now, and the next song
                s = app.sessions.active.get(ch["id"])
                if s and hasattr(s, "skip"):
                    s.skip()
                return "pictures"
            try:
                skipped, status = app.skips.use(prof, do)
            except SkipRefused as e:
                return self.json({"error": str(e), "skip": app.skips.status(prof)}, e.status)
            return self.json({"skipped": skipped, "skip": status})
        if ch.get("type") in epg.SPECIAL:
            return self.error(400, "There's nothing to skip on this channel." if m.group(1) == "skip"
                              else "This channel has no subtitles.")
        if m.group(1) == "skip" and method == "POST":
            def do():
                label = app.sched.skip(ch)
                if label is not None:
                    app.sessions.reload(ch["id"])
                return label
            try:
                skipped, status = app.skips.use(prof, do)
            except SkipRefused as e:
                return self.json({"error": str(e), "skip": app.skips.status(prof)}, e.status)
            log.info("%s skipped %s on %s%s", self.client_address[0], skipped, ch["name"], f" ({prof['name']})" if prof else "")
            return self.json({"skipped": skipped, "skip": status})
        if m.group(1) == "subtitles" and method in ("GET", "POST"):
            return self.tv_subtitles(method, ch)
        if m.group(1) == "audio" and method in ("GET", "POST"):
            return self.tv_audio(method, ch)
        if m.group(1) == "subload" and method == "GET":      # (polled: are the subtitles of what's on still coming?)
            from .streamer import ChannelSession
            sess = self.app.sessions.active.get(ch["id"])
            ok = isinstance(sess, ChannelSession)
            return self.json({"state": sess.subtitle_status() if ok else "", "sync": sess.sync_status() if ok else None})
        return self.error(404, "unknown action")

    def tv_stats(self, ch):
        """Stats for Nerds (only when turned on in Settings): how the channel is being made and sent right now."""
        app = self.app
        if not app.store.settings.get("stats_for_nerds"):
            return self.error(403, "Stats for Nerds is turned off (Settings → Stats for Nerds)")
        sess = app.sessions.active.get(ch["id"])
        if sess is None or not hasattr(sess, "nerd_stats"):
            return self.json({"running": False, "channel": {"name": ch.get("name"), "number": ch.get("number")}})
        try:
            out = sess.nerd_stats()
        except Exception as e:          # never let a stats box take anything down
            log.exception("stats for %s failed", ch.get("name"))
            return self.error(500, str(e))
        out["running"] = True
        out["viewer_count"] = len(out.get("viewers") or [])
        return self.json(out)

    def tv_subtitles(self, method, ch):
        from .streamer import ChannelSession, show_key
        from . import youtube
        app = self.app
        t0 = time.time()
        _, e = app.sched.entry_at(ch, time.time())
        if e and e["k"] != "program":       # in a break: the show it belongs to (or the next one)
            e = app.sched.next_program(ch, e["s"] + e["d"]) or e
        if not e or not e.get("i") or e["k"] != "program":
            return self.error(400, "Subtitles can be picked while a show is on.")
        item = e["i"]
        sess = app.sessions.active.get(ch["id"])
        if not isinstance(sess, ChannelSession):
            if method == "POST":
                return self.error(400, "Tune to the channel first.")
            sess = ChannelSession(app, ch)
        if method == "GET":
            sess.details.pop(item["id"], None)        # look the tracks up fresh
        info = sess._item_info(item)
        if method == "POST":
            body = self.body_json()
            try:
                if body.get("autosync"):
                    sess.auto_sync(item)
                    log.info("%s asked to match the subtitles of %s on %s to the dialogue", self.client_address[0],
                             item.get("title"), ch["name"])
                elif "delay" in body:
                    sess.set_subtitle_delay(item, body.get("delay") or 0)
                    log.info("%s moved the subtitles of %s on %s by %+g s", self.client_address[0], item.get("title"),
                             ch["name"], sess.subtitle_delay(item))
                else:
                    sess.set_subtitle_override(item, str(body.get("id") or "auto"))
                    log.info("%s picked subtitles %s for %s on %s", self.client_address[0],
                             (sess.sub_override or {}).get("id", "auto"), item.get("title"), ch["name"])
            except (ValueError, TypeError) as err:
                return self.error(400, str(err))
        ov = getattr(sess, "sub_override", None)
        ov = ov if ov and ov["show"] == show_key(item) else None
        # (peek: say what's used without fetching or waiting for it: a track can take the media server minutes)
        auto_sub, auto_why = sess.subtitle_choice(item, sess.with_audio_choice(item, info, "program"), "program",
                                                  use_override=False, peek=True)
        if time.time() - t0 > 5:
            log.warning("the TV menu's subtitles for %s on %s took %.0f s", item.get("title"), ch["name"], time.time() - t0)
        return self.json({"title": item.get("title"), "options": sess.subtitle_options(item, info),
                          "current": ov["id"] if ov else "auto", "auto": auto_why, "auto_on": bool(auto_sub),
                          "delay": sess.subtitle_delay(item), "stretched": bool(app.timing(show_key(item), "subscale")),
                          "syncing": (getattr(sess, "sync_state", None) or {}).get("state") == "working"
                          and sess.sync_state.get("id") == item["id"],
                          "youtube": youtube.is_youtube(item), "shared": len(sess.broadcast.who) > 1})

    def tv_audio(self, method, ch):
        """The audio tracks of the show that's on, and picking one (like subtitles: for this show, for everyone
        watching the channel, until it's changed or the channel stops)."""
        from .streamer import ChannelSession
        from . import youtube
        app = self.app
        t0 = time.time()
        _, e = app.sched.entry_at(ch, time.time())
        if e and e["k"] != "program":       # in a break: the show it belongs to (or the next one)
            e = app.sched.next_program(ch, e["s"] + e["d"]) or e
        if not e or not e.get("i") or e["k"] != "program":
            return self.error(400, "The audio track can be picked while a show is on.")
        item = e["i"]
        sess = app.sessions.active.get(ch["id"])
        if not isinstance(sess, ChannelSession):
            if method == "POST":
                return self.error(400, "Tune to the channel first.")
            sess = ChannelSession(app, ch)
        if method == "GET":
            sess.details.pop(item["id"], None)        # look the tracks up fresh
        info = sess._item_info(item)
        if method == "POST":
            body = self.body_json()
            try:
                if "delay" in body:
                    sess.set_audio_delay(item, body.get("delay") or 0)
                    log.info("%s moved the sound of %s on %s by %+g s", self.client_address[0], item.get("title"),
                             ch["name"], sess.audio_delay(item))
                else:
                    sess.set_audio_override(item, str(body.get("id") or "auto"))
                    log.info("%s picked audio %s for %s on %s", self.client_address[0],
                             (sess.audio_override or {}).get("lang") or (sess.audio_override or {}).get("n", "auto"),
                             item.get("title"), ch["name"])
            except (ValueError, TypeError) as err:
                return self.error(400, str(err))
        if time.time() - t0 > 5:
            log.warning("the TV menu's audio tracks for %s on %s took %.0f s", item.get("title"), ch["name"], time.time() - t0)
        picked = sess.audio_pick(item, info)
        opts = sess.audio_options(item, info)
        auto = next((o for o in opts if o["id"] == f"a:{info.get('audio_index')}"), None) if info.get("audio_index") is not None else None
        return self.json({"title": item.get("title"), "options": opts, "current": f"a:{picked['n']}" if picked else "auto",
                          "auto": auto["label"] if auto else "", "youtube": youtube.is_youtube(item),
                          "has_audio": bool(info.get("has_audio", True)), "delay": sess.audio_delay(item),
                          "shared": len(sess.broadcast.who) > 1})

    def backup_api(self, method, path, qs):
        from . import backup
        app = self.app
        data_dir = app.store.data_dir
        lk = app.lock
        if method == "GET" and (path == "backup.zip" or re.fullmatch(r"backups/[^/]+\.zip", path)):
            # a backup holds the Jellyfin key and the YouTube sign-in: same rule as changing settings
            if lk.enabled and not app.store.settings.get("admin_password") and not lk.valid(self.unlock_token(qs)):
                return self.locked_response("Enter the channel lock code to download a backup")
        try:
            if path == "backup.zip" and method == "GET":
                data, man = backup.create(data_dir, __version__, secrets=qs.get("secrets", "1") != "0")
                log.info("backup downloaded by %s", self.client_address[0])
                return self.send(200, data, "application/zip", {
                    "Content-Disposition": f'attachment; filename="{backup.file_name(man)}"', "Cache-Control": "no-store"})
            if path == "backups" and method == "GET":
                st = app.store.settings
                return self.json({"backups": backup.list_saved(data_dir), "folder": str(backup.backups_dir(data_dir)),
                                  "auto": st.get("backup_auto") or "off", "keep": st.get("backup_keep") or 7,
                                  "extra_folder": st.get("backup_folder") or "", "last_error": app.autobackup.last_error})
            if path == "backups/save" and method == "POST":
                name = backup.save(data_dir, __version__, kind="manual", secrets=self.body_json().get("secrets", True) is not False)
                return self.json({"name": name, "backups": backup.list_saved(data_dir)})
            if path == "backups/auto-now" and method == "POST":
                name = app.autobackup.run(force=True)
                if not name:
                    return self.error(500, app.autobackup.last_error or "The backup failed")
                return self.json({"name": name, "backups": backup.list_saved(data_dir)})
            if path == "backups/upload" and method == "POST":
                data = self.body()
                if len(data) > backup.MAX_UPLOAD:
                    return self.error(400, "That file is too big to be a backup.")
                man = backup.inspect(data)
                folder = backup.backups_dir(data_dir)
                folder.mkdir(parents=True, exist_ok=True)
                name = backup.file_name(dict(man, created=time.time()), "uploaded")
                (folder / name).write_bytes(data)
                return self.json({"name": name, "manifest": man})
            m = re.fullmatch(r"backups/([^/]+\.zip)(?:/(restore))?", path)
            if m:
                name, sub = m.group(1), m.group(2)
                p = backup.saved_path(data_dir, name)
                if not sub and method == "GET":
                    return self.send(200, p.read_bytes(), "application/zip",
                                     {"Content-Disposition": f'attachment; filename="{name}"', "Cache-Control": "no-store"})
                if not sub and method == "DELETE":
                    p.unlink()
                    return self.json({"backups": backup.list_saved(data_dir)})
                if sub == "restore" and method == "POST":
                    man, safety = backup.schedule_restore(data_dir, name, __version__)
                    log.info("restoring %s (asked by %s): restarting", name, self.client_address[0])
                    app.restart()
                    return self.json({"ok": True, "safety": safety, "manifest": man, "started": app.started})
        except backup.BackupError as e:
            return self.error(400, str(e))
        return self.error(404, "unknown backup action")

    def profile_admin_api(self, method, rest):
        from .profiles import ProfileError
        pr = self.app.profiles
        try:
            if rest == "" and method == "GET":
                return self.json(pr.admin_info())
            if rest == "settings" and method == "PUT":
                pr.update_settings(self.body_json())
                return self.json(pr.admin_info())
            if rest == "" and method == "POST":
                pr.create(self.body_json(), admin=True)
                return self.json(pr.admin_info())
            if rest == "gallery" and method == "POST":
                pr.save_picture(self.body(), gallery=True)
                return self.json(pr.admin_info())
            m = re.fullmatch(r"gallery/([a-f0-9]{12})", rest)
            if m and method == "DELETE":
                pr.remove_from_gallery(m.group(1))
                return self.json(pr.admin_info())
            m = re.fullmatch(r"([A-Za-z0-9]+)(?:/(avatar|signout))?", rest)
            if m:
                pid, sub = m.group(1), m.group(2)
                if not sub and method == "PUT":
                    pr.update(pid, self.body_json(), admin=True)
                    return self.json(pr.admin_info())
                if not sub and method == "DELETE":
                    pr.delete(pid, admin=True)
                    return self.json(pr.admin_info())
                if sub == "avatar" and method == "POST":
                    ref = pr.save_picture(self.body())
                    pr.update(pid, {"avatar": ref}, admin=True)
                    return self.json(pr.admin_info())
                if sub == "signout" and method == "POST":
                    pr.sign_out_everywhere(pid)
                    return self.json(pr.admin_info())
        except ProfileError as e:
            return self.json({"error": str(e)}, e.status)
        return self.error(404, "unknown profile action")

    def lock_api(self, method, action):
        lk = self.app.lock
        token = self.unlock_token()
        if action == "status" and method == "GET":
            return self.json({"enabled": lk.enabled, "unlocked": lk.valid(token), "until": lk.expiry(token),
                              "minutes": self.app.store.settings.get("lock_unlock_minutes")})
        if action == "unlock" and method == "POST":
            code = str(self.body_json().get("code", "")).strip()
            try:
                tok, until = lk.unlock(code, self.client_address[0])
            except PermissionError as e:
                return self.json({"error": str(e)}, 403)
            return self.json({"ok": True, "token": tok, "until": until})
        if action == "lock" and method == "POST":
            lk.relock(token)
            return self.json({"ok": True})
        self.error(404, "unknown lock action")

    SAMPLE_CTX = {"show": "Cosmic Diner", "episode": "The One With The Toaster", "next": "Midnight Mysteries"}
    SAMPLE_WEATHER = {"weather": "41° and light rain", "temp": "41°", "feels_like": "35°", "conditions": "light rain",
                      "high": "46°", "low": "33°", "rain_chance": "80%", "wind": "14 mph", "humidity": "88%",
                      "tomorrow": "partly cloudy", "tomorrow_high": "52°", "sunset": "4:31 PM", "sunrise": "6:58 AM",
                      "city": "Springfield", "weather_channel": "Weather Now", "weather_number": "11"}

    def bumper_api(self, method, rest, qs=None):
        store = self.app.store
        if not rest:
            if method == "GET":
                from .graphics import bumper_needs_weather
                return self.json([dict(b, duration=store.bumper_duration(b), weather=bumper_needs_weather(b))
                                  for b in store.bumpers()])
            if method == "POST":
                data = self.body_json()
                was = store.bumper(data["id"]) if data.get("id") else None
                b = store.save_bumper(data)
                plan = lambda x: ((x.get("ai") or {}).get("on"), (x.get("ai") or {}).get("lines"))   # noqa: E731
                if was is None or plan(was) != plan(b):       # (new, or its AI line range changes its length on air)
                    self._reschedule_bumper_channels()
                return self.json(dict(b, duration=store.bumper_duration(b)))
        if rest == "render" and method == "POST":
            data = self.body_json()
            b = store._norm_bumper(data.get("bumper") or {})
            n = max(0, min(int(data.get("card") or 0), len(b["cards"]) - 1))
            ch = store.channel(data.get("channel") or "") or {"name": "Toon TV", "number": 7}
            from .graphics import bumper_vars, render_bumper_card
            live = self.app.weather.bumper_info()[0]
            values = bumper_vars(dict(self.SAMPLE_CTX, next_start=time.time() + 300), ch,
                                 store.settings.get("station_name"), weather=dict(self.SAMPLE_WEATHER, **live))
            img = render_bumper_card(self.app.fonts(), 960, 540, b, b["cards"][n]["text"], values)
            import io as _io
            buf = _io.BytesIO()
            img.save(buf, "PNG")
            return self.send(200, buf.getvalue(), "image/png")
        if rest == "music_check" and method == "GET":    # is this music path usable on the server?
            from .streamer import AUDIO_EXT
            p = Path(((qs or {}).get("path") or "").strip().strip('"'))
            if not str(p) or str(p) == ".":
                return self.json({"kind": "none"})
            from . import loudness
            lv = {}
            if p.is_file() or p.is_dir():
                if store.settings.get("music_match_loudness", True):
                    loudness.prewarm([str(p)])          # start measuring right away
                done, total = loudness.status(str(p))
                lv = {"measured": done, "measurable": total}
            if p.is_file():
                return self.json({"kind": "file", "ok": p.suffix.lower() in AUDIO_EXT, "name": p.name, **lv})
            if p.is_dir():
                n = 0
                for f in p.rglob("*"):
                    if f.suffix.lower() in AUDIO_EXT:
                        n += 1
                        if n >= 5000:
                            break
                return self.json({"kind": "folder", "ok": n > 0, "files": n, **lv})
            return self.json({"kind": "missing", "ok": False})
        if rest == "packs" and method == "GET":
            from .graphics import bumper_needs_weather
            wx = self.app.weather.bumper_channel()
            values, tags = self.app.weather.bumper_info()
            return self.json({"missing": store.missing_pack_bumpers(), "weather_channel": bool(wx),
                              "weather_now": sorted(tags), "weather_values": values,
                              "weather_bumpers": sum(1 for b in store.bumpers() if bumper_needs_weather(b))})
        if rest == "restore" and method == "POST":
            n = store.restore_pack_bumpers()
            if n:
                self._reschedule_bumper_channels()
            return self.json({"restored": n})
        if method == "DELETE" and rest:
            store.delete_bumper(rest)
            self._reschedule_bumper_channels()
            return self.json({"ok": True})
        self.error(404, "unknown bumper endpoint")

    def ai_api(self, method, rest, qs=None):
        """The AI writer's admin page: setup, models, a test run, and the log of what it wrote."""
        from .ai import AiError
        ai, store = self.app.ai, self.app.store
        try:
            if not rest and method == "GET":
                return self.json(ai.status())
            if rest == "log" and method == "GET":
                return self.json(list(reversed(ai.log_entries()))[:120])
            if rest == "log" and method == "DELETE":
                ai.clear_log()
                return self.json({"ok": True})
            if rest == "install" and method == "POST":
                gpu = (self.body_json() or {}).get("gpu")
                if gpu is not None:
                    store.update_settings({"ai_gpu": bool(gpu)})
                return self.json({"started": ai.install_runner(gpu)})
            if rest == "models/download" and method == "POST":
                q = self.body_json() or {}
                return self.json({"name": ai.download_model(q.get("id"), q.get("url"))})
            if rest == "models/cancel" and method == "POST":
                ai.cancel_download()
                return self.json({"ok": True})
            if rest.startswith("models/") and method == "DELETE":
                ai.delete_model(urllib.parse.unquote(rest[len("models/"):]))
                return self.json({"ok": True})
            if rest == "server_models" and method == "POST":     # what another server offers (before it's saved)
                q = self.body_json() or {}
                key = q.get("key")
                return self.json({"models": ai.server_models(q.get("url"), store.settings.get("ai_server_key") if key in (None, "") else key)})
            if rest == "unload" and method == "POST":
                ai.stop_runner()
                return self.json({"ok": True})
            if rest == "write" and method == "POST":             # a test run: this bumper, now, on this channel
                q = self.body_json() or {}
                given = q.get("bumper")
                if isinstance(given, str):                        # (by id: one from the library)
                    given = next((x for x in store.bumpers() if x.get("id") == given), None)
                if isinstance(given, dict) and not given.get("id"):   # (not saved yet: still compared with its last tries)
                    given = dict(given, id="unsaved")
                b = store._norm_bumper(given if isinstance(given, dict) else {"id": "test", "name": "Test", "kind": "any", "ai": {"on": True},
                                                         "cards": [{"text": "you're watching television.", "seconds": 3},
                                                                   {"text": "good choice.", "seconds": 3}]})
                ch = store.channel(q.get("channel") or "") or next(
                    (c for c in store.channels() if c.get("type") not in ("guide", "weather", "pictures")), None)
                now = time.time()
                entry = {"s": now, "d": store.bumper_duration(b), "place": b["kind"], "ctx": dict(self.SAMPLE_CTX)}
                if ch:
                    try:
                        cur = next((e for e in reversed(self.app.sched.ensure(ch)) if e["k"] == "program" and e["s"] <= now), None)
                        nxt = self.app.sched.next_program(ch, now + 1)
                        if cur and (cur.get("i") or {}).get("title"):
                            entry["ctx"] = {"show": cur["i"]["title"], "episode": cur["i"].get("episode_title", ""),
                                            "next": ((nxt or {}).get("i") or {}).get("title", "")}
                    except Exception:
                        pass
                ch = ch or {"id": "", "name": "Toon TV", "number": 7}
                temp = q.get("temperature")
                rec = ai.write(b, ch, entry, now, temperature=float(temp) if temp not in (None, "") else None,
                               base_prompt=q.get("prompt") if "prompt" in q else None, purpose="test")
                return self.json(rec)
        except AiError as e:
            return self.error(400, str(e))
        self.error(404, "unknown AI endpoint")

    def _reschedule_bumper_channels(self):
        """New or deleted bumpers: re-plan the future (after the current show) of channels that use bumpers."""
        self.app.sched._bump_cache = None
        for ch in self.app.store.channels():
            if (ch.get("bumpers") or {}).get("enabled") and ch.get("type") not in epg.SPECIAL:
                try:
                    self.app.sched.reset(ch, keep_current=True)
                except Exception as e:
                    log.info("reschedule after bumper change failed for %s: %s", ch["name"], e)

    def diag_api(self, method, action, qs):
        """Help & diagnostics: setup checks, one-click fixes, the log, and the report to send for help."""
        from . import diagnostics, ffinstall, winsetup
        app = self.app
        if action == "checks" and method == "GET":
            return self.json({"checks": diagnostics.app_checks(app), "system": diagnostics.system_info(app.store.data_dir),
                              "ffmpeg": app.ffmpeg_info(), "packages": dict(winsetup.installing)})
        if action == "report" and method == "GET":
            checks = diagnostics.app_checks(app)
            name, data = diagnostics.build_report(app.store.data_dir, checks, app)
            log.info("diagnostic report made (%d KB)", len(data) // 1024)
            return self.send(200, data, "application/zip", {"Content-Disposition": f'attachment; filename="{name}"',
                                                            "Cache-Control": "no-store"})
        if action == "log" and method == "GET":
            n = max(20, min(int(qs.get("lines") or 400), 5000))
            return self.json({"lines": diagnostics.recent_log(app.store.data_dir, n, (qs.get("level") or "INFO").upper(),
                                                               app.store.settings)})
        if action == "fix" and method == "POST":
            act = (self.body_json() or {}).get("action")
            if act == "install_ffmpeg":
                started = ffinstall.start(app.store.data_dir, on_done=app.ffmpeg_installed)
                return self.json({"ok": True, "message": "Downloading ffmpeg (about 100 MB)…" if started else
                                  "ffmpeg is already being installed.", "ffmpeg": app.ffmpeg_info()})
            if act == "install_packages":
                winsetup.install_packages()
                return self.json({"ok": True, "message": "Installing the missing Python packages…"})
            if act == "update_youtube":
                from . import youtube
                youtube.update()
                return self.json({"ok": True, "message": "Updating YouTube support in the background…"})
            if act in ("firewall", "startup"):
                ok, msg = winsetup.run_script("open-firewall.ps1" if act == "firewall" else "install-windows-startup.ps1",
                                              port=app.port)
                if ok and not winsetup.is_admin():
                    msg += " (The prompt appears on the screen of the computer Bumperline runs on.)"
                return self.json({"ok": ok, "message": msg})
            return self.error(400, "unknown fix")
        if action == "ack" and method == "POST":       # dismiss a setup check (or show it again)
            b = self.body_json() or {}
            try:
                diagnostics.save_ack(app.store.data_dir, b.get("id"), b.get("detail"), bool(b.get("undo")))
            except (ValueError, OSError) as e:
                return self.error(400, str(e))
            return self.json({"ok": True})
        if action == "ffmpeg" and method == "GET":
            return self.json(app.ffmpeg_info())
        return self.error(404, "not found")

    def youtube_api(self, method, action, qs):
        from . import youtube
        if action == "status" and method == "GET":
            ver, rt = youtube.installed()
            return self.json({"ytdlp": ver, "js_runtime": rt[0] if rt else None, "cookies": youtube.has_cookies(),
                              "relay": ytrelay.stats(), "downloads": youtube.download_status(),
                              "update": youtube.update_status(), "cookie_trouble_until": youtube.cookie_status()})
        if action == "cookies" and method == "POST":         # a cookies.txt exported from a signed-in browser
            text = self.body().decode("utf-8", "replace")
            lines = [l for l in text.splitlines() if l.strip() and not l.startswith("#") or l.startswith("#HttpOnly_")]
            yt = [l for l in lines if ".youtube.com" in l.split("\t")[0]]
            if not yt or any(len(l.split("\t")) < 7 for l in yt):
                return self.error(400, "That doesn't look like a cookies.txt with YouTube cookies in it (Netscape format, "
                                       "exported while signed in to youtube.com).")
            p = youtube.cookies_path()
            p.parent.mkdir(parents=True, exist_ok=True)
            p.write_text(text if text.startswith("# Netscape") else "# Netscape HTTP Cookie File\n" + text, encoding="utf-8")
            try:
                os.chmod(p, 0o600)
            except OSError:
                pass
            youtube.cookie_reset()                      # (a fresh file: try it first again)
            return self.json({"ok": True, "cookies": len(yt)})
        if action == "cookies" and method == "DELETE":
            p = youtube.cookies_path()
            if p and p.exists():
                p.unlink()
            return self.json({"ok": True})
        if action == "update" and method == "POST":
            youtube.update()
            return self.json(youtube.update_status())
        if action == "inspect" and method == "GET":         # what a URL holds (when it's added to a channel)
            try:
                title, items, skipped = youtube.list_source(qs.get("url", ""), youtube.source_limit(qs.get("limit")))
            except Exception as e:
                return self.error(400, str(e))
            items, by_length = youtube.length_filter(items, qs.get("min"), qs.get("max"))
            url = youtube.normalize_url(qs.get("url", ""))
            return self.json({"title": title, "kind": youtube.kind_of(url), "url": url, "videos": len(items),
                              "skipped": skipped, "by_length": by_length,
                              "hours": round(sum(i["duration"] for i in items) / 3600, 1)})
        if action == "test" and method == "GET":            # can we actually play it? (checks cookies + runtime)
            try:
                _, items, _ = youtube.list_source(qs.get("url") or "https://www.youtube.com/watch?v=jNQXAC9IVRw", 1)
                if not items:
                    return self.error(400, "No playable video at that address.")
                r = youtube.resolve(items[0], self.app.builder().H)
            except Exception as e:
                return self.error(400, str(e))
            return self.json({"title": items[0]["title"], "format": r.get("format"), "height": r.get("height"),
                              "separate_audio": bool(r.get("audio"))})
        return self.error(404, "unknown YouTube action")

    def channel_summary(self, ch, deep=True, status=None):
        out = dict(ch)
        out["logo_url"] = f"/logos/{ch['id']}.png?v={self.logo_version(ch)}"
        out["stream_url"] = f"{self.base}/stream/{ch['id']}.ts"
        out["locked"] = self.app.lock.is_locked(ch)
        sess = (self.app.sessions.status() if status is None else status).get(ch["id"])
        out["session"] = sess
        out["rebuilding"] = self.app.sched.busy(ch["id"])
        live = self.app.sessions.active.get(ch["id"])
        v = (live.video if live is not None and live.is_alive() and not live.stop_evt.is_set() else None) \
            or self.app.channel_video(ch)
        out["video"] = {k: v.get(k) for k in ("resolution", "codec", "kbps", "source", "problem", "wanted_codec")}
        from .ffmpeg import parse_res
        out["video"]["station"] = "%dx%d" % parse_res(self.app.store.settings.get("resolution"))
        if deep and ch.get("type") == "weather":
            now = time.time()
            progs = epg.weather_entries(self.app, ch, now, now + 7200)
            out["now"], out["next"] = entry_json(progs[0]), entry_json(progs[1]) if len(progs) > 1 else None
        elif deep and ch.get("type") == "pictures":
            from . import pictures as PX
            now = time.time()
            progs = epg.pictures_entries(self.app, ch, now, now + 7200)
            out["now"], out["next"] = entry_json(progs[0]), entry_json(progs[1]) if len(progs) > 1 else None
            s = self.app.sessions.active.get(ch["id"])
            cur = s.now() if s and hasattr(s, "now") else {}
            if cur.get("item") and out["now"]:        # what's on screen now: where the picture is from, and the song
                bits = [PX.caption_for(cur["item"], "folder_date")]
                if cur.get("song"):
                    bits.append("♪ " + os.path.splitext(os.path.basename(cur["song"][0]))[0])
                out["now"]["subtitle"] = " · ".join(b for b in bits if b)
            elif out["now"]:
                out["now"]["subtitle"] = progs[0]["i"].get("summary") or ""
        elif deep and ch.get("type") != "guide" and (self.app.media.any() or ch_uses_youtube(ch)):
            try:
                now = time.time()
                progs = epg.merged_programs(self.app.sched.entries_between(ch, now - 6 * 3600, now + 12 * 3600, wait=False))
                cur = next((p for p in progs if p["s"] <= now < p["s"] + p["d"]), None)
                nxt = next((p for p in progs if p["s"] > now and p["k"] == "program"), None)
                out["now"] = entry_json(cur)
                out["next"] = entry_json(nxt)
                pool = self.app.sched.pools.get(ch["id"])
                if pool:
                    out["pool"] = {"items": len(pool.items), "hours": round(pool.total_seconds / 3600, 1),
                                   "fillers": len(pool.fillers), "commercials": len(pool.commercials),
                                   "video_bumpers": len(pool.bumpers), "error": pool.error, "fetched": pool.fetched}
            except Exception as ex:
                out["error"] = str(ex)
        return out

    @staticmethod
    def viewer_summary(out):
        """A channel as viewers may see it: what the TV page needs, not folders, sources or the plan."""
        out = {k: v for k, v in out.items() if k not in CHANNEL_PRIVATE}
        for k in ("breaks", "bumpers"):
            if isinstance(out.get(k), dict):
                out[k] = {a: b for a, b in out[k].items() if a != "sources"}
        if isinstance(out.get("pictures"), dict):
            out["pictures"] = {a: b for a, b in out["pictures"].items() if a not in ("paths", "music", "music_path")}
        if isinstance(out.get("video"), dict):            # (the player needs the size and codec, not this computer's encoder trouble)
            out["video"] = {a: b for a, b in out["video"].items() if a in ("resolution", "codec")}
        return out

    def channel_api(self, method, cid, action, qs):
        app, store, sched = self.app, self.app.store, self.app.sched
        ch = store.channel(cid)
        if not ch:
            return self.error(404, "no such channel")
        cid = ch["id"]
        if not action:
            if method == "GET":
                return self.json(self.channel_summary(ch))
            if method == "PUT":
                data = self.body_json()
                data.pop("id", None)
                for k in ("now", "next", "pool", "session", "logo_url", "stream_url", "error"):
                    data.pop(k, None)
                new = store.update_channel(cid, data)
                if new.get("type") != ch.get("type") or not new.get("enabled", True) or \
                        any(ch.get(k) != new.get(k) for k in ("resolution", "video_codec", "video_bitrate_kbps", "crt")):
                    app.sessions.stop(cid)            # (a new picture size, codec or CRT look needs a fresh stream)
                if any(ch.get(k) != new.get(k) for k in SCHEDULE_KEYS):
                    # re-plan in the background (re-reading the library only if the sources changed): the page
                    # gets its answer right away, and the stream picks up the new plan when it's ready
                    sched.rebuild_async(cid, on_done=lambda: app.sessions.reload(cid))
                else:
                    app.sessions.reload(cid)
                return self.json(self.channel_summary(new))
            if method == "DELETE":
                app.sessions.stop(cid)
                sched.delete(cid)
                store.delete_channel(cid)
                app.profiles.channel_removed(cid)
                L = store.data_dir / "logos"
                for p in (L / f"{cid}.png", L / f"{cid}-header.png", L / "untrimmed" / f"{cid}.png",
                          L / "untrimmed" / f"{cid}-header.png"):
                    if p.exists():
                        p.unlink()
                return self.json({"ok": True})
        if action == "schedule":
            hours = min(72.0, float(qs.get("hours", 24)))
            now = time.time()
            return self.json([entry_json(e) for e in epg.channel_entries(app, ch, now - 3600, now + hours * 3600, wait=False)])
        if action == "logo":
            p = store.data_dir / "logos" / f"{cid}.png"
            if method == "POST":
                w, h = normalize_logo(self.body(), p)
                logo = dict(ch.get("logo") or {}, file=f"{cid}.png")
                store.update_channel(cid, {"logo": logo})
                app.sessions.reload(cid)
                return self.json({"ok": True, "width": w, "height": h})
            if method == "DELETE":
                if p.exists():
                    p.unlink()
                store.update_channel(cid, {"logo": dict(ch.get("logo") or {}, file="")})
                app.sessions.reload(cid)
                return self.json({"ok": True})
        if action == "header_logo":       # guide / weather channels: the artwork in the top-left corner
            p = store.data_dir / "logos" / f"{cid}-header.png"
            hl = dict(ch.get("header_logo") or {})
            if method == "GET":
                if hl.get("file") and p.exists():
                    return self.send(200, p.read_bytes(), "image/png", {"Cache-Control": "no-cache"})
                return self.error(404, "no header logo uploaded")
            if method == "POST":
                try:
                    w, h = normalize_logo(self.body(), p)
                except Exception as e:
                    return self.error(400, f"That doesn't look like an image ({e})")
                store.update_channel(cid, {"header_logo": dict(hl, file=f"{cid}-header.png", mode="custom")})
                return self.json({"ok": True, "width": w, "height": h})
            if method == "DELETE":
                if p.exists():
                    p.unlink()
                store.update_channel(cid, {"header_logo": dict(hl, file="",
                                                               mode="station" if hl.get("mode") == "custom" else hl.get("mode"))})
                return self.json({"ok": True})
        if action == "pictures" and method == "GET":         # pictures channel: what its folders hold
            from . import pictures as PX
            cfg = PX.config(ch)
            items = app.pictures.items(cfg, wait=bool(qs.get("wait")))
            st = app.pictures.status(cfg)
            dates = sorted(i[2] for i in items if i[2])
            sample = random.sample(items, min(12, len(items))) if len(items) > 12 else list(items)
            per = {p: sum(1 for i in items if i[0] == p or i[0].startswith(p.rstrip("/\\") + os.sep)) for p in cfg["paths"]}
            return self.json({"count": len(items), "missing": st["missing"], "busy": st["busy"], "per_path": per,
                              "dated": len(dates), "oldest": dates[0] if dates else None, "newest": dates[-1] if dates else None,
                              "sample": [i[0] for i in sample]})
        if action == "picture_thumb" and method == "GET":    # a small copy of one of its pictures (for the admin page)
            from . import pictures as PX
            from PIL import Image, ImageOps
            path = qs.get("path") or ""
            if path not in {i[0] for i in app.pictures.items(PX.config(ch))}:
                return self.error(404, "not one of this channel's pictures")
            try:
                with Image.open(path) as im:
                    im.draft("RGB", (480, 480))
                    im = ImageOps.exif_transpose(im).convert("RGB")
                    im.thumbnail((320, 240))
                    buf = io.BytesIO()
                    im.save(buf, "JPEG", quality=80)
            except Exception as e:
                return self.error(500, str(e))
            return self.send(200, buf.getvalue(), "image/jpeg", {"Cache-Control": "max-age=3600"})
        if action == "crt.jpg" and method == "POST":         # a test picture through the CRT look in the request
            from . import crt
            from .ffmpeg import esc
            cfg = crt.normalize((self.body_json() or {}).get("crt"))
            ok, why = app.crt_check()
            if not ok:
                return self.error(400, f"This ffmpeg can't do the CRT effect ({why}).")
            W, H = app.builder(ch).W, app.builder(ch).H
            W, H = (W, H) if H <= 1080 else (1920, 1080)       # (a preview needn't be 4K)
            buf = io.BytesIO()
            crt.test_card(W, H).save(buf, "PNG", compress_level=1)
            cmd = [app.ffmpeg_path(), "-hide_banner", "-nostdin", "-v", "error", "-f", "image2pipe", "-c:v", "png", "-i", "pipe:0"]
            if crt.enabled(cfg):
                g = "[0:v]format=yuv420p," + crt.graph(cfg, W, H, store.data_dir / "cache" / "crt", esc) + "[v]"
                cmd += ["-filter_complex", g, "-map", "[v]"]
            cmd += ["-frames:v", "1", "-f", "image2", "-c:v", "mjpeg", "-q:v", "2", "pipe:1"]
            try:
                r = subprocess.run(cmd, input=buf.getvalue(), capture_output=True, timeout=30,
                                   creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
            except subprocess.TimeoutExpired:
                return self.error(500, "The preview took too long.")
            if r.returncode != 0 or not r.stdout:
                return self.error(500, "The preview couldn't be made.")
            return self.send(200, r.stdout, "image/jpeg", {"Cache-Control": "no-store"})
        if action == "recap.jpg" and method == "GET":        # the recap card as this channel would show it now
            from . import preview as pv
            from .graphics import render_recap
            if ch.get("type") in epg.SPECIAL:
                return self.error(400, "This kind of channel has no shows to recap.")
            b = app.builder()
            T = app.theme(ch)
            Ft, Fd = app.theme_fonts(T)
            prev, nxt, after = sched.recap_titles(ch, time.time() + 1)
            logo = store.data_dir / "logos" / f"{cid}.png"
            img = render_recap(Ft, store.data_dir / "slates", b.W, b.H, ch, prev or "Space Pups", nxt or "Tokyo Night Drive",
                               after or "", logo if (ch.get("logo") or {}).get("file") else None, T, Fd, still=True)
            return self.send(200, pv.jpeg(img, None), "image/jpeg", {"Cache-Control": "no-store"})
        if action == "breakdown" and method == "GET":
            if ch.get("type") in epg.SPECIAL:
                return self.json({"groups": []})
            return self.json(sched.breakdown(ch))
        if action == "export" and method == "GET":
            from . import channelshare
            try:
                doc = channelshare.export(app, ch, __version__)
            except channelshare.ShareError as e:
                return self.error(400, str(e))
            return self.send(200, json.dumps(doc, indent=1), "application/json", {
                "Content-Disposition": f'attachment; filename="{channelshare.file_name(doc)}"', "Cache-Control": "no-store"})
        if action == "skip" and method == "POST":
            if ch.get("type") == "pictures":           # new pictures now, and the next song
                s = app.sessions.active.get(cid)
                if s and hasattr(s, "skip"):
                    s.skip()
                return self.json(dict(self.channel_summary(store.channel(cid)), skipped="pictures"))
            if ch.get("type") in epg.SPECIAL:
                return self.error(400, "nothing to skip on this channel")
            skipped = sched.skip(ch)
            app.sessions.reload(cid)
            return self.json(dict(self.channel_summary(store.channel(cid)), skipped=skipped))
        if action == "slots" and method == "GET":         # time slots: what each found, and its next airings
            if ch.get("type") in epg.SPECIAL:
                return self.json([])
            return self.json(sched.slots_info(ch))
        m = re.fullmatch(r"slots/([^/]+)/next", action or "")
        if m and method == "POST":                        # in-order slot: choose the next episode
            sid, item = m.group(1), (self.body_json() or {}).get("id")
            if not item or not any(s.get("id") == sid for s in ch.get("slots") or []):
                return self.error(400, "unknown time slot or episode")
            sched.slot_next(ch, sid, item)
            app.sessions.reload(cid)
            return self.json(sched.slots_info(ch))
        if action == "blocks/export" and method == "GET":      # programming blocks as a YAML file
            from . import blocks
            pool = sched._pool_ready(ch)

            def label(iid):
                it = pool.by_id.get(iid) if pool else None
                if not it:
                    return None
                from .scheduler import _ep_label
                return f"{it['title']} {_ep_label(it)}".strip() if it["type"] == "Episode" else it["title"]
            text = blocks.to_text(blocks.export(ch, label))
            fname = re.sub(r"[^A-Za-z0-9._-]+", "-", f"{ch.get('number')}-{ch.get('name')}").strip("-") + "-schedule.yaml"
            return self.send(200, text.encode("utf-8"), "text/yaml; charset=utf-8", {
                "Content-Disposition": f'attachment; filename="{fname}"', "Cache-Control": "no-store"})
        if action == "blocks/import" and method == "POST":     # check a schedule file (and with apply: use it)
            from . import blocks
            body = self.body_json() or {}
            doc, err = blocks.parse_text(body.get("text") or "")
            if err:
                return self.json({"ok": False, "errors": [{"where": "file", "msg": err}], "warnings": []})
            patch, rep = blocks.build(doc, _BlockLookup(app), ch.get("slots") or [], ch.get("blocks") or [])
            out = {"ok": not rep.errors, "errors": rep.errors, "warnings": rep.warnings, "summary": blocks.summary(patch)}
            old = [b for b in ch.get("blocks") or [] if not b.get("hidden")]
            gone = [b["name"] for b in old if b["id"] not in {x["id"] for x in patch["blocks"]}]
            if gone:
                out["warnings"].append({"where": "blocks", "msg": "Importing replaces the channel's blocks: " +
                                        ", ".join(f"“{n}”" for n in gone) + " isn't in this file and will be removed."})
            old_y = [s for s in ch.get("slots") or [] if s.get("yaml")]
            if old_y:
                out["warnings"].append({"where": "lineup", "msg": f"This file's airings replace the {len(old_y)} from the last "
                                        f"imported file. Time slots and marathons made on the channel page stay."})
            if body.get("apply") and not rep.errors:
                used = {s.get("block") for s in blocks.merge_slots(ch.get("slots"), patch["slots"])}
                keep = [b for b in patch["blocks"] if not b.get("hidden") or b["id"] in used]
                new = store.update_channel(cid, {"blocks": keep, "regular_block": patch["regular_block"],
                                                 "slots": blocks.merge_slots(ch.get("slots"), patch["slots"])})
                sched.rebuild_async(cid, on_done=lambda: app.sessions.reload(cid))
                out["applied"] = True
                out["channel"] = self.channel_summary(new)
            return self.json(out)
        if action in ("rebuild_now", "rebuild") and method == "POST":     # runs in the background
            sched.rebuild_async(cid, on_done=lambda: app.sessions.reload(cid),
                                mode="now" if action == "rebuild_now" else "refresh")
            return self.json(self.channel_summary(store.channel(cid)))
        if action == "viewers" and method == "GET":
            sess = app.sessions.status().get(cid) or {}
            return self.json(sess.get("watchers") or [])
        m = re.fullmatch(r"viewers/([^/]+)/kick", action or "")
        if m and method == "POST":                        # disconnect one viewer (a ghost connection)
            s = app.sessions.active.get(cid)
            if not s or not s.broadcast.kick(m.group(1)):
                return self.error(404, "that viewer isn't connected any more")
            log.info("viewer %s disconnected from %s by the admin", m.group(1), ch["name"])
            return self.json({"ok": True})
        if action == "status" and method == "GET":        # is a background re-plan still running?
            job = sched.jobs.get(cid) or {}
            return self.json({"rebuilding": sched.busy(cid), "since": job.get("started")})
        if action == "refresh" and method == "POST":
            pool = sched.pool(ch, force=True)
            return self.json({"items": len(pool.items), "hours": round(pool.total_seconds / 3600, 1),
                              "error": pool.error})
        if action == "restart" and method == "POST":
            app.sessions.reload(cid)
            return self.json({"ok": True})
        if action == "log" and method == "GET":
            p = store.data_dir / "logs" / f"channel-{cid}.log"
            txt = p.read_text(encoding="utf-8", errors="replace")[-20000:] if p.exists() else ""
            return self.send(200, txt, "text/plain; charset=utf-8")
        if action == "preview.jpg" and method == "POST" and ch.get("type") == "guide":
            # live preview of unsaved guide layout / corner-logo settings (nothing is saved)
            body = self.body_json() or {}
            over = {k: body[k] for k in ("guide_header", "header_logo", "clock") if isinstance(body.get(k), dict)}
            over.update({k: body[k] for k in ("theme", "guide_font", "guide_display_font") if isinstance(body.get(k), str)})
            if "header_logo" in over:        # the uploaded file stays as saved
                over["header_logo"] = dict(over["header_logo"], file=(ch.get("header_logo") or {}).get("file", ""))
            self.qs_slide = None
            return self.preview(dict(ch, **over))
        if action == "preview.jpg" and method == "GET":
            self.qs_slide = qs.get("slide") if qs.get("slide") in ("current", "hourly", "daily", "radar_local",
                                                                   "radar_regional", "radar_future", "almanac", "alerts") else None
            return self.preview(ch)
        if action == "weather" and method == "GET":
            return self.json(self.weather_check(ch, qs.get("slide")))
        if action == "commercials" and method == "GET":     # compilation splitting status
            pool = sched.pools.get(cid) or sched.pool(ch)
            files = [app.adsplit.status(c) for c in pool.compilations]
            with app.adsplit.lock:
                waiting = len(app.adsplit.queue) + (1 if app.adsplit.current else 0)
            return self.json({"files": files, "spots": len(pool.commercials), "scanning": waiting,
                              "refreshing": any(f["state"] == "done" and f["mode"] == "auto" and
                                                not any(c["id"] == f["id"] for c in pool.commercials) for f in files)})
        if action == "subtitles" and method == "GET":
            return self.json(self.subtitle_check(ch))
        self.error(404, "unknown channel action")

    def _compilation(self, iid):
        for pool in list(self.app.sched.pools.values()):
            for c in pool.compilations:
                if c["id"] == iid:
                    return c
        return None

    def commercial_api(self, method, iid, action, qs):
        app = self.app
        item = self._compilation(iid)
        if not item:
            return self.error(404, "not one of the commercial compilations")
        if action == "thumb.jpg" and method == "GET":
            t = max(0.0, float(qs.get("t", 0) or 0))
            from .mediaservers import fs_name
            p = app.store.data_dir / "cache" / "adsplit" / "thumbs" / f"{fs_name(iid)}-{t:.2f}.jpg"
            if not p.exists():
                src, headers = app.adsplit._source(item)
                cmd = [app.ffmpeg_path(), "-hide_banner", "-loglevel", "error", "-nostdin"]
                if headers:
                    cmd += ["-headers", headers]
                cmd += ["-ss", f"{t:.3f}", "-i", src, "-frames:v", "1", "-vf", "scale=240:-2", "-q:v", "5",
                        "-f", "mjpeg", "pipe:1"]
                try:
                    r = subprocess.run(cmd, capture_output=True, timeout=30, creationflags=NO_WINDOW)
                except subprocess.TimeoutExpired:
                    return self.error(504, "timed out")
                if not r.stdout:
                    return self.error(502, r.stderr.decode("utf-8", "replace")[-200:] or "no picture")
                p.parent.mkdir(parents=True, exist_ok=True)
                p.write_bytes(r.stdout)
            return self.send(200, p.read_bytes(), "image/jpeg", {"Cache-Control": "max-age=86400"})
        if method != "POST":
            return self.error(405, "POST only")
        if action == "rescan":
            app.adsplit.forget(item)
            app.adsplit.enqueue(item, front=True)
            return self.json(app.adsplit.status(item))
        if action == "mode":
            mode = (self.body_json() or {}).get("mode")
            if mode not in ("auto", "whole"):
                return self.error(400, "mode is auto or whole")
            app.adsplit.set_mode(item, mode)
            if mode == "auto":
                app.adsplit.spots(item)
            threading.Thread(target=app.adsplit._refresh_channels, daemon=True).start()
            return self.json(app.adsplit.status(item))

    def page(self, name, mode="tv", frame=True):
        """index.html / tv.html with the station's name filled in. frame=False: not inside another site's page
        (the admin page, so nobody can lay it under their own page and have clicks land on it)."""
        short = branding.short()
        title = f"{short} Remote" if mode == "remote" else short
        html = (WEB / name).read_text(encoding="utf-8")
        from . import i18n
        lang, choice, browser = i18n.choose(self.cookie("bumperline_lang"), self.headers.get("Accept-Language"))
        data = dict(i18n.page_data(lang, choice, browser), station=i18n.station())
        html = (html.replace("%%I18N%%", json.dumps(data, ensure_ascii=False).replace("</", "<\\/"))
                .replace('<html lang="en">', f'<html lang="{lang}">')
                .replace("%%MODE%%", mode).replace("%%TITLE%%", self._h(title)).replace("%%BRAND%%", self._h(branding.name()))
                .replace("%%SHORT%%", self._h(short)).replace("%%BRANDV%%", branding.version())
                .replace("%%BRANDJSON%%", json.dumps(branding.public()).replace("</", "<\\/")))
        head = {"Cache-Control": "no-cache"}
        if not frame:
            head.update({"Content-Security-Policy": "frame-ancestors 'self'", "X-Frame-Options": "SAMEORIGIN"})
        return self.send(200, html, "text/html; charset=utf-8", head, etag=True)

    def cookie(self, name):
        for part in (self.headers.get("Cookie") or "").split(";"):
            k, _, v = part.strip().partition("=")
            if k == name:
                return urllib.parse.unquote(v)
        return ""

    @staticmethod
    def _h(text):
        return str(text).replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;").replace('"', "&quot;")

    def brand_file(self, kind, size=None, small=None):
        if kind == "favicon":
            data = (WEB / "favicon.png").read_bytes() if branding.is_default() else branding.generated("favicon")
        elif kind == "icon":
            data = (WEB / f"icon-{size}.png").read_bytes() if branding.is_default() else branding.generated("icon", size)
        else:
            data = branding.path(kind).read_bytes()
        if small:
            data = shrink_png(data, small)
        return self.send(200, data, "image/png", {"Cache-Control": "no-cache"})

    def manifest(self, mode):
        short = branding.short()
        icons = [{"src": f"/static/icon-192.png?v={branding.version()}", "sizes": "192x192", "type": "image/png"},
                 {"src": f"/static/icon-512.png?v={branding.version()}", "sizes": "512x512", "type": "image/png",
                  "purpose": "any maskable"}]
        m = {"name": f"{short} Remote — {branding.name()}" if mode == "remote" else f"{short} — {branding.name()}",
             "short_name": f"{short} Remote" if mode == "remote" else short,
             "start_url": "/remote" if mode == "remote" else "/tv", "scope": "/", "display": "standalone",
             "orientation": "portrait" if mode == "remote" else "any",
             "background_color": "#050a1f", "theme_color": branding.color(), "icons": icons}
        return self.send(200, json.dumps(m, ensure_ascii=False), "application/manifest+json; charset=utf-8",
                         {"Cache-Control": "no-cache"})

    def app_page(self):
        base = self._h(self.base)
        short = self._h(branding.short())
        app_name = short if not branding.is_default() else "Bumperline"
        has_apk = (WEB / "app" / "Bumperline.apk").is_file()
        dl = (f'<p><a class="btn primary" href="/app/Bumperline.apk">⬇ Download Bumperline.apk</a></p>'
              f'<p>Short link to type on the TV: <code>{base}/app.apk</code></p>') if has_apk else (
              '<p class="warn">The app file isn\'t in this copy yet. Build it from the <code>android-tv</code> folder '
              '(open it in Android Studio and choose <b>Build → Build APK(s)</b>), then copy the APK to '
              '<code>web/app/Bumperline.apk</code>. See GUIDE.md → “TV app for Google TV and Android TV”.</p>')
        return f"""<!DOCTYPE html><html><head><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1">
<title>{short} app</title><link rel="icon" href="/favicon.png"><link rel="stylesheet" href="/static/app.css"><link rel="stylesheet" href="/theme.css"></head>
<body><main><h1>📺 {short} for Google TV &amp; Android TV</h1><div class="card stack">
<p>Watch every channel right on the TV, with the TV remote: <b>▲▼</b> change channel, <b>OK</b> opens the menu (guide, info, subtitles…),
<b>◀</b> jumps back to the last channel, <b>▶</b> shows what's on, <b>Back</b> closes things. TV remotes with
<b>CH +/−</b>, <b>Guide</b> or number buttons work too.</p>{dl}
<p class="sub">Once it's installed (version 1.5 or newer), the app updates itself from this server: when there's a newer version, the TV offers it
and Android asks you to confirm.</p>
<h2>Install it on a Google TV Streamer / Chromecast with Google TV</h2><ol class="steps">
<li>On the TV: <b>Settings → System → About</b>, then click <b>Android TV OS build</b> 7 times to turn on developer options.</li>
<li>From the TV's Play Store, install <b>Downloader</b> (by AFTVnews).</li>
<li><b>Settings → Apps → Security &amp; restrictions → Unknown sources</b>: allow <b>Downloader</b>.</li>
<li>Open Downloader, type <code>{base}/app.apk</code> and press Go, then <b>Install</b>.</li>
<li>Open <b>{app_name}</b> from your apps. It finds this server on its own the first time.</li></ol>
<p class="sub">Phone instead? Any “send files to TV” app works too: send Bumperline.apk to the TV and open it there.</p>
</div></main></body></html>"""

    def theme_preview(self, tid, kind, qs, spec=None):
        from . import preview as pv
        app = self.app
        T = themes.Theme(spec=spec) if spec else themes.get(tid)
        Ft, Fd = app.theme_fonts(T, qs.get("font"), qs.get("display"))
        if kind == "guide":
            img = pv.guide_preview(T, Ft, Fd, app.fonts(), station=branding.name(),
                                   clock_fmt=qs.get("fmt") or "12h")
        elif kind == "recap":
            img = pv.recap_preview(T, Ft, Fd, app.store.data_dir / "slates")
        elif kind == "weather":
            img = pv.weather_preview(T, Ft, Fd, station=branding.name())
        else:
            img = pv.slate_preview(T, Ft, Fd, app.store.data_dir / "slates")
        self.send(200, pv.jpeg(img), "image/jpeg", {"Cache-Control": "no-cache"})

    def weather_check(self, ch, slide=None):
        """Look the location up now and report what the weather channel will show (admin page 'Check')."""
        app = self.app
        loc, err = app.weather.location(ch, wait=True)
        if not loc:
            return {"ok": False, "error": err or "Couldn't find the location"}
        snap = app.weather.snapshot(ch, wait=True, refresh=True)     # fetch the forecast now, to show any error
        fc = snap.get("forecast")
        out = {"ok": bool(fc), "location": loc, "imperial": snap.get("imperial"),
               "errors": {k: v for k, v in (snap.get("errors") or {}).items() if v}, "alerts": len(snap.get("alerts") or [])}
        if fc:
            out["forecast_age_min"] = round((time.time() - fc.get("fetched", 0)) / 60)
        rd = (snap.get("radar") or {}).get("local") or {}
        if rd.get("frames"):
            out["radar_age_min"] = round((time.time() - rd["frames"][-1][0]) / 60)
        if fc:
            from .weather import describe
            cur = fc["current"]
            out["now"] = f"{round(cur['temp'])}° {describe(cur['code'])[0]}"
        return out

    def subtitle_check(self, ch):
        """What the subtitle settings do for the show on this channel right now (for the admin page)."""
        from .streamer import ChannelSession
        app = self.app
        if ch.get("type") in epg.SPECIAL:
            return {"ok": False, "reason": "This channel has no shows."}
        _, e = app.sched.entry_at(ch, time.time())
        if e and e["k"] != "program":       # in a break: look at the next show
            e = app.sched.next_program(ch, e["s"] + e["d"]) or e
        if not e or not e.get("i"):
            return {"ok": False, "reason": "Nothing is scheduled right now."}
        sess = app.sessions.active.get(ch["id"])
        if not isinstance(sess, ChannelSession):
            sess = ChannelSession(app, ch)
        sess.details.pop(e["i"]["id"], None)        # look the tracks up fresh
        info = sess._item_info(e["i"])
        sub, why = sess.subtitle_choice(e["i"], info, e["k"])
        return {"ok": bool(sub), "title": e["i"].get("title"), "reason": why, "audio": info.get("audio_lang") or "",
                "youtube": bool(info.get("youtube")),
                "libass": app.ffmpeg_has_filter("subtitles"),
                "tracks": [{k: t[k] for k in ("lang", "codec", "forced", "text", "external", "title")}
                           for t in info.get("subs") or []]}

    def preview(self, ch):
        """One still frame of 'what's on' with this channel's logo/clock overlays applied."""
        from .graphics import render_slate
        from .streamer import ChannelSession
        app = self.app
        b = app.builder()
        logo = str(app.store.data_dir / "logos" / f"{ch['id']}.png")
        logo = logo if (ch.get("logo") or {}).get("file") and Path(logo).exists() else None
        now = time.time()
        cmd = None
        up = app.up_next_overlay(ch, -1, 9999, "Your next show") if (ch.get("up_next") or {}).get("enabled") else None
        if ch.get("type") == "weather":     # the weather channel: its current-conditions screen, live data
            from . import preview as pv
            from .weathergfx import WeatherRenderer
            T = app.theme(ch)
            Ft, Fd = app.theme_fonts(T, ch.get("guide_font"), ch.get("guide_display_font"))
            R = WeatherRenderer(T, Ft, Fd, b.W, b.H, (ch.get("clock") or {}).get("format", "12h"),
                                branding.name(), app.header_logo(ch))
            snap = app.weather.snapshot(ch, R.map_size, T.light, wait=True)
            slide = self.qs_slide if getattr(self, "qs_slide", None) else "current"
            img = R.frame(snap, slide, 0, time.time(), [slide])
            return self.send(200, pv.jpeg(img, None), "image/jpeg")
        if ch.get("type") == "guide":       # the guide channel: a sample frame in its theme and fonts
            from . import preview as pv
            T = app.theme(ch)
            Ft, Fd = app.theme_fonts(T, ch.get("guide_font"), ch.get("guide_display_font"))
            img = pv.guide_preview(T, Ft, Fd, app.fonts(), b.W, b.H, branding.name(),
                                   (ch.get("clock") or {}).get("format", "12h"), header=app.header_logo(ch),
                                   layout=ch.get("guide_header"))
            return self.send(200, pv.jpeg(img, None), "image/jpeg")
        if ch.get("type") == "pictures":    # a pictures channel: one of its pictures, with the caption, logo and clock
            from . import pictures as PX
            import tempfile
            cfg = PX.config(ch)
            items = app.pictures.items(cfg, wait=True)
            if items:
                it = PX.order(items, cfg["order"])[0] if cfg["order"] != "shuffle" else random.choice(items)
                img = PX.prepare(it[0], app.store.data_dir / "cache" / "pictures" / "img", b.W, b.H, cfg["fit"], False)
                with tempfile.TemporaryDirectory() as wd:
                    cmd, _ = b.slideshow(ch, [{"img": img, "frames": 1, "caption": PX.caption_for(it, cfg["caption"])}],
                                         logo_path=logo, caption_pos=cfg["caption_position"], work_dir=wd, preview=True)
                    r = subprocess.run(cmd, capture_output=True, timeout=60, creationflags=NO_WINDOW)
                if r.returncode == 0 and r.stdout:
                    return self.send(200, r.stdout, "image/jpeg")
                log.info("pictures preview failed: %s", r.stderr.decode("utf-8", "replace")[-300:])
        if app.media.any() or ch_uses_youtube(ch):
            try:
                _, e = app.sched.entry_at(ch, now)
                if e and e["k"] in ("program", "filler"):
                    sess = ChannelSession(app, ch)
                    info = sess._item_info(e["i"])
                    src, headers, asrc, aheaders = sess._source(e["i"], info)
                    try:
                        sub = sess._subtitle(e["i"], info, e["k"])
                    except Exception:
                        sub = None
                    off = max(1.0, now - e["s"] + e.get("o", 0.0))
                    credits = sess.music_overlay(ch, e, e["i"], info, off, 1, always=True) if e["k"] == "program" else None
                    from . import musicinfo
                    if credits and (credits.get("ticker", {}).get("next") or musicinfo.uses_corner(credits, "bottom-left")):
                        up = None
                    cmd = b.segment(ch, source=src, headers=headers, audio_source=asrc, audio_headers=aheaders, offset=off,
                                    duration=1, audio_index=info["audio_index"], has_audio=info["has_audio"],
                                    hdr=info["hdr"], logo_path=logo, up_next=up, preview=True, subtitle=sub, credits=credits)
            except Exception as ex:
                log.info("preview fell back to slate: %s", ex)
        if cmd is None:
            T = app.theme(ch)
            Ft, Fd = app.theme_fonts(T)
            img = render_slate(Ft, app.store.data_dir / "slates", b.W, b.H, "upnext", ch,
                               {"s": now + 600, "d": 1800, "k": "program",
                                "i": {"title": "Sample Program", "type": "Movie", "year": 1999}}, logo, T, Fd)
            cmd = b.segment(ch, image=str(img), duration=1, logo_path=logo, up_next=up, preview=True)
        try:
            r = subprocess.run(cmd, capture_output=True, timeout=45, creationflags=NO_WINDOW)
        except subprocess.TimeoutExpired:
            return self.error(504, "preview timed out")
        if r.returncode != 0 or not r.stdout:
            return self.error(500, r.stderr.decode("utf-8", "replace")[-600:] or "ffmpeg failed")
        self.send(200, r.stdout, "image/jpeg")


def serve(app, host, port):
    Handler.app = app
    httpd = ThreadingHTTPServer((host, port), Handler)
    httpd.daemon_threads = True
    return httpd
