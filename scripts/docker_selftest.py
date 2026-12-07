"""Bumperline self-test: checks a running server from the inside, the way a user would use it.

    docker exec bumperline python /app/scripts/docker_selftest.py          (or copy it in: docker cp ... first)
    python scripts/docker_selftest.py --url http://127.0.0.1:8420 --app .   (any install)

It makes its own short test videos (one SDR, one HDR10), adds them as a folder, builds a channel from them, watches
it for a few seconds, turns on Stats for Nerds and reads them, and checks ffmpeg can do everything Bumperline asks of
it (HDR tone mapping, subtitles, text). It leaves the test folder and channel behind unless --cleanup is given.
Prints one line per check and exits 1 if any failed. Needs nothing but Python and this server's own ffmpeg.
"""
import argparse
import json
import os
import shutil
import subprocess
import sys
import tempfile
import time
import urllib.error
import urllib.request

RESULTS = []


def say(ok, name, detail=""):
    RESULTS.append((ok, name))
    print(f"{'PASS' if ok else 'FAIL'}  {name}{(': ' + str(detail)) if detail else ''}", flush=True)
    return ok


def api(base, method, path, body=None, timeout=60, raw=False):
    req = urllib.request.Request(base + "/api/" + path, method=method,
                                 data=json.dumps(body).encode() if body is not None else None,
                                 headers={"Content-Type": "application/json"} if body is not None else {})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        data = r.read()
    return data if raw else json.loads(data or b"null")


