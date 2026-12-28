"""Geometry Dash's save file: each level's best %, attempts and practice best, as the game
itself keeps them (Settings > Where GD Quiet reads from > Best % and attempts > Save file).

Only reads the file, never writes it, and never touches the game: Geometry Dash keeps the
file in %LOCALAPPDATA%\\GeometryDash\\CCGameManager.dat and rewrites it when it saves
(when you close it, and at times while you play). GD Quiet reads its own copy of the
numbers from it when it changes.

The file, on Windows: every byte XORed with 11, then URL-safe base64, of a gzip of an XML
plist in Geometry Dash's own short form (<d> dict, <k> key, <s> text, <i> whole number,
<r> number, <t /> true). The levels are dictionaries keyed by level ID, under:

  GLM_01  the official levels        GLM_03  online levels you've saved or played
  GLM_10  daily and weekly levels    GLM_16  gauntlet levels

and in each level: k1 level ID, k2 name, k18 attempts, k19 best % (normal mode),
k20 best % in practice, k26 stars, and its difficulty: k9/k10 its rating (votes and their
sum, as GD's level server gives them), k25 demon, k76 demon tier, k33 auto, k7 the face of
GD's own levels, k64 how many coins it has, k65 whether they're verified (silver). The coins
you have are lists of their own, "<level ID>_<which coin>": GS_3 the silver ones, GS_4 the
bronze (not verified) ones, and in GS_value, as "unique_<level ID>_<which coin>", the gold
ones of the official levels. Your own levels (in CCLocalLevels.dat) have no ID and
aren't read."""

from __future__ import annotations

import base64
import io
import os
import re
import xml.etree.ElementTree as ET
import zlib
from dataclasses import dataclass
from pathlib import Path

from memory_reader import level_difficulty

SAVE_NAME = "CCGameManager.dat"
LEVEL_LISTS = ("GLM_01", "GLM_03", "GLM_10", "GLM_16")
MAX_FILE_BYTES = 400 * 1024 * 1024
_XOR_11 = bytes(b ^ 11 for b in range(256))   # (bytes.translate: one pass in C, not one per byte)


class SaveFileError(RuntimeError):
    pass


@dataclass
class SavedLevel:
    level_id: int
    name: str
    attempts: int
    best: int
    practice_best: int
    stars: int | None = None
    difficulty: str | None = None   # a memory_reader.DIFFICULTIES key or "unrated"; None if the save doesn't say
    coins: int = 0          # how many it has (0-3)
    coins_got: int = 0      # how many of them you have
    coin_kind: str = ""     # "gold" (official levels), "silver" (verified) or "bronze"; "" without coins


def save_path() -> Path:
    base = os.environ.get("LOCALAPPDATA") or str(Path.home() / "AppData" / "Local")
    return Path(base) / "GeometryDash" / SAVE_NAME


def decode(raw: bytes) -> bytes:
    """The save file's bytes -> its XML."""
    data = raw.translate(_XOR_11).rstrip(b"\0")
    data = data.replace(b"-", b"+").replace(b"_", b"/")
    data += b"=" * (-len(data) % 4)
    try:
        return zlib.decompress(base64.b64decode(data), 15 | 32)
    except Exception as exc:
        raise SaveFileError("Geometry Dash's save file couldn't be read (it may be from a Mac, or damaged)") from exc


def encode(xml: bytes) -> bytes:
    """XML -> save file bytes (only for tests: GD Quiet never writes Geometry Dash's file)."""
    import gzip

    data = base64.b64encode(gzip.compress(xml)).replace(b"+", b"-").replace(b"/", b"_")
    return data.translate(_XOR_11)


def _number(el: ET.Element | None) -> int | None:
    if el is None or el.tag not in ("i", "r", "s"):
        return None
    try:
        return int(float(el.text or "0"))
    except ValueError:
        return None


def _true(el: ET.Element | None) -> bool:
    return el is not None and (el.tag == "t" or (el.tag in ("i", "s") and (el.text or "").strip() not in ("", "0")))


# The keys of a level's difficulty in the save: its rating (k9 votes, k10 their sum, as on GD's
# level server), demon (k25), its demon tier (k76), auto (k33) and, for GD's own levels, the face (k7).
_DIFFICULTY_KEYS = ("k7", "k9", "k10", "k25", "k26", "k33", "k76")


def _difficulty(level_id: int, values: dict[str, ET.Element], stars: int | None) -> str | None:
    """The level's difficulty, worked out the way game memory's is (memory_reader.level_difficulty)."""
    if not any(k in values for k in _DIFFICULTY_KEYS):
        return None
    return level_difficulty(
        level_id, stars or 0, _true(values.get("k25")) or stars == 10, _number(values.get("k76")) or 0, _true(values.get("k33")),
        gd_difficulty=_number(values.get("k7")), ratings=_number(values.get("k9")) or 0,
        ratings_sum=_number(values.get("k10")) or 0,
    )


_COIN_LISTS = ("GS_3", "GS_4", "GS_value")
_COIN_RE = re.compile(r"(?:unique_)?(\d+)_([123])")


