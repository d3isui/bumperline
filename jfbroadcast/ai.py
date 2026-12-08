"""The AI writer: a small language model that writes bumpers.

A bumper marked "written by AI" gets fresh words each time it airs. The model is told what the channel knows (what
just aired, what's next and when, the day and the hour, the weather) and asked for a few short lines; they're checked
and shown on the bumper's usual cards. The bumper's own text is the plain version: it airs whenever the model's words
aren't ready or don't pass the checks, so a channel never waits on the model and never shows a broken card.

Two ways to run a model:

  built-in   Bumperline downloads llama.cpp's small server program (github.com/ggml-org/llama.cpp, MIT licence) into
             data/tools/llama and starts it, only on this computer's own address, when there's writing to do. Models
             are GGUF files in data/models: download one of the two suggested ones, add one from a link, or drop a
             file in the folder.
  server     any program that speaks the OpenAI chat API: Ollama, LM Studio, a llama.cpp server someone already runs.

Either way the conversation is the same HTTP call, so the rest of the code doesn't care which it is.

Writing happens ahead of time (a background thread looks a few minutes down the schedule of the channels being
watched), one request at a time, with the built-in runner at low priority so it stays out of the encoder's way.

Only the standard library is used.
"""
import difflib
import hashlib
import json
import logging
import os
import platform
import random
import re
import shutil
import socket
import subprocess
import sys
import tarfile
import threading
import time
import unicodedata
import urllib.error
import urllib.parse
import urllib.request
import zipfile
from datetime import datetime
from pathlib import Path

log = logging.getLogger("ai")

RUNNER_API = os.environ.get("BUMPERLINE_LLAMA_API") or "https://api.github.com/repos/ggml-org/llama.cpp/releases?per_page=12"
NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0)
EXE = "llama-server.exe" if os.name == "nt" else "llama-server"

# Models offered for download (both Apache 2.0; 4-bit files, which is where small models keep nearly all their
# quality). Anything else: add it from a link, or put the .gguf file in data/models.
MODELS = [
    {"id": "qwen35-2b", "name": "Qwen3.5 2B", "file": "Qwen3.5-2B-Q4_K_M.gguf", "size": 1_280_835_840, "ram_gb": 2.5,
     "url": "https://huggingface.co/unsloth/Qwen3.5-2B-GGUF/resolve/main/Qwen3.5-2B-Q4_K_M.gguf",
     "license": "Apache 2.0", "note": "The suggested one: the best writing of the two, in many languages."},
    {"id": "qwen35-08b", "name": "Qwen3.5 0.8B", "file": "Qwen3.5-0.8B-Q4_K_M.gguf", "size": 533_000_000, "ram_gb": 1.2,
     "url": "https://huggingface.co/unsloth/Qwen3.5-0.8B-GGUF/resolve/main/Qwen3.5-0.8B-Q4_K_M.gguf",
     "license": "Apache 2.0", "note": "For small computers: faster and lighter, plainer writing."},
]

# What the model is told about its job. Settings → AI writer shows this and lets it be changed; the facts and the
# format rules are added by the code for each bumper, so editing this can't break how the answer is read.
DEFAULT_PROMPT = (
    "You write the short on-screen bumpers for a TV channel: the few words a station shows between programmes.\n"
    "Voice: dry, warm and a little playful, like a late-night cable channel talking to one person on the sofa. "
    "Plain, everyday words. Short sentences.\n"
    "Use only the facts you are given. Never invent anything about a show: no plot, no cast, no times. "
    "If a fact is missing, write around it.\n"
    "No hashtags, no emoji, no quotation marks, no exclamation marks. Never say that you are an AI or a model."
)
DEFAULT_ASK = "Write a bumper that fits this moment on the channel."

SETTINGS = {                           # (merged into config.DEFAULT_SETTINGS)
    "ai_enabled": False,
    "ai_mode": "builtin",              # "builtin" (Bumperline runs llama.cpp) or "server" (Ollama, LM Studio, ...)
    "ai_model": "",                    # built-in: the .gguf file in data/models ("" = the first one there)
    "ai_gpu": False,                   # built-in: use the graphics card (the Vulkan build of the runner)
    "ai_threads": 0,                   # built-in: processor threads (0 = half the cores, at most 4)
    "ai_keep_minutes": 10,             # built-in: how long the model stays in memory after its last use
    "ai_server_url": "",               # server: e.g. http://localhost:11434 (Ollama) or http://localhost:1234 (LM Studio)
    "ai_server_model": "",
    "ai_server_key": "",
    "ai_temperature": 0.9,             # how adventurous the writing is (0.2 safe and samey ... 1.5 wild)
    "ai_prompt": "",                   # "" = DEFAULT_PROMPT
    "ai_block": "",                    # words and phrases never to show (one per line, or commas)
}
LEAD = 300                             # write this many seconds ahead of air time (the facts stay fresh)
LOG_KEEP = 300
MAX_MODEL_BYTES = 24 << 30
REFUSALS = re.compile(r"(?i)\b(as an ai|as a language model|i can(?:'|no)t (?:help|assist|write|comply)|i'm sorry|i am sorry|"
                      r"i'm unable|i am unable|i apologi[sz]e)\b")
MILD = ("fuck", "shit", "bitch", "asshole", "bastard", "dick", "piss", "cunt", "slut", "whore")      # never on a card


class AiError(RuntimeError):
    """Something to tell the person at the admin page (no model yet, the server isn't answering...)."""


def _open(req, timeout=60):
    if isinstance(req, str):
        req = urllib.request.Request(req, headers={"User-Agent": "Bumperline", "Accept": "application/octet-stream, application/json, */*"})
    try:
        from . import net
        return net.urlopen(req, timeout=timeout)
    except ImportError:
        return urllib.request.urlopen(req, timeout=timeout)


_DIRECT = urllib.request.build_opener(urllib.request.ProxyHandler({}))


# ------------------------------------------------------------------ the built-in runner: finding the right download

def runner_asset_tag(gpu=False):
    """llama.cpp's name for this computer's build ("win-cpu-x64", "ubuntu-vulkan-x64", "macos-arm64"...), or None."""
    m = platform.machine().lower()
    arm = m in ("arm64", "aarch64", "armv8", "armv8l")
    x64 = m in ("amd64", "x86_64", "x64") or not m
    arch = "arm64" if arm else "x64" if x64 else None
    if not arch:
        return None
    if sys.platform.startswith("win"):
        return f"win-{'vulkan' if gpu else 'cpu'}-{arch}"
    if sys.platform == "darwin":
        return f"macos-{arch}"                  # (Apple's graphics are used by this build already)
    if sys.platform.startswith("linux"):
        return f"ubuntu-{'vulkan-' if gpu else ''}{arch}"
    return None


def pick_runner(releases, tag):
    """(release tag, asset) for the newest release that has this computer's build, or (None, None)."""
    for rel in releases or []:
        if rel.get("draft"):
            continue
        for a in rel.get("assets") or []:
            if re.fullmatch(rf"llama-[A-Za-z0-9.]+-bin-{re.escape(tag)}\.(zip|tar\.gz)", a.get("name") or ""):
                return rel.get("tag_name") or "", a
    return None, None


