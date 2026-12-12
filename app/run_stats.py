"""Runs by % range: the numbers players track while grinding a level.

Every run with a known start is recorded here, from the start of the level
or from a start position or practice checkpoint (RunTracker tells them
apart). From those, per level:

- best runs: the furthest you got from each start, keeping only the ones no
  other run beats from an earlier start ("0-67, 32-100" but not "40-90");
- runs to the end: completions from each start ("40-100 x3");
- how often you get past each part of the level (5% at a time), from the
  most recent runs, so it follows how you play now;
- your best % from 0 and how many runs, each day.

Kept on this PC (runs.json). Nothing is read from or sent to Geometry Dash.
"""

from __future__ import annotations

import json
import math
import threading
import time
from pathlib import Path
from typing import Any, Callable

FULL_START = 3.0          # a run starting at or below this % is from the start (as in run_tracker)
COMPLETE = 99.95
MAX_RUNS = 3000           # recent runs kept per level (for how often you get past each part)
MAX_DAYS = 730
MAX_LEVELS = 2000
SECTION = 5               # parts of the level, in %
SECTION_SLACK = 1.0       # a run starting this far into a part still counts for it (40.6 for 40-45)
MIN_TRIES = 3             # a part needs this many tries before its rate shows
HARDEST_MIN_TRIES = 5


def _today() -> str:
    return time.strftime("%Y-%m-%d")


def _pct(value: Any) -> float | None:
    if isinstance(value, bool):
        return None
    try:
        n = float(value)
    except (TypeError, ValueError):
        return None
    if not math.isfinite(n):
        return None
    return round(max(0.0, min(100.0, n)), 2)


def show_pct(value: float) -> str:
    """40.0 -> "40", 62.5 -> "62.5"."""
    return f"{value:.2f}".rstrip("0").rstrip(".")


