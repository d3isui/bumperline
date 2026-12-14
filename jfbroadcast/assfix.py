"""Styled (ASS/SSA) subtitles that don't say what screen size they were written for.

An ASS file measures every font size and position against a reference resolution, its PlayResX x PlayResY. When a file
leaves that out, libass (like VSFilter) falls back to 384 x 288, so a file written for 1080p, with dialogue in size 60
or so, comes out nearly four times too big. fix_playres() spots that and adds the resolution the file was evidently
written for, judging by its positions and the size of its main dialogue style. Files that say, or whose sizes suit
384 x 288 anyway, are left exactly as they are."""
import re

HEIGHTS = (360, 480, 720, 1080, 1440, 2160)     # the reference heights a file can be given
LOW = 288                                        # what libass assumes when a file doesn't say
DIALOGUE = 0.065                                 # a dialogue line's usual height, as a share of the picture's


def _sections(text):
    """{section name (lower case): [its lines]}."""
    out, cur = {}, None
    for line in text.splitlines():
        s = line.strip()
        if s.startswith("[") and s.endswith("]"):
            cur = s[1:-1].strip().lower()
            out.setdefault(cur, [])
        elif cur is not None:
            out[cur].append(line)
    return out


def _fields(line, n):
    """A 'Key: a,b,c' line's comma-separated values (the last field may hold commas)."""
    return [x.strip() for x in line.split(":", 1)[1].split(",", n - 1)]


