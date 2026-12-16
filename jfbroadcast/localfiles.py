"""Folders: play video files straight from a folder, without a media server.

A folder can be
  * on this computer (D:\\TV, /mnt/media/tv),
  * a network share (\\\\nas\\media\\TV on Windows; on Linux and macOS, mount the share and use the mounted path), or
  * a plain web directory listing (http://nas:8080/tv/ from nginx, Apache, Caddy, a NAS's web share...).

Nothing needs to be installed or configured on the other end, and no API is used: the files are listed, ffprobe (or
ffmpeg) reads their length and tracks, and everything else comes from the names. Kodi-style .nfo files, poster.jpg /
fanart.jpg / <name>-thumb.jpg pictures and .srt / .ass subtitle files next to the videos are used when they're there.

What's read from a folder is kept in data/cache/folders/<folder id>.json, so a file is only probed again when its size
or date changes, and channels can play right after a restart without walking the folders first.

This client answers the same calls as the media server clients (see mediaservers.py). Item ids start with "files:".
"""
import concurrent.futures
import hashlib
import io
import json
import logging
import os
import re
import string
import subprocess
import shutil
import tempfile
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
import xml.etree.ElementTree as ET
from pathlib import Path

from . import net
from .config import NO_WINDOW
from .jellyfin import JellyfinError

log = logging.getLogger("folders")

PREFIX = "files:"
VIDEO_EXT = {".mkv", ".mp4", ".m4v", ".avi", ".mov", ".wmv", ".ts", ".m2ts", ".mts", ".mpg", ".mpeg", ".webm", ".flv",
             ".vob", ".ogv", ".3gp", ".divx", ".asf", ".rmvb", ".f4v"}
SUB_EXT = {".srt", ".ass", ".ssa", ".vtt"}
IMG_EXT = {".jpg", ".jpeg", ".png", ".webp"}
KINDS = {"auto": "Work it out from the names", "shows": "TV shows", "movies": "Movies",
         "music": "Music videos", "other": "Short videos (ads, bumpers, clips)"}
TYPE_OF = {"movies": "Movie", "music": "MusicVideo", "other": "Video"}
TEXT_SUBS = {"srt", "subrip", "ass", "ssa", "webvtt", "vtt", "mov_text", "smi", "sami", "txt", "text"}
MAX_FILES = 100000            # per folder
MAX_DEPTH = 12
FRESH = 600                   # a walk this recent is reused (several sources from one folder in one schedule refresh)

# ------------------------------------------------------------------------------------------------ names
SXE = re.compile(r"(?i)(?:^|[\s._\-\[(])s(\d{1,3})[\s._-]*e(\d{1,4})(?:[\s._-]*(?:-|e|-e)\d{1,4})*(?=$|[\s._\-\])])")
NXN = re.compile(r"(?i)(?:^|[\s._\-\[(])(\d{1,2})x(\d{2,3})(?=$|[\s._\-\])])")
SEASON_DIR = re.compile(r"(?i)^(?:season|series|saison|staffel|temporada|s)[\s._-]*(\d{1,3})$|^(specials?|extras?)$")
DISC_DIR = re.compile(r"(?i)^(?:disc|disk|dvd|cd|part)[\s._-]*\d{1,2}$")
YEAR = re.compile(r"(?:^|[\s._(\[])((?:19|20)\d\d)(?=$|[\s._)\]])")
JUNK = re.compile(r"(?i)(?:^|[\s._\-\[(])(?:2160p|1080[pi]|720p|576[pi]|480[pi]|uhd|hdr10\+?|dovi|web[\s._-]?dl|"
                  r"webrip|blu[\s._-]?ray|bdrip|brrip|dvdrip|hdtv|pdtv|x26[45]|h[\s._]?26[45]|hevc|avc|xvid|divx|"
                  r"aac(?:\d(?:\.\d)?)?|ac3|eac3|dts(?:-hd)?|truehd|ddp?\d(?:\.\d)?|atmos|10bit|8bit|remux|proper|repack|"
                  r"extended|unrated|imax|amzn|dsnp|hmax|atvp)(?=$|[\s._\-\])])")
EP_NUM = re.compile(r"(?i)^(?:ep(?:isode)?[\s._-]*)?(\d{1,4})(?=$|[\s._\-)\]])")
LANGS = {"english": "eng", "en": "eng", "eng": "eng", "spanish": "spa", "es": "spa", "spa": "spa", "french": "fre",
         "fr": "fre", "fre": "fre", "fra": "fre", "german": "ger", "de": "ger", "ger": "ger", "deu": "ger",
         "italian": "ita", "it": "ita", "ita": "ita", "portuguese": "por", "pt": "por", "por": "por", "dutch": "dut",
         "nl": "dut", "nld": "dut", "japanese": "jpn", "ja": "jpn", "jpn": "jpn", "chinese": "chi", "zh": "chi",
         "chi": "chi", "zho": "chi", "korean": "kor", "ko": "kor", "kor": "kor", "russian": "rus", "ru": "rus",
         "rus": "rus", "swedish": "swe", "sv": "swe", "swe": "swe", "danish": "dan", "da": "dan", "dan": "dan",
         "norwegian": "nor", "no": "nor", "nor": "nor", "finnish": "fin", "fi": "fin", "fin": "fin", "polish": "pol",
         "pl": "pol", "pol": "pol", "arabic": "ara", "ar": "ara", "ara": "ara", "hindi": "hin", "hi": "hin", "hin": "hin"}


def natural(s):
    return [int(t) if t.isdigit() else t.lower() for t in re.split(r"(\d+)", str(s))]


def tidy(text):
    """A file or folder name as a title: release-group junk, brackets and dots taken out."""
    t = re.sub(r"\[[^\]]*\]|\{[^}]*\}", " ", text or "")
    m = JUNK.search(t)
    if m and m.start() > 0:
        t = t[:m.start()]
    if " " not in t.strip() and re.search(r"[._]", t):
        t = re.sub(r"(?<!\b[A-Za-z])\.|_", " ", t)        # The.Office -> The Office, but keep "S.H.I.E.L.D" mostly
        t = t.replace("_", " ")
    t = re.sub(r"\(\s*\)", " ", t)
    t = re.sub(r"\s+", " ", t).strip(" -._,")
    return t


def split_year(text):
    """("Title", 1999) from "Title (1999)" / "Title.1999.1080p" (no year: (text, None))."""
    m = None
    for m in YEAR.finditer(text or ""):
        pass                                           # the last year: "2001 A Space Odyssey (1968)" -> 1968
    if m and m.start() > 0:
        return tidy(text[:m.start()]), int(m.group(1))
    return tidy(text), None