class RunStats:
    """Runs per level by where they started and ended. Thread-safe."""

    def __init__(self, path: Path, today: Callable[[], str] = _today) -> None:
        self._path = Path(path)
        self._today = today
        self._lock = threading.Lock()
        self._dirty = False
        self._levels: dict[str, dict[str, Any]] = self._load()

    # ---- the file ----

    def _load(self) -> dict[str, dict[str, Any]]:
        try:
            data = json.loads(self._path.read_text(encoding="utf-8"))
        except Exception:
            return {}
        levels = data.get("levels") if isinstance(data, dict) else None
        out: dict[str, dict[str, Any]] = {}
        for key, raw in (levels.items() if isinstance(levels, dict) else []):
            if not isinstance(raw, dict) or not isinstance(key, str) or not key:
                continue
            try:
                out[key] = self._clean_level(key, raw)
            except Exception:
                continue   # one damaged level is skipped, not a crash at startup
            if len(out) >= MAX_LEVELS:
                break
        return out

    @staticmethod
    def _clean_level(key: str, raw: dict[str, Any]) -> dict[str, Any]:
        runs = []
        for r in raw.get("runs") or []:
            if isinstance(r, list) and len(r) >= 2:
                start, end = _pct(r[0]), _pct(r[1])
                if start is not None and end is not None and end >= start:
                    runs.append([start, end])
        ends: dict[str, int] = {}
        for k, v in (raw.get("ends") or {}).items() if isinstance(raw.get("ends"), dict) else []:
            if str(k).isdigit() and 0 <= int(k) <= 100 and isinstance(v, int) and not isinstance(v, bool) and v > 0:
                ends[str(int(k))] = v
        top: dict[str, float] = {}
        for k, v in (raw.get("top") or {}).items() if isinstance(raw.get("top"), dict) else []:
            end = _pct(v)
            if str(k).isdigit() and 0 <= int(k) <= 100 and end is not None:
                top[str(int(k))] = end
        days: dict[str, list[float]] = {}
        for day, v in (raw.get("days") or {}).items() if isinstance(raw.get("days"), dict) else []:
            if isinstance(day, str) and len(day) == 10 and isinstance(v, list) and len(v) == 3:
                best = _pct(v[0]) if v[0] is not None else None
                n = [int(x) if isinstance(x, (int, float)) and not isinstance(x, bool) and x >= 0 else 0 for x in v[1:]]
                days[day] = [best if best is not None else -1.0, n[0], n[1]]
        return {"name": str(raw.get("name") or key)[:120], "runs": runs[-MAX_RUNS:], "ends": ends, "top": top,
                "days": dict(sorted(days.items())[-MAX_DAYS:])}

    def save(self) -> None:
        with self._lock:
            if not self._dirty:
                return
            text = json.dumps({"levels": self._levels}, allow_nan=False)
            self._dirty = False
        try:
            tmp = self._path.with_name(f"{self._path.name}.{threading.get_ident()}.tmp")
            tmp.write_text(text, encoding="utf-8")
            tmp.replace(self._path)
        except Exception:
            with self._lock:
                self._dirty = True   # try again next time instead of losing these runs

    # ---- recording ----

    def add(self, key: str, name: str, start: Any, end: Any, completed: bool = False) -> None:
        """One run: where it started and where it ended (100 for a completion)."""
        s, e = _pct(start), _pct(100.0 if completed else end)
        if not key or s is None or e is None or e < s:
            return
        if completed or e >= COMPLETE:
            e, completed = 100.0, True
        if not completed and e - s < 0.05:
            return   # died straight away where it started: not a run worth a row
        with self._lock:
            level = self._levels.get(key)
            if level is None:
                if len(self._levels) >= MAX_LEVELS:
                    return
                level = self._levels[key] = {"name": name or key, "runs": [], "ends": {}, "top": {}, "days": {}}
            if name:
                level["name"] = name[:120]
            level["runs"].append([s, e])
            if len(level["runs"]) > MAX_RUNS:
                del level["runs"][: len(level["runs"]) - MAX_RUNS]
            from_start = s <= FULL_START
            bucket = "0" if from_start else str(int(s))
            if completed:
                level["ends"][bucket] = int(level["ends"].get(bucket, 0)) + 1
            if e > float(level["top"].get(bucket, -1.0)):
                level["top"][bucket] = e
            day = self._today()
            row = level["days"].setdefault(day, [-1.0, 0, 0])
            row[1] += 1
            if completed:
                row[2] += 1
            if from_start and e > row[0]:
                row[0] = e
            if len(level["days"]) > MAX_DAYS:
                for old in sorted(level["days"])[: len(level["days"]) - MAX_DAYS]:
                    del level["days"][old]
            self._dirty = True

    def reset(self, key: str) -> None:
        with self._lock:
            if self._levels.pop(key, None) is not None:
                self._dirty = True

    # ---- reading ----

    def levels(self) -> list[dict[str, Any]]:
        with self._lock:
            return [{"key": k, "name": v["name"], "runs": len(v["runs"])} for k, v in self._levels.items()]

    def completions(self, key: str) -> int:
        with self._lock:
            level = self._levels.get(key)
            return sum(level["ends"].values()) if level else 0

    def summary(self, key: str) -> dict[str, Any] | None:
        with self._lock:
            level = self._levels.get(key)
            if level is None:
                return None
            runs = [list(r) for r in level["runs"]]
            ends = dict(level["ends"])
            top = dict(level["top"])
            days = {d: list(v) for d, v in level["days"].items()}
            name = level["name"]
        if not runs and not ends:
            return None
        sections = self._sections(runs)
        tried = [s for s in sections if s["tries"] >= HARDEST_MIN_TRIES]
        hardest = min(tried, key=lambda s: (s["rate"], -s["tries"])) if tried else None
        if hardest is not None and hardest["rate"] >= 0.995:
            hardest = None   # every part is passed every time: nothing to point at
        return {
            "key": key,
            "name": name,
            "runs": len(runs),
            "from_start": sum(1 for r in runs if r[0] <= FULL_START),
            "best_from_0": top.get("0"),   # kept for good (the recent runs are trimmed)
            "best_runs": self._best_runs(top),
            "to_end": sorted(({"from": int(k), "count": v} for k, v in ends.items()), key=lambda x: x["from"]),
            "completions": sum(ends.values()),
            "sections": sections,
            "hardest": hardest,
            "days": [{"day": d, "best": (v[0] if v[0] >= 0 else None), "runs": int(v[1]), "completions": int(v[2])}
                     for d, v in sorted(days.items())][-90:],
        }

    @staticmethod
    def _sections(runs: list[list[float]]) -> list[dict[str, Any]]:
        out = []
        for a in range(0, 100, SECTION):
            b = a + SECTION
            tries = passed = 0
            for start, end in runs:
                if start > a + SECTION_SLACK or end < a:
                    continue   # started past this part, or died before it
                if start > a and end < a + SECTION_SLACK:
                    continue   # started just inside it and died at once: a respawn, not a try at the part
                tries += 1
                if end >= b or (b == 100 and end >= COMPLETE):
                    passed += 1
            out.append({"from": a, "to": b, "tries": tries, "passed": passed,
                        "rate": round(passed / tries, 3) if tries >= MIN_TRIES else None})
        return out

    @staticmethod
    def _best_runs(top: dict[str, float], limit: int = 8) -> list[dict[str, float]]:
        """The furthest run from each start, without the ones another run contains."""
        runs = sorted(((float(k), float(v)) for k, v in top.items()), key=lambda r: (r[0], -r[1]))
        kept: list[tuple[float, float]] = []
        for start, end in runs:
            if end - start < 1.0:
                continue
            if any(s <= start and e >= end for s, e in kept):
                continue   # an earlier start already got at least this far
            kept.append((start, end))
        # The longest ones when there are many.
        kept = sorted(sorted(kept, key=lambda r: r[1] - r[0], reverse=True)[:limit])
        return [{"from": s, "to": e} for s, e in kept]

    def text(self, key: str, name: str = "") -> str:
        """One line for a chat bot: "Bloodbath: best 67% from 0, runs 32-100, 40-100 x3"."""
        s = self.summary(key)
        label = name or (s["name"] if s else "") or "This level"
        if not s:
            return f"{label}: no runs recorded yet."
        bits = []
        if s["best_from_0"] is not None:
            bits.append(f"best {show_pct(s['best_from_0'])}% from 0")
        runs = [r for r in s["best_runs"] if r["from"] > FULL_START]
        if runs:
            bits.append("runs " + ", ".join(f"{show_pct(r['from'])}-{show_pct(r['to'])}" for r in runs[:4]))
        ends = [e for e in s["to_end"] if e["from"] > 0]
        if ends:
            bits.append("to the end " + ", ".join(f"{e['from']}-100 x{e['count']}" for e in ends[:4]))
        return f"{label}: " + ("; ".join(bits) if bits else f"{s['runs']} runs recorded")