def _extract(archive, dest):
    """Unpack a release (zip or tar.gz), refusing anything that would land outside dest."""
    dest.mkdir(parents=True, exist_ok=True)
    root = dest.resolve()
    if archive.name.endswith(".zip"):
        with zipfile.ZipFile(archive) as z:
            for info in z.infolist():
                target = (dest / info.filename).resolve()
                if not (target == root or root in target.parents):
                    raise AiError(f"the download has a file outside its folder ({info.filename}); not using it")
                if (info.external_attr >> 16) & 0o170000 == 0o120000:
                    raise AiError(f"the download has a link in it ({info.filename}); not using it")
            z.extractall(dest)
        return
    with tarfile.open(archive, "r:*") as t:
        members = []
        for m in t.getmembers():
            target = (dest / m.name).resolve()
            if not (target == root or root in target.parents):
                raise AiError(f"the download has a file outside its folder ({m.name}); not using it")
            if m.issym() or m.islnk():
                link = (target.parent / m.linkname).resolve() if m.issym() else (dest / m.linkname).resolve()
                if not (link == root or root in link.parents):
                    raise AiError(f"the download has a link pointing outside its folder ({m.name}); not using it")
            if m.isfile() or m.isdir() or m.issym() or m.islnk():
                members.append(m)
        if hasattr(tarfile, "data_filter"):
            t.extractall(dest, members=members, filter="data")
        else:
            t.extractall(dest, members=members)


def _runner_version(exe):
    try:
        r = subprocess.run([str(exe), "--version"], capture_output=True, text=True, timeout=30, creationflags=NO_WINDOW,
                           env=_runner_env(exe))
        text = (r.stdout or "") + (r.stderr or "")
        m = re.search(r"version:\s*(\S+)", text)
        return (m.group(1) if m else text.strip().splitlines()[0][:60]) if r.returncode == 0 and text.strip() else ""
    except (OSError, subprocess.SubprocessError, IndexError):
        return ""


def _runner_env(exe):
    env = dict(os.environ)
    d = str(Path(exe).parent)
    if os.name != "nt":                         # the program's own libraries sit beside it
        var = "DYLD_LIBRARY_PATH" if sys.platform == "darwin" else "LD_LIBRARY_PATH"
        env[var] = d + (os.pathsep + env[var] if env.get(var) else "")
    return env


# ------------------------------------------------------------------ reading what a model wrote

def strip_thinking(text):
    """A reasoning model's notes to itself aren't the answer."""
    text = re.sub(r"(?is)<think(?:ing)?>.*?</think(?:ing)?>", "", text or "")
    if re.search(r"(?i)</think(?:ing)?>", text):                 # (an opening tag swallowed by the server)
        text = re.split(r"(?i)</think(?:ing)?>", text)[-1]
    return re.sub(r"(?is)<think(?:ing)?>.*", "", text).strip()   # (never closed: it ran out of room while thinking)


def _printable(ch):
    cat = unicodedata.category(ch)
    return cat[0] in "LNPZ" or cat in ("Sc", "Sm", "Mn", "Mc") or ch in "°"


