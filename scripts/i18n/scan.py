"""For translators: English lines found in the page scripts and in the Python messages the pages show (setup checks,
folder and ffmpeg messages). Complements collect.py, which only sees what's on screen while it looks.

    python scripts/i18n/scan.py > scanned.json
"""
import json
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
WEB_FILES = ["web/app.js", "web/tv.js", "web/tv-profiles.js", "web/panel.html", "web/tv.html", "web/index.html"]
PY_FILES = ["jfbroadcast/diagnostics.py", "jfbroadcast/ffinstall.py", "jfbroadcast/localfiles.py", "jfbroadcast/winsetup.py",
            "jfbroadcast/launcher.py"]


def placeholders(s):
    """${...} (balanced) and Python {...} → {0}, {1}..."""
    out, i, n = [], 0, 0
    while i < len(s):
        if s.startswith("${", i):
            depth, j = 1, i + 2
            while j < len(s) and depth:
                depth += {"{": 1, "}": -1}.get(s[j], 0)
                j += 1
            out.append(f"{{{n}}}")
            n += 1
            i = j
        else:
            out.append(s[i])
            i += 1
    return "".join(out)


def keep(s):
    t = re.sub(r"\{\d\}", "", s)
    if not re.search(r"[A-Za-z]{2}", t) or len(s) > 900:
        return False
    if re.fullmatch(r"[\w.#\-\[\]=:>~*+ ,()\"'/]+", s) and " " not in s.strip():
        return False                                  # identifiers, selectors, ids
    if re.search(r"^[a-z_]+$|^#?[a-z][\w-]*$|\.(js|css|png|json|py)\b|^https?://|=>|\bfunction\b|;\s*$|^\s*[.#][\w-]+\s*\{", s):
        return False
    if re.search(r"(?:^|\s)(?:var\(--|rgba?\(|px\b|\d+%\s*$)", s):
        return False
    return True


def norm(s):
    return re.sub(r"\s+", " ", s).strip()


found = set()
for f in WEB_FILES:
    text = (ROOT / f).read_text("utf-8")
    for m in re.finditer(r">([^<>]{2,600})<", text):                    # text between tags
        s = norm(placeholders(m.group(1)))
        if keep(s) and not s.startswith(("{0}", "$")) or (keep(s) and len(re.sub(r"\{\d\}", "", s).strip()) > 3):
            found.add(s)
    for m in re.finditer(r'(?:title|placeholder|aria-label|alt)="([^"]{2,300})"', text):
        s = norm(placeholders(m.group(1)))
        if keep(s):
            found.add(s)
    for m in re.finditer(r'(?:toast|confirm|alert|prompt|note|say|textContent\s*=|innerText\s*=)\(?\s*(["`])((?:\\.|(?!\1).){3,600})\1', text, re.S):
        s = norm(placeholders(m.group(2)))
        if keep(s) and " " in s:
            found.add(s)
    for m in re.finditer(r'\[\s*"[\w-]+"\s*,\s*"([^"]{2,120})"\s*\]', text):    # [["value", "Label"], ...]
        s = norm(m.group(1))
        if keep(s):
            found.add(s)
    for m in re.finditer(r'"([A-Z][^"<>{}]{2,200})"', text):               # "Sentences like this."
        s = norm(m.group(1))
        if keep(s) and " " in s and not re.search(r"[;=]|\(\)", s):
            found.add(s)
for f in PY_FILES:
    text = (ROOT / f).read_text("utf-8")
    for m in re.finditer(r'(?<![\w])f?"((?:\\.|[^"\\]){6,600})"', text):
        raw = m.group(1)
        n = [0]

        def sub(_m):
            n[0] += 1
            return f"{{{n[0] - 1}}}"
        s = norm(re.sub(r"\{[^{}]+\}", sub, raw) if m.group(0).startswith("f") else raw)
        if keep(s) and " " in s and s[0].isupper() and not re.search(r"%[sdr]|\\n|^[A-Z_]+\s*=", s):
            found.add(s)
json.dump(sorted(found), sys.stdout, indent=0, ensure_ascii=False)