def parse_name(rel, kind):
    """What a file's place and name say: {type, show, show_dir, season, episode, title, episode_title, year,
    artists}. rel uses "/" separators; show_dir is the relative folder the show's pictures and tvshow.nfo are in."""
    parts = rel.split("/")
    stem = os.path.splitext(parts[-1])[0]
    dirs = parts[:-1]
    out = {"type": TYPE_OF.get(kind, ""), "show": "", "show_dir": None, "season": None, "episode": None,
           "title": "", "episode_title": "", "year": None, "artists": []}
    m = SXE.search(stem) or NXN.search(stem)
    season_dir = None
    for n in range(len(dirs) - 1, -1, -1):
        sm = SEASON_DIR.match(dirs[n].strip())
        if sm:
            season_dir = 0 if sm.group(2) else int(sm.group(1))
            break
        if not DISC_DIR.match(dirs[n].strip()):
            break
    episode = kind == "shows" or (kind == "auto" and (m or season_dir is not None))
    if kind == "music":
        bits = re.split(r"\s+-\s+", tidy(stem), maxsplit=1)
        if len(bits) == 2:
            out["artists"], out["title"] = [bits[0].strip()], bits[1].strip()
        else:
            out["title"] = bits[0]
            if dirs:
                out["artists"] = [tidy(dirs[-1])]
        return out
    if kind == "other":                                 # commercials and such: the name as it is ("Cola 1985")
        out["title"] = tidy(stem) or stem
        return out
    if not episode:
        title, year = split_year(stem)
        if (not title or re.fullmatch(r"(?i)movie|video|film|main|feature|\d+", title)) and dirs:
            title, year2 = split_year(dirs[-1])
            year = year or year2
        out.update(type=out["type"] or "Movie", title=title or stem, year=year)
        return out
    out["type"] = "Episode"
    # the show: the nearest folder that isn't a season / disc folder, else the start of the file name
    show_idx = None
    for n in range(len(dirs) - 1, -1, -1):
        d = dirs[n].strip()
        if not (SEASON_DIR.match(d) or DISC_DIR.match(d)):
            show_idx = n
            break
    before = stem[:m.start()] if m else ""
    if show_idx is not None:
        out["show"], out["year"] = split_year(dirs[show_idx])
        out["show_dir"] = "/".join(dirs[:show_idx + 1])
    elif tidy(before):
        out["show"], out["year"] = split_year(before)
        out["show_dir"] = "/".join(dirs)
    else:
        out["show_dir"] = "/".join(dirs)                    # the folder itself is one show: named after the folder
    if m:
        out["season"], out["episode"] = int(m.group(1)), int(m.group(2))
        after = stem[m.end():]
        out["episode_title"] = tidy(re.sub(r"^[\s._-]*(?:-\s*)?", "", after))
    else:
        out["season"] = season_dir if season_dir is not None else (1 if kind == "shows" else None)
        rest = stem
        if out["show"] and tidy(stem).lower().startswith(out["show"].lower()):
            rest = tidy(stem)[len(out["show"]):].strip(" -._")
        em = EP_NUM.match(rest.strip())
        if em:
            out["episode"] = int(em.group(1))
            rest = rest.strip()[em.end():]
        out["episode_title"] = tidy(rest.strip(" -._")) if rest.strip(" -._") else ""
    if season_dir is not None and out["season"] is None:
        out["season"] = season_dir
    return out


def parse_nfo(data):
    """The useful bits of a Kodi .nfo (movie / episodedetails / tvshow / musicvideo)."""
    text = data.decode("utf-8-sig", "replace")
    m = re.search(r"<(movie|episodedetails|tvshow|musicvideo)\b", text)
    if not m:
        return {}                                    # not XML (some .nfo files are just a link to a web page)
    end = text.rfind(f"</{m.group(1)}>")
    try:
        root = ET.fromstring(text[m.start():end + len(m.group(1)) + 3] if end > 0 else text[m.start():])
    except ET.ParseError:
        return {}

    def val(tag):
        el = root.find(tag)
        return (el.text or "").strip() if el is not None and el.text else ""

    def num(tag):
        try:
            return int(val(tag))
        except ValueError:
            return None
    out = {"title": val("title"), "plot": val("plot") or val("outline"), "year": num("year"),
           "premiered": (val("premiered") or val("aired"))[:10], "rating": val("mpaa"),
           "studio": val("studio"), "season": num("season"), "episode": num("episode"),
           "genres": [g.text.strip() for g in root.findall("genre") if g.text and g.text.strip()][:4],
           "artists": [a.text.strip() for a in root.findall("artist") if a.text and a.text.strip()][:3],
           "show": val("showtitle"), "tag": root.tag}
    if not out["year"] and re.match(r"\d{4}", out["premiered"] or ""):
        out["year"] = int(out["premiered"][:4])
    return {k: v for k, v in out.items() if v not in (None, "", [])}


# ------------------------------------------------------------------------------------------------ places
def scrub(text):
    """Text with any user name and password in web addresses taken out (for logs and messages)."""
    return re.sub(r"(?i)(https?://)[^/@\s]+@", r"\1", str(text))


def quote_rel(rel):
    return "/".join(urllib.parse.quote(p) for p in rel.split("/"))


def is_web(path):
    return str(path or "").lower().startswith(("http://", "https://"))


def check_path(path):
    """None if the folder setting looks usable, else what's wrong (for the Settings page)."""
    p = str(path or "").strip()
    if not p:
        return "Type the folder's path or web address"
    if re.match(r"(?i)^(smb|nfs|ftp|sftp|afp)://", p):
        return ("Bumperline can't open smb:// or nfs:// addresses itself. On Windows type the share as \\\\server\\share\\folder; "
                "on Linux or macOS mount the share first and use the mounted folder.")
    if is_web(p):
        return None
    if not os.path.isabs(p) and not p.startswith("\\\\"):
        return "Use the full path (for example D:\\Videos\\TV or /mnt/media/tv)"
    return None


