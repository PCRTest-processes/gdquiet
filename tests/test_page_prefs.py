"""8.2.6: the page's small choices (folded and hidden level categories, open sidebar
groups...) are kept in GD Quiet's settings, because WebView2 runs in private mode and
empties the page's storage at every start. And Windows notifications say "GD Quiet"."""

from __future__ import annotations

import re
import sys
import unittest
from pathlib import Path
from unittest.mock import MagicMock, patch

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "app"))
sys.path.insert(0, str(Path(__file__).resolve().parent))

import _isolation  # noqa: E402,F401

from _helpers import make_app  # noqa: E402

import config  # noqa: E402

UI = Path(__file__).resolve().parent.parent / "app" / "ui"


class PagePrefsTests(unittest.TestCase):
    def setUp(self) -> None:
        self.w, self.app, self.done = make_app(dict(config.DEFAULT_CONFIG))

    def tearDown(self) -> None:
        self.done()

    def test_saved_and_given_back(self) -> None:
        self.assertEqual(self.app.get_page_prefs(), {})
        self.assertTrue(self.app.set_page_pref("gdq-closed-categories", '["Extreme"]'))
        self.assertTrue(self.app.set_page_pref("gdq-hidden-categories", '["Practice"]'))
        self.assertEqual(self.app.get_page_prefs(),
                         {"gdq-closed-categories": '["Extreme"]', "gdq-hidden-categories": '["Practice"]'})
        self.assertEqual(self.app.cfg["page_prefs"]["gdq-closed-categories"], '["Extreme"]')

    def test_a_copy_is_given(self) -> None:
        self.app.set_page_pref("gdq-nav-open", '["levels"]')
        self.app.get_page_prefs()["gdq-nav-open"] = "changed"
        self.assertEqual(self.app.get_page_prefs()["gdq-nav-open"], '["levels"]')

    def test_cleared_with_none(self) -> None:
        self.app.set_page_pref("gdq-sp-hide-done", "1")
        self.assertTrue(self.app.set_page_pref("gdq-sp-hide-done", None))
        self.assertEqual(self.app.get_page_prefs(), {})

    def test_bad_keys_and_values_are_refused(self) -> None:
        for key in ("", "theme", "level_profiles", "gdq-" + "x" * 70, "gdq-<b>", ["gdq-a"], 5, None):
            with self.subTest(key=key):
                self.assertFalse(self.app.set_page_pref(key, "1"))
        for value in (5, ["a"], {"a": 1}, "x" * 20001):
            with self.subTest(value=type(value).__name__):
                self.assertFalse(self.app.set_page_pref("gdq-a", value))
        self.assertEqual(self.app.get_page_prefs(), {})

    def test_number_of_keys_is_capped(self) -> None:
        for i in range(self.app.PAGE_PREF_KEYS):
            self.assertTrue(self.app.set_page_pref(f"gdq-k{i}", "1"))
        self.assertFalse(self.app.set_page_pref("gdq-one-more", "1"))
        self.assertTrue(self.app.set_page_pref("gdq-k0", "2"))   # changing one still works

    def test_page_cant_overwrite_it_as_a_setting(self) -> None:
        self.app.set_page_pref("gdq-nav-open", "[]")
        self.app.set_setting("page_prefs", {"gdq-nav-open": "x" * 50000})
        self.assertEqual(self.app.get_page_prefs(), {"gdq-nav-open": "[]"})

    def test_through_the_page_api(self) -> None:
        from web_api import WebApi

        api = WebApi(self.app)
        self.assertTrue(api.set_page_pref("gdq-open-startpos", '["id:1"]'))
        self.assertEqual(api.get_page_prefs(), {"gdq-open-startpos": '["id:1"]'})

    def test_loads_from_the_settings_file(self) -> None:
        ok, value = config.checked_setting("page_prefs", {"gdq-a": "1"})
        self.assertTrue(ok)
        self.assertEqual(value, {"gdq-a": "1"})
        ok, _ = config.checked_setting("page_prefs", ["gdq-a"])
        self.assertFalse(ok)


class PageScriptTests(unittest.TestCase):
    def test_page_storage_goes_through_the_saved_copy(self) -> None:
        # Only app.js (the helpers) and the language (read before GD Quiet answers, and
        # kept in the settings anyway) touch localStorage directly.
        for path in UI.glob("app*.js"):
            if path.name in ("app.js", "app-i18n.js"):
                continue
            with self.subTest(file=path.name):
                self.assertNotIn("localStorage", path.read_text(encoding="utf-8"))

    def test_choices_are_put_back_before_anything_is_drawn(self) -> None:
        start = (UI / "app-start.js").read_text(encoding="utf-8")
        ready = start[start.index('addEventListener("pywebviewready"'):]
        self.assertLess(ready.index("await prefsLoad()"), ready.index("bindEvents()"))
        self.assertLess(ready.index("await prefsLoad()"), ready.index("get_state("))
        app = (UI / "app.js").read_text(encoding="utf-8")
        body = app[app.index("async function prefsLoad"):]
        for reader in ("levelPrefsRead()", "navPrefsRead()", "spPrefsRead()"):
            self.assertIn(reader, body[:body.index("\n}\n")])

    def test_every_saved_key_is_a_valid_name(self) -> None:
        keys = set()
        for path in UI.glob("app*.js"):
            text = path.read_text(encoding="utf-8")
            keys.update(re.findall(r'pref(?:Set|Get|Json)\("([^"]+)"', text))
        keys.add("gdq-clipcheck")
        self.assertTrue(keys)
        for key in keys:
            with self.subTest(key=key):
                self.assertRegex(key, r"^gdq-[a-z0-9-]+$")
                self.assertLessEqual(len(key), 64)


class NotificationNameTests(unittest.TestCase):
    def test_name_and_icon_are_registered(self) -> None:
        import app_notify

        winreg = MagicMock()
        winreg.CreateKeyEx.return_value.__enter__.return_value = "KEY"
        with patch.dict(sys.modules, {"winreg": winreg}), patch.object(app_notify.os, "name", "nt"):
            self.assertTrue(app_notify.register_app_name("gdquiet.desktop.app"))
        path = winreg.CreateKeyEx.call_args[0][1]
        self.assertEqual(path, r"Software\Classes\AppUserModelId\gdquiet.desktop.app")
        values = {c[0][1]: c[0][4] for c in winreg.SetValueEx.call_args_list}
        self.assertEqual(values["DisplayName"], "GD Quiet")
        icon = Path(values["IconUri"])
        self.assertTrue(icon.is_file())
        self.assertEqual(icon.parent, config.app_data_dir())

    def test_a_failure_never_stops_the_start(self) -> None:
        import app_notify

        winreg = MagicMock()
        winreg.CreateKeyEx.side_effect = OSError("denied")
        with patch.dict(sys.modules, {"winreg": winreg}), patch.object(app_notify.os, "name", "nt"):
            self.assertFalse(app_notify.register_app_name())

    def test_started_with_the_same_id(self) -> None:
        main = (Path(__file__).resolve().parent.parent / "app" / "gdquiet.py").read_text(encoding="utf-8")
        import app_notify
        import taskbar

        self.assertEqual((app_notify.APP_USER_MODEL_ID, taskbar.APP_ID), ("gdquiet.desktop.app", "gdquiet.desktop.app"))
        self.assertIn("SetCurrentProcessExplicitAppUserModelID(APP_ID)", main)
        self.assertIn("register_app_name(APP_ID)", main)


if __name__ == "__main__":
    unittest.main()
