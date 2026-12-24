"""Start positions in a level (the Start positions tab, beta).

With game memory reading on, GD Quiet reads the level being played from Geometry
Dash's memory (read-only: nothing is ever written to the game). That level holds
its whole object list as one string, which is where this comes from:

- a start position is object 31; its x position says where it is in the level;
- the level's length is the furthest object's x plus 340 (GD's own rule: a start
  position at x 28305 in a level whose last object is at x 35295 starts runs at
  28305 / 35635 = 79.43%, which is what the game shows);
- each start position's own settings (gamemode, speed, mini, dual) are in its keys.

Then, from the runs GD Quiet already keeps (runs.json), each start position's
tries, best and how often you get to the next one.

Kept on this PC (start_positions.json). Nothing is sent anywhere.
"""

from __future__ import annotations

import base64
import binascii
import json
import math
import re
import threading
import time
import zlib
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Callable

START_POS_ID = 31
LEVEL_END_PAD = 340.0          # GD's level length: the furthest object's x + this
MAX_DATA_BYTES = 64 << 20      # the level string as stored (compressed), at most
MAX_TEXT_BYTES = 256 << 20     # ...and unpacked
CHUNK = 1 << 20                # parsed this much at a time, so the % reading never waits on it
MAX_POSITIONS = 500            # kept per level
MAX_LEVELS = 1000

# A run starting this close to a start position started from it (the first % read
# is a frame or two after the spawn, so mostly a little above it).
ATTRIBUTE_BELOW = 0.3
ATTRIBUTE_ABOVE = 1.0
NEXT_GAP = 0.5                 # start positions closer than this are the same place
COMPLETE = 99.95
MIN_TRIES = 3                  # tries before a start position's rate counts toward "weakest"
RECENT = 10

GAMEMODES = {0: "Cube", 1: "Ship", 2: "Ball", 3: "UFO", 4: "Wave", 5: "Robot", 6: "Spider", 7: "Swing"}
SPEEDS = {0: "1x", 1: "0.5x", 2: "2x", 3: "3x", 4: "4x"}

_OBJ_RE = re.compile(r";1,(\d+),2,(-?\d+(?:\.\d+)?(?:[eE][-+]?\d+)?)")
_B64_PREFIXES = (b"H4sI", b"eJ")      # gzip / zlib, base64
_RAW_PREFIXES = (b"kS38", b"kA")      # an unpacked level (its header comes first)


@dataclass(frozen=True)
class StartPos:
    x: float
    percent: float
    gamemode: int = 0
    speed: int = 0
    mini: bool = False
    dual: bool = False

    def to_row(self) -> list[Any]:
        return [round(self.x, 2), self.percent, self.gamemode, self.speed, int(self.mini), int(self.dual)]

    @staticmethod
    def from_row(row: Any) -> "StartPos | None":
        if not isinstance(row, list) or len(row) < 2:
            return None
        try:
            x, pct = float(row[0]), float(row[1])
        except (TypeError, ValueError):
            return None
        if not (math.isfinite(x) and math.isfinite(pct)) or not 0.0 <= pct <= 100.0:
            return None

        def small(i: int, hi: int) -> int:
            v = row[i] if len(row) > i else 0
            return int(v) if isinstance(v, (int, float)) and not isinstance(v, bool) and 0 <= v <= hi else 0

        return StartPos(x, round(pct, 2), small(2, 7), small(3, 4), bool(small(4, 1)), bool(small(5, 1)))


@dataclass(frozen=True)
class LevelStartPositions:
    positions: tuple[StartPos, ...] = field(default_factory=tuple)
    length: float = 0.0      # in GD units (the % is x / length)
    objects: int = 0

    @property
    def count(self) -> int:
        return len(self.positions)


def looks_like_level_data(head: bytes) -> bool:
    """The start of a GJGameLevel string field that holds the level's objects."""
    return head.startswith(_B64_PREFIXES) or head.startswith(_RAW_PREFIXES)


def decode_level_data(raw: bytes | str) -> str | None:
    """The level's object list as text, from the string GD keeps it in (base64 of
    gzip or zlib, or already unpacked in the editor). None if it isn't one."""
    data = raw.encode("latin-1", errors="ignore") if isinstance(raw, str) else bytes(raw)
    data = data.split(b"\x00", 1)[0].strip()
    if not data or len(data) > MAX_DATA_BYTES:
        return None
    if data.startswith(_B64_PREFIXES):
        cleaned = data.replace(b"-", b"+").replace(b"_", b"/")
        cleaned += b"=" * (-len(cleaned) % 4)
        try:
            packed = base64.b64decode(cleaned)
            inflater = zlib.decompressobj(47)   # gzip or zlib header, either
            out = inflater.decompress(packed, MAX_TEXT_BYTES)
        except (binascii.Error, ValueError, zlib.error):
            return None
        text = out.decode("utf-8", errors="replace")
    elif data.startswith(_RAW_PREFIXES):
        text = data.decode("utf-8", errors="replace")
    else:
        return None
    return text if ";" in text else None


