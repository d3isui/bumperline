"""Pictures channels: a slideshow of photos from folders (and single files) on this computer, with transitions,
slow pans and zooms, captions and music.

How it plays: the session (streamer.PicturesSession) asks plan() for the next stretch of pictures, prepare() turns
each one into a screen-ready JPEG (turned the right way up, fitted, with a blurred copy behind it), and
ffmpeg.Builder.slideshow() makes one ffmpeg run of it all: the pans and zooms, the transitions, the captions, the
channel's clock and logo, and the music. Stretches follow each other seamlessly: each one starts with the last
picture of the one before, mid-transition, and the music carries on where it was.
"""
import hashlib
import json
import logging
import os
import random
import re
import threading
import time
from datetime import datetime
from pathlib import Path

from PIL import Image, ImageFilter, ImageOps

from . import i18n
from .config import CHANNEL_DEFAULT
from .ffmpeg import music_length
from .loudness import AUDIO_EXT

log = logging.getLogger("pictures")

EXTS = {".jpg", ".jpeg", ".png", ".webp", ".bmp", ".gif", ".tif", ".tiff", ".jfif"}
SKIP_DIRS = {"@eadir", ".thumbnails", "thumbs", ".trash", "$recycle.bin", ".picasaoriginals", "#recycle", ".git"}
MIN_SIDE = 320               # smaller pictures are icons and thumbnails, not photos
CANVAS = 1.25                # pans and zooms work on a picture this much bigger than the screen, so they stay sharp

DEFAULTS = CHANNEL_DEFAULT["pictures"]      # (see config.py)

# ffmpeg's xfade transitions (all there since ffmpeg 4.4). The ones with a direction get a random one each time.
TRANSITIONS = {
    "fade": ["fade"], "fadeblack": ["fadeblack"], "fadewhite": ["fadewhite"], "dissolve": ["dissolve"],
    "slide": ["slideleft", "slideright", "slideup", "slidedown"],
    "smooth": ["smoothleft", "smoothright", "smoothup", "smoothdown"],
    "wipe": ["wipeleft", "wiperight", "wipeup", "wipedown"],
    "circle": ["circleopen", "circleclose"], "radial": ["radial"], "zoom": ["zoomin"], "pixelize": ["pixelize"],
    "blur": ["hblur"], "squeeze": ["squeezeh", "squeezev"], "gray": ["fadegrays"],
}
RANDOM_MIX = ["fade", "fadeblack", "dissolve", "slide", "smooth", "wipe", "circle", "radial", "zoom", "blur"]
ORDERS = ("shuffle", "name", "oldest", "newest", "memories")
FITS = ("blur", "black", "fill")
CAPTIONS = ("none", "date", "folder", "name", "folder_date")


def config(ch):
    p = dict(DEFAULTS)
    p.update({k: v for k, v in (ch.get("pictures") or {}).items() if v is not None})
    try:
        p["seconds"] = max(2.0, min(600.0, float(p["seconds"])))
    except (TypeError, ValueError):
        p["seconds"] = DEFAULTS["seconds"]
    try:
        p["transition_seconds"] = max(0.0, min(5.0, float(p["transition_seconds"])))
    except (TypeError, ValueError):
        p["transition_seconds"] = 1.0
    if p["transition"] == "cut":
        p["transition_seconds"] = 0.0
    p["transition_seconds"] = min(p["transition_seconds"], p["seconds"] / 2)
    for k, ok in (("order", ORDERS), ("fit", FITS), ("caption", CAPTIONS)):
        if p[k] not in ok:
            p[k] = DEFAULTS[k]
    p["paths"] = [str(x).strip() for x in (p.get("paths") or []) if str(x).strip()]
    return p


# ------------------------------------------------------------------------------------------------ finding pictures
def taken(path):
    """When a photo was taken (EXIF), as a timestamp, or None."""
    try:
        with Image.open(path) as im:
            ex = im.getexif()
            raw = ex.get_ifd(0x8769).get(36867) or ex.get_ifd(0x8769).get(36868) or ex.get(306)
    except Exception:
        return None
    if not raw:
        return None
    m = re.match(r"(\d{4})[:\-](\d\d)[:\-](\d\d)[ T](\d\d):(\d\d):(\d\d)", str(raw).strip())
    if not m or m.group(1) in ("0000", "1970"):
        return None
    try:
        return datetime(*map(int, m.groups())).timestamp()
    except ValueError:
        return None


