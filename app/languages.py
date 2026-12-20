"""The page's languages (Settings > Language): only English comes with GD Quiet. Another
language is downloaded the first time it's picked, and only that one, into
%APPDATA%\\GDQuiet\\languages, where it stays for next time.

A language is a table from the English text to that language's (languages/<code>.json in
GD Quiet's repo; see app/ui/app-i18n.js for how the page uses it). It's downloaded from
GitHub, from the release this GD Quiet was built from, so its text matches this version;
an update fetches the table again, and the one already downloaded is used until the new
one arrives. Anything not in a table stays in English.

The table is only ever used as text (never as code or HTML), and it's checked before it's
kept: an object of text to text, of a sensible size."""

from __future__ import annotations

import json
import os
import threading
import urllib.request
from pathlib import Path
from typing import Any, Callable

# code -> (its own name, the locale for dates and numbers). English comes with GD Quiet.
LANGUAGES: dict[str, tuple[str, str]] = {
    "en": ("English", "en"),
    "es": ("Español", "es"),
    "pt": ("Português (Brasil)", "pt-BR"),
}
DOWNLOADED = tuple(code for code in LANGUAGES if code != "en")

REPO_RAW = "https://raw.githubusercontent.com/PCRTest-processes/gdquiet"
FORMAT = 1
MAX_BYTES = 4 * 1024 * 1024
MAX_ENTRY = 4000           # one translation, in characters
MIN_ENTRIES = 50           # fewer than this isn't a real table (an error page, say)
TIMEOUT_S = 15.0


class LanguageError(RuntimeError):
    pass


def pack_dir() -> Path:
    base = os.environ.get("APPDATA") or str(Path.home())
    return Path(base) / "GDQuiet" / "languages"


def pack_path(code: str) -> Path:
    return pack_dir() / f"{code}.json"


def urls(code: str, version: str) -> list[str]:
    """Where to download `code`'s table: this version's release first, then the newest."""
    out = []
    if version and version[0].isdigit():
        out.append(f"{REPO_RAW}/v{version}/languages/{code}.json")
    out.append(f"{REPO_RAW}/main/languages/{code}.json")
    return out


def clean_table(data: Any) -> dict[str, str]:
    """A table as it may be used: English text -> translated text. Raises LanguageError."""
    if not isinstance(data, dict):
        raise LanguageError("not a language table")
    table = {k: v for k, v in data.items()
             if isinstance(k, str) and isinstance(v, str) and k.strip() and v.strip()
             and len(k) <= MAX_ENTRY and len(v) <= MAX_ENTRY}
    if len(table) < MIN_ENTRIES:
        raise LanguageError("not a language table")
    return table


_cache: dict[str, tuple[float, dict[str, Any]]] = {}
_cache_lock = threading.Lock()


def load_pack(code: str) -> dict[str, Any] | None:
    """The downloaded pack for `code` ({"version", "strings"}), or None if there isn't a good one."""
    if code not in DOWNLOADED:
        return None
    path = pack_path(code)
    try:
        mtime = path.stat().st_mtime
    except OSError:
        return None
    with _cache_lock:
        hit = _cache.get(code)
        if hit and hit[0] == mtime:
            return hit[1]
    try:
        raw = json.loads(path.read_text(encoding="utf-8"))
        if not isinstance(raw, dict) or raw.get("format") != FORMAT or raw.get("code") != code:
            return None
        pack = {"version": str(raw.get("version") or ""), "strings": clean_table(raw.get("strings"))}
    except (OSError, ValueError, LanguageError):
        return None
    with _cache_lock:
        _cache[code] = (mtime, pack)
    return pack


def _fetch(url: str) -> bytes:
    if os.environ.get("GDQUIET_NO_DOWNLOADS"):   # (the tests: never the real GitHub)
        raise LanguageError("downloads are off")
    request = urllib.request.Request(url, headers={"User-Agent": "GDQuiet (languages)"})
    with urllib.request.urlopen(request, timeout=TIMEOUT_S) as response:
        data = response.read(MAX_BYTES + 1)
    if len(data) > MAX_BYTES:
        raise LanguageError("the language file is too big")
    return data


def download_pack(code: str, version: str, fetch: Callable[[str], bytes] = _fetch) -> dict[str, Any]:
    """Download `code`'s table for this `version` and keep it on this PC. Returns the pack;
    raises LanguageError with a sentence for the player if it can't."""
    if code not in DOWNLOADED:
        raise LanguageError("GD Quiet doesn't have that language")
    problem = ""
    for url in urls(code, version):
        try:
            table = clean_table(json.loads(fetch(url).decode("utf-8")))
            break
        except LanguageError as exc:
            problem = str(exc)
        except Exception:   # no internet, GitHub down, this version's release has no table...
            problem = problem or "couldn't reach GitHub"
    else:
        raise LanguageError(f"Couldn't download {LANGUAGES[code][0]}: {problem}. GD Quiet tries again later.")
    folder = pack_dir()
    folder.mkdir(parents=True, exist_ok=True)
    tmp = folder / f"{code}.json.part"
    tmp.write_text(json.dumps({"format": FORMAT, "code": code, "version": version, "strings": table},
                              ensure_ascii=False), encoding="utf-8")
    os.replace(tmp, pack_path(code))
    return {"version": version, "strings": table}


def translate(text: str, lang: str, *args: Any) -> str:
    """`text` in `lang` (its downloaded table), with {0}, {1}... filled in. English, a
    language not downloaded yet, or text not in the table: `text` as it is."""
    pack = load_pack(lang) if lang in DOWNLOADED else None
    out = (pack["strings"] if pack else {}).get(text, text)
    for i, arg in enumerate(args):
        out = out.replace("{" + str(i) + "}", str(arg))
    return out
