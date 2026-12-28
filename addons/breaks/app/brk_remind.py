"""The Breaks add-on: a gentle reminder to stand up, stretch or drink some water after a while
of playing (minutes in Geometry Dash, or a number of attempts). It only comes between
attempts, never in the middle of a run, in GD Quiet's message window."""

from __future__ import annotations

import threading
import time
from typing import Any

from addon_kit import cfg

TICK_S = 2.0
TIPS = ("stretch your hands and wrists", "drink some water", "look away from the screen for a bit", "stand up and move around")

AWAY_S = 300.0     # this long away from the game was a break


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


class Breaks:
    PAGE_METHODS = ("state", "breaks_test", "breaks_reset")

    def __init__(self, app: Any) -> None:
        self.app = app
        self.played_s = 0.0        # time in Geometry Dash since the last break
        self.attempts = 0          # attempts since the last break
        self.due = False           # time for one: said at the end of the next attempt
        self.reminded = 0
        self._last = time.monotonic()
        self._away_s = 0.0         # time since Geometry Dash was last in front
        self._lock = threading.Lock()

    def _settings(self) -> tuple[bool, int, int]:
        c = cfg(self.app, "brk_on", "brk_minutes", "brk_attempts")
        minutes = int(max(0, min(600, int(c["brk_minutes"] or 0))))
        attempts = int(max(0, min(100000, int(c["brk_attempts"] or 0))))
        return bool(c["brk_on"]), minutes, attempts

    def tick(self) -> None:
        now = time.monotonic()
        passed, self._last = now - self._last, now   # (long after the PC slept: that's time away)
        gap = min(10.0, passed)
        on, minutes, attempts = self._settings()
        if not on:
            return
        playing = False
        try:
            playing = bool(self.app._game_in_front())
        except Exception:
            pass
        with self._lock:
            self._away_s = self._away_s + passed if not playing else passed - gap
            if self._away_s >= AWAY_S:
                self.played_s, self.attempts, self.due = 0.0, 0, False
            if playing:
                self.played_s += gap
            if (minutes and self.played_s >= minutes * 60) or (attempts and self.attempts >= attempts):
                self.due = True

    def on_event(self, event: str, params: dict[str, Any]) -> None:
        on, _m, _a = self._settings()
        if not on:
            return
        if event == "attempt_starts":
            with self._lock:
                self.attempts += 1
        elif event in ("died", "level_complete", "level_ends") and self.due:
            self._remind()

    def _remind(self) -> None:
        with self._lock:
            mins = int(self.played_s // 60)
            tip = TIPS[self.reminded % len(TIPS)]
            self.played_s, self.attempts, self.due = 0.0, 0, False
            self.reminded += 1
        if mins >= 2:
            tell(self.app, "Time for a short break: you've played for {0}. Maybe {1}.", said(self.app, "{0} minutes", mins),
                 said(self.app, tip), kind="break")
        else:
            tell(self.app, "Time for a short break. Maybe {0}.", said(self.app, tip), kind="break")

    def breaks_test(self) -> dict[str, Any]:
        tell(self.app, "Time for a short break. Maybe {0}.", said(self.app, TIPS[0]), kind="break")
        return self.state()

    def breaks_reset(self) -> dict[str, Any]:
        with self._lock:
            self.played_s, self.attempts, self.due = 0.0, 0, False
        return self.state()

    def state(self) -> dict[str, Any]:
        with self._lock:
            return {"minutes": int(self.played_s // 60), "attempts": self.attempts, "due": self.due}


DEFAULTS: dict[str, Any] = {"brk_on": False, "brk_minutes": 45, "brk_attempts": 0}
PROFILE_KEYS = ("brk_on",)


def make(app: Any) -> Breaks:
    return Breaks(app)
