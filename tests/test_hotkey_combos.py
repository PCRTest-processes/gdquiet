"""Hotkeys can be combos like Alt+F5 or Ctrl+Alt+F5 (v6.5.10), except the Discord hotkey:
Discord won't take a combo for its keybind, so that one is a single key (7.8.2)."""

from __future__ import annotations

import sys
import threading
import time
import unittest
from pathlib import Path
from unittest.mock import patch

APP_DIR = Path(__file__).resolve().parent.parent / "app"
sys.path.insert(0, str(APP_DIR))
import _isolation  # noqa: E402,F401  (temp APPDATA, no log file, no game access)

import discord_hotkey  # noqa: E402
from test_app import web_app  # noqa: E402
from test_obs_clips import wait_for  # noqa: E402

CTRL_ALT_F5 = {"vk": 0x74, "modifiers": ["ctrl", "alt"], "label": "Ctrl+Alt+F5"}


class SavingCombosTests(unittest.TestCase):
    def test_the_discord_hotkey_is_one_key_not_a_combo(self) -> None:
        with web_app() as (_app, api):
            for spec in (
                {"vk": 0x74, "modifiers": ["alt"], "label": "Alt+F5"},
                CTRL_ALT_F5,
                {"vk": 0x74, "modifiers": ["ctrl", "shift", "alt"], "label": "Ctrl+Shift+Alt+F5"},
            ):
                st = api.set_deafen_hotkey(spec)
                self.assertIsNone(st["cfg"]["deafen_hotkey"])
                self.assertIn("has to be one key on its own", st["footer_message"])
            f8 = {"vk": 0x77, "modifiers": [], "label": "F8"}
            st = api.set_deafen_hotkey(f8)
            self.assertEqual(st["cfg"]["deafen_hotkey"], f8)
            self.assertEqual(st["hotkey_warnings"]["deafen"], "")

    def test_a_combo_saved_before_still_works_but_asks_for_one_key(self) -> None:
        with web_app() as (app, api):
            with app.cfg_lock:
                app.cfg["deafen_hotkey"] = dict(CTRL_ALT_F5)
            st = api.get_state()
            self.assertEqual(st["cfg"]["deafen_hotkey"]["label"], "Ctrl+Alt+F5")
            self.assertIn("has to be one key on its own", st["hotkey_warnings"]["deafen"])

    def test_the_watch_hotkey_can_be_a_combo(self) -> None:
        with web_app() as (_app, api):
            st = api.set_watch_hotkey({"vk": 0x75, "modifiers": ["ctrl", "alt"], "label": "Ctrl+Alt+F6"})
            self.assertEqual(st["cfg"]["watch_toggle_hotkey"]["modifiers"], ["ctrl", "alt"])

    def test_a_game_key_is_fine_for_the_watch_hotkey_with_ctrl_or_alt(self) -> None:
        """Windows only takes Ctrl+Alt+R for GD Quiet: a plain R still reaches the game."""
        with web_app() as (_app, api):
            st = api.set_watch_hotkey({"vk": 0x52, "modifiers": ["ctrl", "alt"], "label": "Ctrl+Alt+R"})
            self.assertEqual(st["cfg"]["watch_toggle_hotkey"]["label"], "Ctrl+Alt+R")
            st = api.set_watch_hotkey({"vk": 0x20, "modifiers": ["alt"], "label": "Alt+Space"})
            self.assertEqual(st["cfg"]["watch_toggle_hotkey"]["label"], "Alt+Space")

    def test_a_game_key_alone_or_with_shift_is_still_refused_for_watching(self) -> None:
        with web_app() as (_app, api):
            st = api.set_watch_hotkey({"vk": 0x52, "modifiers": [], "label": "R"})
            self.assertIsNone(st["cfg"]["watch_toggle_hotkey"])
            self.assertIn("Hold Ctrl or Alt with it", st["footer_message"])
            st = api.set_watch_hotkey({"vk": 0x20, "modifiers": ["shift"], "label": "Shift+Space"})
            self.assertIsNone(st["cfg"]["watch_toggle_hotkey"])

    def test_a_game_key_is_refused_for_discord(self) -> None:
        """GD Quiet presses the Discord hotkey mid-run: the game would get D too."""
        with web_app() as (_app, api):
            st = api.set_deafen_hotkey({"vk": 0x44, "modifiers": [], "label": "D"})
            self.assertIsNone(st["cfg"]["deafen_hotkey"])
            self.assertIn("D is a Geometry Dash key", st["footer_message"])
            self.assertIn("like F8", st["footer_message"])


