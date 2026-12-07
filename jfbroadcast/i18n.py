"""Languages.

The catalogs are web/i18n/<lang>.json (English -> translation), shared by the web pages (web/i18n.js) and the
pictures this server draws (the guide and weather channels, Up Next, Please Stand By...).

  * Pages (admin, TV page, remote, control panel) are in the language chosen on that device (the bumperline_lang
    cookie, set from the language menu), else the browser's, else English.
  * What's drawn on the channels is in the station language: Settings → Station → Language on the channels.

tr("Feels like") gives the station-language text; tr("Updated {0}", "5:02 PM") fills in the parts that change.
Day and month names, and the date formats the channels use, come from here too.
"""
import json
import re
from pathlib import Path

WEB = Path(__file__).resolve().parent.parent / "web"
LANGS = {"en": "English", "es": "Español", "fr": "Français", "de": "Deutsch", "pt": "Português", "ja": "日本語"}
LOCALES = {"en": "", "es": "es", "fr": "fr-FR", "de": "de-DE", "pt": "pt-BR", "ja": "ja-JP"}
_cache = {}
_station = lambda: "en"      # noqa: E731  (set by the app: the station language)

DAYS = {
    "en": (["Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday"],
           ["Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun"]),
    "es": (["lunes", "martes", "miércoles", "jueves", "viernes", "sábado", "domingo"],
           ["lun", "mar", "mié", "jue", "vie", "sáb", "dom"]),
    "fr": (["lundi", "mardi", "mercredi", "jeudi", "vendredi", "samedi", "dimanche"],
           ["lun.", "mar.", "mer.", "jeu.", "ven.", "sam.", "dim."]),
    "de": (["Montag", "Dienstag", "Mittwoch", "Donnerstag", "Freitag", "Samstag", "Sonntag"],
           ["Mo", "Di", "Mi", "Do", "Fr", "Sa", "So"]),
    "pt": (["segunda-feira", "terça-feira", "quarta-feira", "quinta-feira", "sexta-feira", "sábado", "domingo"],
           ["seg", "ter", "qua", "qui", "sex", "sáb", "dom"]),
    "ja": (["月曜日", "火曜日", "水曜日", "木曜日", "金曜日", "土曜日", "日曜日"], ["月", "火", "水", "木", "金", "土", "日"]),
}
MONTHS = {
    "en": (["January", "February", "March", "April", "May", "June", "July", "August", "September", "October",
            "November", "December"], ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"]),
    "es": (["enero", "febrero", "marzo", "abril", "mayo", "junio", "julio", "agosto", "septiembre", "octubre",
            "noviembre", "diciembre"], ["ene", "feb", "mar", "abr", "may", "jun", "jul", "ago", "sept", "oct", "nov", "dic"]),
    "fr": (["janvier", "février", "mars", "avril", "mai", "juin", "juillet", "août", "septembre", "octobre",
            "novembre", "décembre"], ["janv.", "févr.", "mars", "avr.", "mai", "juin", "juil.", "août", "sept.", "oct.",
                                      "nov.", "déc."]),
    "de": (["Januar", "Februar", "März", "April", "Mai", "Juni", "Juli", "August", "September", "Oktober", "November",
            "Dezember"], ["Jan.", "Feb.", "März", "Apr.", "Mai", "Juni", "Juli", "Aug.", "Sept.", "Okt.", "Nov.", "Dez."]),
    "pt": (["janeiro", "fevereiro", "março", "abril", "maio", "junho", "julho", "agosto", "setembro", "outubro",
            "novembro", "dezembro"], ["jan", "fev", "mar", "abr", "mai", "jun", "jul", "ago", "set", "out", "nov", "dez"]),
    "ja": ([f"{n}月" for n in range(1, 13)], [f"{n}月" for n in range(1, 13)]),
}
AMPM = {"en": ("AM", "PM"), "es": ("a. m.", "p. m."), "fr": ("AM", "PM"), "de": ("AM", "PM"), "pt": ("AM", "PM"), "ja": ("午前", "午後")}


def set_station(getter):
    global _station
    _station = getter


def station():
    try:
        lang = _station() or "en"
    except Exception:
        lang = "en"
    return lang if lang in LANGS else "en"


def catalog(lang):
    """English -> translation for a language (cached; read again when the file changes)."""
    if lang == "en" or lang not in LANGS:
        return {}
    p = WEB / "i18n" / f"{lang}.json"
    try:
        m = p.stat().st_mtime
    except OSError:
        return {}
    hit = _cache.get(lang)
    if hit and hit[0] == m:
        return hit[1]
    try:
        cat = {k: v for k, v in json.loads(p.read_text("utf-8")).items() if isinstance(v, str) and v and not k.startswith("@")}
    except (OSError, ValueError):
        cat = {}
    _cache[lang] = (m, cat)
    return cat


def tr(text, *vals, lang=None):
    """text in the station language (or lang), with {0}, {1}... filled in from vals."""
    lang = lang or station()
    s = catalog(lang).get(text, text) if lang != "en" else text
    if vals:
        s = re.sub(r"\{(\d)\}", lambda m: str(vals[int(m.group(1))]) if int(m.group(1)) < len(vals) else m.group(0), s)
    return s


def choose(cookie_value, accept_language):
    """(language for this page, what was chosen on the device or "", the browser's own language)."""
    browser = "en"
    for part in (accept_language or "").split(","):
        code = part.split(";")[0].strip().lower()[:2]
        if code in LANGS:
            browser = code
            break
    choice = (cookie_value or "").strip().lower()
    choice = choice if choice in LANGS else ""
    return choice or browser, choice, browser


def page_data(lang, choice, browser):
    """window.I18N for a page."""
    return {"lang": lang, "locale": LOCALES.get(lang, ""), "langs": LANGS, "choice": choice, "browser": browser,
            "cat": catalog(lang)}


# ---------------------------------------------------------------------------------------------- dates and times
def day_name(dt, short=False, lang=None):
    lang = lang or station()
    return DAYS.get(lang, DAYS["en"])[1 if short else 0][dt.weekday()]


def month_name(dt, short=False, lang=None):
    lang = lang or station()
    return MONTHS.get(lang, MONTHS["en"])[1 if short else 0][dt.month - 1]


def date_long(dt, lang=None):
    """Sunday, December 6 / domingo, 6 de diciembre (and 6 de dezembro) / dimanche 6 décembre / Sonntag, 6. Dezember / 12月6日(日)"""
    lang = lang or station()
    d, m = day_name(dt, lang=lang), month_name(dt, lang=lang)
    return {"es": f"{d}, {dt.day} de {m}", "pt": f"{d}, {dt.day} de {m}", "fr": f"{d} {dt.day} {m}", "de": f"{d}, {dt.day}. {m}",
            "ja": f"{dt.month}月{dt.day}日({day_name(dt, True, lang)})"}.get(lang, f"{d}, {m} {dt.day}")


def date_full(dt, lang=None):
    """December 6, 2026 / 6 de diciembre de 2026 / 6 décembre 2026 / 6. Dezember 2026 / 2026年12月6日 (photo captions)"""
    lang = lang or station()
    m = month_name(dt, lang=lang)
    return {"es": f"{dt.day} de {m} de {dt.year}", "pt": f"{dt.day} de {m} de {dt.year}", "fr": f"{dt.day} {m} {dt.year}",
            "de": f"{dt.day}. {m} {dt.year}", "ja": f"{dt.year}年{dt.month}月{dt.day}日"}.get(lang, f"{m} {dt.day}, {dt.year}")


def date_short(dt, lang=None, comma=True):
    """Sun, Dec 6 / dom, 6 dic / dim. 6 déc. / So, 6. Dez. / 12/6(日)"""
    lang = lang or station()
    d, m = day_name(dt, True, lang), month_name(dt, True, lang)
    sep = ", " if comma else " "
    return {"es": f"{d}{sep}{dt.day} {m}", "pt": f"{d}{sep}{dt.day} {m}", "fr": f"{d} {dt.day} {m}", "de": f"{d}{sep}{dt.day}. {m}",
            "ja": f"{dt.month}/{dt.day}({d})"}.get(lang, f"{d}{sep}{m} {dt.day}")


def month_day(dt, lang=None):
    """Dec 6 / 6 dic / 6 déc. / 6. Dez. / 12/6"""
    lang = lang or station()
    m = month_name(dt, True, lang)
    return {"es": f"{dt.day} {m}", "pt": f"{dt.day} {m}", "fr": f"{dt.day} {m}", "de": f"{dt.day}. {m}", "ja": f"{dt.month}/{dt.day}"}.get(
        lang, f"{m} {dt.day}")


def ampm(dt, lang=None):
    lang = lang or station()
    return AMPM.get(lang, AMPM["en"])[0 if dt.hour < 12 else 1]


def time12(dt, seconds=False, suffix=True, lang=None, hour_only=False):
    """3:05 PM / 3:05 p. m. / 午後3:05"""
    lang = lang or station()
    h = dt.hour % 12 or 12
    core = f"{h}" if hour_only else f"{h}:{dt.minute:02d}" + (f":{dt.second:02d}" if seconds else "")
    if not suffix:
        return core
    return f"{ampm(dt, lang)}{core}" if lang == "ja" else f"{core} {ampm(dt, lang)}"
