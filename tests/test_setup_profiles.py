"""Settings > Setup profiles: named sets of settings, switched in one click (off until
turned on in Settings)."""

from __future__ import annotations

import sys
import unittest
from pathlib import Path
from unittest.mock import patch

APP_DIR = Path(__file__).resolve().parent.parent / "app"
sys.path.insert(0, str(APP_DIR))
import _isolation  # noqa: E402,F401  (temp APPDATA, no log file, no game access, no online calls)
from _helpers import make_app  # noqa: E402

import config  # noqa: E402
import setup_profiles as SP  # noqa: E402
from app_helpers import RESET_KEEPS_KEYS  # noqa: E402
from backup import THIS_PC_KEYS  # noqa: E402


class ProfileFormatTests(unittest.TestCase):
    def test_every_kept_setting_is_a_real_one_and_none_is_tied_to_this_pc(self) -> None:
        for key in SP.PROFILE_KEYS:
            self.assertIn(key, config.DEFAULT_CONFIG, key)
            self.assertNotIn(key, THIS_PC_KEYS, key)
        for never in ("level_profiles", "rules", "language", "theme", "rules_webhook_enc", "recording_output_id"):
            self.assertNotIn(never, SP.PROFILE_KEYS)

    def test_saved_profiles_are_checked(self) -> None:
        good = {"id": "ab12cd34", "name": "  Streaming   setup ", "settings": {"audio_mode": "duck", "theme": "light"}, "saved_at": 5}
        cleaned = SP.clean_profiles([good, good, {"id": "zz", "name": "x", "settings": {}}, "junk", {"id": "beef", "name": "", "settings": {}}])
        self.assertEqual(len(cleaned), 1)                                   # duplicates and broken ones dropped
        self.assertEqual(cleaned[0]["name"], "Streaming setup")
        self.assertEqual(cleaned[0]["settings"], {"audio_mode": "duck"})    # only the settings a profile keeps

    def test_differences(self) -> None:
        cfg = {"audio_mode": "mute", "auto_deafen": True}
        self.assertEqual(SP.differences(cfg, {"audio_mode": "duck", "auto_deafen": True}), ["audio_mode"])


class SetupProfileAppTests(unittest.TestCase):
    def setUp(self) -> None:
        self.web_ui, self.app, done = make_app()
        self.addCleanup(done)
        self.api = self.web_ui.WebApi(self.app)

    def state(self) -> dict:
        return self.app.get_state(False, True)["setups"]

    def test_off_until_turned_on_in_settings(self) -> None:
        self.assertFalse(self.app.cfg["setup_profiles_enabled"])
        self.api.save_setup_profile("Streaming")
        self.assertEqual(self.state()["profiles"], [])
        self.api.set_setting("setup_profiles", [{"id": "ab12", "name": "x", "settings": {}}])   # never from the page
        self.assertEqual(self.app.cfg["setup_profiles"], [])

    def test_save_switch_and_see_what_changed(self) -> None:
        self.api.set_setting("setup_profiles_enabled", True)
        self.api.set_setting("audio_mode", "mute")
        self.api.set_setting("auto_deafen", False)
        self.api.save_setup_profile("Practice")
        practice = self.state()["active"]
        self.api.set_setting("audio_mode", "duck")
        self.api.set_setting("auto_deafen", True)
        self.app.cfg["mute_at_percent"] = 70.0
        self.assertFalse(self.state()["profiles"][0]["matches"])       # "In use, changed since"
        self.api.save_setup_profile("Streaming")
        streaming = self.state()["active"]
        self.assertNotEqual(practice, streaming)

        self.api.use_setup_profile(practice)
        self.assertEqual((self.app.cfg["audio_mode"], self.app.cfg["auto_deafen"]), ("mute", False))
        self.assertEqual(self.app.cfg["mute_at_percent"], 50.0)
        self.assertEqual(self.state()["active"], practice)
        self.assertTrue(next(p for p in self.state()["profiles"] if p["id"] == practice)["matches"])

        self.api.use_setup_profile(streaming)
        self.assertEqual((self.app.cfg["audio_mode"], self.app.cfg["auto_deafen"], self.app.cfg["mute_at_percent"]),
                         ("duck", True, 70.0))

    def test_switching_uses_the_same_paths_as_changing_a_setting(self) -> None:
        self.api.set_setting("setup_profiles_enabled", True)
        self.api.save_setup_profile("A")
        a = self.state()["active"]
        self.app.cfg["selected_apps"] = ["spotify.exe", "chrome.exe"]
        self.app.cfg["obs_overlay_enabled"] = True
        with patch.object(self.app.audio_ctrl, "restore_process") as restore, \
                patch.object(type(self.app.audio_ctrl), "has_active_effect", new=True), \
                patch.object(self.app, "_stop_obs_overlay") as stop:
            self.api.use_setup_profile(a)
        self.assertEqual(self.app.cfg["selected_apps"], [])
        self.assertEqual(sorted(c.args[0] for c in restore.call_args_list), ["chrome.exe", "spotify.exe"])   # sound back now
        stop.assert_called_once()

    def test_save_rename_and_remove_with_undo(self) -> None:
        self.api.set_setting("setup_profiles_enabled", True)
        self.api.save_setup_profile("Streaming")
        pid = self.state()["active"]
        self.api.save_setup_profile("streaming")                      # the same name: refused
        self.assertEqual(len(self.state()["profiles"]), 1)
        self.api.set_setting("audio_mode", "duck")
        self.api.update_setup_profile(pid)                             # "Save": the settings as they are now
        self.assertEqual(self.app.cfg["setup_profiles"][0]["settings"]["audio_mode"], "duck")
        self.api.rename_setup_profile(pid, "Stream")
        self.assertEqual(self.state()["profiles"][0]["name"], "Stream")
        self.api.delete_setup_profile(pid)
        self.assertEqual(self.state()["profiles"], [])
        self.assertEqual(self.state()["active"], "")
        self.api.undo_last(self.app._undo_state()["id"])
        self.assertEqual([p["name"] for p in self.state()["profiles"]], ["Stream"])

    def test_reset_keeps_the_profiles(self) -> None:
        self.assertIn("setup_profiles", RESET_KEEPS_KEYS)


if __name__ == "__main__":
    unittest.main()
