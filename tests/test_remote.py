"""Settings > Phone remote: a page for the phone, on the home network only, with the key."""

from __future__ import annotations

import json
import sys
import unittest
import urllib.error
import urllib.request
from pathlib import Path
from unittest.mock import patch

APP_DIR = Path(__file__).resolve().parent.parent / "app"
sys.path.insert(0, str(APP_DIR))
import _isolation  # noqa: E402,F401  (temp APPDATA, no log file, no game access, no online calls)
from _helpers import make_app  # noqa: E402

import backup  # noqa: E402
import remote  # noqa: E402


class AddressTests(unittest.TestCase):
    def test_only_home_networks_and_this_pc(self) -> None:
        for ok in ("192.168.1.20", "10.0.0.5", "172.16.3.4", "127.0.0.1", "::1", "::ffff:192.168.1.20", "fe80::1%12"):
            self.assertTrue(remote.lan_allowed(ok), ok)
        for bad in ("8.8.8.8", "172.32.0.1", "100.64.0.1", "0.0.0.0", "203.0.113.9", "nonsense", "2001:4860::8888"):
            self.assertFalse(remote.lan_allowed(bad), bad)


class ServerTests(unittest.TestCase):
    KEY = "k" * 32

    def setUp(self) -> None:
        self.done: list = []
        self.server = remote.RemoteServer(lambda: self.KEY, lambda: {"percent": 42.5, "watching": True},
                                          lambda what, arg: (self.done.append((what, arg)) or True, "Done"), "<p>remote</p>")
        self.port = self.server.start(port=18766, tries=20)
        self.addCleanup(self.server.stop)

    def url(self, path: str) -> str:
        return f"http://127.0.0.1:{self.port}{path}"

    def get(self, path: str) -> tuple[int, bytes, dict]:
        try:
            with urllib.request.urlopen(self.url(path), timeout=5) as r:
                return r.status, r.read(), dict(r.headers)
        except urllib.error.HTTPError as exc:
            return exc.code, exc.read(), dict(exc.headers)

    def test_the_page_and_state_need_the_key(self) -> None:
        status, body, headers = self.get(f"/r/{self.KEY}/")
        self.assertEqual((status, body), (200, b"<p>remote</p>"))
        self.assertEqual(headers.get("Cache-Control"), "no-store")
        self.assertIn("default-src 'none'", headers.get("Content-Security-Policy", ""))
        self.assertEqual(json.loads(self.get(f"/r/{self.KEY}/state")[1])["percent"], 42.5)
        self.assertEqual(self.get("/r/wrong-key/state")[0], 404)
        self.assertEqual(self.get("/")[0], 404)

    def test_a_link_without_the_slash_is_sent_to_the_page(self) -> None:
        status, body, _h = self.get(f"/r/{self.KEY}")
        self.assertEqual((status, body), (200, b"<p>remote</p>"))   # (followed the redirect)

    def test_actions(self) -> None:
        req = urllib.request.Request(self.url(f"/r/{self.KEY}/do"), data=json.dumps({"do": "pause"}).encode(),
                                     headers={"Content-Type": "application/json"}, method="POST")
        with urllib.request.urlopen(req, timeout=5) as r:
            self.assertEqual(json.loads(r.read()), {"ok": True, "message": "Done"})
        self.assertEqual(self.done, [("pause", "")])
        bad = urllib.request.Request(self.url(f"/r/{self.KEY}/do"), data=b"x" * 5000, method="POST")
        with self.assertRaises(urllib.error.HTTPError) as err:
            urllib.request.urlopen(bad, timeout=5)
        self.assertEqual(err.exception.code, 400)                     # too big: refused

    def test_guessing_the_key_gets_shut_out(self) -> None:
        for _ in range(remote.BAD_KEY_LIMIT):
            self.get("/r/guess/")
        self.assertEqual(self.get(f"/r/{self.KEY}/")[0], 429)        # even the right key, for a while

    def test_outside_addresses_are_refused(self) -> None:
        with patch.object(remote, "lan_allowed", return_value=False):
            self.assertEqual(self.get(f"/r/{self.KEY}/")[0], 403)


class RemoteAppTests(unittest.TestCase):
    def setUp(self) -> None:
        self.web_ui, self.app, done = make_app()
        self.addCleanup(done)
        self.api = self.web_ui.WebApi(self.app)
        self.app.cfg["remote_port"] = 18866
        self.addCleanup(self.app._stop_remote)

    def test_off_until_turned_on_then_a_link_with_a_key(self) -> None:
        self.assertFalse(self.app.cfg["remote_enabled"])
        self.assertFalse(self.app.get_state(False, True)["remote"]["running"])
        with patch.object(sys.modules["remote"], "lan_addresses", return_value=["192.168.1.5"]):
            self.api.set_setting("remote_enabled", True)
            state = self.app.get_state(False, True)["remote"]
        key = self.app.cfg["remote_token"]
        self.assertGreaterEqual(len(key), 30)
        self.assertTrue(state["running"])
        self.assertEqual(state["links"], [f"http://192.168.1.5:{self.app._remote_server.port}/r/{key}/"])
        self.assertNotIn("remote_token", self.app.get_state(False, True)["cfg"])   # (only inside the link)
        self.api.new_remote_link()
        self.assertNotEqual(self.app.cfg["remote_token"], key)
        self.api.set_setting("remote_enabled", False)
        self.assertFalse(self.app._remote_server.running)

    def test_what_the_phone_can_do(self) -> None:
        with patch.object(self.app, "_deck_do", return_value=(True, "Watching paused")) as deck:
            self.assertEqual(self.app._remote_do("pause", ""), (True, "Watching paused"))
        deck.assert_called_once_with("pause", "")
        self.assertEqual(self.app._remote_do("rm -rf", ""), (False, "Unknown action"))
        self.assertFalse(self.app._remote_do("profile", "ab12")[0])                  # setup profiles are off
        status = self.app._remote_status()
        self.assertIn("threshold", status)
        self.assertEqual(status["profiles"], [])

    def test_kept_on_this_pc(self) -> None:
        for key in ("remote_enabled", "remote_token", "remote_port"):
            self.assertIn(key, backup.THIS_PC_KEYS)


if __name__ == "__main__":
    unittest.main()
