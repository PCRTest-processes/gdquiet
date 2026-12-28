"""The Warm-up add-on: a short routine for each level ("62-78%, three times"), ticked off by
itself from the runs GD Quiet already records, before you go for real attempts.

A run counts for a part when it started at or before the part and got to its end. Only this
sitting's runs count: after SITTING_GAP_S without a run on the level (or Start over), the
warm-up starts again. It only watches: nothing is sent to Geometry Dash."""

from __future__ import annotations

import math
import threading
import time
from typing import Any

from addon_kit import cfg, data_file, load_json, save_json

SITTING_GAP_S = 4 * 3600
START_SLACK = 1.0        # as the Practice tab: a run starting this far into a part still counts
COMPLETE = 99.95
MAX_STEPS = 12
MAX_TIMES = 50
SUGGESTED = 3


def clean_step(raw: Any) -> dict[str, Any] | None:
    """{"from", "to", "times"} as real numbers in range, or None."""
    if not isinstance(raw, dict):
        return None
    try:
        a, b, n = float(raw.get("from")), float(raw.get("to")), float(raw.get("times"))   # type: ignore[arg-type]
    except (TypeError, ValueError):
        return None
    if not all(math.isfinite(x) for x in (a, b, n)) or not 0 <= a < b <= 100 or b - a < 1 or not 1 <= n <= MAX_TIMES:
        return None
    return {"from": round(a, 1), "to": round(b, 1), "times": int(n)}


def sitting(runs: list[list[float]], now: float, reset: float = 0.0) -> list[list[float]]:
    """The runs of this sitting: back from the newest until a gap of SITTING_GAP_S, and only
    those after `reset`. (Runs from old versions have no time: they're not from now.)"""
    out: list[list[float]] = []
    later = now
    for run in reversed(runs):
        if len(run) < 3 or run[2] <= reset or later - run[2] > SITTING_GAP_S:
            break
        out.append(run)
        later = run[2]
    return out[::-1]


def passes(runs: list[list[float]], a: float, b: float) -> int:
    end = min(b, COMPLETE)
    return sum(1 for r in runs if r[0] <= a + START_SLACK and r[1] >= end)


def label(step: dict[str, Any]) -> str:
    return f"{step['from']:g}-{step['to']:g}%"


def tell(app: Any, text: str, *args: Any, **how: Any) -> None:
    """To whoever plays: GD Quiet's own message window, in your language. (Before 8.8.5 there was only the
    OBS overlay for that.)"""
    if hasattr(app, "tell_player"):
        app.tell_player(text, *args, **how)
        return
    for i, arg in enumerate(args):
        text = text.replace("{" + str(i) + "}", str(arg))
    app._raise_alert(text)