class Library:
    """The pictures a channel's paths hold, with when each was taken (read once, cached in data/cache/pictures)."""

    RESCAN = 900             # look for new pictures every 15 minutes

    def __init__(self, data_dir):
        self.dir = Path(data_dir) / "cache" / "pictures"
        self.lock = threading.Lock()
        self.scans = {}      # key -> {"at", "items": [(path, mtime, taken)], "busy", "error", "missing"}
        self._dates = None

    def _date_cache(self):
        if self._dates is None:
            try:
                self._dates = json.loads((self.dir / "dates.json").read_text("utf-8"))
            except (OSError, ValueError):
                self._dates = {}
        return self._dates

    def _save_dates(self):
        try:
            self.dir.mkdir(parents=True, exist_ok=True)
            tmp = self.dir / "dates.json.tmp"
            with self.lock:
                text = json.dumps(self._dates)
            tmp.write_text(text, "utf-8")
            os.replace(tmp, self.dir / "dates.json")
        except OSError as e:
            log.warning("couldn't save the picture dates: %s", e)

    @staticmethod
    def key(cfg):
        return json.dumps([cfg["paths"], cfg["subfolders"]])

    def items(self, cfg, wait=False):
        """[(path, mtime, taken or None)] for these settings: what's known now, and a scan in the background when
        it's due. wait=True: if nothing is known yet, list the files now (quick) and read their dates afterwards."""
        k = self.key(cfg)
        with self.lock:
            s = self.scans.get(k)
            due = not s or (time.time() - s["at"] > self.RESCAN and not s.get("busy"))
            if due:
                s = self.scans.setdefault(k, {"at": 0, "items": [], "missing": []})
                s["busy"] = True
        if due:
            if wait and not s["items"]:
                found, missing = self._list(cfg)
                if len(found) <= 1500:                  # few enough to read their dates now (a few seconds at most)
                    self._scan(k, cfg)
                    return list(self.scans[k]["items"])
                dates = self._date_cache()
                quick = []
                for path in found:
                    c = dates.get(path)
                    if c and c[2]:
                        continue
                    try:
                        mt = int(os.stat(path).st_mtime)
                    except OSError:
                        continue
                    quick.append((path, mt, c[1] if c and c[0] == mt else None))
                with self.lock:
                    self.scans[k].update(items=quick, missing=missing)
            threading.Thread(target=self._scan, args=(k, cfg), daemon=True, name="pictures-scan").start()
        return list(self.scans[k]["items"])

    def status(self, cfg):
        s = self.scans.get(self.key(cfg)) or {}
        return {"count": len(s.get("items") or []), "missing": s.get("missing") or [], "busy": bool(s.get("busy")),
                "at": s.get("at") or 0}

    @staticmethod
    def _list(cfg):
        found, missing = [], []
        for p in cfg["paths"]:
            if os.path.isfile(p):
                if os.path.splitext(p)[1].lower() in EXTS:
                    found.append(p)
                continue
            if not os.path.isdir(p):
                missing.append(p)
                continue
            for root, dirs, files in os.walk(p):
                dirs[:] = sorted(d for d in dirs if not d.startswith(".") and d.lower() not in SKIP_DIRS) \
                    if cfg["subfolders"] else []
                for f in files:
                    if not f.startswith(".") and os.path.splitext(f)[1].lower() in EXTS:
                        found.append(os.path.join(root, f))
        return list(dict.fromkeys(found)), missing     # (a file listed twice, or inside two chosen folders)

    def _scan(self, k, cfg):
        try:
            found, missing = self._list(cfg)
            dates = self._date_cache()
            out, changed = [], 0
            for path in found:
                try:
                    st = os.stat(path)
                except OSError:
                    continue
                if st.st_size < 2000:
                    continue
                c = dates.get(path)
                if not c or c[0] != int(st.st_mtime):
                    small = False
                    try:
                        with Image.open(path) as im:
                            small = max(im.size) < MIN_SIDE
                    except Exception:
                        small = True                    # not a picture Pillow can open (HEIC, a broken file...)
                    c = dates[path] = [int(st.st_mtime), None if small else taken(path), 1 if small else 0]
                    changed += 1
                    if changed % 500 == 0:              # a big first scan: what's read so far is usable already
                        with self.lock:
                            have = {o[0] for o in out}
                            self.scans[k]["items"] = out + [i for i in self.scans[k]["items"] if i[0] not in have]
                if c[2]:
                    continue
                out.append((path, int(st.st_mtime), c[1]))
            if changed:
                live = set(found)
                for p in [p for p in dates if p not in live and any(p.startswith(r) for r in cfg["paths"])]:
                    dates.pop(p, None)
                self._save_dates()
            with self.lock:
                self.scans[k] = {"at": time.time(), "items": out, "missing": missing, "busy": False}
            log.info("pictures: %d in %s%s", len(out), ", ".join(cfg["paths"]),
                     f" (not found: {', '.join(missing)})" if missing else "")
        except Exception as e:
            log.exception("reading the pictures failed")
            with self.lock:
                s = self.scans.setdefault(k, {"at": 0, "items": [], "missing": []})
                s.update(at=time.time(), busy=False, error=str(e))


