"""The CRT effect: a channel made to look like it's on an old television.

Off unless a channel turns it on (channel → Appearance → CRT effect). It's the last thing done to the picture, so the
shows, the cards, the logo and the clock all sit "behind the glass", and it's part of the stream: every player shows
it. Each look is a few cheap ffmpeg filters (softness, colour bleed, grain) plus one still picture laid over the
frame (scanlines, the darker edges of the tube, its rounded corners), drawn once per size and kept in the cache.
"""
import hashlib
from pathlib import Path

from PIL import Image, ImageChops, ImageDraw, ImageFilter

# what each look is made of (at "Normal" strength):
#   scan     how dark the gaps between scanlines get (0-1)
#   soft     horizontal softness of the picture (blur sigma at 720p): a tube never drew sharp edges
#   bleed    colour smeared sideways (sigma at 720p), shift = colour pushed off to one side (pixels at 720p)
#   sat      colour strength; gain makes up for the light the scanlines take away
#   vig      how dark the edges of the screen get (0-1)
#   noise    grain / snow (0-100)
#   mono     black and white
#   tape     the torn strip at the bottom of a tape's picture
STYLES = {
    "scanlines": {"scan": 0.34, "soft": 0.0, "bleed": 0.0, "shift": 0, "sat": 1.0, "vig": 0.12, "noise": 0},     # just the lines
    "tv90": {"scan": 0.30, "soft": 0.55, "bleed": 2.2, "shift": 1, "sat": 1.14, "vig": 0.30, "noise": 0},         # the living-room set
    "arcade": {"scan": 0.52, "soft": 0.22, "bleed": 0.6, "shift": 0, "sat": 1.24, "vig": 0.20, "noise": 0},       # sharp, deep lines, vivid
    "vhs": {"scan": 0.14, "soft": 0.95, "bleed": 4.0, "shift": 3, "sat": 0.92, "vig": 0.22, "noise": 5, "tape": True},
    "bw": {"scan": 0.28, "soft": 0.70, "bleed": 0.0, "shift": 0, "sat": 0.0, "vig": 0.50, "noise": 6, "mono": True},
}
STRENGTHS = {"subtle": 0.6, "normal": 1.0, "strong": 1.45}
SHAPES = ("flat", "rounded", "curved")      # the screen's outline: square, rounded corners, or a tube's bowed edges too
DEFAULT = {"style": "", "strength": "normal", "shape": "rounded"}
VERSION = 4          # (bump to redraw the cached overlays)


def normalize(cfg):
    """The channel's setting, cleaned up. style "" = off."""
    c = cfg if isinstance(cfg, dict) else {}
    style = c.get("style") if c.get("style") in STYLES else ""
    return {"style": style, "strength": c.get("strength") if c.get("strength") in STRENGTHS else "normal",
            "shape": c.get("shape") if c.get("shape") in SHAPES else "rounded"}


def enabled(cfg):
    return bool(normalize(cfg)["style"])


def _params(cfg):
    c = normalize(cfg)
    p, k = dict(STYLES[c["style"]]), STRENGTHS[c["strength"]]
    for name in ("scan", "soft", "bleed", "vig", "noise"):
        p[name] = p[name] * k
    p["scan"], p["vig"] = min(0.8, p["scan"]), min(0.85, p["vig"])
    p["shift"] = round(p["shift"] * k)
    if not p.get("mono"):
        p["sat"] = 1 + (p["sat"] - 1) * k
    return c, p


def scan_period(H):
    """Rows per scanline: an old set drew about 240 lines a field, whatever the size of today's picture."""
    return max(3, round(H / 240))