class PressingCombosTests(unittest.TestCase):
    def test_a_combo_is_pressed_in_order_and_let_go_in_reverse(self) -> None:
        events: list[tuple[int, bool]] = []

        def send_input(count, inputs, _size) -> int:
            for i in range(count):
                ki = inputs[i].union.ki
                events.append((int(ki.wVk), bool(ki.dwFlags & discord_hotkey.KEYEVENTF_KEYUP)))
            return count

        with (
            patch.object(discord_hotkey.user32, "SendInput", side_effect=send_input),
            patch.object(discord_hotkey.time, "sleep"),
        ):
            self.assertTrue(discord_hotkey.send_hotkey(CTRL_ALT_F5))
        ctrl, alt, f5 = 0x11, 0x12, 0x74
        self.assertEqual(events, [(ctrl, False), (alt, False), (f5, False), (f5, True), (alt, True), (ctrl, True)])

    def test_a_combo_is_registered_with_its_modifiers(self) -> None:
        registered: list[tuple[int, int]] = []

        def register(_hwnd, _id, mods, vk) -> int:
            registered.append((mods, vk))
            return 1

        watcher = discord_hotkey.GlobalHotkeyWatcher(on_trigger=lambda: None)
        with (
            patch.object(discord_hotkey.user32, "RegisterHotKey", side_effect=register),
            patch.object(discord_hotkey.user32, "UnregisterHotKey", return_value=1),
        ):
            ok, _msg = watcher.set_hotkey({"vk": 0x74, "modifiers": ["ctrl", "shift", "alt"]})
            watcher.stop()
        self.assertTrue(ok)
        mods = discord_hotkey.MOD_CONTROL | discord_hotkey.MOD_SHIFT | discord_hotkey.MOD_ALT | discord_hotkey.MOD_NOREPEAT
        self.assertEqual(registered, [(mods, 0x74)])


class RecordingCombosTests(unittest.TestCase):
    UI = APP_DIR / "ui"

    def test_the_app_offers_combos_only_where_they_work(self) -> None:
        html = (self.UI / "index.html").read_text(encoding="utf-8")
        self.assertIn("a combo like Ctrl+Alt+F6", html)              # the watching hotkey
        self.assertNotIn("Ctrl+Alt+F5", html)                        # (was the Discord hotkey's example)
        self.assertIn("One key on its own, like F8", html)           # the Discord hotkey
        self.assertNotIn("Ctrl+Shift+D", html)   # D is a Geometry Dash key: GD Quiet refuses it

    def test_recorded_labels_read_like_ctrl_alt_f5(self) -> None:
        js = "\n".join(p.read_text(encoding="utf-8") for p in sorted(self.UI.glob("app*.js")))
        self.assertIn('label: parts.join("+")', js)


class HotkeyTests(unittest.TestCase):
    def test_a_slow_start_doesnt_leave_the_key_registered(self) -> None:
        """Right after signing in to Windows, the hotkey thread can take over a second.
        GD Quiet gave up after 1 s but the thread carried on with the key registered."""
        watcher = discord_hotkey.GlobalHotkeyWatcher(on_trigger=lambda: None)
        watcher.READY_WAIT_S = 0.2
        threads: list[threading.Thread] = []
        unregistered: list[int] = []

        def slow_register(*_args) -> int:
            threads.append(threading.current_thread())
            time.sleep(0.6)
            return 1

        with (
            patch.object(discord_hotkey.user32, "RegisterHotKey", side_effect=slow_register),
            patch.object(discord_hotkey.user32, "UnregisterHotKey", side_effect=lambda *_a: unregistered.append(1)),
        ):
            ok, msg = watcher.set_hotkey({"modifiers": ["ctrl", "shift", "alt"], "vk": 0x7B})
            self.assertFalse(ok)
            self.assertIn("didn't answer in time", msg)
            self.assertTrue(wait_for(lambda: bool(threads) and not threads[0].is_alive(), timeout=3.0))
        self.assertEqual(unregistered, [1])               # the key it got late was let go
        watcher.stop()


if __name__ == "__main__":
    unittest.main()