def run(cmd, timeout=180):
    r = subprocess.run(cmd, capture_output=True, timeout=timeout)
    return r.returncode, (r.stdout + r.stderr).decode("utf-8", "replace")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--url", default=f"http://127.0.0.1:{os.environ.get('BUMPERLINE_PORT', '8420')}")
    ap.add_argument("--app", default="/app", help="the app folder (for its ffmpeg command builder)")
    ap.add_argument("--media", default=None, help="where to make the test videos (default: a folder in the data volume)")
    ap.add_argument("--cleanup", action="store_true")
    ap.add_argument("--quick", action="store_true", help="only the tools and the HDR pictures (short clips, no channel)")
    a = ap.parse_args()
    base = a.url.rstrip("/")
    sys.path.insert(0, a.app)

    # ---- the server answers
    try:
        hello = json.loads(urllib.request.urlopen(base + "/api/tvapp/hello", timeout=10).read())
        say(hello.get("app") == "bumperline", "server answers", f"version {hello.get('version')}")
    except Exception as e:
        say(False, "server answers", e)
        return finish()
    status = api(base, "GET", "status")
    ff = (status.get("ffmpeg") or {})
    ffmpeg = ff.get("path") or shutil.which("ffmpeg") or "ffmpeg"
    say(bool(ff.get("version")), "ffmpeg found", ff.get("version"))

    # ---- ffmpeg can do what Bumperline asks of it
    _, filters = run([ffmpeg, "-hide_banner", "-filters"])
    for f in ("zscale", "tonemap", "subtitles", "drawtext", "bwdif", "loudnorm", "setparams"):
        say(f" {f} " in filters, f"ffmpeg filter {f}")
    _, encs = run([ffmpeg, "-hide_banner", "-encoders"])
    say(" libx264 " in encs, "ffmpeg encoder libx264")
    _, hw = run([ffmpeg, "-hide_banner", "-hwaccels"])
    print("      hardware decoders this ffmpeg knows:", " ".join(hw.split()[3:]) or "none")
    if os.path.exists("/dev/dri"):
        print("      /dev/dri:", " ".join(sorted(os.listdir("/dev/dri"))))
    else:
        print("      /dev/dri: not passed in (no Intel/AMD hardware encoding)")

    # ---- test videos: SDR H.264, HDR10 and HLG HEVC, 75 s each (a quick run: 6 s, for the pictures only)
    secs = 6 if a.quick else 75
    st0 = api(base, "GET", "settings")
    settings = st0.get("settings", st0)
    data_dir = os.environ.get("BUMPERLINE_DATA") or "/data"
    media = a.media or (os.path.join(tempfile.gettempdir(), "selftest-quick") if a.quick else
                        os.path.join(data_dir if os.access(data_dir, os.W_OK) else tempfile.gettempdir(), "selftest-media"))
    os.makedirs(media, exist_ok=True)
    have_x265 = " libx265 " in encs
    clips = [("Selftest SDR.mkv", None)] + ([("Selftest HDR10.mkv", "smpte2084"), ("Selftest HLG.mkv", "arib-std-b67")]
                                            if have_x265 else [])
    if not have_x265:
        say(False, "ffmpeg encoder libx265 (only needed to make the HDR test video)")
    for name, trc in clips:
        out = os.path.join(media, name)
        if os.path.exists(out) and not a.quick:
            continue
        src = ["-f", "lavfi", "-i", f"testsrc2=s=1280x720:r=24:d={secs}", "-f", "lavfi", "-i", f"sine=f=330:d={secs}"]
        if trc is None:
            cmd = [ffmpeg, "-v", "error", "-y"] + src + ["-c:v", "libx264", "-preset", "ultrafast", "-pix_fmt", "yuv420p",
                                                         "-c:a", "aac", out]
        else:
            vf = ("zscale=transferin=bt709:matrixin=bt709:primariesin=bt709:rangein=tv:transfer=linear:primaries=bt709:"
                  f"matrix=gbr:npl=203,format=gbrpf32le,zscale=p=bt2020:t={trc}:m=bt2020nc:r=tv,format=yuv420p10le")
            x265 = f"log-level=error:colorprim=bt2020:transfer={trc}:colormatrix=bt2020nc:range=limited"
            if trc == "smpte2084":
                x265 += ":hdr10=1:master-display=G(13250,34500)B(7500,3000)R(34000,16000)WP(15635,16450)L(10000000,1):max-cll=1000,400"
            cmd = [ffmpeg, "-v", "error", "-y"] + src + ["-vf", vf, "-c:v", "libx265", "-preset", "ultrafast",
                                                         "-x265-params", x265, "-c:a", "aac", out]
        code, txt = run(cmd, 600)
        if not say(code == 0 and os.path.exists(out), f"make test video {name}", "" if code == 0 else txt.strip()[-200:]):
            return finish()

    # ---- HDR to SDR with Bumperline's own ffmpeg command, tagged and untagged
    try:
        from jfbroadcast import ffmpeg as F
        from jfbroadcast.config import DEFAULT_SETTINGS
        stv = dict(DEFAULT_SETTINGS, video_encoder="libx264", hw_decode=False)
        b = F.Builder(stv, ffmpeg, None)
        untagged = None
        if have_x265:
            untagged = os.path.join(tempfile.gettempdir(), "selftest-untagged.mkv")
            run([ffmpeg, "-v", "error", "-y", "-i", os.path.join(media, "Selftest HDR10.mkv"), "-c", "copy", "-bsf:v",
                 "hevc_metadata=colour_primaries=2:transfer_characteristics=2:matrix_coefficients=2", untagged])
        cases = [("SDR", "Selftest SDR.mkv", False)]
        if have_x265:
            cases += [("HDR10", "Selftest HDR10.mkv", True), ("HLG", "Selftest HLG.mkv", "hlg"),
                      ("HDR10 without colour tags", untagged, "pq")]
        for label, f, hdr in cases:
            cmd = b.segment({"name": "Selftest", "id": "selftest"}, source=os.path.join(media, f), duration=1, offset=2,
                            hdr=hdr, preview=True)
            r = subprocess.run(cmd, capture_output=True, timeout=120)
            say(r.returncode == 0 and len(r.stdout) > 1000, f"picture from {label}",
                (r.stderr.decode("utf-8", "replace").strip()[-200:] if r.returncode else f"{len(r.stdout)} bytes"))
    except Exception as e:
        say(False, "Bumperline's ffmpeg commands", repr(e))

    # ---- pictures channels: every transition, the zoom and pan, captions, with this ffmpeg
    pics = os.path.join(media, "pictures")
    try:
        from PIL import Image, ImageDraw
        from jfbroadcast import pictures as PX
        os.makedirs(pics, exist_ok=True)
        for k, col in enumerate(((200, 80, 40), (40, 120, 200), (60, 160, 90))):
            im = Image.new("RGB", (1600 if k != 1 else 900, 1200), col)
            ImageDraw.Draw(im).ellipse((300, 300, 800, 800), outline="white", width=20)
            im.save(os.path.join(pics, f"Selftest picture {k}.jpg"), quality=85)
        names = sorted({n for v in PX.TRANSITIONS.values() for n in v})
        imgs = [PX.prepare(os.path.join(pics, f), os.path.join(tempfile.gettempdir(), "selftest-px"), b.W, b.H, "blur", True)
                for f in sorted(os.listdir(pics))]
        fr = b.fps // 2
        pclips = [{"img": imgs[k % len(imgs)], "frames": fr + 6 if k < len(names) else fr, "total": fr + 6, "start": 0,
                  "motion": PX.motion_for(str(k), True), "caption": "Selftest · 2024"} for k in range(len(names) + 1)]
        wd = tempfile.mkdtemp(prefix="selftest-px-")
        cmd, dur = b.slideshow({"name": "Selftest", "id": "selftest"}, pclips, T=6 / b.fps, transitions=names,
                               music=[], fade_in=True, work_dir=wd)
        r = subprocess.run(cmd, capture_output=True, timeout=300)
        say(r.returncode == 0 and len(r.stdout) > 100_000, f"pictures: {len(names)} transitions, zoom and pan, captions",
            r.stderr.decode("utf-8", "replace").strip()[-300:] if r.returncode else f"{dur:.1f} s of video")
        shutil.rmtree(wd, ignore_errors=True)
    except Exception as e:
        say(False, "pictures: slideshow", repr(e))

    if a.quick:
        if a.media is None:
            shutil.rmtree(media, ignore_errors=True)
        return finish()

    # ---- a folder, a channel from it, watching it
    folders = [f for f in settings.get("folders") or [] if f.get("path") != media]
    fid = "selftest"
    api(base, "POST", "settings", {"folders": folders + [{"id": fid, "name": "Selftest", "path": media, "kind": "movies"}]})
    api(base, "POST", "files/scan", {"id": fid, "force": True})
    n = 0
    for _ in range(60):
        time.sleep(1)
        fs = [f for f in api(base, "GET", "files/status")["folders"] if f["id"] == fid]
        n = (fs[0].get("items") or 0) if fs else 0
        if fs and fs[0].get("state") in ("done", "known") and n:
            break
    if not say(n >= len(clips), "folder read", f"{n} videos"):
        return finish()
    chans = api(base, "GET", "channels")
    chans = chans.get("channels", chans) if isinstance(chans, dict) else chans
    ch = next((c for c in chans if c.get("name") == "Selftest"), None)
    if not ch:
        ch = api(base, "POST", "channels", {"number": 990, "name": "Selftest", "order": "sequential",
                                            "sources": [{"server": "files", "type": "library", "id": fid, "name": "Selftest"}]})
    cid = ch["id"]
    api(base, "POST", f"channels/{cid}/rebuild_now")
    time.sleep(4)
    api(base, "POST", "settings", {"stats_for_nerds": True})
    got, err = 0, ""
    tmp = os.path.join(tempfile.gettempdir(), "selftest.ts")
    try:
        with urllib.request.urlopen(base + f"/stream/{cid}.ts?via=selftest", timeout=30) as r, open(tmp, "wb") as out:
            t0 = time.time()
            stats = None
            while time.time() - t0 < 14:
                chunk = r.read(65536)
                if not chunk:
                    break
                out.write(chunk)
                got += len(chunk)
                if stats is None and time.time() - t0 > 9:
                    stats = api(base, "GET", f"tv/stats/{cid}")
    except Exception as e:
        err = str(e)
    say(got > 500_000, "channel streams", f"{got // 1024} KB in about 14 s {err}")
    fp = shutil.which("ffprobe") or os.path.join(os.path.dirname(ffmpeg), "ffprobe")
    code, txt = run([fp, "-v", "error", "-select_streams", "v:0", "-show_entries",
                     "stream=codec_name,width,height,color_transfer", "-of", "csv=p=0", tmp])
    say(code == 0 and txt.startswith("h264,"), "stream is H.264", txt.strip())
    # Stats for Nerds: wait for ffprobe of the source
    for _ in range(20):
        if stats and stats.get("probe"):
            break
        time.sleep(1.5)
        try:
            with urllib.request.urlopen(base + f"/stream/{cid}.ts?via=selftest", timeout=10) as r:
                r.read(200_000)
                stats = api(base, "GET", f"tv/stats/{cid}")
        except Exception:
            pass
    ok = bool(stats and stats.get("running") and (stats.get("output") or {}).get("encoder"))
    say(ok, "Stats for Nerds", json.dumps({k: (stats or {}).get(k) for k in ("playing", "probe")})[:300] if stats else "none")
    pv = ((stats or {}).get("probe") or {}).get("video") or {}
    say(bool(pv.get("codec")), "Stats for Nerds reads the file", f"{pv.get('codec')} {pv.get('width')}x{pv.get('height')} {pv.get('hdr')}")

    # ---- a pictures channel on the server
    try:
        pch = next((c for c in api(base, "GET", "channels") if c.get("name") == "Selftest Pictures"), None) or \
            api(base, "POST", "channels", {"number": 991, "name": "Selftest Pictures", "type": "pictures"})
        api(base, "PUT", f"channels/{pch['id']}", {"pictures": {"paths": [pics], "seconds": 3, "transition": "random",
                                                                 "caption": "folder_date"}})
        got, pstats = 0, None
        with urllib.request.urlopen(base + f"/stream/{pch['id']}.ts?via=selftest", timeout=30) as r:
            t0 = time.time()
            while time.time() - t0 < 12:
                chunk = r.read(65536)
                if not chunk:
                    break
                got += len(chunk)
                if pstats is None and time.time() - t0 > 8:
                    pstats = api(base, "GET", f"tv/stats/{pch['id']}")
        say(got > 300_000, "pictures channel streams", f"{got // 1024} KB")
        say(((pstats or {}).get("playing") or {}).get("kind") == "picture", "pictures channel in Stats for Nerds",
            ((pstats or {}).get("pictures") or {}).get("path"))
    except Exception as e:
        say(False, "pictures channel", repr(e))
        pch = None

    # ---- the checks, the report, a backup
    checks = api(base, "GET", "diag/checks", timeout=90)["checks"]
    bad = [f"{c['title']}: {c['detail']}" for c in checks if c["status"] == "fail"]
    for c in checks:
        if c["status"] != "ok":
            print(f"      setup check {c['status']}: {c['title']}: {c['detail'][:160]}")
    say(not [b_ for b_ in bad if "Selftest" in b_ or "ffmpeg" in b_.lower()], "setup check has no new problems", "; ".join(bad)[:300])
    rep = api(base, "GET", "diag/report", raw=True, timeout=120)
    say(rep[:2] == b"PK", "diagnostic report", f"{len(rep) // 1024} KB")
    bk = api(base, "GET", "backup.zip", raw=True, timeout=120)
    say(bk[:2] == b"PK", "backup", f"{len(bk) // 1024} KB")

    if a.cleanup:
        api(base, "DELETE", f"channels/{cid}")
        if pch:
            api(base, "DELETE", f"channels/{pch['id']}")
        api(base, "POST", "settings", {"folders": folders, "stats_for_nerds": bool(settings.get("stats_for_nerds"))})
        shutil.rmtree(media, ignore_errors=True)
    return finish()


def finish():
    failed = [n for ok, n in RESULTS if not ok]
    print(f"\n{len(RESULTS) - len(failed)} passed, {len(failed)} failed" + (": " + ", ".join(failed) if failed else ""))
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
