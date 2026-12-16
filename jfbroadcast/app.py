"""Ties the pieces together and runs background maintenance."""
import hashlib
import io
import json
import logging
import os
import socket
import subprocess
import threading
import time

from .cast import CastManager
from .config import Store, find_ffmpeg, find_fonts, ffmpeg_usable, ffmpeg_version
from .ffmpeg import Builder
from . import fontlib, themes
from .weather import WeatherService
from .adsplit import AdSplitter
from . import branding, loudness, youtube
from .graphics import Fonts, font_set
from .hls import HLSManager
from .lock import ChannelLock
from .profiles import Profiles
from .tvremote import SkipAllowance
from .scheduler import ScheduleManager
from .streamer import Sessions

log = logging.getLogger("app")


def lan_ip():
    try:
        s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        s.connect(("10.255.255.255", 1))
        ip = s.getsockname()[0]
        s.close()
        return ip
    except Exception:
        return "127.0.0.1"


def channel_uses_youtube(ch):
    """Whether any of a channel's sources is a YouTube link (those need no media server)."""
    lists = [ch.get("sources"), ch.get("filler_sources"), (ch.get("breaks") or {}).get("sources"),
             (ch.get("bumpers") or {}).get("sources")] + [sl.get("sources") for sl in ch.get("slots") or []] + \
        [sg.get("sources") for b in ch.get("blocks") or [] for sg in b.get("segments") or []]
    return any((s or {}).get("type") == "youtube" for lst in lists for s in lst or [])


