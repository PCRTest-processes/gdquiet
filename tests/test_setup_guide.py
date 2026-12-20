"""The setup guide (app/ui/app-guide.js): shown on a new install's first start only. Anyone
updating (settings saved before the guide existed) never sees it unless they ask for it."""

from __future__ import annotations

import json
import re
import sys
import unittest
from pathlib import Path

APP_DIR = Path(__file__).resolve().parent.parent / "app"
sys.path.insert(0, str(APP_DIR))
import _isolation  # noqa: E402,F401  (temp APPDATA, no log file, no game access, no online calls)
from _helpers import make_app  # noqa: E402

import config  # noqa: E402
from app_helpers import RESET_KEEPS_KEYS  # noqa: E402


class WhoSeesItTests(unittest.TestCase):
    def tearDown(self) -> None:
        config.config_path().unlink(missing_ok=True)

    def test_a_new_install_sees_it(self) -> None:
        config.config_path().unlink(missing_ok=True)
        self.assertFalse(config.load_config()["first_guide_done"])

    def test_someone_updating_never_does(self) -> None:
        # Settings saved by any earlier version (no "first_guide_done" in them).
        config.config_path().write_text(json.dumps({"mute_at_percent": 60.0, "selected_apps": ["spotify.exe"]}),
                                        encoding="utf-8")
        self.assertTrue(config.load_config()["first_guide_done"])

    def test_closing_it_before_finishing_shows_it_again_next_start(self) -> None:
        config.config_path().write_text(json.dumps({"first_guide_done": False}), encoding="utf-8")
        self.assertFalse(config.load_config()["first_guide_done"])

    def test_reset_all_settings_doesnt_bring_it_back(self) -> None:
        self.assertIn("first_guide_done", RESET_KEEPS_KEYS)

    def test_settings_can_show_it_again(self) -> None:
        web_ui, app, done = make_app()
        try:
            api = web_ui.WebApi(app)
            api.set_setting("first_guide_done", True)
            self.assertTrue(app.get_state(False, True)["cfg"]["first_guide_done"])
            api.set_setting("first_guide_done", False)            # Troubleshooting > Setup guide > Show
            self.assertFalse(app.get_state(False, True)["cfg"]["first_guide_done"])
        finally:
            done()


class PageTests(unittest.TestCase):
    def test_every_step_is_on_the_page(self) -> None:
        js = (APP_DIR / "ui" / "app-guide.js").read_text(encoding="utf-8")
        html = (APP_DIR / "ui" / "index.html").read_text(encoding="utf-8")
        steps = json.loads(re.search(r"const GUIDE_STEPS = (\[[^\]]*\]);", js).group(1))
        self.assertEqual(steps[0], "welcome")
        self.assertEqual(steps[-1], "done")
        for step in steps:
            self.assertIn(f'data-step="{step}"', html)
        for ident in re.findall(r'\$\("([a-z0-9-]+)"\)', js):
            self.assertIn(f'id="{ident}"', html, ident)
        self.assertIn('<script src="app-guide.js"></script>', html)
        self.assertIn("guideBind();", (APP_DIR / "ui" / "app-start.js").read_text(encoding="utf-8"))
        self.assertIn("renderGuide(state);", (APP_DIR / "ui" / "app-state.js").read_text(encoding="utf-8"))

    def test_it_only_changes_settings_through_the_usual_calls(self) -> None:
        js = (APP_DIR / "ui" / "app-guide.js").read_text(encoding="utf-8")
        calls = set(re.findall(r"a\.([a-z_]+)\(", js))
        self.assertEqual(calls, {"set_setting", "set_threshold", "toggle_screen_test"})


if __name__ == "__main__":
    unittest.main()
