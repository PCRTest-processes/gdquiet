"""The Headphones add-on (see the app's addons.py): your headphones' noise mode,
switched by GD Quiet when it mutes (noise cancelling for the hard part, ambient sound again
after the run), or by hand, with a 3D model of them on the page (app-hp3d.js).

The headphones' messages are in hp_protocols.py, the Bluetooth connection in hp_link.py,
and the connection's state in hp_manager.py. This module is what plugs into GD Quiet: the
settings it adds, its rule action, and Headphones (made by make(app))."""

from __future__ import annotations

import threading
import time
from typing import Any

from diagnostics import log
from hp_manager import DEMO_MODELS, HeadphonesManager
from hp_protocols import MODES

HP_ON_MUTE = ("anc", "ambient", "off", "none")
HP_AFTER = ("previous", "ambient", "anc", "off", "none")
NOISE_MODES = ("anc", "ambient", "wind", "off")
DEVICES_FRESH_S = 30.0

# ---- what it adds to GD Quiet (addons.prepare) ----

# The pair to stay connected to, and what GD Quiet switches them to when it mutes ("anc",
# "ambient", "off" or "none") and after ("previous" or a mode).
DEFAULTS: dict[str, Any] = {
    "hp_device_id": "",
    "hp_device_name": "",
    "hp_on_mute": "anc",
    "hp_after": "previous",
    "hp_colors": {},               # the color picked for each 3D model
}
CHOICES = {"hp_on_mute": HP_ON_MUTE, "hp_after": HP_AFTER}
PROFILE_KEYS = ("hp_on_mute", "hp_after")
PAGE_NEVER_SETS = ("hp_device_id", "hp_device_name", "hp_colors")
THIS_PC_KEYS = ("hp_device_id", "hp_device_name")
RULE_ACTIONS = {"headphones": ("Set my headphones' noise mode (Headphones tab)", [("mode", "choice", "mode")])}
RULE_CHOICES = {"headphones": {"mode": [("anc", "Noise cancelling"), ("ambient", "Ambient sound"),
                                        ("wind", "Wind noise reduction"), ("off", "Off")]}}


def make(app: Any) -> "Headphones":
    return Headphones(app)