class App:
    def __init__(self, data_dir, port):
        self.store = Store(data_dir)
        try:                                       # logos uploaded before 2.2: cut away their transparent margins (once)
            from .graphics import trim_saved_logos
            trim_saved_logos(self.store.data_dir / "logos")
        except Exception as e:
            log.warning("couldn't trim the saved logos: %s", e)
        branding.init(self.store)
        fontlib.USER_DIR[0] = self.store.data_dir / "fonts"
        try:
            (self.store.data_dir / "fonts").mkdir(parents=True, exist_ok=True)
        except OSError:
            pass
        self.port = port
        self.bind_host = "0.0.0.0"          # set by broadcast.py
        youtube.init(self.store.data_dir, lambda: self.store.settings)
        self.sched = ScheduleManager(self.store)
        from .mediaservers import MediaHub
        self.media = MediaHub(self.store, self.ffmpeg_path)      # Jellyfin, Emby and Plex
        self.sched.media = self.media
        self.sessions = Sessions(self)
        from . import i18n
        i18n.set_station(lambda: self.store.settings.get("language") or "en")
        self.hls = HLSManager(self)
        self.cast = CastManager(self)
        self.lock = ChannelLock(self.store)
        self._enc_lock = threading.Lock()
        self.profiles = Profiles(self.store.data_dir)
        self.skips = SkipAllowance(self.store)
        from . import __version__
        from .backup import AutoBackup
        self.autobackup = AutoBackup(self, __version__)
        from .updater import Updater
        self.updater = Updater(self)
        self.weather = WeatherService(self)
        from .ai import AiWriter
        self.ai = AiWriter(self)
        from .ytlive import LiveWatch
        self.ytlive = LiveWatch(self)                      # YouTube live alerts
        from .pictures import Library
        self.pictures = Library(self.store.data_dir)      # pictures channels: what their folders hold
        self.adsplit = AdSplitter(self)
        self.sched.splitter = self.adsplit
        self._fonts = (None, None)
        self._header_cache = {}
        self._ffmpeg = (None, None)
        self.stop_evt = threading.Event()
        self.started = time.time()
        self.restart_requested = False
        self.shutdown_hook = None

    def restart(self):
        """Full restart (Settings -> Restart server): remember which TVs were casting what, stop everything
        cleanly, and exit so the supervisor starts a fresh server."""
        import json
        try:
            casting = {uid: p["cid"] for uid, p in self.cast.playing.items()}
            (self.store.data_dir / "state").mkdir(parents=True, exist_ok=True)
            (self.store.data_dir / "state" / "restart.json").write_text(
                json.dumps({"t": time.time(), "casting": casting}), encoding="utf-8")
        except Exception as e:
            log.warning("couldn't save casting state: %s", e)
        self.restart_requested = True
        if self.shutdown_hook:
            threading.Timer(0.4, self.shutdown_hook).start()

    def ffmpeg_path(self):
        key = self.store.settings.get("ffmpeg_path", "")
        if self._ffmpeg[0] != key or not ffmpeg_usable(self._ffmpeg[1]):
            mem = self.store.data_dir / "state" / "ffmpeg-path.txt"
            try:
                remembered = mem.read_text(encoding="utf-8").strip() if mem.exists() else ""
            except OSError:
                remembered = ""
            found = find_ffmpeg(key, remembered)
            if not ffmpeg_usable(found):            # none on this computer: the one Bumperline downloaded, if any
                from . import ffinstall
                found = ffinstall.installed(self.store.data_dir) or found
            self._ffmpeg = (key, found)
            if os.path.isabs(found) and os.path.isfile(found) and found != remembered:
                try:
                    mem.parent.mkdir(parents=True, exist_ok=True)
                    mem.write_text(found, encoding="utf-8")
                except OSError:
                    pass
        return self._ffmpeg[1]

    def ffmpeg_supports(self, option):
        """Whether this ffmpeg build knows a command-line option (checked once per ffmpeg path)."""
        path = self.ffmpeg_path()
        cache = getattr(self, "_ff_opts", None)
        if not cache or cache[0] != path:
            import subprocess
            from .config import NO_WINDOW
            try:
                out = subprocess.run([path, "-hide_banner", "-h", "long"], capture_output=True, text=True,
                                     timeout=20, creationflags=NO_WINDOW).stdout
            except Exception:
                out = ""
            self._ff_opts = cache = (path, out)
        return f"-{option}" in cache[1]

    def ffmpeg_http_option(self, option):
        """Whether this ffmpeg's http protocol has an option (they're only listed by "-h protocol=http")."""
        path = self.ffmpeg_path()
        cache = getattr(self, "_ff_http", None)
        if not cache or cache[0] != path:
            import subprocess
            from .config import NO_WINDOW
            try:
                out = subprocess.run([path, "-hide_banner", "-h", "protocol=http"], capture_output=True, text=True,
                                     timeout=20, creationflags=NO_WINDOW).stdout
            except Exception:
                out = ""
            self._ff_http = cache = (path, out)
        return f"-{option} " in cache[1]

    def ffmpeg_input_queue(self):
        """Whether -thread_queue_size can be given to an input. ffmpeg 6-8 describe it as the demuxer's queue; newer
        builds (ffmpeg 9) only have the muxer's, and refuse it on an input ("cannot be applied to input url")."""
        self.ffmpeg_supports("thread_queue_size")            # fills the cached help text
        text = (getattr(self, "_ff_opts", None) or ("", ""))[1]
        lines = [l for l in text.splitlines() if "-thread_queue_size" in l]
        return any("demux" in l for l in lines) or not text      # can't tell (no help text): keep the old behaviour

    def ffmpeg_has_filter(self, name):
        """Whether this ffmpeg build has a filter (e.g. 'subtitles' needs libass)."""
        path = self.ffmpeg_path()
        cache = getattr(self, "_ff_filters", None)
        if not cache or cache[0] != path:
            import subprocess
            from .config import NO_WINDOW
            try:
                out = subprocess.run([path, "-hide_banner", "-filters"], capture_output=True, text=True,
                                     timeout=20, creationflags=NO_WINDOW).stdout
            except Exception:
                out = ""
            self._ff_filters = cache = (path, {ln.split()[1] for ln in out.splitlines() if len(ln.split()) > 2})
        return name in cache[1]

    def ffmpeg_info(self):
        from . import ffinstall
        p = self.ffmpeg_path()
        own = ffinstall.installed(self.store.data_dir)
        return {"path": p, "version": ffmpeg_version(p), "downloaded": bool(own and os.path.abspath(own) == os.path.abspath(p)),
                "install": dict(ffinstall.state), "can_install": ffinstall.can_install(), "how": ffinstall.how_to_install()}

    def ensure_ffmpeg(self):
        """No working ffmpeg anywhere: download one (in the background) unless that's switched off."""
        from . import ffinstall
        if ffmpeg_usable(self.ffmpeg_path()) or not self.store.settings.get("ffmpeg_auto_install", True):
            return False
        if not ffinstall.can_install():
            log.warning("ffmpeg isn't installed and can't be downloaded automatically here. %s", ffinstall.how_to_install())
            return False
        log.warning("ffmpeg isn't installed: downloading it now (about 100 MB, once) into %s",
                    ffinstall.folder(self.store.data_dir))
        return ffinstall.start(self.store.data_dir, on_done=lambda path: self.ffmpeg_installed(path))

    def ffmpeg_installed(self, path):
        self._ffmpeg = (None, None)                  # look again: the new one is found now
        log.info("ffmpeg is ready: %s", path)
        try:
            self.sessions.stop_all()                 # anything that started without it starts properly next time
        except Exception:
            pass

    def font_paths(self):
        return find_fonts(self.store.settings)

    def fonts(self):
        paths = self.font_paths()
        key = tuple(sorted(paths.items()))
        if self._fonts[0] != key:
            self._fonts = (key, Fonts(paths))
        return self._fonts[1]

    def font_set(self, font_id):
        """Pillow fonts for a font id from the library ("system" = the OS fonts)."""
        return font_set(font_id, self.fonts())

    def theme(self, ch=None):
        """The theme a channel uses: its own choice, else the station theme."""
        return themes.get((ch or {}).get("theme") or self.store.settings.get("theme"))

    def brand_changed(self):
        """Branding edited: the guide and weather channels restyle themselves; slates are re-rendered on demand."""
        log.info("branding is now %s (%s)", branding.name(), branding.short())

    def header_logo(self, ch):
        """What the guide / weather channel draws in its top-left corner:
        {"mode", "image" (PIL RGBA or None), "size", "recolor", "key"}. Falls back to the station mark."""
        from PIL import Image
        from .config import HEADER_LOGO_DEFAULT
        from .graphics import default_logo
        hl = dict(HEADER_LOGO_DEFAULT, **((ch or {}).get("header_logo") or {}))
        mode = hl["mode"] if hl["mode"] in ("station", "channel", "custom", "name", "none") else "station"
        out = {"mode": mode, "image": None, "size": max(40, min(200, int(hl.get("size") or 100))),
               "recolor": bool(hl.get("recolor")), "key": None}
        if mode in ("channel", "custom") and ch:
            logos = self.store.data_dir / "logos"
            if mode == "channel":
                p = logos / f"{ch['id']}.png"
                p = p if (ch.get("logo") or {}).get("file") and p.exists() else None
            else:
                p = logos / f"{ch['id']}-header.png"
                p = p if hl.get("file") and p.exists() else None
            try:
                if mode == "custom" and p is None:
                    raise FileNotFoundError("no custom header logo uploaded")
                if p is not None:
                    key = (str(p), p.stat().st_mtime)
                    img = self._header_cache.get(key) or Image.open(p).convert("RGBA")
                else:                    # "this channel's logo" with none uploaded: the generated badge
                    key = ("badge", ch.get("id"), ch.get("number"), ch.get("name"))
                    img = self._header_cache.get(key) or Image.open(io.BytesIO(default_logo(self.fonts(), ch, 400))).convert("RGBA")
                if len(self._header_cache) > 8:
                    self._header_cache.clear()
                self._header_cache[key] = img
                out["image"], out["key"] = img, key
            except Exception as e:
                log.info("header logo for %s unavailable (%s); using the station mark", ch.get("name"), e)
                out["mode"] = "station"
        out["look"] = (out["mode"], out["key"], out["size"], out["recolor"])
        return out

    def theme_fonts(self, T, text_id="theme", display_id="theme"):
        """(text fonts, display fonts) for a theme, honouring per-channel overrides."""
        t = T.font("guide") if text_id in (None, "", "theme") else text_id
        dsp = T.font("guide_display") if display_id in (None, "", "theme") else display_id
        return self.font_set(t), self.font_set(dsp)

    def clock_font(self, ch):
        """(font file, size scale) for a channel's on-screen clock."""
        fid = (ch.get("clock") or {}).get("font") or "theme"
        if fid == "theme":
            fid = self.theme(ch).font("clock")
        f = fontlib.get(fid)
        path = fontlib.file_path(f, True) if f else ""
        if not path:
            return self.fonts().path_for("", True), 1.0
        return path, float(f.get("scale", 1.0))

    SUB_SIZES = {"small": 16, "medium": 20, "large": 25, "huge": 31}
    # the black edge around white subtitles: (outline, shadow) in libass units (1 = a 288th of the picture's
    # height). The shadow grows with it, or a thin outline still looks heavy. "thick" is how they were before 2.3.
    SUB_OUTLINES = {"thin": ("0.6", "0.5"), "medium": ("1.1", "0.75"), "thick": ("2", "1")}

    # ---- Subtitle and sound timing moved on a TV: kept per show (all its episodes, on every channel) until it's reset,
    # in data/timing.json: {show key: {"sub": seconds, "audio": seconds, "subscale": stretch, "t": when}}. + = later.
    # subscale: the subtitles' times multiplied by this (timed for another film speed; found by auto sync).
    TIMING_LIMIT = {"sub": 600.0, "audio": 10.0, "subscale": None}
    _timing_lock = threading.Lock()

    def _timing_all(self):
        if getattr(self, "_timing", None) is None:
            try:
                d = json.loads((self.store.data_dir / "timing.json").read_text(encoding="utf-8"))
                self._timing = d if isinstance(d, dict) else {}
            except (OSError, ValueError):
                self._timing = {}
        return self._timing

    def timing(self, show, what):
        """Seconds this show's subtitles ("sub") or sound ("audio") were moved on a TV; 0 when not."""
        with self._timing_lock:
            try:
                return float((self._timing_all().get(show) or {}).get(what) or 0)
            except (TypeError, ValueError):
                return 0.0

    def set_timing(self, show, what, seconds):
        lim = self.TIMING_LIMIT[what]
        if lim is None:                              # (a stretch: 1 means none)
            seconds = round(float(seconds), 6)
            seconds = 0.0 if abs(seconds - 1) < 1e-6 or not 0.9 < seconds < 1.1 else seconds
        else:
            seconds = max(-lim, min(lim, round(float(seconds), 2)))
        from .config import _atomic_write
        with self._timing_lock:
            d = self._timing_all()
            e = dict(d.get(show) or {})
            if seconds:
                e[what] = seconds
            else:
                e.pop(what, None)
            e.pop("t", None)
            if e:
                d[show] = dict(e, t=int(time.time()))
            else:
                d.pop(show, None)
            if len(d) > 1000:                       # (the oldest go first)
                for k in sorted(d, key=lambda k: d[k].get("t", 0))[:len(d) - 1000]:
                    d.pop(k)
            _atomic_write(self.store.data_dir / "timing.json", json.dumps(d, indent=1))
        return seconds

    # picture subtitles (Blu-ray PGS, DVD, DVB): how much of the disc's own outline to keep, in pixels at 1080 lines
    # (None = as on the disc), and the largest size step, so long lines stay on screen at Huge
    IMAGE_SUB_OUTLINES = {"thin": 1.5, "medium": 3, "thick": None}
    IMAGE_SUB_MAX_SCALE = 1.4

    def image_subtitle_look(self, cfg):
        """{"scale", "outline"} for picture subtitles from the channel's size and outline settings. Medium size is
        the disc's own size; the other sizes scale by the same steps as text subtitles."""
        k = self.SUB_SIZES.get(cfg.get("size"), 20) / self.SUB_SIZES["medium"]
        out = {"scale": round(min(k, self.IMAGE_SUB_MAX_SCALE), 3)}
        if cfg.get("style") != "box":
            out["outline"] = self.IMAGE_SUB_OUTLINES.get(cfg.get("outline") or "medium", 3)
        return out

    def subtitle_style(self, cfg, lang, codec):
        """libass options for text subtitles: our fonts folder, plus a font/size/style override for plain (SRT)
        subtitles. Styled ASS subtitles (anime typesetting) keep their own look."""
        out = {"fontsdir": str(fontlib.FONT_DIR)}
        if codec in ("ass", "ssa") and not cfg.get("override_ass"):
            return out
        cjk = (lang or "")[:2] in ("ja", "jp", "zh", "ch", "ko") or lang in ("jpn", "chi", "zho", "kor")
        fid = cfg.get("font") or ""
        f = fontlib.get(fid) if fid else None
        if cjk and not (f and f.get("cjk")):
            fid = "maru"           # a font that has Japanese characters
        if not fid or fid == "system" or not fontlib.file_path(fontlib.get(fid)):
            fid = "inter"          # always name a font we ship, so it works even where ffmpeg can't see system fonts
        fam = fontlib.family(fid)
        outline, shadow = self.SUB_OUTLINES.get(cfg.get("outline"), self.SUB_OUTLINES["medium"])
        style = [f"FontSize={self.SUB_SIZES.get(cfg.get('size'), 20)}", "MarginV=22"]
        if fam:
            style.insert(0, f"FontName={fam}")
        if cfg.get("style") == "box":
            style += ["Shadow=1", "BorderStyle=3", "Outline=1", "BackColour=&H60000000"]
        else:
            style += [f"Shadow={shadow}", "BorderStyle=1", f"Outline={outline}"]
        out["style"] = ",".join(style)
        return out

    def up_next_overlay(self, ch, t0, t1, title):
        """The 'UP NEXT > title' lower-third in the channel theme's font and colours."""
        T = self.theme(ch)
        Ft, _ = self.theme_fonts(T)
        label = Ft.text(f"UP NEXT  ›  {title}", True)
        return (t0, t1, label, {"font": Ft.path_for(label, True), "box": T.hex["accent2"],
                                "fg": T.hex["on_accent"] if T.light else "#ffffff"})

    def encoder_check(self):
        """(encoder to use, problem or ""). A hardware encoder chosen in Settings is tried once (and again whenever the
        encoder, its device or the ffmpeg changes); if it can't start on this computer (no GPU, no driver: a backup
        restored from another machine, say), channels use the CPU encoder instead of failing, and Settings says why.
        For VAAPI (AMD / Intel graphics on Linux) the graphics device is found automatically unless one is set."""
        st = self.store.settings
        use, problem, device = self._encoder_try(st.get("video_encoder") or "libx264", st.get("resolution"))
        self._enc_device = device if use == "h264_vaapi" else None
        return use, problem

    def _encoder_try(self, want, resolution):
        """(encoder to use, problem or "", VAAPI device or None) for this encoder at this picture size, tested once.
        A hardware encoder that can't start gives way to the processor (libx264); HEVC that can't start gives way to
        H.264 on the same hardware first (an older card that only does H.264, or a size it can't make)."""
        from . import hwenc
        from .ffmpeg import enc_codec, enc_family
        st = self.store.settings
        key = (self.ffmpeg_path(), want, st.get("vaapi_device"), str(resolution), st.get("encoder_preset"))
        with self._enc_lock:
            cache = self.__dict__.setdefault("_enc_tests", {})
            if key in cache:
                return cache[key]
            if len(cache) > 60:
                cache.clear()
            use, problem, device = want, "", None
            if want.endswith("_vaapi"):
                device = hwenc.vaapi_device(st.get("vaapi_device"))
            trial = dict(st, video_encoder=want, resolution=resolution)
            if device:
                trial["vaapi_device"] = device
            if want != "libx264":
                ok, why = hwenc.test(key[0], trial)
                if ok is False:
                    problem = why
                    use = enc_family(want) if enc_codec(want) == "hevc" else "libx264"
                    log.warning("the %s encoder can't start on this computer at %s (%s): using %s instead.", want,
                                resolution, problem, use)
                elif ok is None:
                    log.info("couldn't test the %s encoder (%s); using it as set", want, why)
                elif device:
                    log.info("video encoder: %s on %s", want, device)
            cache[key] = (use, problem, device if use == want else None)
        if use != want and use != "libx264":          # HEVC gave way to H.264: is that one all right here?
            use2, problem2, device2 = self._encoder_try(use, resolution)
            return use2, problem or problem2, device2
        return cache[key]

    # ---------------------------------------------------------------- each channel's own picture
    AUTO_SAMPLE, AUTO_BUDGET, AUTO_AGE = 12, 8.0, 7 * 86400

    def _auto_cache(self):
        c = self.__dict__.get("_autores")
        if c is None:
            try:
                c = json.loads((self.store.data_dir / "cache" / "autores.json").read_text(encoding="utf-8"))
            except (OSError, ValueError):
                c = {}
            self.__dict__.setdefault("_autores_lock", threading.Lock())
            self._autores = c if isinstance(c, dict) else {}
        return self._autores

    @staticmethod
    def size_class(w, h):
        """The standard picture size that holds a w x h video (a 3840 x 1600 film is a 4K one)."""
        size = max(int(h or 0), round(int(w or 0) * 9 / 16))
        return "1280x720" if size <= 800 else "1920x1080" if size <= 1200 else "2560x1440" if size <= 1700 else "3840x2160"

    def auto_resolution(self, ch, wait=False):
        """What "Auto" comes to for this channel: the smallest standard size that holds most (70%) of what it plays,
        found by looking at a dozen of its items, and never above the limit in Settings. Remembered until the
        channel's sources change (and looked at again every week). None = not known (yet): the station's size."""
        from .ffmpeg import RESOLUTIONS, parse_res
        from .scheduler import pool_hash
        st = self.store.settings
        cap = parse_res(st.get("auto_resolution_max") or "1920x1080")

        def capped(res):
            w, h = parse_res(res)
            return res if w * h <= cap[0] * cap[1] else "%dx%d" % cap
        if ch.get("type") in ("guide", "weather", "pictures"):
            return None                               # nothing to measure: these draw at whatever size they're given
        cache, cid, h = self._auto_cache(), ch["id"], pool_hash(ch)
        c = cache.get(cid)
        if c and c.get("hash") == h and time.time() - c.get("at", 0) < self.AUTO_AGE:
            return capped(c["res"])
        pool = self.sched._pool_ready(ch)
        if pool is None and wait:
            try:
                pool = self.sched.pool(ch)
            except Exception:
                pool = None
        items = list(getattr(pool, "items", None) or [])
        if not items:
            return capped(c["res"]) if c else None
        if not wait:                                  # (a page asking: answer with what's known, look in the background)
            if not self.__dict__.setdefault("_autores_busy", set()) & {cid}:
                self._autores_busy.add(cid)

                def look():
                    try:
                        self.auto_resolution(ch, wait=True)
                    finally:
                        self._autores_busy.discard(cid)
                threading.Thread(target=look, daemon=True, name=f"autores-{cid}").start()
            return capped(c["res"]) if c else None
        with self._autores_lock:
            c = cache.get(cid)
            if c and c.get("hash") == h and time.time() - c.get("at", 0) < self.AUTO_AGE:
                return capped(c["res"])
            from . import youtube
            items.sort(key=lambda it: hashlib.md5(str(it.get("id")).encode()).hexdigest())      # the same dozen each time
            step = max(1, len(items) // self.AUTO_SAMPLE)
            sample, sizes, tube, t0 = items[::step][:self.AUTO_SAMPLE], [], 0, time.time()
            for it in sample:
                if time.time() - t0 > self.AUTO_BUDGET:
                    break
                if youtube.is_youtube(it):
                    tube += 1
                    continue
                try:
                    d = self.media.details(it["id"]) or {}
                    streams = d.get("MediaStreams") or ((d.get("MediaSources") or [{}])[0].get("MediaStreams") or [])
                    v = next((x for x in streams if x.get("Type") == "Video"), None)
                    if v and v.get("Height"):
                        sizes.append(self.size_class(v.get("Width"), v.get("Height")))
                    elif d.get("Path"):               # a file in a folder, listed before sizes were noted: look now
                        from .localfiles import video_size
                        wh = video_size(self.ffmpeg_path(), d["Path"])
                        if wh:
                            sizes.append(self.size_class(*wh))
                except Exception as e:
                    log.debug("auto resolution: couldn't look at %s: %s", it.get("title"), e)
            if sizes:
                res = next(r for r in RESOLUTIONS if sum(1 for x in sizes if RESOLUTIONS.index(x) <= RESOLUTIONS.index(r))
                           >= 0.7 * len(sizes))
            elif tube:
                res = "1920x1080"                     # YouTube: nearly everything is offered at 1080p
            else:
                return capped(c["res"]) if c else None
            cache[cid] = {"hash": h, "res": res, "at": time.time(), "looked": len(sizes) or tube}
            for gone in [k for k in cache if not self.store.channel(k)]:
                cache.pop(gone, None)
            try:
                f = self.store.data_dir / "cache" / "autores.json"
                f.parent.mkdir(parents=True, exist_ok=True)
                f.write_text(json.dumps(cache), encoding="utf-8")
            except OSError:
                pass
            log.info("ch %s: Auto resolution is %s (from %d of its items)", ch.get("number"), res, len(sizes) or tube)
            return capped(res)

    def channel_video(self, ch=None, wait=False):
        """The picture a channel sends: {"resolution", "codec", "kbps", "source", "encoder", "problem"}. source says
        where the size came from: "station" (the size in Settings), "auto" (worked out from its shows), "channel"
        (set on the channel) or "pending" (Auto, not worked out yet: the station's size meanwhile)."""
        from .ffmpeg import HEVC_OF, RESOLUTIONS, enc_codec, parse_res, scaled_bitrate
        st = self.store.settings
        base = "%dx%d" % parse_res(st.get("resolution"))
        ch = ch or {}
        want, res, source = str(ch.get("resolution") or "").lower(), base, "station"
        if want == "auto":
            found = self.auto_resolution(ch, wait) if ch.get("id") else None
            res, source = (found, "auto") if found else (base, "station" if ch.get("type") in ("guide", "weather", "pictures")
                                                         else "pending")
        elif want in RESOLUTIONS:
            res, source = want, "channel"
        station_enc, _ = self.encoder_check()
        wanted = HEVC_OF.get(station_enc, "libx265") if ch.get("video_codec") == "hevc" else station_enc
        if wanted == "libx265" and not self.ffmpeg_has_encoder("libx265"):
            enc, problem, device = station_enc, "this ffmpeg has no HEVC encoder (libx265)", None
        elif wanted != station_enc or res != base:
            enc, problem, device = self._encoder_try(wanted, res)
        else:
            enc, problem, device = station_enc, "", getattr(self, "_enc_device", None)
        codec = enc_codec(enc)
        try:
            own = int(ch.get("video_bitrate_kbps") or 0)
        except (TypeError, ValueError):
            own = 0
        base_kbps = int(st.get("video_bitrate_kbps") or 4000)
        kbps = max(300, min(100000, own)) if own > 0 else \
            base_kbps if (res == base and codec == "h264") else scaled_bitrate(base_kbps, base, res, codec)
        return {"resolution": res, "codec": codec, "kbps": kbps, "source": source, "encoder": enc, "problem": problem,
                "device": device, "wanted_codec": "hevc" if ch.get("video_codec") == "hevc" else "h264"}

    def crt_check(self):
        """(can this ffmpeg do the CRT effect?, why not). Tried once per ffmpeg with the look that uses every filter;
        if it can't (a cut-down ffmpeg without one of them), channels play without the effect instead of failing."""
        from . import crt
        from .ffmpeg import esc
        key = self.ffmpeg_path()
        c = self.__dict__.setdefault("_crt_checks", {})
        if key not in c:
            try:
                g = "[0:v]format=yuv420p," + crt.graph({"style": "vhs"}, 320, 240, self.store.data_dir / "cache" / "crt", esc) + "[v]"
                r = subprocess.run([key, "-hide_banner", "-nostdin", "-v", "error", "-f", "lavfi", "-i", "color=c=gray:s=320x240:r=5:d=1",
                                    "-filter_complex", g, "-map", "[v]", "-frames:v", "3", "-f", "null", "-"],
                                   capture_output=True, text=True, timeout=30, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
                why = ([l.strip() for l in (r.stderr or "").splitlines() if l.strip()] or ["it didn't start"])[0][-200:]
                c[key] = (r.returncode == 0, "" if r.returncode == 0 else why)
            except subprocess.TimeoutExpired:
                c[key] = (True, "")               # (a busy computer: assume it can, as before)
            except Exception as e:
                c[key] = (False, str(e)[:200])
            if not c[key][0]:
                log.warning("this ffmpeg can't do the CRT effect (%s): channels with it turned on play without it", c[key][1])
        return c[key]

    def ffmpeg_has_encoder(self, name):
        """Does this ffmpeg have the encoder (asked once per ffmpeg)?"""
        key = self.ffmpeg_path()
        c = self.__dict__.setdefault("_ff_encoders", {})
        if key not in c:
            try:
                out = subprocess.run([key, "-hide_banner", "-encoders"], capture_output=True, text=True, timeout=20,
                                     creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0)).stdout
                c[key] = {l.split()[1] for l in out.splitlines() if len(l.split()) > 2 and l.startswith(" ")}
            except (OSError, subprocess.SubprocessError, IndexError):
                c[key] = None
        return True if c[key] is None else name in c[key]

    def hw_decode_ok(self, st):
        """Settings → Video → "Decode the video on the graphics card too", checked once per ffmpeg, encoder and
        device: if it can't here (no driver, a backup restored on another computer), the processor decodes as
        before instead of every channel failing."""
        from . import hwenc
        from .ffmpeg import hwdec_args
        args = hwdec_args(st)
        if not st.get("hw_decode") or not args:
            return False
        key = (self.ffmpeg_path(), tuple(args))
        c = getattr(self, "_hwdec_check", None)
        if c and c[0] == key:
            return c[1]
        ok, why = hwenc.test_decode(self.ffmpeg_path(), self.store.data_dir / "cache", args)
        if ok is False:
            log.warning("decoding on the graphics card (%s) doesn't work here (%s): the processor decodes instead",
                        args[1], why)
        self._hwdec_check = (key, ok is not False, why)
        return ok is not False

    def builder(self, ch=None, video=None):
        """What makes the ffmpeg commands. With a channel (or its channel_video), for that channel's own picture size,
        codec and bitrate; without, for the station's."""
        st = self.store.settings
        v = video or self.channel_video(ch)
        st = dict(st, video_encoder=v["encoder"], resolution=v["resolution"], video_bitrate_kbps=v["kbps"])
        if v.get("device"):
            st["vaapi_device"] = v["device"]                  # the graphics device found (or set)
        if st.get("hw_decode") and not self.hw_decode_ok(st):
            st = dict(st, hw_decode=False)
        b = Builder(st, self.ffmpeg_path(), self.fonts())
        b.clock_font = self.clock_font
        if self.crt_check()[0]:
            b.crt_dir = self.store.data_dir / "cache" / "crt"
        b.input_queue = self.ffmpeg_input_queue()
        b.reconnect_net = self.ffmpeg_http_option("reconnect_on_network_error")
        return b

    def local_base(self):
        """How this server's own ffmpeg reaches it (the YouTube relay)."""
        h = self.bind_host if self.bind_host not in ("", "0.0.0.0", "::") else "127.0.0.1"
        return f"http://{h}:{self.port}"

    def is_local_client(self, ip):
        ip = (ip or "").removeprefix("::ffff:")
        return ip.startswith("127.") or ip == "::1" or ip == self.bind_host

    def channel_say(self, cid):
        """Write to a channel's log (and broadcast.log) from outside its session."""
        def say(msg):
            log.info("%s", msg)
            s = self.sessions.active.get(cid) if cid else None
            if s is not None:
                try:
                    s.logf(msg)
                except Exception:
                    pass
        return say

    def public_url(self):
        """Settings -> Server address, else BUMPERLINE_URL from the environment (how a Docker container, which can't
        see the network's own address, is told it), else "" (work it out)."""
        return ((self.store.settings.get("public_url") or "").strip() or os.environ.get("BUMPERLINE_URL", "").strip()).rstrip("/")

    def default_base(self):
        pub = self.public_url()
        return pub or f"http://{lan_ip()}:{self.port}"

    def music_paths(self):
        st = self.store.settings
        return [st.get("bumper_music_path")] + [c.get("music_path") for c in self.store.channels()] + \
               [b.get("music_path") for b in self.store.bumpers()]

    def _music_scan(self):
        """Look for new music to measure (bumper/guide/weather beds). Waits a couple of minutes after startup so it
        doesn't compete with getting the channels on the air, then checks every 30 minutes."""
        self.stop_evt.wait(120)
        while not self.stop_evt.is_set():
            if self.store.settings.get("music_match_loudness", True):
                try:
                    loudness.prewarm(self.music_paths())
                except Exception as e:
                    log.warning("music loudness scan failed: %s", e)
            self.stop_evt.wait(1800)

    def fetch_image(self, item_id, h, wide=False):
        """Art for an item: the poster, or with wide a landscape picture (a backdrop or a still from it). YouTube
        thumbnails (already wide) come from YouTube, everything else from its media server."""
        if youtube.is_youtube(item_id):
            return youtube.thumbnail_bytes(item_id, h)
        return self.media.image_bytes(item_id, h, wide)

    def start_maintenance(self):
        try:
            self.ensure_ffmpeg()
        except Exception:
            log.exception("checking for ffmpeg failed")
        loudness.init(self.store.data_dir / "cache" / "music-loudness.json", self.ffmpeg_path)
        threading.Thread(target=self.encoder_check, daemon=True, name="encoder-check").start()
        threading.Thread(target=self._setup_check, daemon=True, name="setup-check").start()
        self.ytlive.start()
        self.ai.start()
        threading.Thread(target=self._maintain, daemon=True, name="maintenance").start()
        from .streamer import subtitle_prefetch
        threading.Thread(target=subtitle_prefetch, args=(self,), daemon=True, name="sub-prefetch").start()
        threading.Thread(target=self.cast.start, daemon=True, name="cast-discovery").start()

    def _setup_check(self):
        """A setup check soon after starting, written to the log (and counted on the admin page)."""
        self.stop_evt.wait(25)
        if self.stop_evt.is_set():
            return
        try:
            from . import diagnostics
            checks = diagnostics.app_checks(self)
            bad = [c for c in checks if c["status"] in ("fail", "warn")]
            if not bad:
                log.info("setup check: everything looks good (%d checks)", len(checks))
            for c in bad:
                (log.error if c["status"] == "fail" else log.warning)("setup check: %s / %s: %s", c["group"], c["title"],
                                                                     c["detail"])
        except Exception:
            log.exception("setup check failed")

    def _update_tick(self):
        try:
            self.updater.tick()                # checks for updates; installs them at night in "auto" mode
        except Exception:
            log.exception("update check failed")

    def _maintain(self):
        time.sleep(3)
        threading.Thread(target=self._music_scan, daemon=True, name="music-scan").start()
        while not self.stop_evt.is_set():
            have_media = self.media.any()
            for ch in self.store.channels():
                if ch.get("type") in ("guide", "weather", "pictures") or not ch.get("enabled", True):
                    continue
                if not (have_media or channel_uses_youtube(ch)):      # nothing it could play
                    continue
                try:
                    self.sched.ensure(ch)
                except Exception as e:
                    log.warning("schedule maintenance failed for %s: %s", ch["name"], e)
            self.autobackup.run()              # daily / weekly backups, when they're switched on and due
            try:
                youtube.cleanup()                  # YouTube videos downloaded ahead that aren't needed any more
            except Exception as e:
                log.warning("cleaning up YouTube downloads failed: %s", e)
            threading.Thread(target=self._update_tick, daemon=True, name="update-check").start()
            self.stop_evt.wait(600)