def order(items, how, seed=None):
    """The pictures in the order they're shown. `seed`: a shuffle stays the same for the same seed."""
    if how == "name":
        return sorted(items, key=lambda i: [int(t) if t.isdigit() else t.lower() for t in re.split(r"(\d+)", i[0])])
    when = lambda i: i[2] or i[1]                       # taken, else the file's date
    if how == "oldest":
        return sorted(items, key=when)
    if how == "newest":
        return sorted(items, key=when, reverse=True)
    rnd = random.Random(seed)
    out = list(items)
    rnd.shuffle(out)
    if how == "memories":
        # this week of the year in other years first (oldest year first), then everything else
        today = datetime.now()
        doy = today.timetuple().tm_yday

        def near(i):
            if not i[2]:
                return False
            d = datetime.fromtimestamp(i[2])
            return d.year != today.year and min(abs(d.timetuple().tm_yday - doy), 365 - abs(d.timetuple().tm_yday - doy)) <= 3
        first = sorted((i for i in out if near(i)), key=when)
        out = first + [i for i in out if not near(i)]
    return out


class Queue:
    """Which picture and song come next, kept in data/state so a restart carries on instead of starting over."""

    def __init__(self, data_dir, cid):
        self.path = Path(data_dir) / "state" / f"pictures-{cid}.json"
        try:
            self.st = json.loads(self.path.read_text("utf-8"))
        except (OSError, ValueError):
            self.st = {}

    def save(self):
        try:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            tmp = self.path.with_suffix(".tmp")
            tmp.write_text(json.dumps(self.st), "utf-8")
            os.replace(tmp, self.path)
        except OSError:
            pass

    def next_pictures(self, items, how, n, src=""):
        """The next n pictures. Each round goes through every picture once (a new shuffle each round); the order
        picks up after the last one shown."""
        if not items:
            return []
        out = []
        by_path = {i[0]: i for i in items}
        # a new round when the order or the folders change (and each day for memories)
        rnd_key = f"{how}|{hashlib.sha1(src.encode()).hexdigest()[:8]}" + (f"|{datetime.now().date()}" if how == "memories" else "")
        for _ in range(n):
            if self.st.get("how") != rnd_key or self.st.get("round") is None:
                self.st.update(how=rnd_key, round=random.randrange(1 << 30), shown=[])
            seq = order(items, how, self.st["round"])
            shown = set(self.st.get("shown") or [])
            nxt = next((i for i in seq if i[0] not in shown), None)
            if nxt is None:                                      # all shown: a new round
                last = self.st.get("last")
                self.st.update(round=random.randrange(1 << 30), shown=[])
                seq = order(items, how, self.st["round"])
                nxt = seq[0] if len(seq) < 2 or seq[0][0] != last else seq[1]
            self.st.setdefault("shown", []).append(nxt[0])
            self.st["last"] = nxt[0]
            out.append(by_path.get(nxt[0], nxt))
        if len(self.st["shown"]) > 50000:
            self.st["shown"] = self.st["shown"][-50000:]
        return out

    def music(self, ffmpeg, path, seconds):
        """Pieces of music covering `seconds`: [(file, start, length)], carrying on from where the last stretch
        stopped. Songs play whole, in a shuffled order (each once a round). [] = no music."""
        songs = music_files(path)
        if not songs:
            return []
        out, need, guard = [], float(seconds), 0
        while need > 0.05 and guard < 200:
            guard += 1
            cur, pos = self.st.get("song"), float(self.st.get("song_pos") or 0)
            ln = music_length(ffmpeg, cur) if cur and cur in songs else None
            if not ln or pos >= ln - 0.3:
                played = [s for s in (self.st.get("songs_played") or []) if s in songs]
                left = [s for s in songs if s not in played] or [s for s in songs if s != cur] or songs
                cur, pos = random.choice(left), 0.0
                self.st["songs_played"] = (played if len(played) < len(songs) - 1 else []) + [cur]
                ln = music_length(ffmpeg, cur)
                if not ln:
                    self.st["song"], self.st["song_pos"] = cur, 0
                    if guard > len(songs) + 2:
                        break
                    continue
            take = min(need, ln - pos)
            out.append((cur, pos, take))
            need -= take
            self.st["song"], self.st["song_pos"] = cur, pos + take
        return out

    def now_song(self):
        return self.st.get("song")


def music_files(path):
    path = str(path or "").strip()
    if not path:
        return []
    if os.path.isfile(path):
        return [path]
    if not os.path.isdir(path):
        return []
    out = []
    for root, dirs, files in os.walk(path):
        dirs[:] = [d for d in dirs if not d.startswith(".") and d.lower() not in SKIP_DIRS]
        out += [os.path.join(root, f) for f in files if os.path.splitext(f)[1].lower() in AUDIO_EXT]
    return sorted(out)


