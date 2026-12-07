"""Sharing a theme: export it to a small file someone else can import on their own server (or to keep a copy).

The file holds everything the theme builder sets (colours, fonts, boxes, decoration, finish) and, when the theme has
its own header picture, the picture itself. Fonts travel by name: a font the other server doesn't have (one of your
own .ttf files) falls back to the font of the theme it was started from.
"""
import base64
import binascii
import json
import re
import time

from . import themes

FORMAT = 1
MAX_PICTURE = 12 * 1024 * 1024
LEAVE_OUT = ("id", "custom", "builtin")
PARTS = ("slate", "weather")          # the parts of a theme that can have a background picture of their own


class ShareError(Exception):
    pass


def export(tid, version):
    if tid in themes.CUSTOM:
        spec = dict(themes.CUSTOM[tid])
    elif tid in themes.THEMES:
        spec = themes.builtin_spec(tid, edit=True)
    else:
        raise ShareError("There's no such theme.")
    doc = {"bumperline_theme": FORMAT, "version": version, "exported": int(time.time()),
           "theme": {k: v for k, v in spec.items() if k not in LEAVE_OUT}}
    f = themes.banner_path((spec.get("banner") or {}).get("file"))
    if f:
        doc["picture"] = {"name": f.name, "data": base64.b64encode(f.read_bytes()).decode("ascii")}
    for part in PARTS:                          # the cards' and the weather channel's own background pictures
        f = themes.banner_path(((spec.get(part) or {}).get("banner") or {}).get("file"))
        if f:
            doc.setdefault("pictures", {})[part] = {"name": f.name, "data": base64.b64encode(f.read_bytes()).decode("ascii")}
    return doc


def file_name(doc):
    name = re.sub(r"[^A-Za-z0-9 _-]+", "", str((doc.get("theme") or {}).get("name") or "theme")).strip() or "theme"
    return f"{name}.bumperline-theme.json"


def parse(data):
    try:
        doc = json.loads(data.decode("utf-8-sig") if isinstance(data, (bytes, bytearray)) else data)
    except (ValueError, UnicodeDecodeError):
        raise ShareError("That isn't a Bumperline theme file.")
    if not isinstance(doc, dict) or "bumperline_theme" not in doc or not isinstance(doc.get("theme"), dict):
        raise ShareError("That isn't a Bumperline theme file.")
    try:
        if int(doc["bumperline_theme"]) > FORMAT:
            raise ShareError("That theme was made by a newer Bumperline. Update this one, then import it again.")
    except (TypeError, ValueError):
        raise ShareError("That isn't a Bumperline theme file.")
    return doc


def import_theme(store, data):
    """Add the theme in an exported file as one of this server's own themes; returns it."""
    doc = parse(data)
    th = {k: v for k, v in doc["theme"].items() if k not in LEAVE_OUT}
    def picture(pic):
        """Save a picture from the file; returns its name here ("" if there's none)."""
        if not (isinstance(pic, dict) and pic.get("data")):
            return ""
        try:
            raw = base64.b64decode(pic["data"], validate=True)
        except (binascii.Error, ValueError, TypeError):
            raise ShareError("The picture in that theme file is damaged.")
        if len(raw) > MAX_PICTURE:
            raise ShareError("The picture in that theme file is too big.")
        try:
            return themes.save_banner(raw)["file"]       # (opened and saved again: only a real picture gets in)
        except Exception:
            raise ShareError("The picture in that theme file can't be read.")
    banner = dict(th.get("banner") or {}) if isinstance(th.get("banner"), dict) else {}
    banner["file"] = picture(doc.get("picture"))
    th["banner"] = banner
    more = doc.get("pictures") if isinstance(doc.get("pictures"), dict) else {}
    for part in PARTS:
        if isinstance(th.get(part), dict):
            b = dict(th[part].get("banner") or {}) if isinstance(th[part].get("banner"), dict) else {}
            b["file"] = picture(more.get(part))
            th[part] = dict(th[part], banner=b)
    names = {t["name"] for t in themes.public_list()}
    name = str(th.get("name") or "Imported theme").strip()[:40] or "Imported theme"
    n = 2
    while name in names:                       # "Sunset", "Sunset 2", ...
        name = f"{str(th.get('name') or 'Imported theme').strip()[:36]} {n}"
        n += 1
    th["name"] = name
    return store.save_theme(th)
