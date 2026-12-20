"""Category settings, the "Mute from here" hotkey, and Undo."""

from __future__ import annotations

import sys
import time
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "app"))
sys.path.insert(0, str(Path(__file__).resolve().parent))

import _isolation  # noqa: E402,F401

from _helpers import make_app  # noqa: E402

import app_undo  # noqa: E402
import config  # noqa: E402
from test_app import web_app  # noqa: E402


def levels(**named: dict) -> dict:
    out = {}
    for i, (name, extra) in enumerate(named.items(), 1):
        out[f"id:{i}"] = {"name": name, "level_id": str(i), "enabled": True, "mute_at_percent": None, **extra}
    return out


class Base(unittest.TestCase):
    cfg_extra: dict = {}

    def setUp(self) -> None:
        cfg = dict(config.DEFAULT_CONFIG, level_label_enabled=True, mute_at_percent=50.0, **self.cfg_extra)
        cfg["level_profiles"] = levels(
            Wave={"category": "Straight fly"},
            Ship={"category": "Straight fly", "enabled": False},
            Own={"category": "Straight fly", "mute_at_percent": 80.0, "selected_apps": ["discord.exe"]},
            Other={},
        )
        self.web_ui, self.app, self.done = make_app(cfg)
        self.api = self.web_ui.WebApi(self.app)
        self.app._announce = lambda text, sound=False: self.said.append(text)
        self.said: list[str] = []

    def tearDown(self) -> None:
        self.done()

    def row(self, key: str) -> dict:
        return next(r for r in self.api.get_state()["levels"] if r["key"] == key)

    def play(self, key: str, name: str) -> None:
        self.app._on_level_result(f"{name} ({key[3:]})", "", None, "ok")


class CategorySettingsTests(Base):
    def test_levels_without_their_own_use_the_category(self) -> None:
        self.api.set_level_category_threshold("straight FLY", "15")
        self.api.set_level_category_apps("Straight fly", ["Spotify.exe"])
        st = self.api.get_state()
        self.assertEqual(st["level_category_settings"]["Straight fly"], {"mute_at_percent": 15.0, "selected_apps": ["spotify.exe"]})
        self.assertEqual((self.row("id:1")["cat_threshold"], self.row("id:1")["cat_apps"]), (15.0, 1))
        self.assertTrue(self.row("id:2")["enabled"])                  # switched off, no % of its own: switched on
        self.assertIsNone(self.row("id:3")["cat_threshold"])         # has its own %
        self.assertIsNone(self.row("id:4")["cat_threshold"])         # not in it

        self.play("id:1", "Wave")
        self.assertEqual(self.app.cfg["mute_at_percent"], 15.0)
        self.assertEqual(self.app.cfg["selected_apps"], ["spotify.exe"])
        self.assertTrue(self.app._level_allows_mute())
        self.play("id:3", "Own")                                       # its own % and apps win
        self.assertEqual(self.app.cfg["mute_at_percent"], 80.0)
        self.assertEqual(self.app.cfg["selected_apps"], ["discord.exe"])

    def test_changing_the_category_applies_to_the_level_being_played(self) -> None:
        self.play("id:1", "Wave")
        self.api.set_level_category_threshold("Straight fly", "22")
        self.assertEqual(self.app.cfg["mute_at_percent"], 22.0)
        self.api.set_level_category_threshold("Straight fly", "abc")
        self.assertEqual(self.app._footer_message, "That needs to be a number.")
        self.api.set_level_category_threshold("Straight fly", "")
        self.assertNotIn("mute_at_percent", self.api.get_state()["level_category_settings"]["Straight fly"] or {})

    def test_another_category_leaves_the_level_being_played_alone(self) -> None:
        self.play("id:1", "Wave")
        self.api.toggle_watching()                                     # paused by the player
        self.assertFalse(self.app.cfg["watch_enabled"])
        self.api.add_level_category("Other cat")
        self.api.set_level_category_threshold("Other cat", "30")
        self.api.set_level_category("id:4", "Other cat")
        self.assertFalse(self.app.cfg["watch_enabled"])               # still paused
        self.api.set_level_category_threshold("Straight fly", "22")   # its own category: used, still paused
        self.assertEqual(self.app.cfg["mute_at_percent"], 22.0)
        self.assertFalse(self.app.cfg["watch_enabled"])

    def test_a_category_pct_that_no_longer_applies_doesnt_stay(self) -> None:
        self.api.set_level_category_threshold("Straight fly", "0")
        self.play("id:1", "Wave")
        self.assertEqual(self.app.cfg["mute_at_percent"], 0.0)
        self.api.set_level_category_threshold("Straight fly", "")     # cleared: back to the overall 50
        self.assertEqual(self.app.cfg["mute_at_percent"], 50.0)
        self.api.set_level_category_threshold("Straight fly", "0")
        self.api.remove_level_category("Straight fly")                # removed: the same
        self.assertEqual(self.app.cfg["mute_at_percent"], 50.0)

    def test_changing_apps_on_a_category_level_keeps_your_overall_apps(self) -> None:
        with self.app.cfg_lock:
            self.app.cfg["selected_apps"] = ["chrome.exe", "spotify.exe"]
        self.api.set_level_category_apps("Straight fly", ["discord.exe"])
        self.play("id:1", "Wave")
        self.assertEqual(self.app.cfg["selected_apps"], ["discord.exe"])
        with self.app.cfg_lock:
            self.app._sync_active_level_apps(["discord.exe", "obs64.exe"])
        self.assertEqual(self.app.cfg["level_profiles"]["id:1"]["selected_apps"], ["discord.exe", "obs64.exe"])
        self.assertEqual(self.app._overall_settings["selected_apps"], ["chrome.exe", "spotify.exe"])
        self.assertEqual(self.app.cfg["level_category_settings"]["Straight fly"]["selected_apps"], ["discord.exe"])

    def test_rename_and_remove_carry_the_settings(self) -> None:
        self.api.set_level_category_threshold("Straight fly", "15")
        self.api.rename_level_category("Straight fly", "SF")
        self.assertEqual(self.api.get_state()["level_category_settings"]["SF"]["mute_at_percent"], 15.0)
        self.api.remove_level_category("SF")
        self.assertEqual(self.app.cfg["level_category_settings"], {})