def _number(value: str | None, default: float = 0.0) -> float:
    try:
        n = float(value) if value is not None else default
    except ValueError:
        return default
    return n if math.isfinite(n) else default


def _start_pos_of(obj: str) -> tuple[float, dict[str, str]]:
    parts = obj.split(",")
    keys = dict(zip(parts[0::2], parts[1::2]))
    return _number(keys.get("2")), keys


def is_platformer(text: str) -> bool:
    """Whether an unpacked level is a platformer level: its first object (the level's own
    settings, before the first ";") has kA22 = 1 ("Platformer Mode", GD 2.2)."""
    head = text[: text.find(";")] if ";" in text else text[:4096]
    parts = head.split(",")
    keys = dict(zip(parts[0::2], parts[1::2]))
    return keys.get("kA22") == "1"


def parse_level(text: str, pause: Callable[[], None] | None = None, chunk: int = CHUNK) -> LevelStartPositions:
    """Start positions (sorted by where they are) and the level's length.

    Big levels are a few hundred thousand objects: they're gone through a chunk at
    a time, and `pause` runs between chunks (time.sleep(0) lets the % reading in)."""
    start = text.find(";")
    if start < 0:
        return LevelStartPositions()
    furthest = 0.0
    objects = 0
    raw_positions: list[tuple[float, dict[str, str]]] = []
    end_of_text = len(text)
    pos = start
    while pos < end_of_text:
        stop = text.find(";", min(end_of_text, pos + chunk))
        stop = end_of_text if stop < 0 else stop
        for m in _OBJ_RE.finditer(text, pos, stop):
            objects += 1
            x = _number(m.group(2))
            if x > furthest:
                furthest = x
            if m.group(1) == "31":
                obj_end = text.find(";", m.end())
                obj = text[m.start() + 1: obj_end if obj_end >= 0 else end_of_text]
                if len(raw_positions) < MAX_POSITIONS * 4:
                    raw_positions.append(_start_pos_of(obj))
        pos = stop if stop > pos else end_of_text
        if pause is not None and pos < end_of_text:
            pause()
    length = furthest + LEVEL_END_PAD if objects else 0.0
    out = []
    for x, keys in raw_positions:
        if length <= 0:
            break
        pct = round(max(0.0, min(100.0, x / length * 100.0)), 2)
        out.append(StartPos(
            x=x, percent=pct,
            gamemode=int(_number(keys.get("kA2"))) if 0 <= _number(keys.get("kA2")) <= 7 else 0,
            speed=int(_number(keys.get("kA4"))) if 0 <= _number(keys.get("kA4")) <= 4 else 0,
            mini=keys.get("kA3") == "1",
            dual=keys.get("kA8") == "1",
        ))
    out.sort(key=lambda s: s.x)
    return LevelStartPositions(tuple(out[:MAX_POSITIONS]), length, objects)


# ---------------------------------------------------------------------------
# Runs from each start position
# ---------------------------------------------------------------------------


def which_start(percents: list[float], start: float | None) -> int | None:
    """The start position a run starting at `start` began from (index), or None."""
    if start is None:
        return None
    best, best_gap = None, 1e9
    for i, p in enumerate(percents):
        if p - ATTRIBUTE_BELOW <= start <= p + ATTRIBUTE_ABOVE:
            gap = abs(start - p)
            if gap < best_gap:
                best, best_gap = i, gap
    return best


def next_target(percents: list[float], index: int) -> float:
    """Where "getting to the next one" is for start position `index`: the next one
    along (not one in the same place), or the end of the level."""
    here = percents[index]
    for p in percents[index + 1:]:
        if p > here + NEXT_GAP:
            return p
    return 100.0


def _reached(end: float, target: float) -> bool:
    return end >= target or (target >= 100.0 and end >= COMPLETE)


def start_stats(percents: list[float], runs: list[list[float]], since: float = 0.0) -> list[dict[str, Any]]:
    """For each start position (in order): tries from it, the best, runs to the end,
    how often a try gets to the next one, the latest tries and this session's."""
    rows: list[dict[str, Any]] = []
    for i, p in enumerate(percents):
        rows.append({"index": i, "percent": p, "next": next_target(percents, i), "tries": 0, "reached": 0,
                     "best": None, "to_end": 0, "session_tries": 0, "session_reached": 0, "last_at": None,
                     "recent": []})
    for run in runs:
        if not isinstance(run, list) or len(run) < 2:
            continue
        start, end = float(run[0]), float(run[1])
        i = which_start(percents, start)
        if i is None:
            continue
        row = rows[i]
        ok = _reached(end, row["next"])
        row["tries"] += 1
        row["reached"] += int(ok)
        row["best"] = end if row["best"] is None else max(row["best"], end)
        row["to_end"] += int(end >= COMPLETE)
        row["recent"].append(ok)
        when = run[2] if len(run) >= 3 and isinstance(run[2], (int, float)) else None
        if when is not None:
            row["last_at"] = max(row["last_at"] or 0, int(when))
            if since and when >= since:
                row["session_tries"] += 1
                row["session_reached"] += int(ok)
    for row in rows:
        row["rate"] = row["reached"] / row["tries"] if row["tries"] else None
        row["recent"] = row["recent"][-RECENT:]
    return rows