# ------------------------------------------------------------------------------------------------ getting it ready
def prepare(src, out_dir, W, H, fit, motion):
    """The picture, turned the right way up and fitted to the screen (or bigger, for pans and zooms), as a JPEG in
    the cache. Returns its path (made once per picture and look)."""
    scale = CANVAS if motion else 1.0
    cw, ch = int(W * scale) // 2 * 2, int(H * scale) // 2 * 2
    try:
        st = os.stat(src)
        tag = f"{src}|{int(st.st_mtime)}|{st.st_size}|{fit}|{cw}x{ch}|2"
    except OSError:
        return None
    out = Path(out_dir) / (hashlib.sha1(tag.encode("utf-8", "replace")).hexdigest()[:20] + ".jpg")
    if out.exists():
        try:
            os.utime(out)
        except OSError:
            pass
        return str(out)
    with Image.open(src) as im:
        try:
            im.draft("RGB", (cw * 2, ch * 2))           # JPEG: decode at a smaller size straight away (much faster)
        except Exception:
            pass
        if max(im.size) < MIN_SIDE:
            return None                                 # an icon or a thumbnail, not a photo
        im = ImageOps.exif_transpose(im)
        if im.mode in ("RGBA", "LA", "P"):
            im = im.convert("RGBA")
            bg = Image.new("RGB", im.size, (0, 0, 0))
            bg.paste(im, mask=im.split()[-1])
            im = bg
        else:
            im = im.convert("RGB")
        iw, ih = im.size
        if fit == "fill":
            canvas = ImageOps.fit(im, (cw, ch), Image.LANCZOS, centering=(0.5, 0.4))
        else:
            k = min(cw / iw, ch / ih)
            fg = im.resize((max(1, round(iw * k)), max(1, round(ih * k))), Image.LANCZOS)
            if fit == "blur":
                small = ImageOps.fit(im, (max(16, cw // 8), max(9, ch // 8)), Image.BILINEAR)
                small = small.filter(ImageFilter.GaussianBlur(max(2, cw // 240)))
                canvas = small.resize((cw, ch), Image.BILINEAR)
                canvas = Image.eval(canvas, lambda v: int(v * 0.55))     # darker, so the picture stands out
            else:
                canvas = Image.new("RGB", (cw, ch), (0, 0, 0))
            canvas.paste(fg, ((cw - fg.width) // 2, (ch - fg.height) // 2))
    out.parent.mkdir(parents=True, exist_ok=True)
    tmp = out.with_suffix(".tmp.jpg")
    canvas.save(tmp, "JPEG", quality=90)
    os.replace(tmp, out)
    return str(out)


def prune(out_dir, keep=3000):
    """Keep the cache of prepared pictures to the most recently used `keep`."""
    try:
        files = sorted(Path(out_dir).glob("*.jpg"), key=lambda p: p.stat().st_mtime)
    except OSError:
        return
    for p in files[:-keep] if len(files) > keep else []:
        try:
            p.unlink()
        except OSError:
            pass


def motion_for(path, kenburns):
    """How a picture moves: zoom from z0 to z1 while the view goes from (x0, y0) to (x1, y1) (0..1 across the room
    the zoom leaves). The same picture moves differently each time it comes round."""
    if not kenburns:
        return None
    r = random.Random(f"{path}|{random.random()}")
    zin = r.random() < 0.6
    z0, z1 = (1.0, 1.0 + r.uniform(0.10, 0.18)) if zin else (1.0 + r.uniform(0.10, 0.18), 1.0)
    pick = lambda: r.choice((0.0, 0.5, 1.0)) if r.random() < 0.7 else r.uniform(0.1, 0.9)
    return {"z0": z0, "z1": z1, "x0": pick(), "y0": pick(), "x1": pick(), "y1": pick()}


def caption_for(item, how, lang=None):
    path, mtime, tk = item
    folder = os.path.basename(os.path.dirname(path))
    name = os.path.splitext(os.path.basename(path))[0]
    date = i18n.date_full(datetime.fromtimestamp(tk), lang) if tk else ""
    if how == "date":
        return date
    if how == "folder":
        return folder
    if how == "name":
        return re.sub(r"[_]+", " ", name)
    if how == "folder_date":
        return " · ".join(x for x in (folder, date) if x)
    return ""


def transition_for(cfg, rnd=random):
    t = cfg["transition"]
    if t == "cut" or cfg["transition_seconds"] <= 0:
        return None
    if t == "random" or t not in TRANSITIONS:
        t = rnd.choice(RANDOM_MIX)
    return rnd.choice(TRANSITIONS[t])