class Place:
    """One folder setting: lists its files and reads them, whether it's on disk, a share or a web listing."""

    def __init__(self, spec):
        self.spec = spec
        self.root = str(spec.get("path") or "").strip()
        self.web = is_web(self.root)
        if self.web and not self.root.endswith("/"):
            self.root += "/"
        self.auth = None
        if self.web:
            u = urllib.parse.urlsplit(self.root)
            if u.username:
                import base64
                tok = f"{urllib.parse.unquote(u.username)}:{urllib.parse.unquote(u.password or '')}"
                self.auth = "Basic " + base64.b64encode(tok.encode()).decode()
                host = u.hostname + (f":{u.port}" if u.port else "")
                self.plain = urllib.parse.urlunsplit((u.scheme, host, u.path, u.query, ""))
            else:
                self.plain = self.root

    # ---- addresses
    def full(self, rel):
        """What ffmpeg opens for a file (rel uses "/"); web addresses keep their user name and password."""
        if self.web:
            return self.root + quote_rel(rel)
        return os.path.join(self.root, *rel.split("/"))

    def display(self, rel=""):
        if self.web:
            return self.plain + rel
        return os.path.join(self.root, *rel.split("/")) if rel else self.root

    # ---- Windows shares with their own user name and password
    _connected = set()

    def connect(self):
        user = str(self.spec.get("username") or "").strip()
        if not user or os.name != "nt" or not self.root.startswith("\\\\"):
            return
        share = "\\".join(self.root.split("\\")[:4])          # \\server\share
        if share.lower() in Place._connected:
            return
        import ctypes
        from ctypes import wintypes

        class NETRESOURCE(ctypes.Structure):
            _fields_ = [("dwScope", wintypes.DWORD), ("dwType", wintypes.DWORD), ("dwDisplayType", wintypes.DWORD),
                        ("dwUsage", wintypes.DWORD), ("lpLocalName", wintypes.LPWSTR), ("lpRemoteName", wintypes.LPWSTR),
                        ("lpComment", wintypes.LPWSTR), ("lpProvider", wintypes.LPWSTR)]
        nr = NETRESOURCE()
        nr.dwType = 1                                            # RESOURCETYPE_DISK
        nr.lpRemoteName = share
        rc = ctypes.windll.mpr.WNetAddConnection2W(ctypes.byref(nr), str(self.spec.get("password") or ""), user, 0)
        if rc in (0, 1219):        # connected; or already connected (1219: as another user, which may still work)
            Place._connected.add(share.lower())
            return
        raise JellyfinError(f"couldn't sign in to {share} as {user}: {ctypes.FormatError(rc).strip()} (error {rc})")

    # ---- reading
    def _req(self, url, method="GET"):
        h = {"User-Agent": "Bumperline"}
        if self.auth:
            h["Authorization"] = self.auth
        return urllib.request.Request(url, headers=h, method=method)

    def read(self, rel, limit=4 << 20):
        if self.web:
            with net.urlopen(self._req(self.plain + quote_rel(rel)), timeout=30) as r:
                return r.read(limit)
        with open(self.full(rel), "rb") as f:
            return f.read(limit)

    def walk(self, stop=None):
        """Every file under the folder: {rel: (size, mtime)} (web listings: size and date unknown, None)."""
        self.connect()
        out = {}
        if self.web:
            self._walk_web("", out, 0, set(), stop)
        else:
            if not os.path.isdir(self.root):
                raise JellyfinError(f"can't open the folder {self.root}" + (
                    " (if Bumperline runs as a Windows service or startup task, that account needs access to the share: "
                    "fill in a user name and password for it)" if self.root.startswith("\\\\") else ""))
            self._walk_disk(self.root, "", out, 0, stop)
        return out

    def _walk_disk(self, path, rel, out, depth, stop):
        if depth > MAX_DEPTH or len(out) >= MAX_FILES or (stop and stop.is_set()):
            return
        try:
            entries = sorted(os.scandir(path), key=lambda e: natural(e.name))
        except OSError as e:
            if depth == 0:
                raise JellyfinError(f"can't read the folder {path}: {e.strerror or e}") from e
            log.warning("skipped %s: %s", path, e)
            return
        for e in entries:
            if e.name.startswith(".") or e.name.startswith("@") or e.name in ("$RECYCLE.BIN", "System Volume Information"):
                continue
            r = f"{rel}{e.name}"
            try:
                if e.is_dir():
                    self._walk_disk(e.path, r + "/", out, depth + 1, stop)
                elif e.is_file():
                    st = e.stat()
                    out[r] = (st.st_size, int(st.st_mtime))
            except OSError:
                continue
            if len(out) >= MAX_FILES:
                return

    def _walk_web(self, rel, out, depth, seen, stop):
        if depth > MAX_DEPTH or len(out) >= MAX_FILES or rel in seen or (stop and stop.is_set()):
            return
        seen.add(rel)
        url = self.plain + quote_rel(rel)
        try:
            with net.urlopen(self._req(url), timeout=30) as r:
                ctype = r.headers.get("Content-Type") or ""
                body = r.read(8 << 20).decode("utf-8", "replace")
        except urllib.error.HTTPError as e:
            if depth == 0:
                raise JellyfinError(f"{self.plain} answered {e.code} {e.reason}" +
                                    (" (check the user name and password in the address)" if e.code in (401, 403) else "")) from e
            return
        except urllib.error.URLError as e:
            if depth == 0:
                raise JellyfinError(f"can't reach {self.plain}: {e.reason}") from e
            return
        if depth == 0 and "html" not in ctype.lower() and "<a " not in body.lower():
            raise JellyfinError(f"{self.plain} isn't a folder listing (turn on directory listing on that web server: "
                                "autoindex in nginx, Options +Indexes in Apache, file_server browse in Caddy)")
        base = urllib.parse.urlsplit(self.plain)
        subs = []
        for href in re.findall(r"""(?i)<a\s[^>]*href\s*=\s*["']([^"'#]+)["']""", body):
            href = href.strip()
            if not href or href.startswith(("?", "mailto:", "javascript:")):
                continue
            absu = urllib.parse.urlsplit(urllib.parse.urljoin(url, href))
            if absu.netloc.rsplit("@", 1)[-1] != base.netloc or absu.query:
                continue
            p = urllib.parse.unquote(absu.path)
            root_p = urllib.parse.unquote(base.path)
            if not p.startswith(root_p) or len(p) <= len(root_p):
                continue                                         # the parent folder, or somewhere else
            sub = p[len(root_p):]
            name = sub.rstrip("/").rsplit("/", 1)[-1]
            if name.startswith(".") or "/" in sub.rstrip("/")[len(rel):]:
                continue                                         # only this folder's own entries
            if sub.endswith("/"):
                subs.append(sub)
            else:
                out.setdefault(sub, (None, None))
        for sub in sorted(set(subs), key=natural):
            self._walk_web(sub, out, depth + 1, seen, stop)


# ------------------------------------------------------------------------------------------------ probing
def ffprobe_for(ffmpeg):
    """ffprobe next to this ffmpeg, if there is one."""
    p = Path(ffmpeg)
    if p.is_absolute():
        for name in ("ffprobe.exe", "ffprobe") if os.name == "nt" else ("ffprobe",):
            c = p.with_name(name)
            if c.is_file():
                return str(c)
    import shutil
    return shutil.which("ffprobe")          # (e.g. ffmpeg in /usr/local/bin, ffprobe from the system's package)


