"""Runs by % range: the numbers players track while grinding a level.

Every run with a known start is recorded here, from the start of the level
or from a start position or practice checkpoint (RunTracker tells them
apart). From those, per level:

- best runs: the furthest you got from each start, keeping only the ones no
  other run beats from an earlier start ("0-67, 32-100" but not "40-90");
- runs to the end: completions from each start ("40-100 x3");
- how often you get past each part of the level (5% at a time), from the
  most recent runs, so it follows how you play now;
- your best % from 0 and how many runs, each day;
- practice sections (the Practice tab): how often runs that reach a chosen
  part of the level get through it, in a row and by day.

Each run is [start, end, time] (unix seconds; runs saved before 7.5.0 have no time).

Kept on this PC (runs.json). Nothing is read from or sent to Geometry Dash.
"""

from __future__ import annotations

import json
import math
import threading
import time
from pathlib import Path
from typing import Any, Callable

from run_tracker import ADDED_KEPT, added_ids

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


def _tried(run: list[float], a: float) -> bool:
    """The run was at `a`: it started there (or before) and got that far. A run that
    starts just inside it and dies at once is a respawn, not a try at the part."""
    start, end = run[0], run[1]
    if start > a + SECTION_SLACK or end < a:
        return False
    return not (start > a and end < a + SECTION_SLACK)


def _passed(run: list[float], b: float) -> bool:
    return run[1] >= b or (b >= 100 and run[1] >= COMPLETE)


