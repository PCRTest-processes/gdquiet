"""Discord Rich Presence (Settings > Show what I'm playing on Discord, off until turned on)."""

from __future__ import annotations

import json
import struct
import sys
import unittest
from pathlib import Path
from unittest.mock import patch

APP_DIR = Path(__file__).resolve().parent.parent / "app"
sys.path.insert(0, str(APP_DIR))
import _isolation  # noqa: E402,F401  (temp APPDATA, no log file, no game access, no online calls)
from _helpers import make_app  # noqa: E402

import presence  # noqa: E402
from discord_rpc import RpcError  # noqa: E402


class FakeDiscord:
    """Discord's local pipe: answers the handshake and each SET_ACTIVITY."""

    def __init__(self) -> None:
        self.sent: list[tuple[int, dict]] = []
        self.inbox = b""
        self.closed = False

    def write(self, data: bytes) -> int:
        op, length = struct.unpack("<II", data[:8])
        payload = json.loads(data[8:8 + length])
        self.sent.append((op, payload))
        if op == 0:
            self._reply(1, {"evt": "READY", "data": {}})
        elif payload.get("cmd") == "SET_ACTIVITY":
            self._reply(1, {"cmd": "SET_ACTIVITY", "nonce": payload["nonce"], "data": {}})
        return len(data)

    def _reply(self, op: int, payload: dict) -> None:
        body = json.dumps(payload).encode()
        self.inbox += struct.pack("<II", op, len(body)) + body

    def read(self, n: int) -> bytes:
        out, self.inbox = self.inbox[:n], self.inbox[n:]
        return out

    def close(self) -> None:
        self.closed = True


class PresenceTextTests(unittest.TestCase):
    def test_what_discord_shows(self) -> None:
        a = presence.level_activity("Bloodbath", 87.0, 5321, 1700000000)
        self.assertEqual(a["details"], "Bloodbath")
        self.assertEqual(a["state"], "Best 87% · 5,321 attempts")
        self.assertEqual(a["timestamps"], {"start": 1700000000})
        self.assertEqual(presence.level_activity("Stereo Madness", 100.0, 1, None)["state"], "Beaten · 1 attempt")
        self.assertNotIn("state", presence.level_activity("New level", 0.0, 0, None))
        self.assertEqual(presence.menu_activity()["details"], "In the menus")
        # Discord refuses a status line under 2 characters.
        self.assertEqual(presence.level_activity("X", None, None, None)["details"], "Playing X")
        self.assertEqual(presence.level_activity("", None, None, None)["details"], "A level")


class PresenceClientTests(unittest.TestCase):
    def test_handshake_then_status_and_letting_go_clears_it(self) -> None:
        fake = FakeDiscord()
        from discord_rpc import Pipe
        p = presence.Presence("123456789012345678", open_pipe=lambda: Pipe(fake))
        p.set(None)                                          # nothing shown: nothing to do
        self.assertEqual(fake.sent, [])
        p.set(presence.menu_activity())
        self.assertEqual(fake.sent[0], (0, {"v": 1, "client_id": "123456789012345678"}))
        cmd = fake.sent[1][1]
        self.assertEqual(cmd["cmd"], "SET_ACTIVITY")
        self.assertEqual(cmd["args"]["activity"]["details"], "In the menus")
        p.close()
        self.assertTrue(fake.closed and not p.connected)

    def test_discord_not_open_says_so(self) -> None:
        def nope():
            raise RpcError("Discord isn't open.")
        with self.assertRaises(RpcError):
            presence.Presence("1", open_pipe=nope).set(presence.menu_activity())


class PresenceAppTests(unittest.TestCase):
    def setUp(self) -> None:
        self.web_ui, self.app, done = make_app()
        self.addCleanup(done)
        p = patch.object(presence, "DISCORD_PRESENCE_APP_ID", "123456789012345678")
        p.start()
        self.addCleanup(p.stop)
        self.sent: list = []

        class Client:
            def __init__(inner, _id):
                pass

            def set(inner, activity):
                self.sent.append(activity)

            def close(inner):
                self.sent.append("closed")
        q = patch.object(presence, "Presence", Client)
        q.start()
        self.addCleanup(q.stop)

    def test_off_until_turned_on_and_hidden_without_gd_quiets_discord_app(self) -> None:
        self.assertFalse(self.app.cfg["discord_presence"])
        with patch.object(self.app, "_game_open", return_value=True):
            self.app._presence_tick(now=1000.0)
        self.assertEqual(self.sent, [])
        with patch.object(presence, "DISCORD_PRESENCE_APP_ID", ""):
            self.assertFalse(self.app.get_state(False, True)["presence"]["available"])

    def test_the_level_then_the_menus_then_nothing_when_gd_closes(self) -> None:
        self.app.cfg["discord_presence"] = True
        self.app.cfg["level_profiles"] = {"id:10565740": {"name": "Bloodbath", "level_id": "10565740",
                                                          "gd_best": 87, "gd_attempts": 5321}}
        self.app._active_level_key, self.app._active_level_name = "id:10565740", "Bloodbath (10565740)"
        with patch.object(self.app, "_game_open", return_value=True), patch.object(self.app, "_in_level_now", return_value=True):
            self.app._presence_tick(now=1000.0)
            self.app._presence_tick(now=1003.0)              # same thing: not sent again
        self.assertEqual(len(self.sent), 1)
        self.assertEqual((self.sent[0]["details"], self.sent[0]["state"]), ("Bloodbath", "Best 87% · 5,321 attempts"))
        with patch.object(self.app, "_game_open", return_value=True), patch.object(self.app, "_in_level_now", return_value=False):
            self.app._presence_tick(now=1005.0)              # too soon after the last (Discord's limit)
            self.assertEqual(len(self.sent), 1)
            self.app._presence_tick(now=1016.0)
        self.assertEqual(self.sent[-1]["details"], "In the menus")
        with patch.object(self.app, "_game_open", return_value=False):
            self.app._presence_tick(now=1017.0)              # cleared at once (no waiting to show nothing)
        self.assertEqual(self.sent[-1], "closed")

    def test_the_levels_timer_starts_again_after_the_menus(self) -> None:
        self.app.cfg["discord_presence"] = True
        self.app._active_level_key, self.app._active_level_name = "id:1", "Bloodbath (1)"
        with patch.object(self.app, "_game_open", return_value=True), \
                patch.object(presence.time if hasattr(presence, "time") else __import__("time"), "time", return_value=1000.0):
            with patch.object(self.app, "_in_level_now", return_value=True), patch("app_presence.time.time", return_value=1000.0):
                first = self.app._presence_wanted()["timestamps"]["start"]
            with patch.object(self.app, "_in_level_now", return_value=False):
                self.app._presence_wanted()                       # the menus
            with patch.object(self.app, "_in_level_now", return_value=True), patch("app_presence.time.time", return_value=5000.0):
                again = self.app._presence_wanted()["timestamps"]["start"]
        self.assertEqual((first, again), (1000, 5000))


if __name__ == "__main__":
    unittest.main()
