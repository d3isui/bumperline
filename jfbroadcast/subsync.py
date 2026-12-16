"""Auto-sync for subtitles: find how far a subtitle file is ahead of or behind the voices in the video.

A few stretches of the show's sound are decoded with ffmpeg (only those stretches are read, so a big file on the
media server costs seconds, not the whole file), and the loudness of the voice range (300 - 3400 Hz) is followed in
20 ms steps. Speech flutters: its loudness rises and falls with every syllable, several times a second, while music
holds its notes, so what's measured is how much the loudness jumps around from moment to moment. The subtitle file's dialogue lines are then slid along that, and the shift where the lines sit most on
speech wins. This is the idea behind tools like ffsubsync; here it's plain Python, no extra packages.

Subtitles timed for a different speed of the film (made for a 25 or 24 frames-a-second copy, played against a 23.976
one) drift further out as the film goes on; one shift can't fix that, so the usual speed ratios are tried too, and the
subtitles are stretched by the one that fits (retime()).

The answer only counts when it's clear: the best fit has to stand well above all the others, and the stretches of
sound have to agree with each other.
"""
import logging
import math
import re
import subprocess
from array import array

log = logging.getLogger("subsync")

STEP = 0.02          # seconds per loudness step
RATE = 8000          # samples a second, decoded
SEARCH = 90.0        # the furthest shift looked for, either way (seconds)
WINDOW = 150.0       # length of each stretch of sound
MIN_Z = 6.0          # how far the best shift has to stand above the rest (robust z-score) to be trusted
AGREE = 0.5          # stretches agree when their best shifts are this close (seconds)


class SyncError(Exception):
    """A plain-language reason the sync couldn't be worked out."""


# ---------------------------------------------------------------- subtitle lines

_SRT_TIME = re.compile(r"(\d+):(\d{1,2}):(\d{1,2})[,.](\d{1,3})\s*-->\s*(\d+):(\d{1,2}):(\d{1,2})[,.](\d{1,3})")
_ASS_TIME = re.compile(r"(\d+):(\d{1,2}):(\d{1,2})[.,](\d{1,2})")
_ASS_TAG = re.compile(r"\{[^}]*\}")


def _ms(h, m, s, frac):
    return int(h) * 3600 + int(m) * 60 + int(s) + int(frac) / (10 ** len(frac))


def cue_times(data):
    """[(start, end)] of the spoken lines in an SRT, WebVTT or ASS/SSA file, in seconds, sorted. For ASS, only
    lines in dialogue styles (along the bottom, not placed with \\pos or drawn): signs and song lyrics aren't speech."""
    text = (data[3:] if data.startswith(b"\xef\xbb\xbf") else data).decode("utf-8", "replace")
    cues = []
    if re.search(r"^\[events\]", text, re.I | re.M):
        from . import assfix
        try:
            _, styles = assfix.dialogue_styles(data)
        except Exception:
            styles = {}
        bottom = {k.lower() for k, v in styles.items() if v.get("bottom")}
        fmt = None
        in_events = False
        for line in text.splitlines():
            ls = line.strip()
            if ls.startswith("["):
                in_events = ls.lower() == "[events]"
                continue
            if not in_events:
                continue
            if ls.lower().startswith("format:"):
                fmt = [f.strip().lower() for f in ls[7:].split(",")]
                continue
            if not ls.lower().startswith("dialogue:") or not fmt:
                continue
            parts = ls[9:].split(",", len(fmt) - 1)
            if len(parts) < len(fmt):
                continue
            f = dict(zip(fmt, parts))
            try:
                a = _ASS_TIME.fullmatch(f["start"].strip())
                b = _ASS_TIME.fullmatch(f["end"].strip())
                s, e = _ms(*a.groups()), _ms(*b.groups())
            except (AttributeError, KeyError):
                continue
            body = f.get("text", "")
            if re.search(r"\\(pos|move|p[1-9])\b", body) or re.search(r"\\an?[4-9]\b", body):
                continue                     # placed on the picture or a drawing: a sign
            if bottom and f.get("style", "").strip().lower() not in bottom:
                continue
            if not _ASS_TAG.sub("", body).replace("\\N", "").replace("\\n", "").strip():
                continue
            if e > s:
                cues.append((s, e))
    else:
        for m in _SRT_TIME.finditer(text):
            g = m.groups()
            s, e = _ms(*g[:4]), _ms(*g[4:])
            if e > s:
                cues.append((s, e))
    cues = sorted(set(cues))
    # lines on screen together (two speakers) count once: merge overlaps
    out = []
    for s, e in cues:
        if out and s <= out[-1][1]:
            out[-1] = (out[-1][0], max(out[-1][1], e))
        else:
            out.append((s, e))
    return out


# ---------------------------------------------------------------- speech in the sound

