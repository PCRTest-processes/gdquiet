"""The Spoken callouts add-on: Windows' own voice (SAPI) says "New best, 87 percent" once the
run is over (never during it), "You beat Bloodbath!", or that a goal is reached."""

from __future__ import annotations

import os
import threading
from typing import Any

from addon_kit import Worker, cfg


def say_percent(pct: Any) -> str:
    try:
        value = float(pct)
    except (TypeError, ValueError):
        return ""
    return f"{value:.2f}".rstrip("0").rstrip(".")


class Callouts:
    PAGE_METHODS = ("state", "callouts_test")

    def __init__(self, app: Any) -> None:
        self.app = app
        self.waiting: list[str] = []      # said once the run is over
        self._lock = threading.Lock()
        self.voice = Worker("GDQuiet-Callouts")
        self.spoken: list[str] = []       # (the tests: what was said)

    def _on(self, what: str) -> bool:
        c = cfg(self.app, "lab_callouts_on", f"lab_callouts_{what}")
        return bool(c["lab_callouts_on"]) and bool(c[f"lab_callouts_{what}"])

    def on_event(self, event: str, params: dict[str, Any]) -> None:
        if event == "new_best" and self._on("best"):
            pct = say_percent(params.get("percent"))
            with self._lock:
                self.waiting = [w for w in self.waiting if not w.startswith("New best")] + [f"New best, {pct} percent" if pct else "New best"]
        elif event == "goal_reached" and self._on("goal"):
            with self._lock:
                self.waiting.append("Goal reached")
        elif event == "level_complete" and params.get("full") is not False and self._on("complete"):
            with self._lock:   # (a goal reached by beating it is still said; "New best, 100 percent" isn't)
                said, self.waiting = [w for w in self.waiting if not w.startswith("New best")], []
            name = str(self.app._active_level_name or "").split(" (")[0]
            self.say(f"You beat {name}!" if name else "You beat it!")
            for text in said:
                self.say(text)
        elif event in ("died", "level_ends", "attempt_starts"):
            with self._lock:
                said, self.waiting = self.waiting, []
            for text in said:
                self.say(text)

    def state(self) -> dict[str, Any]:
        return {}

    def callouts_test(self) -> dict[str, Any]:
        self.say("New best, 87 percent")
        return {"ok": True}

    def say(self, text: str) -> None:
        self.spoken.append(text)
        if os.environ.get("GDQUIET_NO_SOUNDS"):
            return
        self.voice.put(lambda: self._speak(text))

    @staticmethod
    def _speak(text: str) -> None:
        import comtypes
        import comtypes.client

        comtypes.CoInitialize()
        try:
            voice = comtypes.client.CreateObject("SAPI.SpVoice")
            voice.Speak(text, 0)
        finally:
            comtypes.CoUninitialize()

    def close(self) -> None:
        self.voice.stop()


DEFAULTS: dict[str, Any] = {"lab_callouts_on": False, "lab_callouts_best": True, "lab_callouts_goal": True,
                            "lab_callouts_complete": True}
PROFILE_KEYS = ("lab_callouts_on",)


def make(app: Any) -> Callouts:
    return Callouts(app)