def video_size(ffmpeg, path):
    """(width, height) of a video file on this computer, or None (files listed before sizes were noted)."""
    fp = ffprobe_for(ffmpeg)
    if not fp or not os.path.isfile(path):
        return None
    try:
        r = subprocess.run([fp, "-v", "error", "-select_streams", "v:0", "-show_entries", "stream=width,height", "-of", "csv=p=0",
                            path], capture_output=True, text=True, timeout=20, creationflags=NO_WINDOW)
        w, h = (int(x) for x in r.stdout.strip().splitlines()[0].split(",")[:2])
        return w, h
    except (OSError, subprocess.SubprocessError, ValueError, IndexError):
        return None


def probe(ffmpeg, src, web=False):
    """{duration, streams: [...], chapters: [...], size} of a video (raises JellyfinError)."""
    fp = ffprobe_for(ffmpeg)
    net_opts = ["-rw_timeout", "20000000"] if web else []
    if fp:
        try:
            r = subprocess.run([fp, "-v", "error", "-print_format", "json", "-show_format", "-show_streams", "-show_chapters"]
                               + net_opts + ["-i", src], capture_output=True, timeout=90, creationflags=NO_WINDOW)
        except subprocess.TimeoutExpired as e:
            raise JellyfinError("reading the file took too long") from e
        if r.returncode != 0:
            raise JellyfinError(scrub((r.stderr.decode("utf-8", "replace").strip().splitlines() or ["unreadable"])[-1])[:200])
        d = json.loads(r.stdout or b"{}")
        fmt = d.get("format") or {}
        streams = []
        for s in d.get("streams") or []:
            t = {"video": "Video", "audio": "Audio", "subtitle": "Subtitle"}.get(s.get("codec_type"))
            if not t or (t == "Video" and (s.get("disposition") or {}).get("attached_pic")):
                continue
            tags, disp = s.get("tags") or {}, s.get("disposition") or {}
            streams.append({"t": t, "i": s.get("index"), "c": (s.get("codec_name") or "").lower(),
                            "l": "" if (tags.get("language") or "").lower() == "und" else (tags.get("language") or "").lower(), "n": tags.get("title") or "",
                            "d": bool(disp.get("default")), "f": bool(disp.get("forced")),
                            "hdr": (s.get("color_transfer") or "") in ("smpte2084", "arib-std-b67"), "ch": s.get("channels"),
                            "w": s.get("width"), "h": s.get("height")})
        chapters = sorted({round(float(c.get("start_time") or 0), 1) for c in d.get("chapters") or []})
        try:
            dur = float(fmt.get("duration") or 0)
        except ValueError:
            dur = 0
        if not dur:
            dur = max((float(s.get("duration") or 0) for s in d.get("streams") or [] if s.get("duration") not in (None, "N/A")), default=0)
        return {"duration": round(dur, 3), "streams": streams, "chapters": chapters,
                "size": int(fmt["size"]) if str(fmt.get("size") or "").isdigit() else None}
    # no ffprobe: what "ffmpeg -i" prints
    try:
        r = subprocess.run([ffmpeg, "-hide_banner"] + net_opts + ["-i", src], capture_output=True, timeout=90,
                           creationflags=NO_WINDOW)
    except subprocess.TimeoutExpired as e:
        raise JellyfinError("reading the file took too long") from e
    text = r.stderr.decode("utf-8", "replace")
    m = re.search(r"Duration:\s*(\d+):(\d\d):(\d\d(?:\.\d+)?)", text)
    if not m:
        raise JellyfinError(scrub((text.strip().splitlines() or ["unreadable"])[-1])[:200])
    dur = int(m.group(1)) * 3600 + int(m.group(2)) * 60 + float(m.group(3))
    streams = []
    for sm in re.finditer(r"Stream #0:(\d+)(?:\[[^\]]*\])?(?:\((\w+)\))?[^:]*:\s*(Video|Audio|Subtitle):\s*([\w-]+)([^\n]*)", text):
        if sm.group(3) == "Video" and "attached pic" in sm.group(5):
            continue
        streams.append({"t": sm.group(3), "i": int(sm.group(1)), "c": sm.group(4).lower(),
                        "l": "" if (sm.group(2) or "").lower() == "und" else (sm.group(2) or "").lower(), "n": "",
                        "d": "(default)" in sm.group(5), "f": "(forced)" in sm.group(5),
                        "hdr": "smpte2084" in sm.group(5) or "arib-std-b67" in sm.group(5), "ch": None})
    chapters = sorted({round(float(c), 1) for c in re.findall(r"Chapter #\d+:\d+: start (\d+(?:\.\d+)?)", text)})
    return {"duration": round(dur, 3), "streams": streams, "chapters": chapters, "size": None}


def sub_info(video_rel, name):
    """(lang, forced, default) from a sidecar subtitle's name ("Show S01E01.en.forced.srt"), or None if it isn't
    this video's."""
    stem = os.path.splitext(video_rel.rsplit("/", 1)[-1])[0]
    base, ext = os.path.splitext(name)
    if ext.lower() not in SUB_EXT or not (base == stem or base.startswith(stem + ".") or base.startswith(stem + "_")):
        return None
    lang, forced, default = "", False, False
    for tok in re.split(r"[._]", base[len(stem):].lower()):
        if tok in ("forced", "foreign"):
            forced = True
        elif tok == "default":
            default = True
        elif tok in ("sdh", "cc", "hi"):
            continue
        elif tok in LANGS:
            lang = LANGS[tok]
        elif len(tok) in (2, 3) and tok.isalpha() and not lang:
            lang = tok
    return lang, forced, default


