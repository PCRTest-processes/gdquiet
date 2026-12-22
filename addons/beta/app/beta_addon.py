"""The GD Quiet beta add-on (see the app's addons.py): every beta feature, each off until it's
turned on on its tab.

  Headphones tab   hp_addon.py (and hp_link, hp_manager, hp_protocols)
  Beta lab tab     lab_lights.py   lights that react to your run
                   lab_sound.py    the focus sound while muted, and spoken callouts
                   lab_mic.py      muting your microphone too
                   lab_twitch.py   Twitch chat commands
                   lab_voice.py    voice commands
                   lab_mini.py     the mini window
                   lab_reel.py     best-runs reels
                   lab_levelinfo.py  level details on the Levels tab

This module is what plugs into GD Quiet: the settings they add, and Beta (made by make(app)),
which hands each hook to the parts that use it."""

from __future__ import annotations

import threading
from pathlib import Path
from typing import Any

import hp_addon
from diagnostics import log
from lab_common import Worker
from lab_levelinfo import LevelInfo
from lab_lights import Lights
from lab_mic import Mic
from lab_mini import Mini
from lab_reel import Reel
from lab_sound import SOUNDS, Callouts, Focus
from lab_twitch import TOKENS_KEY, Twitch
from lab_voice import Voice

DEFAULTS: dict[str, Any] = {
    **hp_addon.DEFAULTS,
    # Lights
    "lab_lights_on": False,
    "lab_lights_devices": [],          # [{"kind", "host", "name", "key"}] (key: the pairing key Hue or Nanoleaf gave)
    "lab_lights_mute_color": "#e0302b",
    "lab_lights_best_color": "#ffc400",
    "lab_lights_deaths": True,
    "lab_lights_brightness": 80,
    # Focus sound
    "lab_focus_on": False,
    "lab_focus_sound": "brown",
    "lab_focus_volume": 35,
    # Microphone
    "lab_mic_on": False,
    # Twitch
    "lab_twitch_on": False,
    TOKENS_KEY: "",
    "lab_twitch_login": "",
    "lab_twitch_commands": True,
    "lab_twitch_say_mute": False,
    # Spoken callouts
    "lab_callouts_on": False,
    "lab_callouts_best": True,
    "lab_callouts_goal": True,
    "lab_callouts_complete": True,
    # Voice commands
    "lab_voice_on": False,
    # Mini window
    "lab_mini_on": False,
    "lab_mini_top": True,
    "lab_mini_through": False,
    # Level details
    "lab_levelinfo_on": False,
}
CHOICES = {**hp_addon.CHOICES, "lab_focus_sound": SOUNDS}
PROFILE_KEYS = hp_addon.PROFILE_KEYS + ("lab_lights_on", "lab_focus_on", "lab_mic_on", "lab_callouts_on", "lab_mini_on")
PAGE_NEVER_SETS = hp_addon.PAGE_NEVER_SETS + ("lab_lights_devices", TOKENS_KEY, "lab_twitch_login")
THIS_PC_KEYS = ("hp_device_id", "hp_device_name", "lab_lights_devices", TOKENS_KEY, "lab_twitch_login")
RULE_ACTIONS = hp_addon.RULE_ACTIONS
RULE_CHOICES = hp_addon.RULE_CHOICES
SYNC_EVERY_S = 2.0   # how often Twitch chat, voice commands and the mini window follow their settings


def make(app: Any) -> "Beta":
    return Beta(app)


def _page_file() -> Path:
    import addons

    for entry in addons.loaded:
        if entry["id"] == "beta":
            return Path(entry["ui"]) / "mini.html"
    return Path(__file__).resolve().parent.parent / "ui" / "mini.html"


class Beta:
    def __init__(self, app: Any) -> None:
        self.app = app
        self.worker = Worker("GDQuiet-BetaLab")
        self.headphones = hp_addon.make(app)
        self.lights = Lights(app, self.worker)
        self.focus = Focus(app, self.worker)
        self.mic = Mic(app, self.worker)
        self.twitch = Twitch(app)
        self.callouts = Callouts(app)
        self.voice = Voice(app)
        self.mini = Mini(app, _page_file())
        self.reel = Reel(app)
        self.levelinfo = LevelInfo(app)
        self.parts = [self.headphones, self.lights, self.focus, self.mic, self.twitch, self.callouts, self.voice,
                      self.mini, self.reel, self.levelinfo]
        self._closed = threading.Event()
        threading.Thread(target=self._keep_in_sync, daemon=True, name="GDQuiet-BetaSync").start()
        self.PAGE_METHODS = ("lab_state",) + tuple(m for p in self.parts for m in getattr(p, "PAGE_METHODS", ()))

    def __getattr__(self, name: str) -> Any:
        # (A page method: from the part that has it. Only names in PAGE_METHODS are ever asked.)
        for part in self.__dict__.get("parts", []):
            if name in getattr(part, "PAGE_METHODS", ()):
                return getattr(part, name)
        raise AttributeError(name)

    # ---- the Beta lab tab ----

    def lab_state(self) -> dict[str, Any]:
        self.sync()
        return {"lights": self.lights.state(), "twitch": self.twitch.state(), "voice": self.voice.state(),
                "mini": self.mini.state(), "reel": self.reel.reel_list(), "mic": {"message": self.mic.message},
                "focus": {"playing": self.focus.playing}}

    def _keep_in_sync(self) -> None:
        while not self._closed.wait(SYNC_EVERY_S):
            self.sync()

    def sync(self) -> None:
        """Start or stop what runs on its own (Twitch chat, voice commands, the mini window) as
        its settings say (each part only acts when something changed)."""
        if self._closed.is_set():
            return
        for part in (self.twitch, self.voice, self.mini):
            try:
                part.sync()
            except Exception:
                log().exception("Beta lab: %s couldn't start or stop", type(part).__name__)

    # ---- hooks (app/addons.py) ----

    def on_mute(self, muted: bool) -> None:
        for part in self.parts:
            hook = getattr(part, "on_mute", None)
            if callable(hook):
                try:
                    hook(muted)
                except Exception:
                    log().exception("Beta lab: %s on_mute failed", type(part).__name__)

    def on_event(self, event: str, params: dict[str, Any]) -> None:
        for part in self.parts:
            hook = getattr(part, "on_event", None)
            if callable(hook):
                try:
                    hook(event, params)
                except Exception:
                    log().exception("Beta lab: %s on_event failed", type(part).__name__)

    def rule_action(self, kind: str, action: dict[str, Any], values: dict[str, Any]) -> str | None:
        return self.headphones.rule_action(kind, action, values)

    def close(self) -> None:
        self._closed.set()
        for part in self.parts:
            hook = getattr(part, "close", None)
            if callable(hook):
                try:
                    hook()
                except Exception:
                    pass
        self.worker.stop()