def speech_curve(ffmpeg, src, start, length, *, headers=None, amap="0:a:0", timeout=240):
    """How speech-like each 20 ms of [start, start + length) sounds: how much the voice range's loudness jumps around
    (syllables) near that moment. A list of floats around 0 (positive: more speech-like than average)."""
    cmd = [ffmpeg, "-hide_banner", "-loglevel", "error", "-nostdin"]
    if headers:
        cmd += ["-headers", "".join(f"{k}: {v}\r\n" for k, v in headers.items())]
    cmd += ["-ss", f"{max(0.0, start):.3f}", "-t", f"{length:.3f}", "-i", src, "-map", amap, "-vn", "-sn", "-dn",
            "-af", "highpass=f=300,lowpass=f=3400", "-ac", "1", "-ar", str(RATE), "-f", "s16le", "pipe:1"]
    try:
        r = subprocess.run(cmd, capture_output=True, timeout=timeout)
    except subprocess.TimeoutExpired:
        raise SyncError("reading the sound took too long")
    if r.returncode or len(r.stdout) < RATE * 2 * 10:
        err = r.stderr.decode("utf-8", "replace").strip().splitlines()
        raise SyncError("couldn't read the sound" + (f": {err[-1][:160]}" if err else ""))
    a = array("h")
    a.frombytes(r.stdout[: len(r.stdout) // 2 * 2])
    n = int(RATE * STEP)
    loud = []
    for i in range(0, len(a) - n + 1, n):
        seg = a[i:i + n]
        loud.append(10 * math.log10(sum(v * v for v in seg) / n + 1.0))
    # flutter: how far each step is from the average of the steps around it (±0.12 s), averaged over ±0.2 s
    flutter = [abs(v - m) for v, m in zip(loud, _mean_around(loud, 6))]
    out = _mean_around(flutter, 10)
    m = sum(out) / len(out)
    return [v - m for v in out]


def _mean_around(vals, k):
    """Each value's neighbourhood average (k steps either side)."""
    pre = [0.0]
    for v in vals:
        pre.append(pre[-1] + v)
    n = len(vals)
    return [(pre[min(n, i + k + 1)] - pre[max(0, i - k)]) / (min(n, i + k + 1) - max(0, i - k)) for i in range(n)]


# ---------------------------------------------------------------- lining them up

def _scores(curve, t0, cues, shifts):
    """For each shift d: how much speech lies under the subtitle lines moved by d (+ = later), in [t0, t0 + len)."""
    n = len(curve)
    pre = [0.0]
    for v in curve:
        pre.append(pre[-1] + v)
    end = t0 + n * STEP
    near = [(s, e) for s, e in cues if e > t0 - SEARCH and s < end + SEARCH]
    out = []
    for d in shifts:
        tot = 0.0
        for s, e in near:
            a = int(round((s + d - t0) / STEP))
            b = int(round((e + d - t0) / STEP))
            if b <= 0 or a >= n:
                continue
            tot += pre[min(n, b)] - pre[max(0, a)]
        out.append(tot)
    return out


def _robust_z(vals, i):
    srt = sorted(vals)
    med = srt[len(srt) // 2]
    mad = sorted(abs(v - med) for v in vals)[len(vals) // 2] * 1.4826 or 1e-9
    return (vals[i] - med) / mad


# film speeds subtitles are often timed for, as (subtitle time → film time) stretches: the first is "same speed"
SPEEDS = [(1.0, ""), (25 / 23.976, "25 → 23.976"), (23.976 / 25, "23.976 → 25"), (24 / 23.976, "24 → 23.976"),
          (23.976 / 24, "23.976 → 24"), (25 / 24, "25 → 24"), (24 / 25, "24 → 25")]


def best_fit(windows, cues):
    """The best (stretch, shift) for these subtitle lines: {"scale", "speeds", "shift", "z", "each"}. A stretch other
    than 1 is only taken when it fits clearly better than none."""
    tries = []
    for scale, name in SPEEDS:
        sc = [(s * scale, e * scale) for s, e in cues]
        try:
            r = best_shift(windows, sc)
        except SyncError as e:
            tries.append((-1.0, scale, name, e))
            continue
        tries.append((r["z"], scale, name, r))
    def spread(t):
        each = [e for e in t[3]["each"] if e is not None]
        return max(each) - min(each) if len(each) > 1 else 0.0
    # the right speed is the one the stretches of sound agree on most closely (a wrong one leaves them a steadily
    # growing distance apart); a stretch has to beat "same speed" clearly, by more than 0.15 s of agreement
    ok = sorted((t for t in tries if not isinstance(t[3], SyncError)),
                key=lambda t: (spread(t) + (0.15 if t[1] != 1.0 else 0.0), -t[0]))
    if not ok:
        raise tries[0][3]
    z, scale, name, r = ok[0]
    return dict(r, scale=scale, speeds=name)


def best_shift(windows, cues):
    """windows: [(start second, speech curve)]. Returns {"shift", "z", "each": [per-stretch shift or None],
    "drift"}: shift = seconds to move the subtitles (+ = later). Raises SyncError when it isn't clear."""
    coarse = [round(-SEARCH + i * 0.1, 2) for i in range(int(2 * SEARCH / 0.1) + 1)]
    per = [_scores(c, t0, cues, coarse) for t0, c in windows]
    total = [sum(p[i] for p in per) for i in range(len(coarse))]
    bi = max(range(len(coarse)), key=total.__getitem__)
    z = _robust_z(total, bi)
    each = []
    for (t0, c), p in zip(windows, per):
        i = max(range(len(coarse)), key=p.__getitem__)
        each.append(coarse[i] if _robust_z(p, i) >= MIN_Z * 0.7 else None)
    # finer, around the winner
    fine = [round(coarse[bi] + (j - 10) * STEP, 3) for j in range(21)]
    ft = [sum(v) for v in zip(*[_scores(c, t0, cues, fine) for t0, c in windows])]
    shift = fine[max(range(len(fine)), key=ft.__getitem__)]
    found = [e for e in each if e is not None]
    res = {"shift": shift, "z": round(z, 1), "each": each, "drift": False}
    if len(found) >= 2 and max(found) - min(found) > 1.0:
        # every stretch is sure of itself but they disagree: steadily changing means a different film speed
        ts = [t0 for (t0, _), e in zip(windows, each) if e is not None]
        steady = all((b - a) * (y - x) > 0 for a, b, x, y in zip(ts, ts[1:], found, found[1:]))
        res["drift"] = steady
        raise SyncError("the subtitles drift further out as the film goes on (they were timed for a different "
                        "speed of the film), so one shift can't fix them" if steady else
                        "different parts of the film disagree on how far out the subtitles are")
    if z < MIN_Z or (len(windows) > 1 and len([e for e in found if abs(e - shift) <= AGREE]) < min(3, len(windows))):
        raise SyncError("couldn't line the subtitles up with the dialogue (too much music or too little talking in "
                        "the parts listened to, or the subtitles are for a different version of the film)")
    return res


def plan_windows(duration):
    """Which stretches of a video `duration` seconds long to listen to: [(start, length)]."""
    if duration >= 900:
        return [(round(duration * f), WINDOW) for f in (0.12, 0.3, 0.48, 0.66, 0.84)]
    length = min(WINDOW * 2, max(60.0, duration * 0.8))
    return [(max(0.0, (duration - length) / 2), length)]


def measure(ffmpeg, src, cues, duration, *, headers=None, amap="0:a:0", progress=None):
    """The shift to apply to these subtitle lines so they match the voices in src (+ = later)."""
    if len(cues) < 20:
        raise SyncError("the subtitles have too few dialogue lines to line up")
    windows = []
    for start, length in plan_windows(duration):
        if not any(e > start - SEARCH and s < start + length + SEARCH for s, e in cues):
            continue
        if progress:
            progress(len(windows))
        windows.append((start, speech_curve(ffmpeg, src, start, length, headers=headers, amap=amap)))
    if not windows:
        raise SyncError("the subtitles have no dialogue in the parts listened to")
    return best_fit(windows, cues)


_SRT_ANY = re.compile(r"(\d+):(\d{1,2}):(\d{1,2})([,.])(\d{3})(?=\s*-->|\s*$|\s+)")


def retime(data, scale):
    """The subtitle file (SRT, WebVTT, ASS/SSA bytes) with every line's times multiplied by scale."""
    if scale == 1.0:
        return data
    bom = data.startswith(b"\xef\xbb\xbf")
    text = (data[3:] if bom else data).decode("utf-8", "surrogateescape")

    def fmt_srt(t, sep):
        ms = int(round(max(0.0, t) * 1000))
        return f"{ms // 3600000:02d}:{ms // 60000 % 60:02d}:{ms // 1000 % 60:02d}{sep}{ms % 1000:03d}"

    def fmt_ass(t):
        cs = int(round(max(0.0, t) * 100))
        return f"{cs // 360000}:{cs // 6000 % 60:02d}:{cs // 100 % 60:02d}.{cs % 100:02d}"

    out = []
    if re.search(r"^\[events\]", text, re.I | re.M):
        fmt, in_ev = None, False
        for line in text.split("\n"):
            ls = line.strip()
            if ls.startswith("["):
                in_ev = ls.lower() == "[events]"
            elif in_ev and ls.lower().startswith("format:"):
                fmt = [f.strip().lower() for f in ls[7:].split(",")]
            elif in_ev and fmt and re.match(r"(dialogue|comment):", ls, re.I):
                head, rest = line.split(":", 1)
                parts = rest.split(",", len(fmt) - 1)
                for key in ("start", "end"):
                    if key in fmt and fmt.index(key) < len(parts):
                        i = fmt.index(key)
                        m = _ASS_TIME.fullmatch(parts[i].strip())
                        if m:
                            parts[i] = (" " if i == 0 and parts[i].startswith(" ") else "") + fmt_ass(_ms(*m.groups()) * scale)
                line = head + ":" + ",".join(parts)
            out.append(line)
    else:
        for line in text.split("\n"):
            if "-->" in line:
                line = _SRT_ANY.sub(lambda m: fmt_srt(_ms(m.group(1), m.group(2), m.group(3), m.group(5)) * scale,
                                                      m.group(4)), line)
            out.append(line)
    res = "\n".join(out).encode("utf-8", "surrogateescape")
    return (b"\xef\xbb\xbf" if bom else b"") + res