# ------------------------------------------------------------------------------------------------ the client
class Folders:
    """Every folder in the settings ("folders": [{id, name, path, kind, username, password}])."""
    kind, label, prefix = "files", "Folders", PREFIX

    def __init__(self, folders, data_dir, ffmpeg=None):
        self.folders = [f for f in folders or [] if f.get("id") and str(f.get("path") or "").strip()]
        self.data_dir = Path(data_dir)
        self.ffmpeg = ffmpeg or (lambda: "ffmpeg")
        self.cache_dir = self.data_dir / "cache" / "folders"
        self._lock = threading.RLock()
        self._scan_locks = {f["id"]: threading.Lock() for f in self.folders}
        self._data = {}            # folder id -> {"at", "files": {rel: {...}}, "dirs": {...}, "nfo": {...}}
        self._items = {}           # folder id -> [items]
        self._by_id = {}           # raw id -> item
        self.status = {}           # folder id -> scan progress for the Settings page

    def folder(self, fid):
        f = next((f for f in self.folders if f["id"] == fid), None)
        if not f:
            raise JellyfinError(f"there's no folder {fid} in Settings → Folders any more")
        return f

    # ---- the cache on disk
    def _cache_path(self, fid):
        return self.cache_dir / f"{re.sub(r'[^A-Za-z0-9_-]', '_', fid)}.json"

    def _load(self, fid):
        """What's known about a folder, from memory or the cache file (without walking it)."""
        with self._lock:
            if fid in self._data:
                return self._data[fid]
            f = self.folder(fid)
            data = None
            try:
                data = json.loads(self._cache_path(fid).read_text("utf-8"))
                if data.get("path") != f["path"]:
                    data = None                           # the folder setting points somewhere else now
            except (OSError, ValueError):
                pass
            if data is None:
                return None
            data["at"] = 0                                # loaded, not walked: walk again before the next schedule
            self._data[fid] = data
            self._build(fid)
            return data

    def _save(self, fid, data):
        self.cache_dir.mkdir(parents=True, exist_ok=True)
        tmp = self._cache_path(fid).with_suffix(".tmp")
        tmp.write_text(json.dumps({k: v for k, v in data.items() if k != "at"}), "utf-8")
        tmp.replace(self._cache_path(fid))

    # ---- scanning
    def scan(self, fid, force=False, stop=None, walk=False):
        """Walk a folder and read any new or changed videos (force: every video again). Returns its items. A walk
        from the last few minutes is reused unless walk or force is set."""
        f = self.folder(fid)
        with self._scan_locks.setdefault(fid, threading.Lock()):
            old = self._load(fid) or {}
            if not (force or walk) and old.get("at") and time.time() - old["at"] < FRESH:
                return self._items.get(fid, [])
            place = Place(f)
            st = self.status[fid] = {"state": "listing", "found": 0, "done": 0, "total": 0, "failed": 0,
                                     "started": time.time(), "error": ""}
            try:
                listing = place.walk(stop)
            except JellyfinError as e:
                st.update(state="error", error=str(e))
                raise
            except Exception as e:
                st.update(state="error", error=scrub(e))
                raise JellyfinError(scrub(e)) from e
            files, dirs, nfos = {}, {}, {}
            videos = []
            for rel, (size, mtime) in listing.items():
                d, _, name = rel.rpartition("/")
                ext = os.path.splitext(name)[1].lower()
                slot = dirs.setdefault(d, {"img": [], "sub": [], "nfo": [], "vid": 0})
                if ext in VIDEO_EXT:
                    videos.append((rel, size, mtime))
                    slot["vid"] += 1
                elif ext in IMG_EXT:
                    slot["img"].append(name)
                elif ext in SUB_EXT:
                    slot["sub"].append(name)
                elif ext == ".nfo":
                    slot["nfo"].append(name)
                    prev = (old.get("nfo") or {}).get(rel)
                    if prev and (prev.get("m") == mtime or mtime is None):
                        nfos[rel] = prev
                    else:
                        try:
                            nfos[rel] = {"m": mtime, "d": parse_nfo(place.read(rel, 1 << 20))}
                        except Exception:
                            nfos[rel] = {"m": mtime, "d": {}}
            st.update(state="reading", found=len(videos), total=len(videos))
            todo = []
            for rel, size, mtime in videos:
                prev = (old.get("files") or {}).get(rel)
                if prev and not force and (prev.get("size"), prev.get("mtime")) == (size, mtime) and "p" in prev:
                    files[rel] = prev                     # unchanged (an unreadable file isn't tried again until it changes)
                    st["done"] += 1
                    if not prev["p"]:
                        st["failed"] += 1
                else:
                    todo.append((rel, size, mtime))
            ff = self.ffmpeg() if callable(self.ffmpeg) else self.ffmpeg

            def one(job):
                rel, size, mtime = job
                if stop and stop.is_set():
                    return rel, None
                try:
                    return rel, {"size": size, "mtime": mtime, "p": probe(ff, place.full(rel), place.web)}
                except Exception as e:
                    return rel, {"size": size, "mtime": mtime, "p": None, "err": scrub(e)[:200]}
            saved = time.time()
            with concurrent.futures.ThreadPoolExecutor(max_workers=4 if place.web else 6) as ex:
                for rel, entry in ex.map(one, todo):
                    st["done"] += 1
                    if entry is None:
                        continue
                    files[rel] = entry
                    if not entry["p"]:
                        st["failed"] += 1
                        log.info("couldn't read %s: %s", place.display(rel), entry.get("err"))
                    if time.time() - saved > 30:          # a big first scan: keep what's done so far
                        self._save(fid, {"path": f["path"], "files": dict(old.get("files") or {}, **files),
                                         "dirs": dirs, "nfo": nfos})
                        saved = time.time()
            data = {"path": f["path"], "files": files, "dirs": dirs, "nfo": nfos, "at": time.time()}
            with self._lock:
                self._data[fid] = data
                items = self._build(fid)
            self._save(fid, data)
            shows = len({i["series_id"] for i in items if i["type"] == "Episode"})
            st.update(state="done", finished=time.time(), items=len(items), shows=shows,
                      episodes=sum(1 for i in items if i["type"] == "Episode"),
                      movies=sum(1 for i in items if i["type"] == "Movie"),
                      other=sum(1 for i in items if i["type"] not in ("Episode", "Movie")),
                      hours=round(sum(i["duration"] for i in items) / 3600, 1),
                      minutes=round(sum(i["duration"] for i in items) / 60))
            log.info("folder %s: %d videos (%d new or changed, %d unreadable)", f.get("name") or f["path"], len(items),
                     len(todo), st["failed"])
            return items

    def _build(self, fid):
        """The folder's items from what's been read (names, .nfo files, probe results)."""
        f = self.folder(fid)
        data = self._data.get(fid) or {}
        kind = f.get("kind") if f.get("kind") in KINDS else "auto"
        nfo = {rel: (v or {}).get("d") or {} for rel, v in (data.get("nfo") or {}).items()}
        items = []
        for rel, e in (data.get("files") or {}).items():
            p = e.get("p")
            if not p or (p.get("duration") or 0) < 1:
                continue
            info = parse_name(rel, kind)
            d, _, name = rel.rpartition("/")
            stem = os.path.splitext(name)[0]
            own = nfo.get(f"{d}/{stem}.nfo" if d else f"{stem}.nfo") or {}
            if not own and (data.get("dirs") or {}).get(d, {}).get("vid") == 1:
                own = nfo.get(f"{d}/movie.nfo" if d else "movie.nfo") or {}
            raw = hashlib.sha1(f"{fid}|{rel}".encode("utf-8")).hexdigest()[:16]
            it = {"id": PREFIX + raw, "type": info["type"], "year": info["year"], "artists": info["artists"],
                  "overview": "", "genres": [], "rating": "", "premiere": "", "season": info["season"],
                  "episode": info["episode"], "series_id": "", "episode_title": "", "title": info["title"]}
            if info["type"] == "Episode":
                show_dir = info["show_dir"] or ""
                shownfo = nfo.get(f"{show_dir}/tvshow.nfo" if show_dir else "tvshow.nfo") or {}
                show = shownfo.get("title") or own.get("show") or info["show"] or \
                    (split_year(show_dir.rsplit("/", 1)[-1])[0] if show_dir else (f.get("name") or "Shows"))
                it.update(title=show, episode_title=own.get("title") or info["episode_title"],
                          series_id=PREFIX + "s" + hashlib.sha1(f"{fid}|{show_dir}|{show.lower()}".encode("utf-8")).hexdigest()[:15],
                          season=own.get("season", it["season"]), episode=own.get("episode", it["episode"]),
                          overview=own.get("plot") or shownfo.get("plot") or "",
                          genres=own.get("genres") or shownfo.get("genres") or [],
                          rating=own.get("rating") or shownfo.get("rating") or "",
                          year=info["year"] or shownfo.get("year"))
                it["_show_dir"] = show_dir
            else:
                it.update(title=own.get("title") or it["title"] or stem, year=own.get("year") or it["year"],
                          overview=own.get("plot") or "", genres=own.get("genres") or [], rating=own.get("rating") or "",
                          artists=own.get("artists") or it["artists"])
            if not it["episode_title"] and info["type"] == "Episode" and it["episode"] is None:
                it["episode_title"] = tidy(stem)
            dur = float(p["duration"])
            it.update(duration=round(dur, 3), premiere=own.get("premiered") or "", image_id=PREFIX + raw,
                      path=Place(f).full(rel), location="", overview=(it["overview"] or "")[:600],
                      chapters=[c for c in p.get("chapters") or [] if 30 < c < dur - 30],
                      studio=own.get("studio") or "", _rel=rel, _folder=fid)
            items.append(it)
        # shows: unnumbered episodes get their place in the folder as their number
        by_show = {}
        for it in items:
            if it["type"] == "Episode":
                by_show.setdefault(it["series_id"], []).append(it)
        for eps in by_show.values():
            eps.sort(key=lambda i: (i["season"] if i["season"] is not None else 9999,
                                    i["episode"] if i["episode"] is not None else 99999, natural(i["_rel"])))
            if any(i["episode"] is None for i in eps):
                n = {}
                for i in eps:
                    s = i["season"] if i["season"] is not None else 1
                    n[s] = n.get(s, 0) + 1
                    if i["episode"] is None:
                        i["season"], i["episode"] = s, n[s]
        items.sort(key=lambda i: natural(i["_rel"]))
        with self._lock:
            self._items[fid] = items
            for raw in [k for k, v in self._by_id.items() if v["_folder"] == fid]:
                del self._by_id[raw]                          # (files that are gone)
            for i in items:
                self._by_id[i["id"][len(PREFIX):]] = i
        return items

    def items(self, fid, fresh=True):
        """A folder's items: walked again if it's been a while (fresh), else what's known."""
        if fresh:
            return self.scan(fid)
        if self._load(fid) is None:
            return self.scan(fid)
        return self._items.get(fid, [])

    def _find(self, raw):
        """(folder, item) for an id."""
        with self._lock:
            hit = self._by_id.get(raw)
        if not hit:
            for f in self.folders:
                if f["id"] not in self._data:
                    try:
                        self._load(f["id"])
                    except JellyfinError:
                        pass
            with self._lock:
                hit = self._by_id.get(raw)
        if not hit:
            raise JellyfinError("that file isn't in any of the folders any more")
        return self.folder(hit["_folder"]), hit

    # ---- the media-server interface
    def identity(self):
        import socket
        host = socket.gethostname()
        return "folders@" + host.lower(), f"Folders on {host}"

    def test(self):
        return {"server": "Folders", "folders": [f.get("name") or f["path"] for f in self.folders]}

    def libraries(self):
        return [{"id": f["id"], "name": f.get("name") or f["path"]} for f in self.folders]

    def list_sources(self, kind, search=""):
        if kind == "library":
            res = self.libraries()
        else:
            res, seen = [], set()
            for f in self.folders:
                try:
                    its = self.items(f["id"], fresh=False)
                except JellyfinError as e:
                    log.warning("folder %s: %s", f.get("name") or f["path"], e)
                    continue
                fname = f.get("name") or f["path"]
                for it in its:
                    if kind == "series" and it["type"] == "Episode" and it["series_id"] not in seen:
                        seen.add(it["series_id"])
                        res.append({"id": it["series_id"], "name": it["title"] + (f" ({it['year']})" if it.get("year") else "")})
                    elif kind == "genre":
                        for g in it["genres"]:
                            if g.lower() not in seen:
                                seen.add(g.lower())
                                res.append({"id": g, "name": g})
                    elif kind == "folder":
                        d = it["_rel"].rpartition("/")[0]
                        parts = d.split("/") if d else []
                        for n in range(1, len(parts) + 1):
                            sub = "/".join(parts[:n])
                            key = f"{f['id']}:{sub}"
                            if key not in seen:
                                seen.add(key)
                                res.append({"id": key, "name": f"{fname} / {sub.replace('/', ' / ')}"})
                if kind not in ("series", "genre", "folder"):
                    raise JellyfinError(f"Folders can't be chosen by {kind}")
        if search:
            res = [r for r in res if search.lower() in r["name"].lower()]
        return sorted(res, key=lambda r: natural(r["name"]))

    def resolve_source(self, src, item_types=None):
        kind, sid, name = src.get("type"), str(src.get("id") or ""), src.get("name")
        if kind == "library":
            return list(self.items(sid))
        if kind == "folder":
            fid, _, sub = sid.partition(":")
            pre = sub.rstrip("/") + "/"
            return [i for i in self.items(fid) if i["_rel"].startswith(pre)]
        out = []
        for f in self.folders:
            try:
                its = self.items(f["id"])
            except JellyfinError as e:
                log.warning("folder %s: %s", f.get("name") or f["path"], e)
                continue
            if kind == "series":
                out += [i for i in its if i["series_id"] == sid]
            elif kind == "genre":
                g = (name or sid).lower()
                out += [i for i in its if g in (x.lower() for x in i["genres"])]
            else:
                raise JellyfinError(f"Folders can't be chosen by {kind}")
        if kind == "series":
            out.sort(key=lambda i: (i["season"] if i["season"] is not None else 9999, i["episode"] or 0, natural(i["_rel"])))
        return out

    def normalize(self, raw):
        return {k: v for k, v in raw.items() if not k.startswith("_") and k != "studio"}

    def item_details(self, raw):
        """The item in Jellyfin's shape (MediaStreams, MediaSources, Path, Studios, Chapters)."""
        f, it = self._find(raw)
        data = self._data.get(f["id"]) or {}
        e = (data.get("files") or {}).get(it["_rel"]) or {}
        p = e.get("p") or {}
        streams = [{"Type": s["t"], "Index": s["i"], "Codec": s["c"], "Language": s["l"], "IsDefault": s["d"],
                    "IsForced": s["f"], "IsExternal": False, "IsTextSubtitleStream": s["t"] == "Subtitle" and s["c"] in TEXT_SUBS,
                    "DisplayTitle": s["n"], "VideoRange": "HDR" if s.get("hdr") else "SDR", "Channels": s.get("ch"),
                    "Width": s.get("w"), "Height": s.get("h")}
                   for s in p.get("streams") or []]
        d = it["_rel"].rpartition("/")[0]
        n = 0
        for name in sorted((data.get("dirs") or {}).get(d, {}).get("sub") or [], key=natural):
            info = sub_info(it["_rel"], name)
            if not info:
                continue
            n += 1
            lang, forced, default = info
            ext = os.path.splitext(name)[1].lower().lstrip(".")
            try:                                  # (replacing the file is noticed: streamer's subtitle cache)
                st = os.stat(os.path.join(f["path"], *(f"{d}/{name}" if d else name).split("/")))
                stamp = f"{st.st_size}:{int(st.st_mtime)}"
            except (OSError, KeyError, TypeError):
                stamp = ""
            streams.append({"Stamp": stamp, "Type": "Subtitle", "Index": 1000 + n, "Codec": {"srt": "subrip", "vtt": "webvtt"}.get(ext, ext),
                            "Language": lang, "IsDefault": default, "IsForced": forced, "IsExternal": True,
                            "IsTextSubtitleStream": True, "DisplayTitle": name, "VideoRange": "SDR",
                            "Path": f"{d}/{name}" if d else name})
        return {"Id": raw, "Name": it["title"], "Path": it["path"], "MediaStreams": streams,
                "MediaSources": [{"Id": raw, "Size": e.get("size") or p.get("size") or e.get("mtime")}],
                "ProductionYear": it.get("year"), "Studios": [{"Name": it["studio"]}] if it.get("studio") else [],
                "Chapters": [{"StartPositionTicks": int(c * 1e7)} for c in p.get("chapters") or []]}

    def stream(self, raw, item=None):
        """(what ffmpeg opens, None). A file that isn't in the folders any more (removed, or the folder replaced) still
        gets the address the schedule has for it, so it fails in ffmpeg like any missing file and the channel moves on
        to the next program."""
        try:
            f, it = self._find(raw)
        except JellyfinError:
            return (item or {}).get("path") or f"missing-file-{raw}", None
        place = Place(f)
        try:
            place.connect()
        except JellyfinError as e:
            log.warning("%s", e)
        return place.full(it["_rel"]), None

    def subtitle_bytes(self, raw, info, sub, fmt):
        f, it = self._find(raw)
        place = Place(f)
        if sub.get("path"):                                   # a subtitle file next to the video
            data = place.read(sub["path"])
            ext = os.path.splitext(sub["path"])[1].lower()
            if (ext == ".srt" and fmt == "srt") or (ext in (".ass", ".ssa") and fmt == "ass"):
                return data
            return self._convert(data, ext, fmt)
        # a track inside the video: taken out with ffmpeg in the background (it reads the whole file)
        out = self.data_dir / "cache" / "subs" / f"files-{raw}-{sub['index']}.{fmt}"
        if out.is_file() and out.stat().st_size:
            return out.read_bytes()
        done = _extract(self.ffmpeg() if callable(self.ffmpeg) else self.ffmpeg, place.full(it["_rel"]), sub["index"],
                        fmt, out, f"{f.get('name')}: {it['_rel']}")
        done.wait(2)
        if out.is_file() and out.stat().st_size:
            return out.read_bytes()
        raise JellyfinError("taking the subtitles out of the video file; they show from the next time this plays")

    def fonts(self, raw, info):
        """[(file name, bytes)] of the fonts attached to the video file (they sit in its header: this is quick)."""
        from .jellyfin import is_font
        f, it = self._find(raw)
        src = Place(f).full(it["_rel"])
        ff = self.ffmpeg() if callable(self.ffmpeg) else self.ffmpeg
        fp = ffprobe_for(ff)
        want = None
        if fp:
            r = subprocess.run([fp, "-v", "error", "-select_streams", "t", "-show_entries",
                                "stream=codec_name:stream_tags=filename,mimetype", "-of", "json", src],
                               capture_output=True, timeout=60, creationflags=NO_WINDOW)
            if r.returncode == 0:
                atts = json.loads(r.stdout or b"{}").get("streams") or []
                want = [n for n, a in enumerate(atts) if is_font((a.get("tags") or {}).get("filename"),
                                                                 (a.get("tags") or {}).get("mimetype"), a.get("codec_name"))]
                names = {n: (a.get("tags") or {}).get("filename") or f"font{n}" for n, a in enumerate(atts)}
        tmp = Path(tempfile.mkdtemp(prefix="bl-fonts-"))
        try:
            def dump(ns):                                   # (our own file names, never the file's: it could be a path)
                args = [x for n in ns for x in (f"-dump_attachment:t:{n}", str(tmp / f"a{n}.font"))]
                return subprocess.run([ff, "-v", "error", "-nostdin", "-y", *args, "-i", src, "-t", "0", "-f", "null", "-"],
                                      capture_output=True, timeout=120, creationflags=NO_WINDOW)
            if want is None:                                # (no ffprobe: one at a time until there are no more)
                names, want = {}, []
                for n in range(40):
                    dump([n])
                    if not (tmp / f"a{n}.font").is_file():
                        break
                    head = (tmp / f"a{n}.font").read_bytes()[:4]
                    if head in (b"\x00\x01\x00\x00", b"OTTO", b"ttcf", b"true"):
                        want.append(n)
            elif want:
                dump(want)
            return [(names.get(n) or f"font{n}", (tmp / f"a{n}.font").read_bytes())
                    for n in want if (tmp / f"a{n}.font").is_file()]
        finally:
            shutil.rmtree(tmp, ignore_errors=True)

    def _convert(self, data, ext, fmt):
        ff = self.ffmpeg() if callable(self.ffmpeg) else self.ffmpeg
        r = subprocess.run([ff, "-v", "error", "-f", {".vtt": "webvtt", ".ass": "ass", ".ssa": "ass"}.get(ext, "srt"),
                            "-i", "pipe:0", "-f", "ass" if fmt == "ass" else "srt", "pipe:1"],
                           input=data, capture_output=True, timeout=60, creationflags=NO_WINDOW)
        if r.returncode or not r.stdout:
            raise JellyfinError("couldn't convert the subtitle file")
        return r.stdout

    def _art(self, f, it, wide):
        """The best picture next to the video, as (rel) or None."""
        data = self._data.get(f["id"]) or {}
        dirs = data.get("dirs") or {}
        d, _, name = it["_rel"].rpartition("/")
        stem = os.path.splitext(name)[0]

        def pick(folder, names):
            have = {n.lower(): n for n in (dirs.get(folder) or {}).get("img") or []}
            for want in names:
                for ext in (".jpg", ".jpeg", ".png", ".webp"):
                    hit = have.get((want + ext).lower())
                    if hit:
                        return f"{folder}/{hit}" if folder else hit
            return None
        own_dir = (dirs.get(d) or {}).get("vid", 0) <= 1
        if it["type"] == "Episode":
            sd = it.get("_show_dir") or ""
            if wide:
                return pick(d, [f"{stem}-thumb", stem, f"{stem}-fanart"]) or pick(sd, ["fanart", "backdrop", "background", "landscape"])
            return pick(sd, ["poster", "folder", "cover", "show"]) or pick(d, [f"{stem}-thumb", stem])
        if wide:
            return pick(d, [f"{stem}-fanart", f"{stem}-thumb", f"{stem}-landscape"] +
                        (["fanart", "backdrop", "background", "landscape"] if own_dir else []))
        return pick(d, [f"{stem}-poster", stem, f"{stem}-cover"] + (["poster", "folder", "cover", "movie"] if own_dir else []))

    def image_bytes(self, raw, h, wide=False):
        """A JPEG at most h pixels tall: a picture next to the video if there is one, else a frame from it."""
        from PIL import Image
        f, it = self._find(raw)
        place = Place(f)
        rel = self._art(f, it, wide)
        data = None
        if rel:
            try:
                data = place.read(rel, 20 << 20)
            except Exception:
                data = None
        if data is None:
            ff = self.ffmpeg() if callable(self.ffmpeg) else self.ffmpeg
            at = min(max(it["duration"] * 0.12, 3), 600) if it["duration"] > 6 else 0
            for seek in ([at, 0] if at else [0]):     # (a web server that can't jump into a file: the first frame)
                r = subprocess.run([ff, "-v", "error"] + (["-ss", f"{seek:.1f}"] if seek else []) +
                                   ["-i", place.full(it["_rel"]), "-frames:v", "1", "-vf", f"scale=-2:{int(h)}",
                                    "-f", "image2", "-c:v", "mjpeg", "pipe:1"],
                                   capture_output=True, timeout=60, creationflags=NO_WINDOW)
                if r.returncode == 0 and r.stdout:
                    data = r.stdout
                    break
            if data is None:
                raise JellyfinError("no picture for this video")
        im = Image.open(io.BytesIO(data)).convert("RGB")
        if not rel and not wide and it["type"] != "Episode":     # a frame in a poster spot: its middle, poster-shaped
            w = int(im.height * 2 / 3)
            if w < im.width:
                x = (im.width - w) // 2
                im = im.crop((x, 0, x + w, im.height))
        if im.height > h:
            im = im.resize((max(1, int(im.width * h / im.height)), int(h)), Image.LANCZOS)
        buf = io.BytesIO()
        im.save(buf, "JPEG", quality=86)
        return buf.getvalue()


