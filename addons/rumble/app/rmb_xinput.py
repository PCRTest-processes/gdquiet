"""The Controller rumble add-on: a short buzz on your controller for a new best, a longer one
for beating a level (and, if you like, a tiny one when you die). Xbox controllers, and others
Windows treats as one (XInput). It only makes the controller vibrate: it never reads or
changes your inputs to the game."""

from __future__ import annotations

import ctypes
import time
from ctypes import wintypes
from typing import Any

from addon_kit import Worker, cfg

PATTERNS = {"best": [(1.0, 0.25)], "complete": [(1.0, 0.35), (0.0, 0.12), (1.0, 0.35), (0.0, 0.12), (1.0, 0.6)],
            "died": [(0.35, 0.08)], "test": [(1.0, 0.3)]}


class XINPUT_VIBRATION(ctypes.Structure):
    _fields_ = [("wLeftMotorSpeed", wintypes.WORD), ("wRightMotorSpeed", wintypes.WORD)]


class XINPUT_STATE(ctypes.Structure):
    _fields_ = [("dwPacketNumber", wintypes.DWORD), ("buttons", ctypes.c_byte * 12)]


def _xinput() -> Any:
    for name in ("xinput1_4", "xinput1_3", "xinput9_1_0"):
        try:
            return getattr(ctypes.windll, name)
        except OSError:
            continue
    return None


def connected(lib: Any = None) -> list[int]:
    """The controller slots (0-3) with a controller in them."""
    lib = lib or _xinput()
    if lib is None:
        return []
    out = []
    for i in range(4):
        st = XINPUT_STATE()
        if lib.XInputGetState(i, ctypes.byref(st)) == 0:
            out.append(i)
    return out


class Rumble:
    PAGE_METHODS = ("state", "rumble_test")

    def __init__(self, app: Any, worker: Worker) -> None:
        self.app = app
        self.worker = worker
        self.lib = _xinput()

    def _set(self, pads: list[int], level: float) -> None:
        if self.lib is None:
            return
        speed = int(max(0, min(65535, level * 65535)))
        for i in pads:
            v = XINPUT_VIBRATION(speed, speed)
            self.lib.XInputSetState(i, ctypes.byref(v))

    def play(self, pattern: str) -> None:
        strength = int(max(10, min(100, int(cfg(self.app, "rmb_strength")["rmb_strength"] or 70)))) / 100
        pads = connected(self.lib)
        if not pads:
            return
        try:
            for level, seconds in PATTERNS.get(pattern, []):
                self._set(pads, level * strength)
                time.sleep(seconds)
        finally:
            self._set(pads, 0.0)

    def on_event(self, event: str, params: dict[str, Any]) -> None:
        c = cfg(self.app, "rmb_on", "rmb_best", "rmb_complete", "rmb_died")
        if not c["rmb_on"]:
            return
        full = params.get("full") is not False   # (beaten from 0%, not from a start position)
        which = {"new_best": "best" if c["rmb_best"] else "", "level_complete": "complete" if c["rmb_complete"] and full else "",
                 "died": "died" if c["rmb_died"] else ""}.get(event, "")
        if which:
            self.worker.put(lambda: self.play(which))

    def rumble_test(self) -> dict[str, Any]:
        self.worker.put(lambda: self.play("test"))
        return self.state()

    def state(self) -> dict[str, Any]:
        return {"available": self.lib is not None, "controllers": len(connected(self.lib))}

    def close(self) -> None:
        self.worker.stop()


DEFAULTS: dict[str, Any] = {"rmb_on": False, "rmb_best": True, "rmb_complete": True, "rmb_died": False, "rmb_strength": 70}
PROFILE_KEYS = ("rmb_on",)


def make(app: Any) -> Rumble:
    return Rumble(app, Worker("GDQuiet-Rumble"))
