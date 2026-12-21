"""Watching on and off, the watch and Discord hotkeys, and picking which apps
GD Quiet mutes (and which window it reads)."""

from __future__ import annotations

from typing import Any

from app_helpers import AppPart, hotkey_problem
from app_mute_here import mute_here_clash
from diagnostics import log
from discord_hotkey import send_hotkey


class ControlsMixin(AppPart):
    def toggle_watching(self) -> dict[str, Any]:
        with self.cfg_lock:
            new_state = not bool(self.cfg.get("watch_enabled", True))
            self.cfg["watch_enabled"] = new_state
        self._save_cfg()
        self._watch_auto_on = False
        self._tray_audio_override = None
        if not new_state:
            self._apply_mute_state(False, why="Watching was paused")
        return self.get_state()

    def _on_global_watch_toggle(self) -> None:
        if not self._closing:
            self.toggle_watching()

    def _apply_watch_toggle_hotkey(self) -> None:
        with self.cfg_lock:
            hk = self.cfg.get("watch_toggle_hotkey")
        ok, status = self.global_hotkey.set_hotkey(hk if isinstance(hk, dict) else None)
        if not isinstance(hk, dict):
            self._watch_hotkey_status = "Inactive"
        else:
            self._watch_hotkey_status = status

    def set_watch_hotkey(self, spec: dict[str, Any]) -> dict[str, Any]:
        with self.cfg_lock:
            problem = hotkey_problem(spec, "watch") or mute_here_clash(self.cfg, spec, "watch")
        if problem:
            self._footer_message = problem
            return self.get_state()
        with self.cfg_lock:
            self.cfg["watch_toggle_hotkey"] = spec
        self._save_cfg()
        self._apply_watch_toggle_hotkey()
        return self.get_state()

    def clear_watch_hotkey(self) -> dict[str, Any]:
        with self.cfg_lock:
            self.cfg["watch_toggle_hotkey"] = None
        self._save_cfg()
        self._apply_watch_toggle_hotkey()
        return self.get_state()

    def set_deafen_hotkey(self, spec: dict[str, Any]) -> dict[str, Any]:
        with self.cfg_lock:
            clash = mute_here_clash(self.cfg, spec, "deafen")
        problem = hotkey_problem(spec, "deafen") or clash
        if problem:
            self._footer_message = problem
            log().info("Refused Discord hotkey %s: %s", spec.get("label") if isinstance(spec, dict) else spec,
                       "it's the Mute from here hotkey" if clash else "it's a Geometry Dash key")
            return self.get_state()
        with self.cfg_lock:
            self.cfg["deafen_hotkey"] = spec
        self._save_cfg()
        return self.get_state()

    def clear_deafen_hotkey(self) -> dict[str, Any]:
        with self.cfg_lock:
            self.cfg["deafen_hotkey"] = None
            self.cfg["auto_deafen"] = False
        self._save_cfg()
        return self.get_state()

    def test_deafen_hotkey(self) -> dict[str, Any]:
        with self.cfg_lock:
            hk = self.cfg.get("deafen_hotkey")
        if not isinstance(hk, dict):
            self._footer_message = "No Discord hotkey set. Click Record hotkey first."
            return self.get_state()
        if self.discord_ctrl.deafened_by_us:
            # Toggling now would undeafen you behind GD Quiet's back, and its own
            # "undeafen" after the run would then deafen you instead.
            self._footer_message = "GD Quiet has you deafened right now. Test the hotkey once you're out of the mute zone."
            return self.get_state()
        ok = send_hotkey(hk)
        if ok:
            self._footer_message = f"Sent {hk.get('label', 'hotkey')} — check Discord deafen icon."
        else:
            self._footer_message = "Could not send hotkey."
        return self.get_state()

    def refresh_windows(self) -> dict[str, Any]:
        self._refresh_windows()
        return self.get_state()

    def toggle_app(self, proc_name: str) -> dict[str, Any]:
        target = str(proc_name or "").strip().lower() if isinstance(proc_name, str) else ""
        if not target:
            return self.get_state()
        with self.cfg_lock:
            selected = [str(p).lower() for p in (self.cfg.get("selected_apps") or [])]
            if target in selected:
                selected = [p for p in selected if p != target]
                unchecked = True
            else:
                selected.append(target)
                unchecked = False
            self.cfg["selected_apps"] = sorted(set(selected))
            self._sync_active_level_apps(self.cfg["selected_apps"])
        self._save_cfg()

        if unchecked:
            with self.apply_lock:   # not in the middle of the audio worker's mute
                if self.audio_ctrl.has_active_effect:
                    self.audio_ctrl.restore_process(target)
            if self.current_want_mute:
                # Routing (Keep audio in recordings) lets go of it on the next apply.
                with self._apply_cond:
                    self._force_reapply = True
                    self._apply_cond.notify_all()
        elif self.current_want_mute or self._pre_active():
            with self._apply_cond:
                self._force_reapply = True
                self._apply_cond.notify_all()
        return self.get_state()

    def clear_selected_apps(self) -> dict[str, Any]:
        with self.cfg_lock:
            self.cfg["selected_apps"] = []
            self._sync_active_level_apps([])
        self._save_cfg()
        with self.apply_lock:   # not in the middle of the audio worker's mute
            if self.audio_ctrl.has_active_effect:
                self.audio_ctrl.restore()
            self._sync_media_pause(frozenset())   # music it paused plays again too
        return self.get_state()

    def refresh_target_windows(self) -> dict[str, Any]:
        self._refresh_target_windows()
        return self.get_state()

    def set_target_process(self, proc: str) -> dict[str, Any]:
        val = (proc or "").strip().lower() or "geometrydash.exe"
        with self.cfg_lock:
            self.cfg["target_process"] = val
        self._save_cfg()
        self._refresh_target_windows()
        return self.get_state()