_extracting = {}
_ext_lock = threading.Lock()


def _extract(ffmpeg, src, index, fmt, out, what):
    """Pull one subtitle track out of a video in the background; returns an Event set when it's done."""
    key = str(out)
    with _ext_lock:
        hit = _extracting.get(key)
        if hit and (not hit[1].is_set() or hit[0] > time.time() - 3600):
            return hit[1]
        done = threading.Event()
        _extracting[key] = (time.time(), done)

    def run():
        try:
            out.parent.mkdir(parents=True, exist_ok=True)
            tmp = out.with_name(out.name + ".part")
            r = subprocess.run([ffmpeg, "-v", "error", "-y", "-i", src, "-map", f"0:{int(index)}",
                                "-f", "ass" if fmt == "ass" else "srt", str(tmp)], capture_output=True, timeout=1800,
                               creationflags=NO_WINDOW)
            if r.returncode == 0 and tmp.is_file() and tmp.stat().st_size:
                tmp.replace(out)
            else:
                log.warning("couldn't take subtitles out of %s: %s", what, r.stderr[-300:].decode("utf-8", "replace"))
                tmp.unlink(missing_ok=True)
        except Exception as e:
            log.warning("couldn't take subtitles out of %s: %s", what, e)
        finally:
            done.set()
    threading.Thread(target=run, daemon=True, name="folder-subs").start()
    return done