class Headphones:
    """The Headphones tab's part of GD Quiet."""

    PAGE_METHODS = ("get_headphones", "headphones_scan", "headphones_connect", "headphones_disconnect",
                    "headphones_set_mode", "headphones_demo", "headphones_action", "set_headphones_color")

    def __init__(self, app: Any) -> None:
        self.app = app
        self.headphones = HeadphonesManager(list_devices=self._list)
        self._devices: list[dict[str, Any]] = []
        self._devices_at = 0.0
        self._before_mute = ""      # the mode before GD Quiet switched it (to go back to)
        self._switched = False
        with app.cfg_lock:
            device_id = str(app.cfg.get("hp_device_id") or "")
            name = str(app.cfg.get("hp_device_name") or "")
        if device_id:
            # Reconnect to the pair you used last, in the background.
            threading.Thread(target=lambda: self._reconnect(device_id, name), daemon=True,
                             name="headphones start").start()

    def _list(self) -> list[dict[str, Any]]:
        from hp_link import paired_devices

        return paired_devices()

    def _reconnect(self, device_id: str, name: str) -> None:
        time.sleep(3.0)   # (after the window is up)
        uuids = next((d.get("uuids", []) for d in self._list() if d.get("id") == device_id), [])
        self.headphones.connect(device_id, name, uuids)

    def _cfg(self, *keys: str) -> dict[str, Any]:
        with self.app.cfg_lock:
            return {k: self.app.cfg.get(k) for k in keys}

    def _set(self, **values: Any) -> None:
        with self.app.cfg_lock:
            self.app.cfg.update(values)
        self.app._save_cfg()

    # ---- the page (addon_call) ----

    def get_headphones(self) -> dict[str, Any]:
        cfg = self._cfg("hp_device_id", "hp_on_mute", "hp_after", "hp_colors")
        self.headphones.tick()
        return {
            **self.headphones.snapshot(),
            "devices": list(self._devices),
            "scanned": self._devices_at > 0,
            "on_mute": cfg["hp_on_mute"] if cfg["hp_on_mute"] in HP_ON_MUTE else "anc",
            "after": cfg["hp_after"] if cfg["hp_after"] in HP_AFTER else "previous",
            "colors": dict(cfg["hp_colors"]) if isinstance(cfg["hp_colors"], dict) else {},
            "demo_models": list(DEMO_MODELS),
        }

    def headphones_scan(self) -> dict[str, Any]:
        """Look for paired headphones (a few seconds: Windows asks each paired device)."""
        self._devices = self.headphones.devices()
        self._devices_at = time.monotonic()
        return self.get_headphones()

    def headphones_connect(self, device_id: Any) -> dict[str, Any]:
        device_id = str(device_id or "")
        if time.monotonic() - self._devices_at > DEVICES_FRESH_S:
            self._devices = self.headphones.devices()
            self._devices_at = time.monotonic()
        row = next((d for d in self._devices if d["id"] == device_id), None)
        if row is None:
            return {**self.get_headphones(), "error": "Those headphones aren't paired with this PC any more."}
        raw = next((d for d in self._list() if d.get("id") == device_id), {})
        if self.headphones.connect(device_id, row["name"], raw.get("uuids") or []):
            self._set(hp_device_id=device_id, hp_device_name=row["name"])
            log().info("Headphones: connecting to %s", row["name"])
        return self.get_headphones()

    def headphones_disconnect(self) -> dict[str, Any]:
        self.headphones.disconnect()
        self._set(hp_device_id="", hp_device_name="")
        return self.get_headphones()

    def headphones_set_mode(self, mode: Any, level: Any = None, voice: Any = None) -> dict[str, Any]:
        lvl = None
        if isinstance(level, (int, float)) and not isinstance(level, bool):
            lvl = int(max(0, min(20, level)))
        self.headphones.set_mode(str(mode or ""), lvl, voice if isinstance(voice, bool) else None)
        return self.get_headphones()

    def headphones_demo(self, model: Any) -> dict[str, Any]:
        self.headphones.demo(str(model or ""))
        return self.get_headphones()

    def headphones_action(self, action: Any) -> dict[str, Any]:
        """A button pressed on the 3D model. The noise button (or the left earbud) steps
        through the modes like the real one does; the others only show things on the page."""
        snap = self.headphones.snapshot()
        if action in ("nc", "tap-left"):
            modes = [m for m in snap["modes"] if m in MODES]
            current = snap["mode"] if snap["mode"] in modes else modes[-1]
            self.headphones.set_mode(modes[(modes.index(current) + 1) % len(modes)])
        return self.get_headphones()

    def set_headphones_color(self, model: Any, color: Any) -> dict[str, Any]:
        if isinstance(model, str) and model in DEMO_MODELS and isinstance(color, str) and color.isalnum() and len(color) <= 20:
            with self.app.cfg_lock:
                colors = dict(self.app.cfg.get("hp_colors") or {}) if isinstance(self.app.cfg.get("hp_colors"), dict) else {}
                colors[model] = color
                self.app.cfg["hp_colors"] = colors
            self.app._save_cfg()
        return self.get_headphones()

    # ---- with GD Quiet: switched when it mutes ----

    def on_mute(self, muted: bool) -> None:
        """GD Quiet just muted (or unmuted): switch the headphones' noise mode as set on the tab.
        Never raises (it's called from the reading thread)."""
        try:
            cfg = self._cfg("hp_on_mute", "hp_after")
            on_mute = str(cfg["hp_on_mute"] or "anc")
            after = str(cfg["hp_after"] or "previous")
            hp = self.headphones
            if hp.status not in ("connected", "demo"):
                return
            if muted and on_mute in MODES:
                current = hp.mode
                if current != on_mute:
                    self._before_mute = current
                    self._switched = hp.set_mode(on_mute)
            elif not muted and self._switched:
                self._switched = False
                back = self._before_mute if after == "previous" else after
                if back in MODES and back != hp.mode:
                    hp.set_mode(back)
        except Exception:
            log().exception("Headphones: couldn't switch the noise mode")

    def tick(self) -> None:
        """Every few seconds, whatever tab is open: a pair that dropped is connected again, and
        a message they never answered doesn't hold up the next one."""
        self.headphones.tick()

    def close(self) -> None:
        """GD Quiet is closing: back to the mode from before it muted."""
        if self._switched:
            self.on_mute(False)
            time.sleep(0.4)   # (the message has to get out before the connection goes)

    # ---- for rules ----

    def rule_action(self, kind: str, action: dict[str, Any], _values: dict[str, Any]) -> str | None:
        if kind != "headphones":
            return None
        mode = str(action.get("mode") or "anc")
        if mode not in MODES:
            return "headphones: Unknown noise mode."
        if self.headphones.status not in ("connected", "demo"):
            return "headphones: No headphones connected (Headphones tab)."
        return "headphones: " + ("Done." if self.headphones.set_mode(mode) else "The headphones didn't take that mode.")
