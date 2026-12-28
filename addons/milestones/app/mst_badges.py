"""The Milestones add-on: badges for what you've done in Geometry Dash, from the levels GD Quiet
knows (attempts and bests): 1,000 attempts on a level, your first 50%+ run, ten levels beaten...
Each shows how close you are; a new one is announced once, after the run that earned it."""

from __future__ import annotations

import threading
import time
from typing import Any, Callable

from addon_kit import data_file, load_json, save_json

CHECK_GAP_S = 5.0


def _fmt(n: float) -> str:
    return f"{int(n):,}"


# id: (name, what it takes, progress(levels) -> (have, need, about))
def _top(levels: list[dict[str, Any]], key: str) -> dict[str, Any]:
    return max(levels, key=lambda lv: lv.get(key) or 0, default={})


def _unbeaten_top(levels: list[dict[str, Any]]) -> dict[str, Any]:
    return max((lv for lv in levels if (lv.get("best") or 0) < 100), key=lambda lv: lv.get("best") or 0, default={})


BADGES: list[tuple[str, str, str, Callable[[list[dict[str, Any]]], tuple[float, float, str]]]] = [
    ("first_steps", "First steps", "100 attempts on a level",
     lambda L: (_top(L, "attempts").get("attempts") or 0, 100, _top(L, "attempts").get("name", ""))),
    ("dedicated", "Dedicated", "1,000 attempts on a level",
     lambda L: (_top(L, "attempts").get("attempts") or 0, 1000, _top(L, "attempts").get("name", ""))),
    ("grinder", "Grinder", "10,000 attempts on a level",
     lambda L: (_top(L, "attempts").get("attempts") or 0, 10000, _top(L, "attempts").get("name", ""))),
    ("halfway", "Halfway there", "50% or more on a level",
     lambda L: (_top(L, "best").get("best") or 0, 50, _top(L, "best").get("name", ""))),
    ("so_close", "So close", "90% or more on a level you haven't beaten",
     lambda L: (_unbeaten_top(L).get("best") or 0, 90, _unbeaten_top(L).get("name", ""))),
    ("beaten", "Beaten", "Beat a level",
     lambda L: (sum(1 for lv in L if (lv.get("best") or 0) >= 100), 1, "")),
    ("collector", "Collector", "Beat 10 levels",
     lambda L: (sum(1 for lv in L if (lv.get("best") or 0) >= 100), 10, "")),
    ("marathon", "Marathon", "25,000 attempts in all",
     lambda L: (sum(lv.get("attempts") or 0 for lv in L), 25000, "")),
    ("variety", "Variety", "25 levels in GD Quiet",
     lambda L: (len(L), 25, "")),
]


def badges(levels: list[dict[str, Any]], earned: dict[str, float]) -> list[dict[str, Any]]:
    out = []
    for bid, name, what, progress in BADGES:
        have, need, about = progress(levels)
        done = have >= need or bid in earned
        pct = round(min(100.0, 100.0 * have / need)) if need else 100
        shown = f"{have:g}%" if "%" in what else _fmt(have)
        out.append({"id": bid, "name": name, "what": what, "done": done, "percent": 100 if done else pct,
                    "progress": f"{shown} of {need:g}%" if "%" in what else f"{shown} / {_fmt(need)}",
                    "about": about, "when": earned.get(bid, 0)})
    return out


def tell(app: Any, text: str, *args: Any, **how: Any) -> None:
    """To whoever plays: GD Quiet's own message window, in your language. (Before 8.8.5 there was only the
    OBS overlay for that.)"""
    if hasattr(app, "tell_player"):
        app.tell_player(text, *args, **how)
    else:
        app._raise_alert(said(app, text, *args))


def said(app: Any, text: str, *args: Any) -> str:
    """`text` in your language, where GD Quiet can say it, with {0}, {1}... filled in."""
    if hasattr(app, "in_language"):
        return app.in_language(text, *args)
    for i, arg in enumerate(args):
        text = text.replace("{" + str(i) + "}", str(arg))
    return text


class Milestones:
    PAGE_METHODS = ("state",)

    def __init__(self, app: Any) -> None:
        self.app = app
        self.path = data_file(app, "milestones")
        data = load_json(self.path, {})
        self.earned: dict[str, float] = {k: float(v) for k, v in (data.get("earned") or {}).items() if isinstance(v, (int, float))}
        self.started = bool(data.get("started"))
        self._checked = 0.0
        self._lock = threading.Lock()

    def _levels(self) -> list[dict[str, Any]]:
        try:
            return list(self.app._levels_state(self.app._snapshot_cfg()))
        except Exception:
            return []

    def check(self, announce: bool = True) -> list[str]:
        """Note new badges (said once, in GD Quiet's message window). The first time, the ones already
        done are noted quietly (no flood of old achievements)."""
        with self._lock:
            new = []
            now = time.time()
            for b in badges(self._levels(), self.earned):
                if b["done"] and b["id"] not in self.earned:
                    self.earned[b["id"]] = now
                    what = said(self.app, b["what"])
                    new.append(said(self.app, b["name"]) + (f" ({what}: {b['about']})" if b["about"] else f" ({what})"))
            first = not self.started
            self.started = True
            if new or first:
                save_json(self.path, {"earned": self.earned, "started": True})
        if new and announce and not first:
            tell(self.app, "Milestone: {0}", "; ".join(new))
        return new

    def on_event(self, event: str, params: dict[str, Any]) -> None:
        if event in ("died", "new_best", "level_complete", "level_ends"):
            now = time.monotonic()
            if now - self._checked >= CHECK_GAP_S or event in ("new_best", "level_complete"):
                self._checked = now
                self.check()

    def state(self) -> dict[str, Any]:
        if not self.started:
            self.check(announce=False)
        rows = badges(self._levels(), self.earned)
        return {"badges": rows, "done": sum(1 for b in rows if b["done"]), "total": len(rows)}


DEFAULTS: dict[str, Any] = {}


def make(app: Any) -> Milestones:
    return Milestones(app)
