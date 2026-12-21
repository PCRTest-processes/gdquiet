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
import qr  # noqa: E402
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
                                          lambda what, arg: (self.done.append((what, arg)) or True, "Done"), "<p>remote</p>",
                                          b"\x89PNG-logo")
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

    def test_the_logo_needs_the_key_too(self) -> None:
        status, body, headers = self.get(f"/r/{self.KEY}/logo.png")
        self.assertEqual((status, body, headers.get("Content-Type")), (200, b"\x89PNG-logo", "image/png"))
        self.assertEqual(headers.get("X-Content-Type-Options"), "nosniff")
        self.assertIn("img-src 'self'", self.get(f"/r/{self.KEY}/")[2].get("Content-Security-Policy", ""))
        self.assertEqual(self.get("/r/wrong-key/logo.png")[0], 404)
        self.assertEqual(self.get("/logo.png")[0], 404)

    def test_it_can_go_on_the_home_screen(self) -> None:
        status, body, headers = self.get(f"/r/{self.KEY}/manifest.webmanifest")
        self.assertEqual((status, headers.get("Content-Type")), (200, "application/manifest+json"))
        manifest = json.loads(body)
        self.assertEqual((manifest["start_url"], manifest["display"]), ("./", "standalone"))
        self.assertEqual(manifest["icons"][0]["src"], "logo.png")                # (relative: under the key)
        self.assertIn("manifest-src 'self'", headers.get("Content-Security-Policy", ""))
        self.assertEqual(json.loads(self.get(f"/r/{self.KEY}/strings")[1]), {"lang": "en", "strings": {}})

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

    def test_guessing_the_key_gets_shut_out_but_the_right_key_still_works(self) -> None:
        for _ in range(remote.BAD_KEY_LIMIT):
            self.get("/r/guess/")
        self.assertEqual(self.get("/r/another-guess/")[0], 429)       # wrong keys: shut out for a while
        self.assertEqual(self.get(f"/r/{self.KEY}/state")[0], 200)    # the real phone isn't

    def test_a_phones_own_icon_requests_never_count(self) -> None:
        # iPhones ask for these on every load: they shut the real phone out after a few reloads.
        for _ in range(remote.BAD_KEY_LIMIT * 2):
            for path in ("/favicon.ico", "/apple-touch-icon.png", "/apple-touch-icon-precomposed.png"):
                self.assertEqual(self.get(path)[0], 404)
        self.assertEqual(self.get("/r/one-wrong-guess/")[0], 404)     # not 429: none of those counted

    def test_a_port_in_use_is_skipped_not_shared(self) -> None:
        import socket

        taken = socket.socket()
        taken.bind(("127.0.0.1", 0))
        taken.listen()
        self.addCleanup(taken.close)
        port = taken.getsockname()[1]
        other = remote.RemoteServer(lambda: self.KEY, dict, lambda w, a: (True, ""), "")
        self.addCleanup(other.stop)
        self.assertNotEqual(other.start(port=port, tries=5), port)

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

    def test_the_qr_code_is_of_a_link_shown(self) -> None:
        self.assertEqual(self.api.get_remote_qr(), {"link": "", "svg": ""})          # off: nothing to show
        with patch.object(sys.modules["remote"], "lan_addresses", return_value=["192.168.1.5", "10.0.0.7"]):
            self.api.set_setting("remote_enabled", True)
            links = self.app.get_state(False, True)["remote"]["links"]
            first = self.api.get_remote_qr()
            second = self.api.get_remote_qr(links[1])
            other = self.api.get_remote_qr("http://evil.example/")                  # not one of them: the first
        self.assertEqual(first, {"link": links[0], "svg": qr.svg(links[0], border=3)})
        self.assertEqual(second["link"], links[1])
        self.assertTrue(second["svg"].startswith("<svg "))
        self.assertEqual(other["link"], links[0])

    def test_the_phone_page_follows_the_theme(self) -> None:
        for theme, shown in (("light", "light"), ("system", "system"), ("dark", "dark"), ("neon", "dark")):
            self.app.cfg["theme"] = theme
            self.assertEqual(self.app._remote_status()["theme"], shown)

    def test_the_real_page_and_logo(self) -> None:
        page = self.app._remote_page()
        self.assertIn('data-theme="light"', page)              # GD Quiet's light colors are in it
        self.assertIn("s.theme", page)                         # ... and it follows the setting
        self.assertNotRegex(page, r"(?:src|href)=\"(?:https?:)?//")   # nothing from the internet
        self.assertTrue(self.app._remote_logo().startswith(b"\x89PNG"))

    def test_the_phone_page_is_in_gd_quiets_language(self) -> None:
        self.assertEqual(self.app._remote_strings(), {"lang": "en", "strings": {}})
        self.assertEqual(self.app._remote_status()["lang"], "en")
        table = json.loads((APP_DIR.parent / "languages" / "es.json").read_text(encoding="utf-8"))
        pack = {"version": "x", "strings": table}
        self.app.cfg["language"] = "es"
        with patch.object(sys.modules["languages"], "load_pack", return_value=pack):
            got = self.app._remote_strings()
            self.assertEqual(self.app._remote_status()["lang"], "es")
            self.assertEqual(got["strings"]["Mute now"], table["Mute now"])
            self.assertNotIn("Reset all settings", got["strings"])              # only what the page has
            with patch.object(self.app, "_deck_do", return_value=(True, "Watching paused")):
                self.assertEqual(self.app._remote_do("pause", ""), (True, table["Watching paused"]))
            with patch.object(self.app, "_deck_do", return_value=(True, "Mute at 55%")):
                self.assertEqual(self.app._remote_do("threshold", "up")[1], table["Mute at {0}%"].replace("{0}", "55"))
            # Only the phone's own patterns: a short entry like "{0}s" never rewrites other text.
            with patch.object(self.app, "_deck_do", return_value=(True, "Ran My rules")):
                want = table["Ran {0}"].replace("{0}", "My rules") if "Ran {0}" in table else "Ran My rules"
                self.assertEqual(self.app._remote_do("pause", "")[1], want)
            with patch.object(self.app, "_deck_do", return_value=(True, "Clips are still going strong")):
                self.assertEqual(self.app._remote_do("pause", "")[1], "Clips are still going strong")
            with patch.object(self.app, "_deck_do", return_value=(True, "Something new")):
                self.assertEqual(self.app._remote_do("pause", "")[1], "Something new")   # not in the table: English

    def test_every_piece_of_the_phone_page_is_translated(self) -> None:
        import re

        page = self.app._remote_page()
        keys = set(re.findall(r"\bdata-t>([^<]+)<", page))
        keys |= set(re.findall(r'aria-label="([^"]+)"[^>]*data-t-label', page))
        keys |= set(re.findall(r'\bt\("((?:[^"\\]|\\.)+)"', page))
        for inner in re.findall(r"\bt\(([^()]*\?[^()]*)\)", page):
            keys |= set(re.findall(r'"([^"]+)"', inner))
        self.assertGreater(len(keys), 25)
        for code in ("es", "pt"):
            table = json.loads((APP_DIR.parent / "languages" / f"{code}.json").read_text(encoding="utf-8"))
            self.assertEqual(sorted(k for k in keys if k not in table), [], code)

    def test_kept_on_this_pc_and_hidden_on_the_developer_page(self) -> None:
        for key in ("remote_enabled", "remote_token", "remote_port"):
            self.assertIn(key, backup.THIS_PC_KEYS)
        import app_dev

        self.app.cfg["remote_token"] = "s3cret-phone-key-value"
        self.assertNotIn("s3cret-phone-key-value", app_dev.dev_settings_text(dict(self.app.cfg)))

    def test_the_mute_pct_is_the_levels_own_when_it_has_one(self) -> None:
        cfg = self.app.cfg
        cfg.update({"level_label_enabled": True, "level_overall_mute": False, "mute_at_percent": 50.0,
                    "level_profiles": {"id:1": {"name": "Bloodbath", "level_id": "1", "enabled": True, "mute_at_percent": 80.0}}})
        self.app._active_level_key, self.app._active_level_name = "id:1", "Bloodbath (1)"
        self.assertEqual(self.app._remote_status()["threshold"], 80.0)
        with patch.object(self.app, "set_threshold") as set_pct:
            self.app._deck_do("threshold", "up")
        import app_deck

        self.assertEqual(set_pct.call_args.args[0], 80.0 + app_deck.THRESHOLD_STEP)   # from the level's 80, not the overall 50

    def test_a_new_port_restarts_it_even_after_it_failed(self) -> None:
        self.app.cfg["remote_enabled"], self.app.cfg["remote_token"] = True, "k" * 32
        with patch.object(self.app, "_start_remote") as start, patch.object(self.app, "_stop_remote"):
            self.api.set_setting("remote_port", 19100)
        start.assert_called_once()

    def test_reset_all_settings_stops_it(self) -> None:
        with patch.object(sys.modules["remote"], "lan_addresses", return_value=[]):
            self.api.set_setting("remote_enabled", True)
        self.assertTrue(self.app._remote_server.running)
        self.app.cfg["remote_enabled"] = False                      # (what a reset leaves)
        self.app._apply_after_settings_change()
        self.assertFalse(self.app._remote_server.running)


if __name__ == "__main__":
    unittest.main()