class MuteFromHereTests(Base):
    def reading(self, pct, in_level: bool = True) -> None:
        self.app._latest_reading = SimpleNamespace(percent=pct)
        self.app._last_percent_seen_at = time.monotonic() if in_level else None

    def test_not_in_the_menus(self) -> None:
        self.play("id:2", "Ship")
        self.reading(63.0, in_level=False)                            # died, back in the menus
        self.assertIn("while you're playing a level", self.app.mute_from_here())
        self.assertNotIn("mute_at_percent", {k: v for k, v in self.app.cfg["level_profiles"]["id:2"].items() if v is not None})

    def test_removes_an_unmute_below_the_new_pct(self) -> None:
        self.play("id:2", "Ship")
        with self.app.cfg_lock:
            profiles = dict(self.app.cfg["level_profiles"])
            profiles["id:2"] = {**profiles["id:2"], "mute_until_percent": 80.0}
            self.app.cfg["level_profiles"] = profiles
        self.reading(85.0)
        self.app.mute_from_here()
        level = self.app.cfg["level_profiles"]["id:2"]
        self.assertEqual(level["mute_at_percent"], 85.0)
        self.assertNotIn("mute_until_percent", level)

    def test_other_hotkeys_cant_take_its_keys(self) -> None:
        keys = {"vk": 0x78, "modifiers": [], "label": "F9"}   # (one key: the Discord hotkey can't be a combo)
        self.api.set_mute_here_hotkey(keys)
        self.assertEqual(self.app.cfg["mute_here_hotkey"]["vk"], 0x78)
        self.api.set_deafen_hotkey(dict(keys))
        self.assertIsNone(self.app.cfg["deafen_hotkey"])
        self.api.set_watch_hotkey(dict(keys))
        self.assertIsNone(self.app.cfg["watch_toggle_hotkey"])

    def test_sets_the_level_being_played(self) -> None:
        self.play("id:2", "Ship")                                     # switched off, no %
        self.reading(62.7)
        self.assertEqual(self.app.mute_from_here(), "Ship (2) now mutes at 62%")
        level = self.app.cfg["level_profiles"]["id:2"]
        self.assertEqual((level["mute_at_percent"], level["enabled"]), (62.0, True))
        self.assertEqual(self.app.cfg["mute_at_percent"], 62.0)

    def test_needs_a_reading(self) -> None:
        self.play("id:1", "Wave")
        self.reading(None)
        self.assertIn("while you're playing a level", self.app.mute_from_here())
        self.app._latest_reading = None
        self.assertIn("while you're playing a level", self.app.mute_from_here())

    def test_without_a_level(self) -> None:
        self.reading(40.0)
        self.assertIn("no level detected", self.app.mute_from_here())   # each level's own %
        self.app._latest_reading = None                                 # (the page's state needs a real one)
        self.api.set_setting("level_overall_mute", True)
        self.reading(40.0)
        self.assertEqual(self.app.mute_from_here(), "Now muting at 40%")
        self.assertEqual(self.app.cfg["mute_at_percent"], 40.0)

    def test_hotkey_cant_be_another_hotkey(self) -> None:
        spec = {"vk": 0x76, "modifiers": ["ctrl"], "label": "Ctrl + F7"}
        with patch.object(self.app, "_apply_mute_here_hotkey"):
            self.api.set_watch_hotkey(spec)
            self.api.set_mute_here_hotkey({**spec, "modifiers": ["CTRL"]})
            self.assertIn("watching hotkey", self.app._footer_message)
            self.api.set_mute_here_hotkey({**spec, "vk": 0x77, "label": "Ctrl + F8"})
            self.assertEqual(self.app.cfg["mute_here_hotkey"]["label"], "Ctrl + F8")
            self.api.clear_mute_here_hotkey()
            self.assertIsNone(self.app.cfg["mute_here_hotkey"])