def _main_size(sec):
    """The font size of the style most dialogue lines use, or None."""
    styles = sec.get("v4+ styles") or sec.get("v4 styles") or []
    fmt = next((_fields(l, 99) for l in styles if l.lower().startswith("format:")), None)
    if not fmt:
        return None
    keys = [k.lower() for k in fmt]
    if "fontsize" not in keys or "name" not in keys:
        return None
    sizes = {}
    for l in styles:
        if l.lower().startswith("style:"):
            v = _fields(l, len(keys))
            try:
                sizes[v[keys.index("name")].lstrip("*")] = float(v[keys.index("fontsize")])
            except (IndexError, ValueError):
                pass
    if not sizes:
        return None
    ev = sec.get("events") or []
    efmt = next((_fields(l, 99) for l in ev if l.lower().startswith("format:")), None)
    use = {}
    if efmt and "style" in [k.lower() for k in efmt]:
        si = [k.lower() for k in efmt].index("style")
        for l in ev:
            if l.lower().startswith("dialogue:"):
                v = _fields(l, len(efmt))
                if len(v) > si:
                    name = v[si].lstrip("*")
                    use[name] = use.get(name, 0) + 1
    best = max(use, key=use.get) if use else None
    return sizes.get(best) or sizes.get("Default") or sorted(sizes.values())[len(sizes) // 2]


_COORDS = re.compile(r"\\(?:pos|move|org)\(([^)]*)\)")


def _extent(sec):
    """The furthest x and y any position, movement or rotation origin reaches."""
    mx = my = 0.0
    for l in sec.get("events") or []:
        for m in _COORDS.finditer(l):
            nums = []
            for x in m.group(1).split(","):
                try:
                    nums.append(float(x))
                except ValueError:
                    pass
            for i in range(0, min(len(nums), 4) - 1, 2):            # (\move's times come after its points)
                mx, my = max(mx, nums[i]), max(my, nums[i + 1])
    return mx, my


def fix_playres(data, aspect=16 / 9):
    """(the subtitle file, a note) with PlayResX/PlayResY added when it needs them; note is "" when nothing changed.
    aspect: the video's width / height, so the added width matches the picture (or text would be stretched)."""
    bom = data.startswith(b"\xef\xbb\xbf")
    text = data[3 if bom else 0:].decode("utf-8", "surrogateescape")
    sec = _sections(text)
    info = sec.get("script info")
    if info is None:
        return data, ""
    keys = {l.split(":", 1)[0].strip().lower(): l.split(":", 1)[1].strip() for l in info if ":" in l and not l.lstrip().startswith(";")}
    if "playresx" in keys or "playresy" in keys:
        return data, ""                                  # (it says; with only one, libass works out the other)
    try:
        layout = int(float(keys.get("layoutresy", 0)))
    except ValueError:
        layout = 0
    size = _main_size(sec)
    mx, my = _extent(sec)
    aspect = aspect if 1.0 < (aspect or 0) < 3.0 else 16 / 9
    if layout:                                           # (written for this, just not said as the PlayRes)
        h = layout
    else:
        need = []
        if mx > LOW * 4 / 3 + 1 or my > LOW + 1:         # positions beyond 384 x 288: it was laid out bigger
            need.append(next((h for h in HEIGHTS if h >= my and h * aspect >= mx - 1), HEIGHTS[-1]))
        if size and size / LOW > 0.11:                   # dialogue over 11% of the picture's height: too big at 288
            need.append(next((h for h in HEIGHTS if size / h <= DIALOGUE * 1.3), HEIGHTS[-1]))
        if not need:
            return data, ""
        h = max(need)
    w = round(h * aspect)
    lines = text.split("\n")
    at = next(i for i, l in enumerate(lines) if l.strip().lower() == "[script info]")
    nl = "\r" if lines[at].endswith("\r") else ""
    lines[at + 1:at + 1] = [f"; Bumperline: this file didn't say what screen size it was written for, so it was given one{nl}",
                            f"PlayResX: {w}{nl}", f"PlayResY: {h}{nl}"]
    out = "\n".join(lines).encode("utf-8", "surrogateescape")
    why = f"dialogue in size {size:g}" if size and size / LOW > 0.11 else f"positions up to {mx:g},{my:g}"
    return (b"\xef\xbb\xbf" if bom else b"") + out, f"its styled subtitles didn't say what screen size they were written " \
        f"for ({why}), so they're shown as written for {w}x{h}"


# ---------------------------------------------------------------- the channel's subtitle size, for dialogue
# Styled subtitles keep their own look, but their dialogue should still follow the channel's size setting (Small,
# Medium, Large, Huge) like plain subtitles do. Only the dialogue styles are resized: the ones most lines use,
# sitting at the bottom and not positioned by hand. Signs, titles, karaoke and song lyrics keep the sizes they were
# typeset at, so nothing ends up overlapping what it was placed against.

_PLACED = re.compile(r"\\(?:pos|move|org|p[1-9])\b|\\(?:pos|move|org)\(")
_RISKY = re.compile(r"[.,=:'\"\\]")


def _playres_y(sec):
    keys = {l.split(":", 1)[0].strip().lower(): l.split(":", 1)[1].strip()
            for l in sec.get("script info") or [] if ":" in l and not l.lstrip().startswith(";")}
    try:
        if keys.get("playresy"):
            return float(keys["playresy"])
        if keys.get("playresx"):                         # (libass: the height from the width)
            x = float(keys["playresx"])
            return 1024.0 if x == 1280 else x * 3 / 4
    except ValueError:
        pass
    return float(LOW)


def dialogue_styles(data):
    """(the script's height, {style name: {size, outline, shadow}}) for the styles its dialogue is set in."""
    text = (data[3:] if data.startswith(b"\xef\xbb\xbf") else data).decode("utf-8", "surrogateescape")
    sec = _sections(text)
    styles_sec = sec.get("v4+ styles") or sec.get("v4 styles") or []
    fmt = next((_fields(l, 99) for l in styles_sec if l.lower().startswith("format:")), None)
    if not fmt:
        return _playres_y(sec), {}
    keys = [k.lower() for k in fmt]
    need = ("name", "fontsize", "alignment")
    if any(k not in keys for k in need):
        return _playres_y(sec), {}
    styles = {}
    for l in styles_sec:
        if not l.lower().startswith("style:"):
            continue
        v = _fields(l, len(keys))
        try:
            name = v[keys.index("name")].strip()
            align = int(v[keys.index("alignment")])
            styles[name] = {"size": float(v[keys.index("fontsize")]),
                            "outline": float(v[keys.index("outline")]) if "outline" in keys else None,
                            "shadow": float(v[keys.index("shadow")]) if "shadow" in keys else None,
                            "bottom": align in (1, 2, 3)}       # (the same numbers mean bottom in old SSA files too)
        except (IndexError, ValueError):
            pass
    ev = sec.get("events") or []
    efmt = next((_fields(l, 99) for l in ev if l.lower().startswith("format:")), None)
    if not efmt:
        return _playres_y(sec), {}
    ek = [k.lower() for k in efmt]
    if "style" not in ek or "text" not in ek:
        return _playres_y(sec), {}
    si, ti = ek.index("style"), ek.index("text")
    count = {}
    for l in ev:
        if not l.lower().startswith("dialogue:"):
            continue
        v = _fields(l, len(ek))
        if len(v) <= ti:
            continue
        name = v[si].lstrip("*").strip()
        if name in styles and not _PLACED.search(v[ti]):
            count[name] = count.get(name, 0) + 1
    plain = {n: c for n, c in count.items() if styles[n]["bottom"] and c >= 3 and not _RISKY.search(n)}
    if not plain:
        return _playres_y(sec), {}
    main = max(plain, key=plain.get)
    base = styles[main]["size"]
    pick = {n: styles[n] for n in plain if base and 0.75 <= styles[n]["size"] / base <= 1.34}
    return _playres_y(sec), pick


def dialogue_overrides(data, share):
    """force_style entries that set the dialogue to `share` of the picture's height (the channel's subtitle size),
    keeping the styles' sizes relative to each other and their outlines in proportion. [] when already about right."""
    h, styles = dialogue_styles(data)
    if not styles or not h:
        return []
    main = max(styles.values(), key=lambda s: s["size"])
    k = share * h / main["size"] if main["size"] else 1
    if 0.95 <= k <= 1.05:
        return []
    out = []
    for name, s in styles.items():
        out.append(f"{name}.Fontsize={s['size'] * k:.1f}")
        if s.get("outline"):
            out.append(f"{name}.Outline={s['outline'] * k:.2f}")
        if s.get("shadow"):
            out.append(f"{name}.Shadow={s['shadow'] * k:.2f}")
    return out
