"""The What to play next add-on: picks from the levels you already have in GD Quiet, by your
bests, when you last played them, and their difficulty. Nothing is looked up online."""

from __future__ import annotations

import random
import threading
import time
from typing import Any

from addon_kit import data_file, load_json, save_json

CLOSE_FROM = 50.0          # "closest to beaten" starts here
AGO_DAYS = 14
EACH = 3
HIDE_DAYS = 30


def unbeaten(levels: list[dict[str, Any]], hidden: set[str], current: str = "") -> list[dict[str, Any]]:
    """Levels to pick from: not beaten, not a start position copy, not hidden or being played."""
    from profiles import startpos_base

    return [lv for lv in levels if (lv.get("best") or 0) < 100 and lv["key"] not in hidden and lv["key"] != current
            and startpos_base(lv["name"]) is None]


def picks(levels: list[dict[str, Any]], hidden: set[str], now: float, current: str = "") -> dict[str, list[dict[str, Any]]]:
    """{"close", "ago", "step"}: up to EACH levels, each in one group only."""
    from memory_reader import DIFFICULTIES

    def rank(lv: dict[str, Any]) -> int:
        d = str(lv.get("difficulty") or "")
        return DIFFICULTIES.index(d) if d in DIFFICULTIES else -1

    def best(lv: dict[str, Any]) -> float:
        return float(lv.get("best") or 0)

    left = unbeaten(levels, hidden, current)
    used: set[str] = set()

    def take(rows: list[dict[str, Any]], why: Any) -> list[dict[str, Any]]:
        out = []
        for lv in [r for r in rows if r["key"] not in used][:EACH]:
            used.add(lv["key"])
            out.append({"key": lv["key"], "name": lv["name"], "level_id": lv.get("level_id") or "",
                        "difficulty": lv.get("difficulty_name") or "", "why": why(lv)})
        return out

    close = take(sorted([lv for lv in left if best(lv) >= CLOSE_FROM], key=best, reverse=True), lambda lv: f"Your best is {best(lv):g}%")
    # The easiest ones harder than anything you've beaten.
    top = max((rank(lv) for lv in levels if best(lv) >= 100), default=-1)
    harder = [lv for lv in left if top >= 0 and rank(lv) > top]
    step = take(sorted(harder, key=lambda lv: (rank(lv), lv.get("stars") or 0, -best(lv))), lambda lv: "Harder than anything you've beaten")
    old = [lv for lv in left if 0 < (lv.get("last_played") or 0) < now - AGO_DAYS * 86400]
    ago = take(sorted(old, key=lambda lv: (-best(lv), lv["last_played"])),
               lambda lv: f"Last played {int((now - lv['last_played']) // 86400)} days ago" + (f", best {best(lv):g}%" if best(lv) else ""))
    return {"close": close, "ago": ago, "step": step}


class NextLevel:
    PAGE_METHODS = ("state", "next_hide", "next_show_all", "next_random", "next_copy")

    def __init__(self, app: Any) -> None:
        self.app = app
        self.path = data_file(app, "nextlevel")
        raw = load_json(self.path, {})
        self.hidden: dict[str, float] = {str(k): float(v) for k, v in raw.items() if isinstance(v, (int, float)) and not isinstance(v, bool)}
        self.message = ""
        self._lock = threading.Lock()

    def _levels(self) -> list[dict[str, Any]]:
        try:
            return list(self.app._levels_state(self.app._snapshot_cfg()))
        except Exception:
            return []

    def _hidden_now(self) -> set[str]:
        since = time.time() - HIDE_DAYS * 86400
        with self._lock:
            return {k for k, at in self.hidden.items() if at > since}

    def _current(self) -> str:
        return str(getattr(self.app, "_active_level_key", "") or "") if self.app._in_level_now() else ""

    def next_hide(self, key: Any) -> dict[str, Any]:
        if isinstance(key, str) and any(lv["key"] == key for lv in self._levels()):
            with self._lock:
                self.hidden[key] = time.time()
                # (Ones hidden more than HIDE_DAYS ago are back anyway: not kept in the file for good.)
                since = time.time() - HIDE_DAYS * 86400
                self.hidden = {k: at for k, at in self.hidden.items() if at > since}
                save_json(self.path, self.hidden)
        self.message = ""
        return self.state()

    def on_event(self, event: str, params: dict[str, Any]) -> None:
        if event == "level_moved":   # (the level got its ID: still hidden if it was)
            with self._lock:
                at = self.hidden.pop(str(params.get("from")), None)
                if at is not None:
                    self.hidden[str(params.get("to"))] = at
                    save_json(self.path, self.hidden)

    def next_show_all(self) -> dict[str, Any]:
        with self._lock:
            self.hidden.clear()
            save_json(self.path, self.hidden)
        self.message = ""
        return self.state()

    def next_random(self) -> dict[str, Any]:
        left = unbeaten(self._levels(), self._hidden_now(), self._current())
        self.message = f"How about {random.choice(left)['name']}?" if left else "No unbeaten levels to pick from."
        return self.state()

    def next_copy(self, key: Any) -> dict[str, Any]:
        lv = next((r for r in self._levels() if r["key"] == key), None)
        if lv and lv.get("level_id"):
            self.message = f"Copied {lv['level_id']}: paste it in Geometry Dash's search." if self.app.copy_text(lv["level_id"]) \
                else "Couldn't copy the level's ID."
        return self.state()

    def state(self) -> dict[str, Any]:
        levels, hidden = self._levels(), self._hidden_now()
        return {"picks": picks(levels, hidden, time.time(), self._current()), "levels": len(levels),
                "hidden": sum(1 for lv in levels if lv["key"] in hidden), "message": self.message}


DEFAULTS: dict[str, Any] = {}


def make(app: Any) -> NextLevel:
    return NextLevel(app)