class UndoTests(Base):
    def undo(self) -> dict:
        state = self.api.get_state()["undo"]
        self.assertIsNotNone(state)
        return self.api.undo_last(state["id"])

    def test_undo_removing_a_level(self) -> None:
        self.api.delete_level("id:3")
        self.assertEqual(self.api.get_state()["undo"]["text"], "Removed Own")
        self.undo()
        self.assertEqual(self.app.cfg["level_profiles"]["id:3"]["mute_at_percent"], 80.0)
        self.assertIsNone(self.api.get_state()["undo"])

    def test_undo_removing_a_category(self) -> None:
        self.api.add_level_category("Empty")
        self.api.set_level_category_threshold("Straight fly", "15")
        self.api.remove_level_category("Straight fly")
        self.assertEqual(self.api.get_state()["level_categories"], ["Empty"])
        self.undo()
        st = self.api.get_state()
        self.assertEqual(st["level_categories"], ["Straight fly", "Empty"])
        self.assertEqual(st["level_category_settings"]["Straight fly"]["mute_at_percent"], 15.0)
        self.assertEqual({self.row(k)["category"] for k in ("id:1", "id:2", "id:3")}, {"Straight fly"})

    def test_undo_moving_levels(self) -> None:
        self.api.set_level_category_threshold("Straight fly", "")
        self.api.set_level_category(["id:2", "id:4"], "Waves")      # makes "Waves"
        self.assertEqual(self.api.get_state()["undo"]["text"], "Moved 2 levels to Waves")
        self.undo()
        self.assertEqual(self.row("id:2")["category"], "Straight fly")
        self.assertEqual(self.row("id:4")["category"], "")
        self.assertFalse(self.row("id:2")["enabled"])
        self.assertNotIn("Waves", self.api.get_state()["level_categories"])

    def test_undo_a_move_keeps_a_category_made_after_it(self) -> None:
        self.api.set_level_category("id:4", "Waves")
        self.api.add_level_category("Later")
        self.undo()
        cats = self.api.get_state()["level_categories"]
        self.assertIn("Later", cats)
        self.assertNotIn("Waves", cats)

    def test_undo_removing_a_category_shows_it_again(self) -> None:
        self.api.set_setting("levels_filter", "cat:Straight fly")
        self.api.remove_level_category("Straight fly")
        self.assertEqual(self.app.cfg["levels_filter"], "all")
        self.undo()
        self.assertEqual(self.app.cfg["levels_filter"], "cat:Straight fly")

    def test_undo_removing_the_level_being_played_uses_it_again(self) -> None:
        self.play("id:3", "Own")
        self.assertEqual(self.app.cfg["mute_at_percent"], 80.0)
        self.api.delete_level("id:3")
        self.assertEqual(self.app._active_level_key, "")
        self.assertEqual(self.app.cfg["mute_at_percent"], 50.0)
        self.undo()
        self.assertEqual(self.app._active_level_key, "id:3")
        self.assertEqual(self.app.cfg["mute_at_percent"], 80.0)
        self.assertTrue(self.app.cfg["watch_enabled"])

    def test_only_the_latest_and_not_too_late(self) -> None:
        self.api.delete_level("id:1")
        first = self.api.get_state()["undo"]["id"]
        self.api.delete_level("id:2")
        self.api.undo_last(first)
        self.assertEqual(self.app._footer_message, "Too late to undo that.")
        self.assertNotIn("id:1", self.app.cfg["level_profiles"])
        with patch.object(app_undo.time, "monotonic", return_value=time.monotonic() + 999):
            self.assertIsNone(self.api.get_state()["undo"])

    def test_a_level_added_again_meanwhile_is_kept(self) -> None:
        self.api.delete_level("id:4")
        state = self.api.get_state()["undo"]
        self.api.add_level("Other", 33, "4")
        self.api.undo_last(state["id"])
        self.assertEqual(self.app.cfg["level_profiles"]["id:4"]["mute_at_percent"], 33.0)


