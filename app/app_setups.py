"""Setup profiles (Settings > Setup profiles): saving, switching and removing them. Nothing
happens until "Setup profiles" is turned on in Settings. See setup_profiles.py for what a
profile holds.

Switching applies each setting that's different the same way changing it in GD Quiet does
(so muting, OBS and the recording output follow at once), then marks that profile as the
one in use. Changing a setting afterwards doesn't change the profile: "Save" does.

Methods of GDQuietWebApp (web_ui.py), kept in their own file by feature."""

from __future__ import annotations

import time
from typing import Any

import setup_profiles as SP
from app_helpers import AppPart, _finite_pct
from config import clean_app_list
from diagnostics import log


class SetupsMixin(AppPart):
    def _setups_on(self) -> bool:
        with self.cfg_lock:
            return bool(self.cfg.get("setup_profiles_enabled", False))

    def _setups(self) -> list[dict[str, Any]]:
        with self.cfg_lock:
            return SP.clean_profiles(self.cfg.get("setup_profiles"))

    def _setup_cfg(self, cfg: dict[str, Any]) -> dict[str, Any]:
        """The settings a setup profile is about: on a switched-on level, your own % and apps
        are the ones kept aside while the level's are in use. Call with cfg_lock held."""
        return {**cfg, **(self._overall_settings or {})}

    def _setups_state(self, cfg: dict[str, Any]) -> dict[str, Any]:
        cfg = self._setup_cfg(cfg)
        profiles = SP.clean_profiles(cfg.get("setup_profiles"))
        active = cfg.get("setup_profile_active") if isinstance(cfg.get("setup_profile_active"), str) else ""
        return {
            "enabled": bool(cfg.get("setup_profiles_enabled", False)),
            "active": active if any(p["id"] == active for p in profiles) else "",
            "profiles": [{
                "id": p["id"], "name": p["name"], "saved_at": p["saved_at"],
                # The settings are as this profile has them (nothing changed since).
                "matches": not SP.differences(cfg, p["settings"]),
            } for p in profiles],
            "max": SP.MAX_PROFILES,
        }

    def _store_setups(self, profiles: list[dict[str, Any]], active: str | None = None) -> None:
        with self.cfg_lock:
            self.cfg["setup_profiles"] = profiles
            if active is not None:
                self.cfg["setup_profile_active"] = active
        self._save_cfg()

    def save_setup_profile(self, name: Any) -> dict[str, Any]:
        """A new profile with the settings as they are now (it becomes the one in use)."""
        if not self._setups_on():
            return self.get_state()
        name = SP.clean_name(name)
        if not name:
            return self._refused("Give the setup profile a name first.")
        profiles = self._setups()
        if any(p["name"].casefold() == name.casefold() for p in profiles):
            return self._refused(f"There's already a setup profile called {name}: use its Save button to update it.")
        if len(profiles) >= SP.MAX_PROFILES:
            return self._refused(f"That's the most setup profiles ({SP.MAX_PROFILES}): remove one first.")
        with self.cfg_lock:
            profile = SP.new_profile(name, self._setup_cfg(self.cfg))
        self._store_setups(profiles + [profile], active=profile["id"])
        log().info("Setup profiles: saved %s", name)
        return self.get_state()

    def update_setup_profile(self, profile_id: Any) -> dict[str, Any]:
        """Save the settings as they are now into this profile."""
        if not self._setups_on():
            return self.get_state()
        profiles = self._setups()
        with self.cfg_lock:
            now = SP.snapshot(self._setup_cfg(self.cfg))
        found = False
        for p in profiles:
            if p["id"] == profile_id:
                # (Keep what it has for settings this GD Quiet doesn't know: an add-on's.)
                p["settings"] = {**{k: v for k, v in p["settings"].items() if SP.unknown_setting(k, v)}, **now}
                p["saved_at"] = int(time.time())
                found = True
        if found:
            self._store_setups(profiles, active=str(profile_id))
        return self.get_state()

    def rename_setup_profile(self, profile_id: Any, name: Any) -> dict[str, Any]:
        if not self._setups_on():
            return self.get_state()
        name = SP.clean_name(name)
        profiles = self._setups()
        if not name or any(p["name"].casefold() == name.casefold() and p["id"] != profile_id for p in profiles):
            return self._refused("That name is empty or already used by another setup profile.")
        for p in profiles:
            if p["id"] == profile_id:
                p["name"] = name
        self._store_setups(profiles)
        return self.get_state()

    def delete_setup_profile(self, profile_id: Any) -> dict[str, Any]:
        """Remove a profile (the settings in use stay as they are)."""
        if not self._setups_on():
            return self.get_state()
        profiles = self._setups()
        gone = [p for p in profiles if p["id"] == profile_id]
        if not gone:
            return self.get_state()
        keep = [p for p in profiles if p["id"] != profile_id]
        with self.cfg_lock:
            active = self.cfg.get("setup_profile_active")
        self._store_setups(keep, active="" if active == profile_id else None)

        def put_back() -> bool:
            current = SP.clean_profiles(self.cfg.get("setup_profiles"))
            if any(p["id"] == profile_id for p in current):
                return False
            self.cfg["setup_profiles"] = current + gone
            return True

        self._remember_undo(f"removed the setup profile {gone[0]['name']}", put_back)
        return self.get_state()

    def use_setup_profile(self, profile_id: Any) -> dict[str, Any]:
        """Switch to a profile: every setting it keeps that's different now is changed."""
        if not self._setups_on():
            return self.get_state()
        profile = next((p for p in self._setups() if p["id"] == profile_id), None)
        if profile is None:
            return self.get_state()
        with self.cfg_lock:
            changed = SP.differences(self._setup_cfg(self.cfg), profile["settings"])
        for key in changed:
            self._apply_setup_value(key, profile["settings"][key])
        with self.cfg_lock:
            self.cfg["setup_profile_active"] = profile["id"]
        self._save_cfg()
        log().info("Setup profiles: switched to %s (%d settings changed)", profile["name"], len(changed))
        self._footer_message = f"Switched to {profile['name']}."
        return self.get_state()

    def _apply_setup_value(self, key: str, value: Any) -> None:
        """One setting from a profile, changed the way GD Quiet changes it."""
        if key == "mute_at_percent":
            # The overall % itself (the Overview slider would set the playing level's %
            # when each level has its own).
            pct = _finite_pct(value)
            if pct is not None:
                with self.cfg_lock:
                    if self._overall_settings is not None:
                        # The level being played keeps its own; this is what comes back after it.
                        self._overall_settings["mute_at_percent"] = pct
                        self._reapply_active_level([self._active_level_key])
                    else:
                        self.cfg["mute_at_percent"] = pct
                self._save_cfg()
        elif key == "selected_apps":
            self._set_selected_apps(clean_app_list(value))
        elif key == "obs_overlay_enabled":
            if value:
                self._start_obs_overlay(persist=True)
            else:
                self._stop_obs_overlay(persist=True)
        else:
            self.set_setting(key, value)

    def _set_selected_apps(self, apps: list[str]) -> None:
        """The apps to mute, all at once: apps taken off get their sound back now."""
        wanted = sorted({a.lower() for a in apps})
        with self.cfg_lock:
            before = {str(a).lower() for a in self.cfg.get("selected_apps") or []}
            if self._overall_settings is not None:
                self._overall_settings["selected_apps"] = wanted   # (as with the %)
                self._reapply_active_level([self._active_level_key])
                wanted = list(self.cfg.get("selected_apps") or [])
            else:
                self.cfg["selected_apps"] = wanted
        self._save_cfg()
        with self.apply_lock:   # not in the middle of the audio worker's mute
            for proc in before - set(wanted):
                if self.audio_ctrl.has_active_effect:
                    self.audio_ctrl.restore_process(proc)
        if self.current_want_mute or self._pre_active():
            with self._apply_cond:
                self._force_reapply = True
                self._apply_cond.notify_all()