def overlay(cfg, W, H, cache_dir):
    """The still picture laid over the frame (scanlines, dark edges, the outline of the glass, a tape's torn
    bottom edge): drawn once for this look and size. Returns its path."""
    c, p = _params(cfg)
    key = hashlib.md5(repr((VERSION, sorted(c.items()), W, H)).encode()).hexdigest()[:14]
    cache_dir = Path(cache_dir)
    path = cache_dir / f"crt-{key}.png"
    if path.is_file():
        return path
    s = H / 720
    # --- scanlines: one column, tiled. Soft-edged where there are rows enough to shape them
    period = scan_period(H)
    col = Image.new("L", (1, period), 0)
    for y in range(period):
        d = abs((y + 0.5) / period - 0.5) * 2                 # 0 in the middle of a line, 1 in the gap
        a = max(0.0, (d - 0.34) / 0.66) ** 1.4 if period > 3 else (1.0 if y == period - 1 else 0.0)
        col.putpixel((0, y), round(255 * p["scan"] * a))
    dark = col.resize((W, period)).crop((0, 0, W, period))
    lines = Image.new("L", (W, H), 0)
    for y in range(0, H, period):
        lines.paste(dark, (0, y))
    # --- the edges of the tube are darker than its middle
    if p["vig"] > 0:
        g = Image.radial_gradient("L").resize((int(W * 1.5), int(H * 1.5)), Image.BILINEAR)
        g = g.crop(((g.width - W) // 2, (g.height - H) // 2, (g.width - W) // 2 + W, (g.height - H) // 2 + H))
        g = g.point(lambda v: round(255 * p["vig"] * min(1.0, max(0.0, (v - 70) / 150)) ** 1.6))
        lines = ImageChops.screen(lines, g)
    # --- the bottom of a tape's picture: a few torn, brighter lines where the heads switch
    tape = None
    if p.get("tape"):
        import random
        rnd = random.Random(7)
        tape = Image.new("RGBA", (W, H), (0, 0, 0, 0))
        d = ImageDraw.Draw(tape)
        band = max(4, round(9 * s))
        for y in range(H - band, H):
            x, k = 0, (y - (H - band)) / band
            while x < W:
                run = rnd.randint(int(8 * s), int(120 * s))
                v = rnd.choice((0, 0, 40, 255, 255, 200))
                d.line((x, y, x + run, y), fill=(v, v, v, round(rnd.randint(40, 150) * (0.4 + 0.6 * k))))
                x += run
    # --- the outline of the glass: rounded corners, and for a curved tube edges that bow out in the middle. Only
    #     the outline is shaped (the picture isn't bent), so it costs nothing and nothing is resampled
    if c["shape"] != "flat":
        r = H * (0.075 if p.get("mono") else 0.055)
        bow = (0.016, 0.030) if c["shape"] == "curved" else (0.0, 0.0)      # how far the corners sit in: (x, y), of the frame
        m = Image.new("L", (W, H), 255)
        ImageDraw.Draw(m).polygon(_outline(W, H, r, bow), fill=0)
        m = m.filter(ImageFilter.GaussianBlur(max(1.0, 1.6 * s)))
        lines = ImageChops.lighter(lines, m)
    out = Image.new("RGBA", (W, H), (0, 0, 0, 255))
    out.putalpha(lines)
    if tape is not None:
        out = Image.alpha_composite(out, tape)
    cache_dir.mkdir(parents=True, exist_ok=True)
    for old in sorted(cache_dir.glob("crt-*.png"), key=lambda f: f.stat().st_mtime)[:-24]:      # (keep the folder small)
        try:
            old.unlink()
        except OSError:
            pass
    tmp = path.with_suffix(".tmp.png")
    out.save(tmp, optimize=False, compress_level=3)
    tmp.replace(path)
    return path


def _outline(W, H, r, bow):
    """The screen's outline as a polygon: a rounded rectangle whose corners are pulled in by bow (the edges then bow
    outward in the middle, as a tube's do)."""
    import math
    pts = []
    for cx, cy, a0 in ((W - 1 - r, r, -90), (W - 1 - r, H - 1 - r, 0), (r, H - 1 - r, 90), (r, r, 180)):
        for i in range(13):
            a = math.radians(a0 + i * 7.5)
            pts.append((cx + r * math.cos(a), cy + r * math.sin(a)))
    dense = []
    for i, (x0, y0) in enumerate(pts):                         # (points along the straight edges too, so they can bow)
        x1, y1 = pts[(i + 1) % len(pts)]
        n = max(1, int(math.hypot(x1 - x0, y1 - y0) / 12))
        dense += [(x0 + (x1 - x0) * j / n, y0 + (y1 - y0) * j / n) for j in range(n)]
    hw, hh = (W - 1) / 2, (H - 1) / 2
    out = []
    for x, y in dense:
        xn, yn = (x - hw) / hw, (y - hh) / hh
        out.append((x - xn * abs(yn) ** 2 * bow[0] * W, y - yn * abs(xn) ** 2 * bow[1] * H))
    return out


def filters(cfg, W, H):
    """The ffmpeg filters run on the picture (yuv420p) before the overlay goes on: [filter, ...]."""
    c, p = _params(cfg)
    s = H / 720
    out = []
    if p["soft"] > 0.05:
        # softness the cheap way: squeeze the picture sideways and stretch it back (a tube's limited detail along a
        # line; a quarter of the work of a blur filter)
        w2 = max(16, round(W / (1 + p["soft"] * 0.9) / 2) * 2)
        out.append(f"scale={w2}:{H}:flags=bilinear,scale={W}:{H}:flags=bilinear")
    if p["bleed"] > 0.05 and not p.get("mono"):
        out.append(f"gblur=sigma={p['bleed'] * s:.2f}:sigmaV={p['bleed'] * s * 0.3:.2f}:planes=6")
    if p["shift"] and not p.get("mono"):
        n = max(1, round(p["shift"] * s / 2))                  # (the colour planes are half as wide as the picture)
        out.append(f"chromashift=cbh={n}:crh={-n}")
    # brightness given back for what the scanlines take, and the colour strength, in one table lookup
    period = scan_period(H)
    lost = p["scan"] * (0.33 if period <= 3 else 0.27)
    gain = min(1.45, 1 / max(0.55, 1 - lost * 0.8))
    y = f"clip((val-16)*{gain:.3f}+16\\,16\\,235)"
    if p.get("mono"):
        out.append(f"lutyuv=y={y}:u=128:v=128")
    elif abs(p["sat"] - 1) > 0.01 or gain > 1.01:
        out.append(f"lutyuv=y={y}:u=clip((val-128)*{p['sat']:.3f}+128\\,16\\,240):v=clip((val-128)*{p['sat']:.3f}+128\\,16\\,240)")
    if p["noise"] >= 1:
        out.append(f"noise=c0s={round(p['noise'])}:c0f=t+u")
    return out


def graph(cfg, W, H, cache_dir, esc, src="crt0", out_tail=""):
    """The piece of filter graph that ends a channel's picture, CRT effect included. It carries on a chain already
    in yuv420p and names nothing but its own labels:

        ...,format=yuv420p,<filters>[crt0];movie=<overlay>,format=yuva420p[crtm];[crt0][crtm]overlay=...,format=yuv420p<out_tail>

    Returns the text that follows "format=yuv420p," in the caller's chain."""
    pre = filters(cfg, W, H)
    png = overlay(cfg, W, H, cache_dir)
    head = (",".join(pre) + f"[{src}]") if pre else f"null[{src}]"
    # (the overlay is turned into the video's own pixel format once, so laying it on each frame is cheap: letting
    #  ffmpeg pick the format costs five times as much)
    return (f"{head};movie=filename={esc(png.as_posix())},format=yuva420p[crtm];"
            f"[{src}][crtm]overlay=0:0:format=yuv420:eof_action=repeat,format=yuv420p{out_tail}")


def test_card(W=1280, H=720):
    """A colourful picture to try the looks on (the admin page's preview): bars, a ramp, shapes and fine lines."""
    im = Image.new("RGB", (W, H), (18, 20, 30))
    d = ImageDraw.Draw(im)
    bars = ((235, 235, 235), (235, 235, 16), (16, 235, 235), (16, 235, 16), (235, 16, 235), (235, 16, 16), (16, 16, 235))
    bw = W / len(bars)
    for i, col in enumerate(bars):
        d.rectangle((round(i * bw), 0, round((i + 1) * bw), int(H * 0.52)), fill=col)
    for x in range(W):                                           # grey ramp
        v = round(255 * x / (W - 1))
        d.line((x, int(H * 0.52), x, int(H * 0.62)), fill=(v, v, v))
    # a cartoon sky with a sun, hills and a house: flat colours and hard edges, which is where a tube shows most
    top = int(H * 0.62)
    d.rectangle((0, top, W, H), fill=(92, 190, 255))
    d.ellipse((W * 0.08, top + H * 0.04, W * 0.08 + H * 0.16, top + H * 0.20), fill=(255, 221, 60), outline=(40, 30, 20), width=max(2, H // 240))
    d.ellipse((-W * 0.1, top + H * 0.22, W * 0.5, H * 1.3), fill=(88, 200, 90), outline=(30, 60, 30), width=max(2, H // 240))
    d.ellipse((W * 0.35, top + H * 0.26, W * 1.1, H * 1.4), fill=(60, 170, 80), outline=(30, 60, 30), width=max(2, H // 240))
    hx, hy, hs = W * 0.62, top + H * 0.10, H * 0.17
    d.rectangle((hx, hy + hs * 0.5, hx + hs * 1.3, hy + hs * 1.35), fill=(240, 96, 80), outline=(40, 20, 20), width=max(2, H // 240))
    d.polygon(((hx - hs * 0.15, hy + hs * 0.5), (hx + hs * 0.65, hy - hs * 0.1), (hx + hs * 1.45, hy + hs * 0.5)), fill=(120, 70, 200), outline=(40, 20, 60))
    d.rectangle((hx + hs * 0.5, hy + hs * 0.85, hx + hs * 0.8, hy + hs * 1.35), fill=(255, 235, 150), outline=(40, 20, 20))
    for i in range(0, int(W * 0.16), max(2, H // 180) * 2):     # fine vertical lines (they soften first)
        d.line((W * 0.82 + i, top + H * 0.05, W * 0.82 + i, top + H * 0.17), fill=(255, 255, 255), width=max(1, H // 360))
    return im