class RunStats:
    """Runs per level by where they started and ended. Thread-safe."""

    def __init__(self, path: Path, today: Callable[[], str] = _today, clock: Callable[[], float] = time.time) -> None:
        self._path = Path(path)
        self._today = today
        self._clock = clock
        self._lock = threading.RLock()
        self._saving = threading.Lock()
        self._added: list[str] = []   # GD Quiet Watcher's files already in here (their ids)
        self._dirty = False
        self._levels: dict[str, dict[str, Any]] = self._load()

    # ---- the file ----

    def _load(self) -> dict[str, dict[str, Any]]:
        try:
            data = json.loads(self._path.read_text(encoding="utf-8"))
        except Exception:
            return {}
        self._added = added_ids(data)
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
                if start is not None and start <= FULL_START:
                    start = 0.0   # from the start (saved before 8.2.11 as the first % read)
                if start is not None and end is not None and end >= start:
                    t = r[2] if len(r) >= 3 else None
                    if isinstance(t, (int, float)) and not isinstance(t, bool) and math.isfinite(t) and t > 0:
                        runs.append([start, end, int(t)])
                    else:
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

    def save(self) -> bool:
        """True once everything is on disk (False: it couldn't be written, and is tried again next time)."""
        with self._saving:   # (one at a time: "nothing new" is only true once the last one has worked)
            with self._lock:
                if not self._dirty:
                    return True
                text = json.dumps({"levels": self._levels, "added": self._added}, allow_nan=False)
                self._dirty = False
            try:
                tmp = self._path.with_name(f"{self._path.name}.{threading.get_ident()}.tmp")
                tmp.write_text(text, encoding="utf-8")
                tmp.replace(self._path)
                return True
            except Exception:
                with self._lock:
                    self._dirty = True   # try again next time instead of losing these runs
                return False

    # ---- recording ----

    def add_file(self, file_id: str, rows: list[dict[str, Any]]) -> bool:
        """Everything from one of GD Quiet Watcher's files (each row what `add` takes), noted
        together with the file's id: False if it's in here already."""
        with self._lock:
            if file_id in self._added:
                return False
            for row in rows:
                self.add(**row)
            self._added = [*self._added, file_id][-ADDED_KEPT:]
            self._dirty = True
            return True

    def add(self, key: str, name: str, start: Any, end: Any, completed: bool = False, at: float | None = None) -> None:
        """One run: where it started and where it ended (100 for a completion). `at`: when it was
        (unix seconds), for one added later (GD Quiet Watcher's); otherwise now."""
        s, e = _pct(start), _pct(100.0 if completed else end)
        if not key or s is None or e is None or e < s:
            return
        if completed or e >= COMPLETE:
            e, completed = 100.0, True
        if not completed and e - s < 0.05:
            return   # died straight away where it started: not a run worth a row
        if s <= FULL_START:
            # From the start: the first % read after a respawn is often a hair past 0
            # (0.03%), and "Last run 0.03% → 15%" looked like a start position.
            s = 0.0
        with self._lock:
            level = self._levels.get(key)
            if level is None:
                if len(self._levels) >= MAX_LEVELS:
                    return
                level = self._levels[key] = {"name": name or key, "runs": [], "ends": {}, "top": {}, "days": {}}
            if name:
                level["name"] = name[:120]
            level["runs"].append([s, e, int(self._clock() if at is None else at)])
            if len(level["runs"]) > MAX_RUNS:
                del level["runs"][: len(level["runs"]) - MAX_RUNS]
            from_start = s <= FULL_START
            bucket = "0" if from_start else str(int(s))
            if completed:
                level["ends"][bucket] = int(level["ends"].get(bucket, 0)) + 1
            if e > float(level["top"].get(bucket, -1.0)):
                level["top"][bucket] = e
            day = self._today() if at is None else time.strftime("%Y-%m-%d", time.localtime(at))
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

    def move(self, old: str, new: str) -> None:
        """A level's key changed (it got its ID): its runs go with it, together with any
        already recorded under the new key."""
        with self._lock:
            moved = self._levels.pop(old, None) if old != new else None
            if moved is None:
                return
            there = self._levels.get(new)
            if there is not None:
                # Oldest first (runs from before 7.5.0 have no time: they're the oldest).
                runs = sorted(moved["runs"] + there["runs"], key=lambda r: r[2] if len(r) >= 3 else 0)
                moved["runs"] = runs[-MAX_RUNS:]
                for start, count in there["ends"].items():
                    moved["ends"][start] = int(moved["ends"].get(start, 0)) + int(count)
                for start, end in there["top"].items():
                    moved["top"][start] = max(float(moved["top"].get(start, -1.0)), float(end))
                for day, (best, n, done) in there["days"].items():
                    row = moved["days"].setdefault(day, [-1.0, 0, 0])
                    moved["days"][day] = [max(row[0], best), row[1] + n, row[2] + done]
                moved["days"] = dict(sorted(moved["days"].items())[-MAX_DAYS:])
                moved["name"] = there["name"] or moved["name"]
            self._levels[new] = moved
            self._dirty = True

    # ---- reading ----

    def levels(self) -> list[dict[str, Any]]:
        with self._lock:
            return [{"key": k, "name": v["name"], "runs": len(v["runs"])} for k, v in self._levels.items()]

    def completions(self, key: str) -> int:
        with self._lock:
            level = self._levels.get(key)
            return sum(level["ends"].values()) if level else 0

    def on_day(self, day: str) -> list[dict[str, Any]]:
        """The levels played on a day ("2026-12-28"): {key, name, best (from the start)}."""
        with self._lock:
            return [{"key": key, "name": level["name"], "best": level["days"][day][0]}
                    for key, level in self._levels.items() if day in level["days"]]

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
            for run in runs:
                if not _tried(run, a):
                    continue
                tries += 1
                if _passed(run, b):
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

    # ---- practice sections (Practice tab) ----

    def runs_of(self, key: str) -> list[list[float]]:
        with self._lock:
            level = self._levels.get(key)
            return [list(r) for r in level["runs"]] if level else []

    def section(self, key: str, a: float, b: float, with_full: bool = False, since: float = 0.0,
                day_of: Callable[[float], str] | None = None, after: float = 0.0) -> dict[str, Any]:
        """How runs that reach `a` do getting to `b`, oldest to newest.

        Runs from the start of the level count only with `with_full` (or when the
        section starts at the beginning): practice is from start positions. With
        `after`, only runs from then on (a goal counts from when it was set)."""
        day_of = day_of or (lambda t: time.strftime("%Y-%m-%d", time.localtime(t)))
        tries: list[tuple[bool, int | None]] = []
        for run in self.runs_of(key):
            if not with_full and a > FULL_START and run[0] <= FULL_START:
                continue
            if after and (len(run) < 3 or run[2] < after):
                continue
            if _tried(run, a):
                tries.append((_passed(run, b), run[2] if len(run) >= 3 else None))
        passed = sum(1 for ok, _t in tries if ok)
        streak = 0
        for ok, _t in reversed(tries):
            if not ok:
                break
            streak += 1
        best = run_len = 0
        for ok, _t in tries:
            run_len = run_len + 1 if ok else 0
            best = max(best, run_len)
        days: dict[str, list[int]] = {}
        for ok, t in tries:
            if t is None:
                continue
            row = days.setdefault(day_of(t), [0, 0])
            row[0] += 1
            row[1] += 1 if ok else 0
        recent = tries[-20:]
        session = [ok for ok, t in tries if t is not None and since and t >= since]
        today = days.get(day_of(self._clock()), [0, 0])
        return {
            "tries": len(tries),
            "passed": passed,
            "rate": round(passed / len(tries), 3) if tries else None,
            "recent_rate": round(sum(1 for ok, _t in recent if ok) / len(recent), 3) if len(recent) >= MIN_TRIES else None,
            "streak": streak,
            "best_streak": best,
            "last": [ok for ok, _t in tries[-12:]],
            "today": {"tries": today[0], "passed": today[1]},
            "session": {"tries": len(session), "passed": sum(1 for ok in session if ok)},
            "days": [{"day": d, "tries": v[0], "passed": v[1]} for d, v in sorted(days.items())][-60:],
            "untimed": sum(1 for _ok, t in tries if t is None),
        }

    # ---- for goals ----

    def export(self) -> dict[str, dict[str, Any]]:
        """Every level's runs and days, copied (GD Replay reads the year from them)."""
        with self._lock:
            return {k: {"name": v["name"], "runs": [list(r) for r in v["runs"]], "days": {d: list(x) for d, x in v["days"].items()}}
                    for k, v in self._levels.items()}

    def times_since(self, since: float) -> list[int]:
        """When each run from then on was, on any level (for play_time.py)."""
        out: list[int] = []
        with self._lock:
            for level in self._levels.values():
                for run in reversed(level["runs"]):   # (the latest are last)
                    if len(run) < 3 or run[2] < since:
                        break
                    out.append(int(run[2]))
        return out

    def best_from_0(self, key: str) -> float | None:
        with self._lock:
            level = self._levels.get(key)
            top = level["top"].get("0") if level else None
        return float(top) if isinstance(top, (int, float)) else None

    def runs_on(self, day: str, key: str = "") -> int:
        """Runs recorded on `day` ("2026-12-13"), on one level or all of them."""
        with self._lock:
            levels = [self._levels[key]] if key and key in self._levels else ([] if key else list(self._levels.values()))
            return sum(int(lv["days"].get(day, [0, 0, 0])[1]) for lv in levels)