def clean_lines(text, max_lines, max_chars, blocked=()):
    """(lines, why not). The model's answer as card text: thinking, numbering, quotes, markdown and emoji removed.
    lines is None, with the reason, when it isn't fit to show."""
    text = strip_thinking(text)
    text = re.sub(r"```[a-z]*", "", text)
    out = []
    for raw in text.replace("\r", "\n").replace(" | ", "\n").split("\n"):
        ln = "".join(c for c in raw if _printable(c))
        ln = re.sub(r"^\s*(?:[-*•–—]+|\d{1,2}\s*[.):]|(?:line|card|bumper)\s*\d*\s*[:.)-])\s*", "", ln, flags=re.I)
        ln = re.sub(r"[*_#`~]+", "", ln)
        ln = re.sub(r"\s+", " ", ln).strip().strip("\"'“”‘’«»「」„").strip()
        if not ln:
            continue
        if not out and ln.endswith(":") and len(ln) < 60:        # "Here are your lines:"
            continue
        out.append(ln)
    if not out:
        return None, "it wrote nothing"
    out = out[:max_lines]
    joined = " ".join(out)
    if REFUSALS.search(joined):
        return None, "it refused or talked about itself"
    if re.search(r"[{}<>\[\]]|https?:|www\.", joined):
        return None, "it wrote brackets or a link"
    low = joined.casefold()
    for w in list(blocked) + list(MILD):
        w = w.strip().casefold()
        if w and re.search(rf"(?<!\w){re.escape(w)}(?!\w)", low):
            return None, "it used a blocked word"
    for ln in out:
        if len(ln) > max_chars * 1.3:                             # (a little over still reads in time; more doesn't)
            return None, f"a line was too long ({len(ln)} characters; about {max_chars} fit)"
        if len(ln) < 2:
            return None, "a line was too short"
        letters = [c for c in ln if c.isalpha()]
        if len(letters) < max(1, len(ln) // 4):
            return None, "a line wasn't words"
    return out, ""


def blocked_words(text):
    return [w.strip() for w in re.split(r"[\n,]+", text or "") if w.strip()][:200]


def part_of_day(dt):
    h = dt.hour
    return ("the middle of the night" if h < 5 else "early morning" if h < 8 else "morning" if h < 12 else "afternoon" if h < 17
            else "evening" if h < 22 else "late at night")


LANG_NAMES = {"en": "English", "es": "Spanish", "fr": "French", "de": "German", "pt": "Portuguese", "ja": "Japanese"}


def build_messages(base_prompt, bumper, facts, n_lines, max_chars, lang="en", kids=False, plain=None, nudge=""):
    """The conversation sent to the model: what its job is, the facts for this moment, and what to hand back.
    Earlier bumpers are deliberately not shown: a small model copies whatever it's shown. They're compared afterwards."""
    system = (base_prompt or "").strip() or DEFAULT_PROMPT
    ai = bumper.get("ai") or {}
    ask = (ai.get("ask") or "").strip()
    lines = ["FACTS"] + [f"- {k}: {v}" for k, v in facts if v]
    lines += ["", "TASK", ask or DEFAULT_ASK]
    plain = [p for p in (plain or []) if p.strip() and "{" not in p]
    if plain and not ask:                                  # (no instructions of its own: the cards say what it's for)
        lines.append(f"It takes the place of a plain card that reads “{' / '.join(plain[:4])}”. Say that in a fresh way, "
                     f"with words of your own.")
    if kids:
        lines.append("This is a children's channel: keep it gentle, simple and suitable for young children.")
    if nudge:
        lines.append(f"To keep this one different from the last: {nudge}")
    lang_name = LANG_NAMES.get(lang, "")
    lines += ["", "FORMAT", format_note(n_lines, max_chars)]
    if lang_name and lang != "en":
        lines.append(f"Write in {lang_name}.")
    return [{"role": "system", "content": system}, {"role": "user", "content": "\n".join(lines)}]


def format_note(n_lines, max_chars):
    return "\n".join([
        (f"Write exactly {n_lines} short lines, one per line. They appear on screen one after another."
         if n_lines > 1 else "Write exactly one short line."),
        f"Each line: at most {max_chars} characters (about {max(4, max_chars // 6)} words).",
        "Reply with the lines only: no numbering, no labels, no explanation."])


# ------------------------------------------------------------------ never the same thing twice
# What the model is told about each show is labelled plainly, and not the way a bumper would say it ("Up next: ..."),
# so the label isn't the first thing it writes.
L_ENDED, L_NEXT, L_AFTER = "The show that just ended", "The show that starts next", "The show after that one"
L_NOW, L_BREAK, L_BACK = "The show on now", "The show on now (it continues after this break)", "The show coming back now"
L_LATER, L_EPISODE = "A later show", "Its episode"
TITLE_LABELS = {L_ENDED, L_NEXT, L_AFTER, L_NOW, L_BREAK, L_BACK, L_LATER, L_EPISODE}

# One of these goes into each request (never one of the last few used for that bumper): a different way in each time
# does more for variety than the temperature does. (what has to be known for it to make sense, the nudge)
NUDGES = [
    ("", "Speak straight to the one person watching."),
    ("", "Lean on the time of day."),
    ("", "Lean on what day of the week it is."),
    ("", "Be as brief and deadpan as you can."),
    ("", "Sound quietly pleased with the channel."),
    ("", "Make staying on the sofa sound like the sensible choice."),
    ("", "Ask the viewer a small question, then answer it yourself."),
    ("", "Pretend, dryly, that the channel planned all of this just for them."),
    ("", "Start with a small remark about this hour, then get to the point."),
    ("title", "Start the first line with the name of the show."),
    ("title", "Save the name of the show for the very end."),
    ("Weather outside", "Work in the weather outside."),
    ("It starts at", "Work in the time it starts."),
    ("What it's about", "Hint at what it's about, without giving anything away."),
    ("Kind of show", "Mention what kind of show it is."),
    (L_AFTER, "Mention what follows it, too."),
]
CLOSE = 0.7                 # two bumpers that share this much of their wording (show names aside) count as the same
LOOK_BACK = 8               # how many earlier ones a new one is compared with
SAME_LINE_BACK = 3          # ...and no whole line may be one of the lines of the last few
TRIES = 3


def pick_nudge(facts, avoid=()):
    known = {k for k, v in facts if v}
    if known & TITLE_LABELS:
        known.add("title")
    fit = [t for need, t in NUDGES if not need or need in known]
    fresh = [t for t in fit if t not in set(avoid)]
    return random.choice(fresh or fit)


def _plain_words(text):
    text = unicodedata.normalize("NFKC", text or "").casefold().replace("'", "").replace("’", "")
    return " ".join(re.sub(r"[^\w\s]", " ", text).replace("_", " ").split())


def norm_lines(lines, names=()):
    """The lines boiled down for comparing: lower case, no punctuation, and without the show, channel and station
    names (those are meant to be there every time; it's the words around them that mustn't repeat)."""
    names = sorted({_plain_words(n) for n in names if n and len(n.strip()) >= 2}, key=len, reverse=True)
    out = []
    for ln in lines or []:
        ln = _plain_words(ln)
        for nm in names:
            if nm:
                ln = re.sub(rf"(?<!\w){re.escape(nm)}(?!\w)", " ", ln)
        ln = " ".join(ln.split())
        if ln:
            out.append(ln)
    return out


def _tokens(text):
    words = text.split()
    letters = text.replace(" ", "")
    if len(words) < 3 and len(letters) > 8:               # written without spaces (Japanese, Chinese): letter by letter
        return list(letters)
    return words


def closeness(a, b):
    """0 to 1: how much of their wording two bumpers share (each a list of norm_lines)."""
    ta, tb = _tokens(" ".join(a)), _tokens(" ".join(b))
    if not ta or not tb:
        return 0.0
    if ta == tb:
        return 1.0
    if min(len(ta), len(tb)) < 3:                         # ("that was" and "this was": too little to judge by share)
        return 0.0
    return difflib.SequenceMatcher(None, ta, tb, autojunk=False).ratio()


def _shared_line(a, b):
    """Whole lines of a (two words or more) that are also lines of b, when there are enough of them to matter: one
    for a bumper of up to four lines, two for five or six (one stock line among six is fine)."""
    theirs = set(b)
    same = [ln for ln in a if ln in theirs and len(_tokens(ln)) >= 2]
    return same[0] if len(same) >= max(1, round(len(a) / 3)) else ""


def too_close(norm, plain_norm, earlier):
    """(why, the text it repeats) when a new bumper says what was said before; ("", "") when it's fresh.
    earlier: [(norm lines, the text as it was shown)], newest first."""
    if plain_norm and (closeness(norm, plain_norm) >= CLOSE or _shared_line(norm, plain_norm)):
        return WHY_PLAIN, ""
    for i, e in enumerate(earlier[:LOOK_BACK]):
        if closeness(norm, e[0]) >= CLOSE or (i < SAME_LINE_BACK and _shared_line(norm, e[0])):
            return WHY_REPEAT, e[1]
    return "", ""


WHY_FEW = "it wrote too few lines"
WHY_PLAIN = "it only repeated the bumper's own text"
WHY_REPEAT = "too close to one it wrote lately"


MAX_LINES = 6


def line_range(bumper):
    """(fewest, most, chosen by range?) lines for an AI bumper: its own range, or one line per card."""
    r = (bumper.get("ai") or {}).get("lines")
    if isinstance(r, (list, tuple)) and len(r) == 2:
        try:
            lo, hi = sorted(max(1, min(MAX_LINES, int(x))) for x in r)
            return lo, hi, True
        except (TypeError, ValueError):
            pass
    n = max(1, min(MAX_LINES, len(bumper.get("cards") or [1])))
    return n, n, False


def line_seconds(bumper):
    """How long each line stays on screen: the bumper's cards, on average (within reason)."""
    cards = bumper.get("cards") or [{"seconds": 3}]
    return max(2.0, min(5.0, sum(float(c.get("seconds") or 3) for c in cards) / len(cards)))


def pick_lines(bumper, last=None):
    """A number of lines for this airing: anything in the bumper's range except the one it had last time."""
    lo, hi, _ = line_range(bumper)
    choice = [n for n in range(lo, hi + 1) if n != last] or [lo]
    return random.choice(choice)


def ai_duration(bumper, n):
    """How long an airing with n lines lasts (the schedule keeps that much room for it)."""
    return round(n * line_seconds(bumper) + float(bumper.get("gap", 0) or 0) * (n + 1), 2)


def card_plan(bumper, n=None):
    """(how many lines to ask for, the most characters a line may have): a card is on screen long enough to read
    about 16 characters a second."""
    if n is None:
        n = line_range(bumper)[0]
    n = max(1, min(MAX_LINES, int(n)))
    cards = bumper.get("cards") or [{"seconds": 3}]
    secs = sum(float(c.get("seconds") or 3) for c in cards) / len(cards)
    return n, int(max(36, min(110, secs * 16)))


def as_cards(bumper, lines):
    """The bumper with the model's lines on its cards (each on screen in proportion to how much there is to read)."""
    cards = bumper.get("cards") or [{"seconds": 3}]
    total = sum(float(c.get("seconds") or 3) for c in cards)
    weights = [max(12, len(ln)) for ln in lines]
    return dict(bumper, cards=[{"text": ln, "seconds": max(1.2, total * w / sum(weights))} for ln, w in zip(lines, weights)])


# ------------------------------------------------------------------ the service

def _why(e):
    """A download error in a few plain words."""
    if isinstance(e, urllib.error.HTTPError):
        if e.code in (401, 403):
            return f"the site refused, {e.code}: the file may need a sign-in, or its licence accepted on the site first"
        if e.code == 404:
            return "there's no file at that link, 404"
        return f"the site answered {e.code}"
    if isinstance(e, urllib.error.URLError):
        return str(e.reason)[:200]
    return (str(e) or type(e).__name__)[:200]


class AiWriter:
    def __init__(self, app):
        self.app = app
        self.lock = threading.RLock()            # the runner process and its state (held briefly)
        self.run_lock = threading.Lock()         # starting the runner (loading a model can take a while)
        self.gen_lock = threading.Lock()         # one piece of writing at a time
        self.proc = None
        self.port = 0
        self.proc_model = ""
        self.proc_started = 0.0
        self.last_used = 0.0
        self.last_error = ""
        self.last_ok = 0.0
        self.ready_text = {}                     # (channel id, air time, bumper id) -> {"lines", "at", "log"}
        self.last_n = {}                         # bumper id -> how many lines its last try had
        self.failed = {}                         # same key -> when it failed (not retried for that airing)
        self.install_state = {"running": False, "phase": "", "done": 0, "total": 0, "error": "", "finished": 0}
        self.download_state = {"running": False, "name": "", "done": 0, "total": 0, "error": "", "finished": 0}
        self._log = None
        self._thread = None
        self._cancel_download = threading.Event()

    # ---------------------------------------------------------------- places
    @property
    def st(self):
        return self.app.store.settings

    def models_dir(self):
        return self.app.store.data_dir / "models"

    def runner_dir(self):
        base = os.environ.get("BUMPERLINE_TOOLS")
        return (Path(base) if base else self.app.store.data_dir / "tools") / "llama"

    def runner_info(self):
        """What's installed: {"path", "version", "tag", "asset", "gpu"} or None."""
        try:
            info = json.loads((self.runner_dir() / "installed.json").read_text("utf-8"))
            return info if Path(info.get("path", "")).is_file() else None
        except (OSError, ValueError):
            return None

    def model_files(self):
        d = self.models_dir()
        try:
            return sorted((f for f in d.iterdir() if f.is_file() and f.suffix.lower() == ".gguf" and not f.name.startswith("mmproj")),
                          key=lambda f: f.name.lower())
        except OSError:
            return []

    def model_path(self):
        files = self.model_files()
        want = self.st.get("ai_model") or ""
        return next((f for f in files if f.name == want), files[0] if files else None)

    # ---------------------------------------------------------------- is it usable?
    def problem(self):
        """Why the writer can't write right now ("" = it can)."""
        st = self.st
        if st.get("ai_mode") == "server":
            if not (st.get("ai_server_url") or "").strip():
                return "No server address is set."
            return ""
        if not self.runner_info():
            return "The model runner isn't installed yet."
        if not self.model_path():
            return "No model has been added yet."
        return ""

    def enabled(self):
        return bool(self.st.get("ai_enabled")) and not self.problem()

    def status(self):
        st = self.st
        sig = tuple(st.get(k) for k in ("ai_mode", "ai_model", "ai_server_url", "ai_server_model", "ai_server_key"))
        if sig != getattr(self, "_sig", sig):                     # (set up differently since: the old trouble is history)
            self.last_error = ""
        self._sig = sig
        files = self.model_files()
        cur = self.model_path()
        info = self.runner_info()
        with self.lock:
            running = self.proc is not None and self.proc.poll() is None
        ram = None
        try:
            if hasattr(os, "sysconf"):
                ram = os.sysconf("SC_PAGE_SIZE") * os.sysconf("SC_PHYS_PAGES")
        except (ValueError, OSError):
            pass
        return {
            "enabled": bool(st.get("ai_enabled")), "mode": st.get("ai_mode") or "builtin", "problem": self.problem(),
            "ready": self.enabled(), "running": running, "loaded_model": self.proc_model if running else "",
            "runner": ({"version": info.get("version"), "tag": info.get("tag"), "gpu": bool(info.get("gpu")),
                        "installed": info.get("installed")} if info else None),
            "can_install": runner_asset_tag() is not None,
            "install": dict(self.install_state), "download": dict(self.download_state),
            "models": [{"file": f.name, "size": f.stat().st_size, "current": f == cur} for f in files],
            "models_folder": str(self.models_dir()),
            "catalog": [dict({k: m[k] for k in ("id", "name", "file", "size", "ram_gb", "license", "note")},
                             installed=any(f.name == m["file"] for f in files)) for m in MODELS],
            "last_error": self.last_error, "last_ok": self.last_ok, "default_prompt": DEFAULT_PROMPT,
            "default_ask": DEFAULT_ASK, "ram": ram, "cores": os.cpu_count() or 1, "threads": self.threads(),
            "waiting": len(self.ready_text),
        }

    def threads(self):
        try:
            n = int(self.st.get("ai_threads") or 0)
        except (TypeError, ValueError):
            n = 0
        cores = os.cpu_count() or 2
        return max(1, min(cores, n)) if n > 0 else max(1, min(4, cores // 2))

    # ---------------------------------------------------------------- installing the runner
    def install_runner(self, gpu=None):
        """Download llama.cpp's server in the background. False if a download is already under way."""
        with self.lock:
            if self.install_state["running"]:
                return False
            self.install_state.update(running=True, phase="Starting…", done=0, total=0, error="")
        gpu = bool(self.st.get("ai_gpu")) if gpu is None else bool(gpu)

        def run():
            try:
                self._install_runner(gpu)
                self.install_state.update(phase="Done")
            except Exception as e:
                msg = str(e) if isinstance(e, AiError) else f"the install failed ({e})"
                log.warning("AI runner install: %s", msg)
                self.install_state.update(error=msg[:1].upper() + msg[1:], phase="")
            finally:
                self.install_state.update(running=False, finished=time.time())
        threading.Thread(target=run, daemon=True, name="ai-install").start()
        return True

    def _install_runner(self, gpu):
        say = lambda **kw: self.install_state.update(kw)             # noqa: E731
        tag = runner_asset_tag(gpu)
        if not tag:
            raise AiError("there's no ready-made llama.cpp for this kind of computer. Use “Another server” "
                          "(Ollama or LM Studio) instead.")
        base = self.runner_dir()
        base.mkdir(parents=True, exist_ok=True)
        say(phase="Finding the newest llama.cpp…")
        try:
            with _open(RUNNER_API, 30) as r:
                rels = json.loads(r.read().decode("utf-8"))
        except Exception as e:
            raise AiError(f"couldn't reach GitHub to download llama.cpp ({_why(e)}). Check this computer's internet "
                          f"connection.") from e
        rels = rels if isinstance(rels, list) else [rels]
        rel_tag, asset = pick_runner(rels, tag)
        if not asset:
            raise AiError(f"couldn't find a llama.cpp download for this computer ({tag}) on GitHub.")
        name, size = asset["name"], int(asset.get("size") or 0)
        digest = str(asset.get("digest") or "")
        want = digest.split(":", 1)[1].lower() if digest.startswith("sha256:") else ""
        if not re.fullmatch(r"[0-9a-f]{64}", want):
            raise AiError("the llama.cpp download has no published checksum, so it wasn't used")
        free = shutil.disk_usage(base).free
        if size and free < size * 4 + (200 << 20):
            raise AiError(f"not enough free space on the drive with {base}")
        part = base / (name + ".part")
        h, done = hashlib.sha256(), 0
        say(phase=f"Downloading {name}…", done=0, total=size)
        try:
            with _open(asset["browser_download_url"], 120) as r, open(part, "wb") as f:
                while True:
                    chunk = r.read(1 << 20)
                    if not chunk:
                        break
                    f.write(chunk)
                    h.update(chunk)
                    done += len(chunk)
                    say(done=done)
        except Exception as e:
            part.unlink(missing_ok=True)
            raise AiError(f"the download stopped ({e}). Try again.") from e
        if h.hexdigest() != want:
            part.unlink(missing_ok=True)
            raise AiError("the download didn't match its published checksum (it may have been damaged on the way), "
                          "so it wasn't used. Try again.")
        archive = base / name
        part.replace(archive)
        say(phase="Unpacking…")
        self.stop_runner()
        final = base / re.sub(r"\.(zip|tar\.gz)$", "", name)
        tmp = base / (".unpack-" + str(int(time.time())))
        try:
            _extract(archive, tmp)
            exe = next(iter(sorted(tmp.glob(f"**/{EXE}"), key=lambda p: len(p.parts))), None)
            if not exe:
                raise AiError("the download has no llama-server in it")
            if final.exists():
                shutil.rmtree(final, ignore_errors=True)
            inner = list(tmp.iterdir())
            top = inner[0] if len(inner) == 1 and inner[0].is_dir() else tmp      # (a release with one folder inside)
            rel_exe = exe.relative_to(top)
            top.replace(final)
            exe = final / rel_exe
        finally:
            shutil.rmtree(tmp, ignore_errors=True)
            archive.unlink(missing_ok=True)
        if os.name != "nt":
            for p in exe.parent.iterdir():
                if p.is_file() and not p.is_symlink():
                    p.chmod(p.stat().st_mode | 0o755)
        say(phase="Testing it…")
        ver = _runner_version(exe)
        if not ver:
            raise AiError("the downloaded llama.cpp doesn't run on this computer. Use “Another server” (Ollama or "
                          "LM Studio) instead" + (", or turn off “Use the graphics card”." if gpu else "."))
        for old in base.iterdir():
            if old.is_dir() and old != final and not old.name.startswith("."):
                shutil.rmtree(old, ignore_errors=True)
        (base / "installed.json").write_text(json.dumps({"asset": name, "path": str(exe), "version": ver, "tag": rel_tag,
                                                         "gpu": gpu, "installed": time.time()}, indent=1), "utf-8")
        log.info("installed llama.cpp %s (%s) at %s", ver, name, exe)

    # ---------------------------------------------------------------- model files
    def download_model(self, model_id=None, url=None):
        """Fetch a model into data/models in the background: one from the list (model_id) or a link to a .gguf file."""
        if model_id:
            m = next((x for x in MODELS if x["id"] == model_id), None)
            if not m:
                raise AiError("That model isn't on the list.")
            url, name, size = m["url"], m["file"], m["size"]
        else:
            url = (url or "").strip()
            if "huggingface.co/" in url:                         # (a page link: the file itself is under /resolve/)
                url = url.replace("/blob/", "/resolve/").split("?")[0]
            if not re.match(r"https://[^\s/]+/\S+", url):
                raise AiError("Paste a link that starts with https:// and ends in .gguf.")
            name = re.sub(r"[^A-Za-z0-9._-]+", "_", url.split("?")[0].rstrip("/").rsplit("/", 1)[-1])[:120]
            if not name.lower().endswith(".gguf"):
                raise AiError("The link has to point at a .gguf file (the kind llama.cpp reads).")
            size = 0
        with self.lock:
            if self.download_state["running"]:
                raise AiError("Another model is still downloading.")
            self.download_state.update(running=True, name=name, done=0, total=size, error="")
        self._cancel_download.clear()

        def run():
            dest = self.models_dir() / name
            part = dest.with_name(name + ".part")
            try:
                self.models_dir().mkdir(parents=True, exist_ok=True)
                with _open(url, 120) as r:
                    total = int(r.headers.get("Content-Length") or 0) or size
                    if total > MAX_MODEL_BYTES:
                        raise AiError("that file is far bigger than a small model")
                    if total and shutil.disk_usage(self.models_dir()).free < total + (500 << 20):
                        raise AiError(f"not enough free space on the drive with {self.models_dir()}")
                    self.download_state.update(total=total)
                    done = 0
                    with open(part, "wb") as f:
                        while True:
                            if self._cancel_download.is_set():
                                raise AiError("cancelled")
                            chunk = r.read(1 << 20)
                            if not chunk:
                                break
                            if not done and chunk[:4] != b"GGUF":
                                raise AiError("that link isn't a GGUF model file (a web page came back instead)")
                            f.write(chunk)
                            done += len(chunk)
                            if done > MAX_MODEL_BYTES:
                                raise AiError("that file is far bigger than a small model")
                            self.download_state.update(done=done)
                if total and done != total:
                    raise AiError("the download stopped part-way. Try again.")
                part.replace(dest)
                log.info("AI model downloaded: %s (%d MB)", name, done >> 20)
                if not self.st.get("ai_model"):
                    self.app.store.update_settings({"ai_model": name})
            except Exception as e:
                part.unlink(missing_ok=True)
                if isinstance(e, AiError):
                    msg = str(e)
                else:
                    host = urllib.parse.urlsplit(url).hostname or "that site"
                    msg = (f"couldn't download from {host} ({_why(e)}). Check this computer's internet connection, or "
                           f"download the file on another computer and copy it into the models folder.")
                if msg != "cancelled":
                    log.warning("AI model download: %s", msg)
                self.download_state.update(error="" if msg == "cancelled" else msg[:1].upper() + msg[1:])
            finally:
                self.download_state.update(running=False, finished=time.time())
        threading.Thread(target=run, daemon=True, name="ai-model").start()
        return name

    def cancel_download(self):
        self._cancel_download.set()

    def delete_model(self, name):
        f = next((x for x in self.model_files() if x.name == name), None)
        if not f:
            raise AiError("That model file isn't there.")
        with self.lock:
            if self.proc_model == f.name:
                self.stop_runner()
        f.unlink()
        if self.st.get("ai_model") == name:
            self.app.store.update_settings({"ai_model": ""})

    # ---------------------------------------------------------------- the runner process
    def _pidfile(self):
        return self.runner_dir() / "runner.pid"

    def _kill_stale(self):
        """A runner left behind by a Bumperline that didn't shut down cleanly (it holds a model's worth of memory)."""
        try:
            pid = int(self._pidfile().read_text().strip())
        except (OSError, ValueError):
            return
        try:
            if os.name == "nt":
                out = subprocess.run(["tasklist", "/FI", f"PID eq {pid}", "/FO", "CSV", "/NH"], capture_output=True, text=True,
                                     timeout=15, creationflags=NO_WINDOW).stdout
                if "llama-server" in out.lower():
                    subprocess.run(["taskkill", "/PID", str(pid), "/F"], capture_output=True, timeout=15, creationflags=NO_WINDOW)
            else:
                cmd = Path(f"/proc/{pid}/cmdline")
                if cmd.exists() and b"llama-server" in cmd.read_bytes():
                    os.kill(pid, 15)
        except (OSError, subprocess.SubprocessError):
            pass
        try:
            self._pidfile().unlink()
        except OSError:
            pass

    def _spawn(self, exe, model, port, minimal=False):
        args = [str(exe), "-m", str(model), "--host", "127.0.0.1", "--port", str(port)]
        if not minimal:
            args += ["-c", "4096", "-t", str(self.threads()), "-np", "1"]
            if (self.runner_info() or {}).get("gpu") or sys.platform == "darwin":
                args += ["-ngl", "99"]
        kw = {"stdin": subprocess.DEVNULL, "stdout": subprocess.DEVNULL, "env": _runner_env(exe), "cwd": str(Path(exe).parent)}
        logf = open(self.app.store.data_dir / "logs" / "ai-runner.log", "ab")
        kw["stderr"] = logf
        if os.name == "nt":
            kw["creationflags"] = NO_WINDOW | 0x00004000         # BELOW_NORMAL_PRIORITY_CLASS: the encoder comes first
        else:
            def lower():
                try:
                    os.nice(10)
                except Exception:
                    pass
            kw["preexec_fn"] = lower
        try:
            logf.write(f"\n--- {time.strftime('%Y-%m-%d %H:%M:%S')} {' '.join(args)}\n".encode())
            logf.flush()
            return subprocess.Popen(args, **kw)
        finally:
            logf.close()

    def _wait_ready(self, proc, port, seconds=180):
        t0 = time.time()
        while time.time() - t0 < seconds:
            if proc.poll() is not None:
                return False
            try:
                with _DIRECT.open(f"http://127.0.0.1:{port}/health", timeout=3) as r:
                    if r.status == 200:
                        return True
            except urllib.error.HTTPError:
                pass                                              # 503: still loading the model
            except (OSError, ValueError):
                pass
            time.sleep(0.4)
        return False

    def _log_tail(self):
        try:
            data = (self.app.store.data_dir / "logs" / "ai-runner.log").read_bytes()[-1500:].decode("utf-8", "replace")
            lines = [ln.strip() for ln in data.splitlines() if ln.strip() and not ln.startswith("---")]
            bad = [ln for ln in lines if re.search(r"(?i)error|failed|unable|invalid|not found|cannot", ln)]
            return (bad or lines or [""])[-1][-220:]
        except OSError:
            return ""

    def _ensure_runner(self):
        """The address of the built-in server, starting it (or swapping its model) if need be."""
        info, model = self.runner_info(), self.model_path()
        if not info:
            raise AiError("The model runner isn't installed yet.")
        if not model:
            raise AiError("No model has been added yet.")
        with self.run_lock:
            with self.lock:
                if self.proc is not None and self.proc.poll() is None and self.proc_model == model.name:
                    self.last_used = time.time()
                    return f"http://127.0.0.1:{self.port}/v1"
            self.stop_runner()
            self._kill_stale()
            (self.app.store.data_dir / "logs").mkdir(parents=True, exist_ok=True)
            for minimal in (False, True):                         # (a runner that doesn't know an option: try without)
                with socket.socket() as s:
                    s.bind(("127.0.0.1", 0))
                    port = s.getsockname()[1]
                t0 = time.time()
                proc = self._spawn(info["path"], model, port, minimal)
                if self._wait_ready(proc, port):
                    with self.lock:
                        self.proc, self.port, self.proc_model, self.proc_started = proc, port, model.name, time.time()
                        self.last_used = time.time()
                    try:
                        self._pidfile().write_text(str(proc.pid))
                    except OSError:
                        pass
                    log.info("AI runner started with %s in %.1fs (port %d, %d threads)", model.name, time.time() - t0, port,
                             self.threads())
                    return f"http://127.0.0.1:{port}/v1"
                early = proc.poll() is not None and time.time() - t0 < 5
                try:
                    proc.kill()
                except OSError:
                    pass
                if not early:
                    break
            why = self._log_tail()
            raise AiError("The model couldn't be started" + (f": {why}" if why else ".") +
                          " (More in data/logs/ai-runner.log.)")

    def stop_runner(self):
        with self.lock:
            p, self.proc, self.proc_model = self.proc, None, ""
            if p is not None and p.poll() is None:
                try:
                    p.terminate()
                    try:
                        p.wait(5)
                    except subprocess.TimeoutExpired:
                        p.kill()
                except OSError:
                    pass
                log.info("AI runner stopped")
            try:
                self._pidfile().unlink()
            except OSError:
                pass

    # ---------------------------------------------------------------- talking to a model
    @staticmethod
    def server_base(url):
        """http://host:port[/v1][/chat/completions] -> http://host:port/v1"""
        u = (url or "").strip().rstrip("/")
        if u and not re.match(r"https?://", u):
            u = "http://" + u
        u = re.sub(r"/chat/completions$", "", u)
        return u if re.search(r"/v\d+$", u) else u + "/v1"

    def _request(self, base, path, body=None, timeout=120, key=""):
        headers = {"Content-Type": "application/json", "Accept": "application/json", "User-Agent": "Bumperline"}
        if key:
            headers["Authorization"] = "Bearer " + key
        req = urllib.request.Request(base + path, data=json.dumps(body).encode("utf-8") if body is not None else None,
                                     headers=headers, method="POST" if body is not None else "GET")
        try:
            # (plain http is a program on this computer or this network: never through a web proxy)
            with (_DIRECT.open(req, timeout=timeout) if base.startswith("http://") else _open(req, timeout)) as r:
                return json.loads(r.read(4 << 20).decode("utf-8", "replace"))
        except urllib.error.HTTPError as e:
            detail = ""
            try:
                j = json.loads(e.read(20000).decode("utf-8", "replace"))
                err = j.get("error")
                detail = (err.get("message") if isinstance(err, dict) else err) or ""
            except Exception:
                pass
            raise AiError(f"The model server answered with an error ({e.code}{': ' + str(detail)[:200] if detail else ''}).") from e
        except (OSError, ValueError) as e:
            raise AiError(f"The model server didn't answer ({getattr(e, 'reason', e)}).") from e

    def server_models(self, url=None, key=None):
        """The models another server offers (for the menu on the admin page)."""
        base = self.server_base(url if url is not None else self.st.get("ai_server_url"))
        j = self._request(base, "/models", timeout=15, key=key if key is not None else self.st.get("ai_server_key") or "")
        return sorted(str(m.get("id")) for m in (j.get("data") or []) if isinstance(m, dict) and m.get("id"))

    def chat(self, messages, temperature, max_tokens=160):
        """(text, model name, milliseconds) from whichever model is set up."""
        st = self.st
        t0 = time.time()
        body = {"messages": messages, "temperature": max(0.0, min(2.0, float(temperature))), "max_tokens": max_tokens,
                "top_p": 0.92, "stream": False}
        if st.get("ai_mode") == "server":
            if not (st.get("ai_server_url") or "").strip():
                raise AiError("No server address is set.")
            base, key = self.server_base(st.get("ai_server_url")), st.get("ai_server_key") or ""
            model = (st.get("ai_server_model") or "").strip()
            if not model:
                found = self.server_models()
                if not found:
                    raise AiError("That server has no models. Add one there first.")
                model = found[0]
            body["model"] = model
            body["max_tokens"] = max_tokens * 4                   # (room for a model that thinks before it answers)
            j = self._request(base, "/chat/completions", body, 180, key)
        else:
            base = self._ensure_runner()
            model = self.proc_model
            body["chat_template_kwargs"] = {"enable_thinking": False}
            try:
                j = self._request(base, "/chat/completions", body, 180)
            except AiError as e:
                if "400" not in str(e):
                    raise
                body.pop("chat_template_kwargs", None)            # (a runner or template that doesn't take the switch)
                j = self._request(base, "/chat/completions", body, 180)
            self.last_used = time.time()
        try:
            text = j["choices"][0]["message"].get("content") or ""
        except (KeyError, IndexError, TypeError, AttributeError):
            raise AiError("The model server's answer wasn't in the usual form.")
        return text, model, int((time.time() - t0) * 1000)

    # ---------------------------------------------------------------- writing a bumper
    def facts(self, ch, entry, air_time, bumper=None):
        """[(label, value)] for the moment a bumper airs: only what's known."""
        st = self.st
        fmt = (ch.get("clock") or {}).get("format", "12h")
        from . import i18n
        from .graphics import fmt_time
        ctx = (entry or {}).get("ctx") or {}
        place = (entry or {}).get("place") or (bumper or {}).get("kind") or "any"
        dt = datetime.fromtimestamp(air_time)
        out = [("Station", st.get("station_name") or ""),
               ("Channel", f"{ch.get('name', '')} (channel {ch.get('number', '')})"),
               ("Day and date", f"{i18n.day_name(dt, lang='en')}, {dt.strftime('%B')} {dt.day}, {dt.year}"),
               ("Time", f"{fmt_time(air_time, fmt)} ({part_of_day(dt)})")]
        show = ctx.get("show") or ""
        try:
            prev, nxt, after = self.app.sched.recap_titles(ch, air_time + float((entry or {}).get("d") or 0), ctx)
        except Exception:
            prev, nxt, after = show, ctx.get("next") or "", ""
        nxt_entry = None
        try:
            nxt_entry = self.app.sched.next_program(ch, air_time)
        except Exception:
            pass
        if place == "into_break":
            out.append((L_BREAK, show))
        elif place == "out_of_break":
            out.append((L_BACK, show))
        elif place == "next":
            out.append((L_ENDED, prev or show))
            out.append((L_NEXT, nxt))
        else:
            out.append((L_NOW, show))
        if place != "next" and nxt and nxt != show:
            out.append((L_LATER, nxt))
        if nxt_entry and place in ("next", "out_of_break", "any"):
            it = nxt_entry.get("i") or {}
            if place == "next":
                out.append(("It starts at", fmt_time(nxt_entry["s"], fmt)))
                if it.get("episode_title") and it.get("episode_title") != nxt:
                    out.append((L_EPISODE, it["episode_title"]))
            about = " ".join(str(it.get("overview") or "").split())[:260]
            if place == "next" and about:
                out.append(("What it's about", about))
            if place == "next" and it.get("genres"):
                out.append(("Kind of show", ", ".join(it["genres"][:3])))
            if place == "next" and it.get("year"):
                out.append(("Year", str(it["year"])))
        if place == "next" and after and after != nxt:
            out.append((L_AFTER, after))
        try:
            wx = self.app.weather.bumper_info(fmt)[0]
        except Exception:
            wx = {}
        if wx:
            out.append(("Weather outside", f"{wx.get('weather', '')} in {wx.get('city', '')}".strip()))
            if wx.get("high") and wx.get("low"):
                out.append(("Today's high and low", f"{wx['high']} / {wx['low']}"))
            if wx.get("tomorrow"):
                out.append(("Tomorrow", wx["tomorrow"] + (f", high {wx['tomorrow_high']}" if wx.get("tomorrow_high") else "")))
        return [(k, v) for k, v in out if v]

    def write(self, bumper, ch, entry=None, air_time=None, temperature=None, base_prompt=None, purpose="air"):
        """Have the model write this bumper. Returns the log record: {"ok", "lines", "why", "raw", "ms", "model",
        "asked"...}. Raises AiError when no model can be reached at all."""
        air_time = air_time or time.time()
        st = self.st
        ai = bumper.get("ai") or {}
        temp = ai.get("temp") if isinstance(ai.get("temp"), (int, float)) else temperature
        temp = float(st.get("ai_temperature") or 0.9) if temp is None else float(temp)
        lo, hi, ranged = line_range(bumper)
        n = (entry or {}).get("n")
        if ranged and not n:                                      # (a test, or a slot planned before the range was set)
            n = pick_lines(bumper, self.last_n.get(bumper.get("id")))
        n, max_chars = card_plan(bumper, n)
        if ranged:
            self.last_n[bumper.get("id")] = n
        fewest = max(lo, n - 1) if ranged else 1                  # (a line short still fits its slot; more short doesn't)
        facts = self.facts(ch, entry, air_time, bumper)
        plain = None
        try:                                                      # the plain version as it would read right now
            from .graphics import bumper_vars, fill_vars
            fmt = (ch.get("clock") or {}).get("format", "12h")
            values = bumper_vars((entry or {}).get("ctx"), ch, st.get("station_name"), air_time, fmt,
                                 self.app.weather.bumper_info(fmt)[0])
            plain = [fill_vars(c.get("text", ""), values) for c in bumper.get("cards") or []]
        except Exception:
            pass
        names = [v for k, v in facts if k in TITLE_LABELS] + [st.get("station_name") or "", ch.get("name") or ""]
        plain_norm = norm_lines(plain or [c.get("text", "") for c in bumper.get("cards") or []], names)
        earlier = self.earlier(bumper.get("id"), names)
        nudge = pick_nudge(facts, [e[2] for e in earlier[:4]])
        msgs = build_messages(base_prompt if base_prompt is not None else st.get("ai_prompt"), bumper, facts, n, max_chars,
                              st.get("language") or "en", bool(ch.get("kids")), plain, nudge)
        blocked = blocked_words(st.get("ai_block"))
        rec = {"t": time.time(), "for": air_time, "channel": ch.get("name", ""), "number": ch.get("number"),
               "bumper": bumper.get("name", ""), "bumper_id": bumper.get("id"), "purpose": purpose, "ok": False, "lines": [],
               "why": "", "near": "", "raw": "", "ms": 0, "model": "", "temp": round(temp, 2), "nudge": nudge, "tries": 0, "n": n,
               "asked": msgs[1]["content"]}
        with self.gen_lock:
            try:
                talk, heat, used = msgs, temp, [nudge] + [e[2] for e in earlier[:4]]
                for attempt in range(TRIES):
                    text, model, ms = self.chat(talk, heat, max_tokens=60 + 40 * n)
                    rec.update(raw=text.strip()[:600], model=model, ms=rec["ms"] + ms, tries=attempt + 1)
                    lines, why = clean_lines(text, n, max_chars, blocked)
                    if lines and len(lines) < fewest:
                        lines, why = None, WHY_FEW
                    near = ""
                    if lines:
                        norm = norm_lines(lines, names)
                        why, near = too_close(norm, plain_norm, earlier)
                        if not why:
                            rec.update(ok=True, lines=lines, norm=norm, why="", near="")
                            break
                    rec.update(why=why, near=near)
                    if attempt == TRIES - 1:
                        break
                    if lines:                                     # said before: tell it so, and push it somewhere else
                        other = pick_nudge(facts, used)
                        used.append(other)
                        again = ("That is too close to " +
                                 (f"one used a moment ago (“{near}”)" if near else "the plain card it takes the place of") +
                                 f". Write it again and make it clearly different: other words, and a different way in. "
                                 f"{other}\n{format_note(n, max_chars)}")
                        talk = msgs + [{"role": "assistant", "content": "\n".join(lines)}, {"role": "user", "content": again}]
                        heat = min(1.5, heat + 0.25)
                        rec["asked"] += f"\n\n(try {attempt + 2}, after it wrote “{' / '.join(lines)}”)\n{again}"
                    else:                                         # not usable at all: once more from the top, calmer
                        talk, heat = msgs, min(temp, 0.7)
                self.last_error, self.last_ok = "", time.time() if rec["ok"] else self.last_ok
            except AiError as e:
                self.last_error = str(e)
                rec["why"] = str(e)
                self.add_log(rec)
                raise
        self.add_log(rec)
        return rec

    # ---------------------------------------------------------------- the log of what it wrote
    def _log_file(self):
        return self.app.store.data_dir / "ai" / "log.json"

    def earlier(self, bumper_id, names=(), n=LOOK_BACK):
        """What was written for this bumper lately, newest first: [(its lines boiled down, as shown, its nudge)].
        Tests count too, and it's read from the log, so it survives a restart."""
        out = []
        for e in reversed(self.log_entries()):
            if e.get("ok") and e.get("lines") and e.get("bumper_id") == bumper_id:
                out.append((e.get("norm") or norm_lines(e["lines"], names), " / ".join(e["lines"]), e.get("nudge") or ""))
                if len(out) >= n:
                    break
        return out

    def log_entries(self):
        with self.lock:
            if self._log is None:
                try:
                    self._log = json.loads(self._log_file().read_text("utf-8"))[-LOG_KEEP:]
                except (OSError, ValueError):
                    self._log = []
            return list(self._log)

    def add_log(self, rec):
        self.log_entries()
        with self.lock:
            self._log.append(rec)
            del self._log[:-LOG_KEEP]
            self._save_log()

    def _save_log(self):
        try:
            f = self._log_file()
            f.parent.mkdir(parents=True, exist_ok=True)
            tmp = f.with_suffix(".tmp")
            tmp.write_text(json.dumps(self._log, ensure_ascii=False), "utf-8")
            tmp.replace(f)
        except OSError:
            pass

    def clear_log(self):
        with self.lock:
            self._log = []
            self._save_log()

    # ---------------------------------------------------------------- on air
    @staticmethod
    def key(cid, entry):
        return (cid, int(round(entry["s"])), entry.get("b"))

    def take(self, ch, entry, bumper):
        """The words written for this airing of a bumper, as the bumper to show; None = air the plain version."""
        if not (bumper.get("ai") or {}).get("on") or not self.st.get("ai_enabled"):
            return None
        got = self.ready_text.pop(self.key(ch["id"], entry), None)
        if not got:
            return None
        with self.lock:
            got["log"]["aired"] = time.time()
            self._save_log()
        return as_cards(bumper, got["lines"])

    def start(self):
        if self._thread is None:
            self._thread = threading.Thread(target=self._loop, daemon=True, name="ai-writer")
            self._thread.start()

    def _loop(self):
        stop = self.app.stop_evt
        self._kill_stale()                       # (a runner left over from a run that didn't shut down cleanly)
        while not stop.wait(8):
            try:
                self._tick()
            except Exception:
                log.exception("AI writer")
        self.stop_runner()

    def _tick(self):
        now = time.time()
        with self.lock:                                           # the model leaves memory when it's had nothing to do
            keep = max(1, int(self.st.get("ai_keep_minutes") or 10)) * 60
            if self.proc is not None and (self.proc.poll() is not None or now - self.last_used > keep
                                          or not self.st.get("ai_enabled") or self.st.get("ai_mode") == "server"):
                if not self.gen_lock.locked():
                    self.stop_runner()
        for k in [k for k in self.ready_text if k[1] < now - 900]:
            self.ready_text.pop(k, None)
        for k in [k for k, t in self.failed.items() if t < now - 3600]:
            self.failed.pop(k, None)
        if not self.enabled():
            return
        store = self.app.store
        ai_ids = {b["id"]: b for b in store.bumpers() if (b.get("ai") or {}).get("on")}
        if not ai_ids:
            return
        todo = []
        for cid, sess in list(self.app.sessions.active.items()):
            if not sess.is_alive() or sess.stop_evt.is_set():
                continue
            ch = store.channel(cid)
            if not ch or ch.get("type") in ("guide", "weather", "pictures"):
                continue
            try:
                entries = self.app.sched.ensure(ch)
            except Exception:
                continue
            for e in entries:
                if e["s"] > now + LEAD:
                    break
                if e.get("k") != "bumper" or e.get("b") not in ai_ids or e["s"] < now + 2:
                    continue
                k = self.key(cid, e)
                if k not in self.ready_text and k not in self.failed:
                    todo.append((e["s"], k, ch, e))
        for _, k, ch, e in sorted(todo, key=lambda x: x[0])[:2]:
            if self.app.stop_evt.is_set() or e["s"] < time.time() + 1:
                continue
            try:
                rec = self.write(ai_ids[e["b"]], ch, e, e["s"])
            except AiError as err:
                self.failed[k] = time.time()
                log.warning("AI writer: %s", err)
                return                                            # (nothing is answering: try again next round)
            if rec["ok"]:
                self.ready_text[k] = {"lines": rec["lines"], "at": time.time(), "log": rec}
            else:
                self.failed[k] = time.time()
                log.info("ch %s: the AI's words for “%s” weren't used (%s); the plain version airs", ch.get("number"),
                         rec["bumper"], rec["why"])