def _coins_in(name: str, el: ET.Element) -> set[tuple[int, int]]:
    """(level ID, which coin) of every coin in one of the save's coin lists."""
    found = set()
    kids = list(el)
    for key, value in zip(kids[0::2], kids[1::2]):
        text = key.text or ""
        # (GS_value has numbers of all kinds: only its unique_ ones are coins.)
        match = _COIN_RE.fullmatch(text) if text.startswith("unique_") == (name == "GS_value") else None
        if match and _true(value):
            found.add((int(match.group(1)), int(match.group(2))))
    return found


def _level(el: ET.Element) -> SavedLevel | None:
    kids = list(el)
    values: dict[str, ET.Element] = {}
    for key, value in zip(kids[0::2], kids[1::2]):
        if key.tag == "k" and key.text:
            values[key.text] = value
    level_id = _number(values.get("k1"))
    if not level_id or level_id <= 0:
        return None
    name_el = values.get("k2")
    stars = _number(values.get("k26"))
    return SavedLevel(
        level_id=level_id,
        name=(name_el.text or "").strip() if name_el is not None and name_el.tag == "s" else "",
        attempts=max(0, _number(values.get("k18")) or 0),
        best=max(0, min(100, _number(values.get("k19")) or 0)),
        practice_best=max(0, min(100, _number(values.get("k20")) or 0)),
        stars=stars if stars is not None and stars >= 0 else None,
        difficulty=_difficulty(level_id, values, stars if stars is not None and stars >= 0 else None),
        coins=max(0, min(3, _number(values.get("k64")) or 0)),
        coin_kind="silver" if _true(values.get("k65")) else "bronze",
    )


class SavedLevels(dict[int, SavedLevel]):
    """Every level by ID, and `coins`: how many you have in all, {"gold", "silver", "bronze"}. Gold (GD's own
    levels and the ones got elsewhere in the game) and silver are Geometry Dash's own counters, so they're the
    numbers on its Stats page, also for levels that aren't in the save any more."""

    coins: dict[str, int]


_COIN_COUNTERS = {"gold": "8", "silver": "12"}   # (their keys in GS_value)


def parse(xml: bytes) -> SavedLevels:
    """Every level with an ID in the save's level lists, by ID. A level in more than one
    list (a daily you also saved) keeps the higher numbers."""
    out = SavedLevels()
    coins = {"gold": 0, "silver": 0, "bronze": 0}
    official: set[int] = set()
    got: set[tuple[int, int]] = set()
    top_key = ""
    depth = 0
    in_list = 0          # depth of the level list being read (0: not in one)
    want_list = False    # the top-level key just read names a level list
    try:
        for event, el in ET.iterparse(io.BytesIO(xml), events=("start", "end")):
            if event == "start":
                depth += 1
                if el.tag == "d" and want_list and depth == 3:
                    in_list = depth
                continue
            # "end"
            if depth == 3 and el.tag == "k":
                top_key = el.text or ""
                want_list = top_key in LEVEL_LISTS
            elif in_list and depth == in_list + 1 and el.tag == "d":
                level = _level(el)
                if level is not None:
                    if top_key == "GLM_01":
                        official.add(level.level_id)
                    old = out.get(level.level_id)
                    if old is not None:
                        level = SavedLevel(level.level_id, level.name or old.name, max(level.attempts, old.attempts),
                                           max(level.best, old.best), max(level.practice_best, old.practice_best),
                                           level.stars if level.stars is not None else old.stars,
                                           level.difficulty or old.difficulty, max(level.coins, old.coins),
                                           coin_kind="silver" if "silver" in (level.coin_kind, old.coin_kind) else "bronze")
                    out[level.level_id] = level
                el.clear()
            elif depth == in_list and el.tag == "d":
                in_list = 0
                want_list = False
                el.clear()
            elif depth == 3:
                if el.tag != "k":
                    if top_key in _COIN_LISTS and el.tag == "d":
                        found = _coins_in(top_key, el)
                        got |= found
                        kind = {"GS_3": "silver", "GS_4": "bronze", "GS_value": "gold"}[top_key]
                        coins[kind] = max(coins[kind], len(found))
                        if top_key == "GS_value":
                            kids = list(el)
                            counted = {k.text: _number(v) or 0 for k, v in zip(kids[0::2], kids[1::2])}
                            for kind, counter in _COIN_COUNTERS.items():
                                coins[kind] = max(coins[kind], min(1_000_000, counted.get(counter, 0)))
                    want_list = False
                el.clear()   # top-level values GD Quiet doesn't need: let them go as they're read
            depth -= 1
    except ET.ParseError as exc:
        raise SaveFileError("Geometry Dash's save file is incomplete (it may be saving right now)") from exc
    for lid, level in out.items():
        level.coins_got = sum(1 for n in range(1, level.coins + 1) if (lid, n) in got)
        level.coin_kind = "" if not level.coins else "gold" if lid in official else level.coin_kind
    out.coins = coins
    return out


def read_levels(path: Path | None = None) -> SavedLevels:
    """Read and decode the save file. Raises SaveFileError with a sentence for the player."""
    path = path or save_path()
    try:
        size = path.stat().st_size
    except OSError as exc:
        raise SaveFileError("Geometry Dash's save file wasn't found (open Geometry Dash once, then try again)") from exc
    if size > MAX_FILE_BYTES:
        raise SaveFileError("Geometry Dash's save file is too big to read")
    try:
        raw = path.read_bytes()
    except OSError as exc:
        raise SaveFileError(f"Geometry Dash's save file couldn't be opened: {exc.strerror or exc}") from exc
    return parse(decode(raw))
