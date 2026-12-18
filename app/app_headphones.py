"""The Headphones tab (beta): your headphones' noise mode, switched by GD Quiet when it mutes
(noise cancelling for the hard part, ambient sound again after the run), or by hand,
with a 3D model of them on the page (app-hp3d.js).

Methods of GDQuietWebApp (web_ui.py), kept in their own file by feature. The headphones'
messages are in hp_protocols.py, the Bluetooth connection in hp_link.py, and the
connection's state in hp_manager.py."""

from __future__ import annotations

import threading
import time
from typing import Any

from app_helpers import AppPart
from diagnostics import log
from hp_manager import DEMO_MODELS, HeadphonesManager
from hp_protocols import MODES

HP_ON_MUTE = ("anc", "ambient", "off", "none")
HP_AFTER = ("previous", "ambient", "anc", "off", "none")
DEVICES_FRESH_S = 30.0


class HeadphonesMixin(AppPart):
    """The Headphones tab. Part of GDQuietWebApp (web_ui.py)."""

    def _headphones_init(self) -> None:
        """Called once from GDQuietWebApp.__init__."""
        self.headphones = HeadphonesManager(list_devices=self._headphones_list)
        self._hp_devices: list[dict[str, Any]] = []
        self._hp_devices_at = 0.0
        self._hp_before_mute = ""      # the mode before GD Quiet switched it (to go back to)
        self._hp_switched = False
        with self.cfg_lock:
            device_id = str(self.cfg.get("hp_device_id") or "")
            name = str(self.cfg.get("hp_device_name") or "")
        if device_id:
            # Reconnect to the pair you used last, in the background.
            threading.Thread(target=lambda: self._headphones_reconnect(device_id, name), daemon=True,
                             name="headphones start").start()

    def _headphones_list(self) -> list[dict[str, Any]]:
        from hp_link import paired_devices

        return paired_devices()

    def _headphones_reconnect(self, device_id: str, name: str) -> None:
        time.sleep(3.0)   # (after the window is up)
        uuids = next((d.get("uuids", []) for d in self._headphones_list() if d.get("id") == device_id), [])
        self.headphones.connect(device_id, name, uuids)

    # ---- the page ----

    def get_headphones(self) -> dict[str, Any]:
        with self.cfg_lock:
            cfg = {k: self.cfg.get(k) for k in ("hp_device_id", "hp_on_mute", "hp_after", "hp_colors")}
        self.headphones.tick()
        return {
            **self.headphones.snapshot(),
            "devices": list(self._hp_devices),
            "scanned": self._hp_devices_at > 0,
            "on_mute": cfg["hp_on_mute"] if cfg["hp_on_mute"] in HP_ON_MUTE else "anc",
            "after": cfg["hp_after"] if cfg["hp_after"] in HP_AFTER else "previous",
            "colors": dict(cfg["hp_colors"]) if isinstance(cfg["hp_colors"], dict) else {},
            "demo_models": list(DEMO_MODELS),
        }

    def headphones_scan(self) -> dict[str, Any]:
        """Look for paired headphones (a few seconds: Windows asks each paired device)."""
        self._hp_devices = self.headphones.devices()
        self._hp_devices_at = time.monotonic()
        return self.get_headphones()

    def headphones_connect(self, device_id: str) -> dict[str, Any]:
        if time.monotonic() - self._hp_devices_at > DEVICES_FRESH_S:
            self._hp_devices = self.headphones.devices()
            self._hp_devices_at = time.monotonic()
        row = next((d for d in self._hp_devices if d["id"] == device_id), None)
        if row is None:
            return {**self.get_headphones(), "error": "Those headphones aren't paired with this PC any more."}
        raw = next((d for d in self._headphones_list() if d.get("id") == device_id), {})
        if self.headphones.connect(device_id, row["name"], raw.get("uuids") or []):
            with self.cfg_lock:
                self.cfg["hp_device_id"] = device_id
                self.cfg["hp_device_name"] = row["name"]
            self._save_cfg()
            log().info("Headphones: connecting to %s", row["name"])
        return self.get_headphones()

    def headphones_disconnect(self) -> dict[str, Any]:
        self.headphones.disconnect()
        with self.cfg_lock:
            self.cfg["hp_device_id"] = ""
            self.cfg["hp_device_name"] = ""
        self._save_cfg()
        return self.get_headphones()

    def headphones_set_mode(self, mode: str, level: Any = None, voice: Any = None) -> dict[str, Any]:
        lvl = None
        if isinstance(level, (int, float)) and not isinstance(level, bool):
            lvl = int(max(0, min(20, level)))
        self.headphones.set_mode(str(mode), lvl, voice if isinstance(voice, bool) else None)
        return self.get_headphones()

    def headphones_demo(self, model: str) -> dict[str, Any]:
        self.headphones.demo(str(model or ""))
        return self.get_headphones()

    def headphones_action(self, action: str) -> dict[str, Any]:
        """A button pressed on the 3D model. The noise button (or the left earbud) steps
        through the modes like the real one does; the others only show things on the page."""
        snap = self.headphones.snapshot()
        if action in ("nc", "tap-left"):
            modes = [m for m in snap["modes"] if m in MODES]
            current = snap["mode"] if snap["mode"] in modes else modes[-1]
            self.headphones.set_mode(modes[(modes.index(current) + 1) % len(modes)])
        return self.get_headphones()

    def set_headphones_color(self, model: str, color: str) -> dict[str, Any]:
        if isinstance(model, str) and model in DEMO_MODELS and isinstance(color, str) and color.isalnum() and len(color) <= 20:
            with self.cfg_lock:
                colors = dict(self.cfg.get("hp_colors") or {}) if isinstance(self.cfg.get("hp_colors"), dict) else {}
                colors[model] = color
                self.cfg["hp_colors"] = colors
            self._save_cfg()
        return self.get_headphones()

    # ---- with GD Quiet: switched when it mutes ----

    def _headphones_on_mute(self, muted: bool) -> None:
        """GD Quiet just muted (or unmuted): switch the headphones' noise mode as set on the tab.
        Never raises (it's called from the reading thread)."""
        try:
            with self.cfg_lock:
                on_mute = str(self.cfg.get("hp_on_mute") or "anc")
                after = str(self.cfg.get("hp_after") or "previous")
            hp = self.headphones
            if hp.status not in ("connected", "demo"):
                return
            if muted and on_mute in MODES:
                current = hp.mode
                if current != on_mute:
                    self._hp_before_mute = current
                    self._hp_switched = hp.set_mode(on_mute)
            elif not muted and self._hp_switched:
                self._hp_switched = False
                back = self._hp_before_mute if after == "previous" else after
                if back in MODES and back != hp.mode:
                    hp.set_mode(back)
        except Exception:
            log().exception("Headphones: couldn't switch the noise mode")

    # ---- for rules ----

    def _headphones_rule(self, mode: str) -> str:
        if mode not in MODES:
            return "Unknown noise mode."
        if self.headphones.status not in ("connected", "demo"):
            return "No headphones connected (Headphones tab)."
        return "Done." if self.headphones.set_mode(mode) else "The headphones didn't take that mode."