# ------------------------------------------------------------------------------------------------ browsing
def browse(path=""):
    """Folders on this computer, for the folder picker: {path, parent, dirs: [{name, path}], videos}."""
    path = str(path or "").strip()
    if not path:
        if os.name == "nt":
            drives = [f"{d}:\\" for d in string.ascii_uppercase if os.path.exists(f"{d}:\\")]
            return {"path": "", "parent": None, "dirs": [{"name": d, "path": d} for d in drives], "videos": 0}
        path = "/"
    if is_web(path):
        raise JellyfinError("web addresses can't be browsed here; type the address of the listing")
    p = os.path.abspath(path)
    try:
        entries = sorted(os.scandir(p), key=lambda e: natural(e.name))
    except OSError as e:
        raise JellyfinError(f"can't open {p}: {e.strerror or e}") from e
    dirs, videos, pics = [], 0, 0
    picture_ext = {".jpg", ".jpeg", ".png", ".webp", ".bmp", ".gif", ".tif", ".tiff", ".jfif"}
    for e in entries:
        if e.name.startswith(".") or e.name in ("$RECYCLE.BIN", "System Volume Information"):
            continue
        try:
            if e.is_dir():
                dirs.append({"name": e.name, "path": e.path})
            elif os.path.splitext(e.name)[1].lower() in VIDEO_EXT:
                videos += 1
            elif os.path.splitext(e.name)[1].lower() in picture_ext:
                pics += 1
        except OSError:
            continue
    parent = os.path.dirname(p.rstrip("\\/")) if p.rstrip("\\/") else None
    if os.name == "nt" and re.fullmatch(r"[A-Za-z]:\\?", p):
        parent = ""
    elif parent == p:
        parent = None
    return {"path": p, "parent": parent, "dirs": dirs[:2000], "videos": videos, "pictures": pics}