class LevelTests(unittest.TestCase):
    def test_3_save_setup_keeps_the_levels_stats_and_extras(self) -> None:
        with web_app() as (app, api):
            app.cfg["level_profiles"] = {"id:14": {
                "name": "Clubstep", "level_id": "14", "enabled": True, "mute_at_percent": 40.0,
                "best_percent": 71.2, "attempts": 705, "gd_best": 72, "favorite": True,
                "mute_until_percent": 80.0, "app_mute_volumes": {"spotify.exe": 20}, "difficulty": "easy_demon",
            }}
            app._active_level_key, app._active_level_name = "id:14", "Clubstep (14)"
            api.set_threshold(45)
            api.save_setup()
            saved = app.cfg["level_profiles"]["id:14"]
            self.assertEqual(saved["mute_at_percent"], 45.0)            # the setup is saved...
            for key, value in {"best_percent": 71.2, "attempts": 705, "gd_best": 72, "favorite": True,
                               "mute_until_percent": 80.0, "difficulty": "easy_demon"}.items():
                self.assertEqual(saved[key], value, key)                # ...and nothing else is lost
            self.assertEqual(saved["app_mute_volumes"], {"spotify.exe": 20})

    def test_4_adding_an_existing_level_with_a_percent_switches_it_on_and_uses_it(self) -> None:
        with web_app() as (app, api):
            app.cfg["level_profiles"] = {"id:14": {"name": "Clubstep", "level_id": "14", "enabled": False}}
            app._active_level_key = "id:14"
            api.add_level("Clubstep", 63, "14")
            self.assertTrue(app.cfg["level_profiles"]["id:14"]["enabled"])
            self.assertEqual(app.cfg["mute_at_percent"], 63.0)          # in use right away

    def test_4_a_percent_that_isnt_a_number_says_so(self) -> None:
        with web_app() as (app, api):
            app.cfg["level_profiles"] = {"id:14": {"name": "Clubstep", "level_id": "14", "mute_at_percent": 40.0}}
            api.add_level("Clubstep", "abc", "14")
            self.assertEqual(app._footer_message, "That needs to be a number.")
            self.assertEqual(app.cfg["level_profiles"]["id:14"]["mute_at_percent"], 40.0)


if __name__ == "__main__":
    unittest.main()
