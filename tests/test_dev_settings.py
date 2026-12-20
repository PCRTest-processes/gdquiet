"""Developer settings: right-click Settings in the sidebar to show the Developer tab."""

from __future__ import annotations

import json
import re
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "app"))
sys.path.insert(0, str(Path(__file__).resolve().parent))

import _isolation  # noqa: E402,F401

from _helpers import make_app  # noqa: E402

import app_dev  # noqa: E402
import config  # noqa: E402
from diagnostics import log  # noqa: E402

UI = Path(__file__).resolve().parent.parent / "app" / "ui"


class DevSettingsTests(unittest.TestCase):
    def setUp(self) -> None:
        cfg = dict(config.DEFAULT_CONFIG, obs_ws_password_enc="secret-blob", deck_token="tok", rules_webhook_enc="")
        self.web_ui, self.app, self.done = make_app(cfg)
        self.api = self.web_ui.WebApi(self.app)

    def tearDown(self) -> None:
        self.done()

    def test_off_by_default_and_shows_nothing(self) -> None:
        self.assertFalse(self.api.get_state()["cfg"]["dev_settings"])
        info = self.api.get_dev_info()
        self.assertFalse(info["ok"])
        self.assertEqual((info["log"], info["settings"]), ([], ""))

    def test_on_shows_the_log_and_settings_without_secrets(self) -> None:
        self.api.set_setting("dev_settings", True)
        log().info("dev tab test line")
        info = self.api.get_dev_info()
        self.assertTrue(info["ok"])
        self.assertTrue(any("dev tab test line" in line for line in info["log"]))
        shown = json.loads(info["settings"])
        self.assertEqual(shown["obs_ws_password_enc"], "(hidden)")
        self.assertEqual(shown["deck_token"], "(hidden)")
        self.assertEqual(shown["rules_webhook_enc"], "")   # empty: nothing to hide
        self.assertTrue(shown["dev_settings"])
        self.assertNotIn("secret-blob", info["settings"])
        self.assertNotIn('"tok"', info["settings"])

    def test_only_a_real_on_off_value(self) -> None:
        self.api.set_setting("dev_settings", "true")
        self.assertFalse(self.app.cfg["dev_settings"])

    def test_inspect_needs_developer_settings_on(self) -> None:
        self.assertFalse(app_dev.dev_inspect_on({"dev_settings": False, "dev_inspect": True}))
        self.assertFalse(app_dev.dev_inspect_on({"dev_settings": True, "dev_inspect": False}))
        self.assertTrue(app_dev.dev_inspect_on({"dev_settings": True, "dev_inspect": True}))
        self.api.set_setting("dev_settings", True)
        self.assertFalse(self.api.get_dev_info()["inspect_now"])


class DevPageTests(unittest.TestCase):
    html = (UI / "index.html").read_text(encoding="utf-8")
    js = (UI / "app-dev.js").read_text(encoding="utf-8")

    def test_developer_tab_sits_under_settings_and_starts_hidden(self) -> None:
        nav = self.html[self.html.index("<nav>"):self.html.index("</nav>")]
        buttons = re.findall(r'data-page="(\w+)"[^>]*', nav)
        self.assertEqual(buttons[-2:], ["dev", "owner"])   # (Creator tools, the developer's account only, after it)
        self.assertRegex(nav, r'<button[^>]*data-page="dev"[^>]*data-parent="settings"[^>]*\bhidden\b')
        self.assertIn('id="view-dev"', self.html)

    def test_right_click_on_settings_opens_the_menu(self) -> None:
        self.assertIn('nav button[data-page="settings"]', self.js)
        self.assertIn('"contextmenu"', self.js)
        self.assertIn("e.preventDefault()", self.js)
        self.assertIn('id="nav-ctx"', self.html)

    def test_script_is_loaded_and_started(self) -> None:
        self.assertIn('<script src="app-dev.js"></script>', self.html)
        self.assertIn('<script src="app-nav.js"></script>', self.html)
        start = (UI / "app-start.js").read_text(encoding="utf-8")
        self.assertIn("devBind();", start)

    def test_dev_tab_is_not_in_the_sidebar_hide_list(self) -> None:
        state_js = (UI / "app-state.js").read_text(encoding="utf-8")
        self.assertIn("!NAV_SETTINGS_PARTS.includes(b.dataset.page)", state_js)


if __name__ == "__main__":
    unittest.main()