def weakest(rows: list[dict[str, Any]]) -> int | None:
    """The start position you get to the next one from least often (with enough tries)."""
    tried = [r for r in rows if r["tries"] >= MIN_TRIES and r["rate"] is not None and r["rate"] < 0.995]
    if not tried:
        return None
    return min(tried, key=lambda r: (r["rate"], -r["tries"]))["index"]


# ---------------------------------------------------------------------------
# Kept per level (start_positions.json)
# ---------------------------------------------------------------------------


class StartPosStore:
    """Start positions of each level read so far, by level key. Thread-safe."""

    def __init__(self, path: Path, clock: Callable[[], float] = time.time) -> None:
        self._path = Path(path)
        self._clock = clock
        self._lock = threading.Lock()
        self._levels: dict[str, dict[str, Any]] = self._load()

    def _load(self) -> dict[str, dict[str, Any]]:
        try:
            raw = json.loads(self._path.read_text(encoding="utf-8"))
        except Exception:
            return {}
        levels = raw.get("levels") if isinstance(raw, dict) else None
        out: dict[str, dict[str, Any]] = {}
        for key, entry in (levels or {}).items() if isinstance(levels, dict) else []:
            if not isinstance(key, str) or not key or not isinstance(entry, dict):
                continue
            rows = [p for p in (StartPos.from_row(r) for r in entry.get("positions") or []) if p is not None]
            read_at = entry.get("read_at")
            out[key] = {
                "name": str(entry.get("name") or key)[:120],
                "positions": [p.to_row() for p in rows[:MAX_POSITIONS]],
                "length": _number(str(entry.get("length", 0))),
                "objects": int(entry.get("objects") or 0) if isinstance(entry.get("objects"), int) else 0,
                "read_at": int(read_at) if isinstance(read_at, (int, float)) and not isinstance(read_at, bool) else 0,
            }
            if len(out) >= MAX_LEVELS:
                break
        return out

    def _save(self) -> None:
        text = json.dumps({"levels": self._levels}, allow_nan=False)
        try:
            tmp = self._path.with_name(f"{self._path.name}.{threading.get_ident()}.tmp")
            tmp.write_text(text, encoding="utf-8")
            tmp.replace(self._path)
        except Exception:
            pass

    def put(self, key: str, name: str, info: LevelStartPositions) -> bool:
        """Remember what was read for a level. True when something changed."""
        if not key:
            return False
        entry = {
            "name": (name or key)[:120],
            "positions": [p.to_row() for p in info.positions[:MAX_POSITIONS]],
            "length": round(info.length, 2),
            "objects": int(info.objects),
            "read_at": int(self._clock()),
        }
        with self._lock:
            old = self._levels.get(key)
            same = old is not None and all(old.get(k) == entry[k] for k in ("name", "positions", "length", "objects"))
            if same and old is not None:
                old["read_at"] = entry["read_at"]   # (not saved for this alone)
                return False
            self._levels.pop(key, None)
            self._levels[key] = entry
            while len(self._levels) > MAX_LEVELS:
                self._levels.pop(next(iter(self._levels)))
            self._save()
        return True

    def move(self, old: str, new: str) -> None:
        """A level's key changed (it got its ID). What's already read under the new key is newer."""
        with self._lock:
            entry = self._levels.pop(old, None) if old != new else None
            if entry is None:
                return
            self._levels.setdefault(new, entry)
            self._save()

    def get(self, key: str) -> dict[str, Any] | None:
        with self._lock:
            entry = self._levels.get(key)
            return json.loads(json.dumps(entry)) if entry else None

    def positions(self, key: str) -> list[StartPos]:
        entry = self.get(key)
        if not entry:
            return []
        return [p for p in (StartPos.from_row(r) for r in entry["positions"]) if p is not None]

    def keys(self) -> list[str]:
        with self._lock:
            return list(self._levels)

    def forget(self, key: str) -> bool:
        with self._lock:
            if self._levels.pop(key, None) is None:
                return False
            self._save()
        return True


def describe(pos: StartPos) -> str:
    """"Wave · 3x · Mini"."""
    bits = [GAMEMODES.get(pos.gamemode, "Cube"), SPEEDS.get(pos.speed, "1x")]
    if pos.mini:
        bits.append("Mini")
    if pos.dual:
        bits.append("Dual")
    return " · ".join(bits)
