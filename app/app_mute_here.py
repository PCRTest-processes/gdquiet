"""GD Quiet: the "Mute from here" hotkey (Overview).

Pressed while playing, it sets the level you're playing to mute from the % you're at
(rounded down), giving it its own % and switching it on, without leaving the game.
With no level detected it sets the overall % instead (when that's used).
"""

from __future__ import annotations

import math
from typing import Any

from app_helpers import AppPart, hotkey_problem
from diagnostics import log
from discord_hotkey import GlobalHotkeyWatcher


def _same_keys(a: Any, b: Any) -> bool:
    if not (isinstance(a, dict) and isinstance(b, dict)):
        return False
    mods = lambda s: sorted(str(m).lower() for m in s.get("modifiers") or [])  # noqa: E731
    return a.get("vk") == b.get("vk") and mods(a) == mods(b)


class MuteHereMixin(AppPart):
    _mute_here_watcher: GlobalHotkeyWatcher | None = None
    _mute_here_status = "Inactive"

    def _apply_mute_here_hotkey(self) -> None:
        with self.cfg_lock:
            hk = self.cfg.get("mute_here_hotkey")
        if self._mute_here_watcher is None:
            if not isinstance(hk, dict):
                self._mute_here_status = "Inactive"
                return
            self._mute_here_watcher = GlobalHotkeyWatcher(on_trigger=self._on_mute_here_hotkey)
        _ok, status = self._mute_here_watcher.set_hotkey(hk if isinstance(hk, dict) else None)
        self._mute_here_status = status if isinstance(hk, dict) else "Inactive"

    def _stop_mute_here_hotkey(self) -> None:
        if self._mute_here_watcher is not None:
            try:
                self._mute_here_watcher.stop()
            except Exception:
                pass

    def set_mute_here_hotkey(self, spec: Any) -> dict[str, Any]:
        problem = hotkey_problem(spec, "watch")
        if not problem:
            with self.cfg_lock:
                others = (("watching", self.cfg.get("watch_toggle_hotkey")), ("Discord", self.cfg.get("deafen_hotkey")))
            used = next((name for name, hk in others if _same_keys(spec, hk)), "")
            if used:
                problem = f"That's already your {used} hotkey. Pick another key."
        if problem or not isinstance(spec, dict):
            self._footer_message = problem or "That key can't be used."
            return self.get_state()
        with self.cfg_lock:
            self.cfg["mute_here_hotkey"] = spec
        self._save_cfg()
        self._apply_mute_here_hotkey()
        log().info("Mute from here hotkey set: %s", spec.get("label"))
        return self.get_state()

    def clear_mute_here_hotkey(self) -> dict[str, Any]:
        with self.cfg_lock:
            self.cfg["mute_here_hotkey"] = None
        self._save_cfg()
        self._apply_mute_here_hotkey()
        return self.get_state()

    def _on_mute_here_hotkey(self) -> None:
        if not self._closing:
            self.mute_from_here()

    def mute_from_here(self) -> str:
        """Set the level being played to mute from the % you're at. Returns what it said."""
        with self.reading_lock:
            reading = self._latest_reading
        pct = getattr(reading, "percent", None) if reading is not None else None
        # Only while you're in a level: in the menus the last level and its last % are
        # still known, and pressing it there would change that level.
        if pct is None or not math.isfinite(float(pct)) or not self._in_level_now():
            message = "Mute from here: press it while you're playing a level."
            self._announce(message)
            return message
        value = float(max(0, min(99, math.floor(float(pct)))))
        with self.cfg_lock:
            if self._active_level_key:
                problem = self._set_active_level_pct(value)
                name = self._active_level_name
            elif self._own_level_pct_only():
                problem = "Mute from here: no level detected, and each level has its own %."
                name = ""
            else:
                self.cfg["mute_at_percent"] = value
                problem = ""
                name = ""
        if problem:
            self._announce(problem)
            return problem
        self._save_cfg()
        message = f"{name} now mutes at {value:g}%" if name else f"Now muting at {value:g}%"
        self._announce(message)
        log().info("Mute from here: %s", message)
        return message


def mute_here_clash(cfg: dict[str, Any], spec: Any, own: str) -> str:
    """A message if `spec` is already the Mute from here hotkey (for the watching or
    Discord hotkey, `own`), else ""."""
    if own != "mute_here" and _same_keys(spec, cfg.get("mute_here_hotkey")):
        return "That's already your Mute from here hotkey. Pick another key."
    return ""
