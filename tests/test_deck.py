"""Stream Deck and chat-bot links (OBS tab)."""

from __future__ import annotations

import json
import sys
import unittest
from pathlib import Path
from typing import Any
from unittest.mock import patch
from urllib.error import HTTPError
from urllib.request import Request, urlopen

APP_DIR = Path(__file__).resolve().parent.parent / "app"
sys.path.insert(0, str(APP_DIR))
import _isolation  # noqa: E402,F401  (temp APPDATA, no log file, no game access, no online calls)
from _helpers import make_app  # noqa: E402

import config  # noqa: E402
from obs_overlay import OverlayServer  # noqa: E402


class DeckTests(unittest.TestCase):
    def setUp(self) -> None:
        cfg = dict(config.DEFAULT_CONFIG, level_profiles={
            "id:1": {"name": "Bloodbath", "level_id": "1", "enabled": True, "best_percent": 87.5, "attempts": 1204,
                     "difficulty": "extreme_demon"}})
        self.web_ui, self.app, self.done = make_app(cfg)
        self.app._active_level_key, self.app._active_level_name = "id:1", "Bloodbath (1)"
        self.app.obs_overlay_server.port = 0     # never the real 8765 (GD Quiet may be open)

    def tearDown(self) -> None:
        self.done()

    def call(self, key: str, *parts: str) -> tuple[int, Any]:
        status, body, kind = self.app._deck_request(key, list(parts))
        return status, (json.loads(body) if "json" in kind else body.decode("utf-8").strip())

    def token(self) -> str:
        return str(self.app.cfg["deck_token"])

    def test_off_until_turned_on_and_only_with_the_key(self) -> None:
        self.assertFalse(config.DEFAULT_CONFIG["deck_enabled"])
        self.assertEqual(self.call("", "pause")[0], 403)
        self.app.set_setting("deck_enabled", True)             # makes the key and starts the server
        self.assertTrue(self.app.obs_overlay_server.running)
        self.assertGreaterEqual(len(self.token()), 20)
        self.assertEqual(self.call("wrong", "pause")[0], 403)
        self.assertTrue(self.app.get_state()["deck"]["url"].endswith(f"/deck/{self.token()}/"))
        self.assertNotIn("deck_token", self.app.get_state(slim=True)["cfg"])
        self.app.set_deck_enabled(False)
        self.assertFalse(self.app.obs_overlay_server.running)

    def test_buttons(self) -> None:
        self.app.set_deck_enabled(True)
        key = self.token()
        self.assertEqual(self.call(key, "pause"), (200, {"ok": True, "message": "Watching paused"}))
        self.assertFalse(self.app.cfg["watch_enabled"])
        self.assertEqual(self.call(key, "mute")[0], 409)         # paused: nothing to mute
        self.assertEqual(self.call(key, "toggle")[1]["message"], "Watching resumed")
        self.assertEqual(self.call(key, "mute")[0], 200)
        self.assertTrue(self.app._rule_audio_override)
        self.app.cfg["mute_at_percent"] = 50.0
        self.assertEqual(self.call(key, "threshold", "up")[1]["message"], "Mute at 55%")
        self.assertEqual(self.call(key, "threshold", "500")[0], 409)
        self.assertEqual(self.call(key, "clip")[0], 409)          # clips are off
        self.assertEqual(self.call(key, "fly")[0], 404)
        self.app.save_rule({"name": "Hello", "when": {"event": "manual"}, "do": [{"do": "sound"}]})
        rid = self.app.cfg["rules"][0]["id"]
        with patch("app_rules.play_chime"):
            self.assertEqual(self.call(key, "rule", rid), (200, {"ok": True, "message": "Ran Hello"}))
        self.assertEqual(self.call(key, "rule", "000000000000")[0], 409)

    def test_text_for_chat_and_status(self) -> None:
        self.app.set_deck_enabled(True)
        key = self.token()
        self.assertEqual(self.call(key, "text", "best"), (200, "Best on Bloodbath: 87.5%"))
        self.assertEqual(self.call(key, "text", "attempts"), (200, "Bloodbath: 1,204 attempts"))
        self.assertEqual(self.call(key, "text", "level"), (200, "Playing Bloodbath (ID 1, Extreme Demon)"))
        self.assertTrue(self.call(key, "text", "session")[1].startswith("This session: 0 attempts, 0 deaths"))
        status = self.call(key, "status")[1]
        self.assertEqual(status["level.name"], "Bloodbath")
        self.assertNotIn("account.name", status)

    def test_over_http_with_the_overlay_off(self) -> None:
        self.app.set_deck_enabled(True)
        base = self.app._deck_base_url()
        with urlopen(base + "text/best", timeout=2) as response:
            self.assertEqual(response.read().decode("utf-8").strip(), "Best on Bloodbath: 87.5%")
            self.assertTrue(response.headers["Content-Type"].startswith("text/plain"))
        with self.assertRaises(HTTPError) as err:
            urlopen(self.app.obs_overlay_server.url, timeout=2)   # the overlay itself is off
        self.assertEqual(err.exception.code, 404)
        # A web page on another site can't press the buttons, even with the key.
        request = Request(base + "pause", headers={"Origin": "https://evil.example"})
        with self.assertRaises(HTTPError) as err:
            urlopen(request, timeout=2)
        self.assertEqual(err.exception.code, 403)
        self.assertTrue(self.app.cfg["watch_enabled"])
        # Turning the overlay on and off again leaves the links running.
        self.app.toggle_obs_overlay()
        self.assertTrue(self.app.get_state()["obs"]["running"])
        self.app.toggle_obs_overlay()
        self.assertFalse(self.app.get_state()["obs"]["running"])
        self.assertTrue(self.app.obs_overlay_server.running)

    def test_new_links_stop_the_old_ones(self) -> None:
        self.app.set_deck_enabled(True)
        old = self.token()
        self.app.new_deck_token()
        self.assertNotEqual(old, self.token())
        self.assertEqual(self.call(old, "pause")[0], 403)

    def test_the_server_on_its_own(self) -> None:
        answers: list[tuple[str, list[str]]] = []
        server = OverlayServer(get_status=lambda: {}, on_control=lambda _p: True, port=0, serve_overlay=lambda: False,
                               on_deck=lambda k, parts: answers.append((k, parts)) or (200, b"{}", "application/json"))
        url = server.start()
        try:
            with urlopen(Request(url + "deck/abc/threshold/up", method="POST", data=b""), timeout=2) as response:
                self.assertEqual(response.status, 200)
            with self.assertRaises(HTTPError):
                urlopen(Request(url + "api/control", method="POST", data=b'{"action":"watch","enabled":false}',
                                headers={"Content-Type": "application/json"}), timeout=2)
        finally:
            server.stop()
        self.assertEqual(answers, [("abc", ["threshold", "up"])])


if __name__ == "__main__":
    unittest.main()
