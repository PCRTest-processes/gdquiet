"""The Start positions tab (beta): each level's start positions, read from game
memory, and how you do from each one (from the runs GD Quiet keeps).

Methods of GDQuietWebApp (web_ui.py), kept in their own file by feature. Reading
and going through the level's objects is in start_positions.py; the read itself
happens on the level reader's thread (screen_reader._maybe_read_start_positions)."""

from __future__ import annotations

import time
from typing import Any

from app_helpers import AppPart
from profiles import level_key
from screen_reader import split_level_id
from start_positions import GAMEMODES, SPEEDS, StartPos, start_stats, weakest, which_start

MAX_DONE_LEVELS = 1000
MAX_DONE_PER_LEVEL = 500


def _same_x(a: float, b: float) -> bool:
    return abs(a - b) < 0.01


class StartPosMixin(AppPart):
    """Start positions. Part of GDQuietWebApp (web_ui.py)."""

    def _startpos_sync(self) -> None:
        """Keep what the level reader found (once per level). Cheap when nothing's new."""
        found = getattr(getattr(self, "watcher", None), "start_positions", None)
        if found is None or found is getattr(self, "_sp_seen", None):
            return
        self._sp_seen = found
        try:
            name, level_id, info = found
            key = level_key(str(name), level_id if level_id else None)
            self.startpos_store.put(key, str(name), info)
            self._sp_cache = {}
        except Exception:
            pass

    def _startpos_percents(self, key: str) -> list[float]:
        """Where each start position of a level is, in % (cached until a new read)."""
        if not key:
            return []
        cache = getattr(self, "_sp_cache", None)
        if cache is None:
            cache = self._sp_cache = {}
        if key not in cache:
            cache[key] = [p.percent for p in self.startpos_store.positions(key)]
            if len(cache) > 50:
                cache.pop(next(iter(cache)))
        return cache[key]

    # ---- done (checked off) ----

    def _startpos_done_xs(self, key: str) -> list[float]:
        """x positions of the start positions checked off in a level."""
        with self.cfg_lock:
            raw = (self.cfg.get("startpos_done") or {}).get(key) if isinstance(self.cfg.get("startpos_done"), dict) else None
        out = []
        for v in raw if isinstance(raw, list) else []:
            if isinstance(v, (int, float)) and not isinstance(v, bool) and v == v and abs(v) < 1e9:
                out.append(float(v))
        return out[:MAX_DONE_PER_LEVEL]

    def _startpos_set_done_xs(self, key: str, xs: list[float]) -> None:
        with self.cfg_lock:
            done = dict(self.cfg.get("startpos_done") or {}) if isinstance(self.cfg.get("startpos_done"), dict) else {}
            unique: list[float] = []
            for x in xs:
                if not any(_same_x(x, y) for y in unique):
                    unique.append(round(float(x), 2))
            done.pop(key, None)
            if unique:
                done[key] = sorted(unique)[:MAX_DONE_PER_LEVEL]
            while len(done) > MAX_DONE_LEVELS:
                done.pop(next(iter(done)))
            self.cfg["startpos_done"] = done
        self._save_cfg()

    def set_startpos_done(self, level: str, index: Any, done: Any) -> dict[str, Any]:
        """Check a start position off as done (or not). `index` is its place in the level."""
        positions = self.startpos_store.positions(level) if isinstance(level, str) and level else []
        if isinstance(index, int) and not isinstance(index, bool) and 0 <= index < len(positions):
            x = positions[index].x
            xs = [v for v in self._startpos_done_xs(level) if not _same_x(v, x)]
            if done is True:
                xs.append(x)
            self._startpos_set_done_xs(level, xs)
        return self.get_start_positions(level if isinstance(level, str) else "")

    def set_startpos_all_done(self, level: str, which: str) -> dict[str, Any]:
        """"beaten": check off every one you've got to the end from; "none": clear them all."""
        positions = self.startpos_store.positions(level) if isinstance(level, str) and level else []
        if positions and which == "none":
            self._startpos_set_done_xs(level, [])
        elif positions and which == "beaten":
            percents = [p.percent for p in positions]
            rows = start_stats(percents, self.run_stats.runs_of(level))
            xs = self._startpos_done_xs(level) + [positions[r["index"]].x for r in rows if r["to_end"]]
            self._startpos_set_done_xs(level, xs)
        return self.get_start_positions(level if isinstance(level, str) else "")

    # ---- for rules ----

    def _startpos_rule_values(self, key: str, started: bool) -> dict[str, Any]:
        self._startpos_sync()
        percents = self._startpos_percents(key) if key else []
        known = bool(key) and self.startpos_store.get(key) is not None
        out: dict[str, Any] = {"level.startpos_count": len(percents) if known else None,
                               "run.startpos": None, "run.next_startpos": None, "level.startpos_done": None}
        if known:
            xs = self._startpos_done_xs(key)
            out["level.startpos_done"] = sum(
                1 for p in self.startpos_store.positions(key) if any(_same_x(p.x, x) for x in xs))
        if not known or not started:
            return out
        runs = self.runs
        start = runs.start
        if start is not None and runs.full_run:
            out["run.startpos"] = 0
        else:
            index = which_start(percents, start)
            out["run.startpos"] = index + 1 if index is not None else None
        peak = float(runs.peak or 0.0)
        out["run.next_startpos"] = next((p for p in percents if p > peak + 0.05), None)
        return out

    # ---- the tab ----

    def _startpos_needs(self, cfg: dict[str, Any]) -> list[str]:
        """What's missing before start positions can be read, first thing first."""
        needs = []
        if not cfg.get("level_label_enabled", False):
            needs.append("detection")
        if not cfg.get("memory_reading_accepted", False):
            needs.append("memory")
        elif not (cfg.get("memory_read_level_id", False) or cfg.get("memory_read_level_name", False)):
            needs.append("memory_level")
        if not cfg.get("startpos_read", False):
            needs.append("switch")
        return needs

    def _startpos_levels(self) -> list[dict[str, Any]]:
        """Levels to pick from: the ones whose start positions were read, newest first."""
        rows = []
        for key in reversed(self.startpos_store.keys()):
            entry = self.startpos_store.get(key)
            if entry:
                name = split_level_id(entry["name"])[0] or key
                rows.append({"key": key, "name": name, "count": len(entry["positions"]), "read_at": entry["read_at"]})
        return rows

    def get_start_positions(self, level: str = "") -> dict[str, Any]:
        self._startpos_sync()
        with self.cfg_lock:
            cfg = {k: self.cfg.get(k) for k in ("level_label_enabled", "memory_reading_accepted", "memory_read_level_id",
                                               "memory_read_level_name", "startpos_read")}
            sections = [s for s in (self.cfg.get("practice_sections") or []) if isinstance(s, dict)]
        watcher = getattr(self, "watcher", None)
        status = str(getattr(watcher, "start_positions_status", "off") or "off")
        levels = self._startpos_levels()
        known = {lv["key"] for lv in levels}
        playing = self._active_level_key if self._active_level_key and self._in_level_now() else ""
        chosen = level if level in known else ""
        if not chosen:
            chosen = playing if playing in known else (levels[0]["key"] if levels else "")
        base = {
            "needs": self._startpos_needs(cfg),
            "status": status,
            "playing_key": playing,
            "playing_read": bool(playing) and playing in known,
            "levels": levels,
            "level": chosen,
        }
        entry = self.startpos_store.get(chosen) if chosen else None
        if not entry:
            return {**base, "name": "", "positions": [], "weakest": None}
        positions = [p for p in (StartPos.from_row(r) for r in entry["positions"]) if p is not None]
        percents = [p.percent for p in positions]
        since = int(getattr(self, "_started_wall", 0.0) or 0.0)
        rows = start_stats(percents, self.run_stats.runs_of(chosen), since=since)
        done_xs = self._startpos_done_xs(chosen)
        for row, pos in zip(rows, positions):
            row.update({"number": row["index"] + 1, "gamemode": GAMEMODES.get(pos.gamemode, "Cube"),
                        "speed": SPEEDS.get(pos.speed, "1x"), "mini": pos.mini, "dual": pos.dual,
                        "done": any(_same_x(pos.x, x) for x in done_xs)})
        live = None
        if playing and playing == chosen and getattr(self.runs, "_started", False):
            start = self.runs.start
            index = None if start is None or self.runs.full_run else which_start(percents, start)
            live = {"index": index, "from_start": bool(start is not None and self.runs.full_run),
                    "peak": round(float(self.runs.peak or 0.0), 2)}
        summary = None
        try:
            summary = self.run_stats.summary(chosen)
        except Exception:
            summary = None
        return {
            **base,
            "name": split_level_id(entry["name"])[0] or chosen,
            "read_at": entry["read_at"],
            "objects": entry["objects"],
            "positions": rows,
            "weakest": weakest([r for r in rows if not r["done"]]),
            "done": sum(1 for r in rows if r["done"]),
            "beaten_not_done": sum(1 for r in rows if r["to_end"] and not r["done"]),
            "played": sum(1 for r in rows if r["tries"]),
            "session": sum(r["session_tries"] for r in rows),
            "best_from_0": (summary or {}).get("best_from_0"),
            "live": live,
            "practicing": [[float(s.get("from", 0)), float(s.get("to", 0))] for s in sections if s.get("level") == chosen],
            "now": int(time.time()),
        }

    def forget_start_positions(self, level: str) -> dict[str, Any]:
        """Forget a level's start positions (they're read again next time you play it)."""
        if isinstance(level, str) and level:
            self.startpos_store.forget(level)
            self._sp_cache = {}
            watcher = getattr(self, "watcher", None)
            if watcher is not None and self._active_level_key == level:
                watcher._sp_ident, watcher._sp_done = None, False   # (still in it: read it again now)
        return self.get_start_positions()