class Warmup:
    PAGE_METHODS = ("state", "warmup_add", "warmup_remove", "warmup_suggest", "warmup_reset")

    def __init__(self, app: Any) -> None:
        self.app = app
        self.path = data_file(app, "warmup")
        raw = load_json(self.path, {})
        steps = raw.get("steps") if isinstance(raw.get("steps"), dict) else {}
        resets = raw.get("resets") if isinstance(raw.get("resets"), dict) else {}
        self.steps: dict[str, list[dict[str, Any]]] = {}
        for key, rows in steps.items():
            good = [s for s in map(clean_step, rows if isinstance(rows, list) else []) if s][:MAX_STEPS]
            if good:
                self.steps[str(key)] = good
        self.resets = {str(k): float(v) for k, v in resets.items() if isinstance(v, (int, float)) and not isinstance(v, bool)}
        self.message = ""
        self._done: dict[str, int] = {}     # steps done when last looked at, per level (to say new ones once)
        self._lock = threading.RLock()

    def _save(self) -> None:
        save_json(self.path, {"steps": self.steps, "resets": self.resets})

    def _current(self) -> str:
        return str(getattr(self.app, "_active_level_key", "") or "")

    def _levels(self) -> list[dict[str, Any]]:
        try:
            return [{"key": lv["key"], "name": lv["name"]} for lv in self.app._levels_state(self.app._snapshot_cfg())]
        except Exception:
            return []

    def progress(self, key: str) -> list[dict[str, Any]]:
        with self._lock:
            steps = [dict(s) for s in self.steps.get(key, [])]
            reset = self.resets.get(key, 0.0)
        if not steps:
            return []
        runs = sitting(self.app.run_stats.runs_of(key), time.time(), reset)
        for s in steps:
            s["passed"] = min(s["times"], passes(runs, s["from"], s["to"]))
            s["done"] = s["passed"] >= s["times"]
        return steps

    def on_event(self, event: str, params: dict[str, Any]) -> None:
        if event == "level_moved":   # (the level got its ID: its warm-up goes with it)
            with self._lock:
                for kept in (self.steps, self.resets, self._done):
                    if params.get("from") in kept:
                        kept.setdefault(str(params.get("to")), kept[params["from"]])
                        del kept[params["from"]]
                self._save()
            return
        if event not in ("level_starts", "died", "level_complete"):
            return
        key = self._current()
        if key not in self.steps:
            return
        steps = self.progress(key)
        done = sum(1 for s in steps if s["done"])
        before = self._done.get(key)
        self._done[key] = done
        if event == "level_starts" or before is None or done <= before or not cfg(self.app, "wrm_alerts")["wrm_alerts"]:
            return
        left = [s for s in steps if not s["done"]]
        if left:
            nxt = left[0]
            tell(self.app, "Warm-up: {0} of {1} done. Next: {2}, {3} more", done, len(steps), label(nxt), nxt["times"] - nxt["passed"],
                 kind="warmup", quick=True)
        else:
            tell(self.app, "Warm-up done: you're ready for real attempts!", kind="warmup", quick=True)

    def _changed(self, key: str) -> None:
        """Steps were edited: what's done now isn't news at the next run."""
        self._save()
        self._done[key] = sum(1 for s in self.progress(key) if s["done"])

    def warmup_add(self, key: Any, a: Any, b: Any, times: Any) -> dict[str, Any]:
        k = str(key or "")[:200]
        step = clean_step({"from": a, "to": b, "times": times})
        self.message = ""
        with self._lock:
            if not k:
                self.message = "Pick a level first."
            elif step is None:
                self.message = f"Use a part from 0 to 100% (at least 1% long), 1 to {MAX_TIMES} times."
            elif len(self.steps.get(k, [])) >= MAX_STEPS:
                self.message = f"A warm-up can have up to {MAX_STEPS} parts."
            else:
                self.steps.setdefault(k, []).append(step)
                self._changed(k)
        return self.state(k)

    def warmup_remove(self, key: Any, index: Any) -> dict[str, Any]:
        k = str(key or "")
        self.message = ""
        with self._lock:
            rows = self.steps.get(k, [])
            if isinstance(index, int) and not isinstance(index, bool) and 0 <= index < len(rows):
                rows.pop(index)
                if not rows:
                    self.steps.pop(k, None)
                self._changed(k)
        return self.state(k)

    def warmup_suggest(self, key: Any) -> dict[str, Any]:
        """The parts you get past least often (with enough tries to tell), three times each."""
        k = str(key or "")[:200]
        self.message = ""
        summary = self.app.run_stats.summary(k) if k else None
        weak = [s for s in (summary or {}).get("sections") or [] if s.get("rate") is not None and s["rate"] < 0.95 and s["tries"] >= 5]
        weak = sorted(sorted(weak, key=lambda s: s["rate"])[:SUGGESTED], key=lambda s: s["from"])
        with self._lock:
            have = {(s["from"], s["to"]) for s in self.steps.get(k, [])}
            new = [{"from": float(s["from"]), "to": float(s["to"]), "times": 3} for s in weak if (s["from"], s["to"]) not in have]
            new = new[:max(0, MAX_STEPS - len(have))]
            if new:
                self.steps.setdefault(k, []).extend(new)
                self._changed(k)
            else:
                self.message = "Nothing to suggest: GD Quiet needs more runs on this level, or its hard parts are already here."
        return self.state(k)

    def warmup_reset(self, key: Any) -> dict[str, Any]:
        k = str(key or "")
        self.message = ""
        with self._lock:
            if k in self.steps:
                self.resets[k] = time.time()
                self._changed(k)
        return self.state(k)

    def state(self, key: Any = "") -> dict[str, Any]:
        levels = self._levels()
        k = str(key or "") or self._current() or (levels[0]["key"] if levels else "")
        return {"level": k, "current": self._current(), "levels": levels, "steps": self.progress(k), "message": self.message}


DEFAULTS: dict[str, Any] = {"wrm_alerts": True}


def make(app: Any) -> Warmup:
    return Warmup(app)
