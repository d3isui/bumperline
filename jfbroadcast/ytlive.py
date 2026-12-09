"""YouTube live alerts: while someone watches a channel that's playing a YouTube video, check now and then whether
that video's YouTube channel is streaming live; the TV page and the TV app ask /api/tv/live/<channel> and offer to
switch to the stream (streamer.LiveSession), open it in YouTube, or dismiss it. Settings → YouTube turns it off and
sets how often to look."""
import logging
import threading
import time

from . import youtube

log = logging.getLogger("ytlive")


class LiveWatch:
    TICK = 15                      # how often to look at what's playing (the YouTube check itself is much rarer)

    def __init__(self, app):
        self.app = app
        self.lock = threading.Lock()
        self.found = {}            # live address -> {"at": when checked, "live": {...} or None, "error"}
        self.known = {}            # live video id -> (channel id, live info): the streams viewers may switch to
        self.stop_evt = threading.Event()

    def settings(self):
        st = self.app.store.settings
        try:
            every = max(2.0, float(st.get("youtube_live_minutes") or 5)) * 60
        except (TypeError, ValueError):
            every = 300.0
        try:
            dismiss = max(0, int(st.get("youtube_live_dismiss_seconds") if st.get("youtube_live_dismiss_seconds") is not None else 20))
        except (TypeError, ValueError):
            dismiss = 20
        return bool(st.get("youtube_live_alerts", True)), every, dismiss

    def after_timeout(self):
        """What the TV does when nobody answers an alert: ("video", 0) = leave it be for the rest of the video
        that's on, ("remind", minutes) = bring it back that much later."""
        st = self.app.store.settings
        if st.get("youtube_live_timeout") != "remind":
            return "video", 0
        try:
            return "remind", max(1, min(240, int(st.get("youtube_live_remind_minutes") or 10)))
        except (TypeError, ValueError):
            return "remind", 10

    def start(self):
        threading.Thread(target=self._loop, daemon=True, name="youtube-live").start()

    @staticmethod
    def current_youtube(sess):
        """The YouTube video a channel session is playing, or played last (an ad break doesn't hide the alert)."""
        return getattr(sess, "last_yt", None)

    def watched(self):
        """{live address: [channel ids]} for channels someone is watching that are on a YouTube video."""
        from .streamer import ChannelSession
        out = {}
        for cid, s in list(self.app.sessions.active.items()):
            if not isinstance(s, ChannelSession) or s.broadcast.count == 0:
                continue
            item = self.current_youtube(s)
            url = youtube.channel_live_url(item) if item else None
            if url:
                out.setdefault(url, []).append(cid)
        return out

    def _loop(self):
        self.stop_evt.wait(20)
        while not self.stop_evt.is_set():
            try:
                on, every, _ = self.settings()
                if on and youtube.installed():
                    now = time.time()
                    for url, cids in self.watched().items():
                        f = self.found.get(url)
                        # an error (YouTube refusing, no internet) waits as long as a normal check
                        if f and now - f["at"] < every:
                            continue
                        self.check(url)
            except Exception:
                log.exception("YouTube live check failed")
            self.stop_evt.wait(self.TICK)

    def check(self, url):
        res = youtube.live_now(url)
        with self.lock:
            prev = (self.found.get(url) or {}).get("live")
            self.found[url] = {"at": time.time(), "live": res if res.get("live") else None, "error": res.get("error")}
            if res.get("live"):
                self.known[res["id"]] = (url, res)
                if not prev or prev.get("id") != res["id"]:
                    log.info("YouTube: %s is live: %s", res.get("channel") or url, res.get("title"))
            elif prev:
                log.info("YouTube: %s isn't live any more", prev.get("channel") or url)
        if res.get("error"):
            log.info("YouTube live check for %s: %s", url, res["error"])
        return res

    def for_channel(self, cid):
        """What to tell the viewers of a channel: the live stream of the YouTube channel its video is from, or None."""
        on, every, _ = self.settings()
        s = self.app.sessions.active.get(cid)
        item = self.current_youtube(s) if s else None
        url = youtube.channel_live_url(item) if item else None
        f = self.found.get(url) if url else None
        if not on or not f or not f.get("live"):
            return None
        if time.time() - f["at"] > every * 3 + 120:          # nobody's been watching: it may be over
            return None
        live = dict(f["live"])
        if youtube.video_id(item) == live["id"]:
            return None
        live["from"] = youtube.video_id(item) or ""             # the video on the channel now (see after_timeout)
        return live

    def allowed(self, vid):
        """A live video viewers may switch to: one this server found live (not any video at all)."""
        k = self.known.get(vid)
        if not k:
            return None
        f = self.found.get(k[0]) or {}
        return k[1] if (f.get("live") or {}).get("id") == vid else None
