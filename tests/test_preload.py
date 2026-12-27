"""Opening GD Quiet with everything ready (app/ui/app-preload.js), and keeping the page light: the
level list's signature worked out only when it changes, and nothing always on screen repainting the
whole page every frame."""

from __future__ import annotations

import re
import sys
import unittest
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parent.parent
UI = ROOT / "app" / "ui"
sys.path.insert(0, str(ROOT / "app"))
import _isolation  # noqa: E402,F401

from _helpers import BASE_CONFIG, make_app  # noqa: E402


class PreloadTests(unittest.TestCase):
    def test_everything_is_ready_before_the_window_says_so(self) -> None:
        start = (UI / "app-start.js").read_text(encoding="utf-8")
        ready = start[start.index('addEventListener("pywebviewready"'):]
        self.assertLess(ready.index("await preloadAll("), ready.index("ui_ready()"))
        self.assertLess(ready.index("applyState(first)"), ready.index("await preloadAll("))

    def test_the_preload_never_holds_the_window_back_long(self) -> None:
        import web_ui

        js = (UI / "app-preload.js").read_text(encoding="utf-8")
        app_cap = int(re.search(r"PRELOAD_MAX_MS = (\d+)", js).group(1))
        addons_cap = int(re.search(r"PRELOAD_ADDONS_MAX_MS = (\d+)", js).group(1))
        self.assertLessEqual(app_cap, 10000)
        self.assertLessEqual(addons_cap, 10000)
        # (Both, the wait for the add-ons' scripts and the page's own loading: well inside the
        # fallback that shows the window anyway.)
        self.assertLess((app_cap + addons_cap + 2000) / 1000 + 3, web_ui.GDQuietWebApp.UI_READY_FALLBACK_S)
        self.assertIn("Promise.race", js)

    def test_gd_quiets_own_tabs_first_then_the_add_ons(self) -> None:
        js = (UI / "app-preload.js").read_text(encoding="utf-8")
        self.assertLess(js.index("await Promise.race([Promise.allSettled(jobs)"), js.index("addonPreloadOne("))
        self.assertIn("for (let i = 0; i < addons.length; i++)", js)   # (one after another)

    def test_how_much_of_it_is_yours_to_pick(self) -> None:
        """The console's `preload` (what each one loads, on the page itself: test_page_smoke.py)."""
        import config

        js = (UI / "app-preload.js").read_text(encoding="utf-8")
        self.assertEqual(config.DEFAULT_CONFIG["preload"], "all")
        self.assertLess(js.index("loadDifficultyIcons()"), js.index('if (much === "off") return;'), "the faces are everywhere: always loaded")
        self.assertLess(js.index('if (much === "off") return;'), js.index("GD Quiet's own tabs ----"))
        self.assertLess(js.index("await Promise.race([Promise.allSettled(jobs)"), js.index('if (much === "tabs") return;'))
        self.assertLess(js.index('if (much === "tabs") return;'), js.index("addonPreloadOne("))

    def test_its_script_is_on_the_page_before_the_start(self) -> None:
        html = (UI / "index.html").read_text(encoding="utf-8")
        self.assertLess(html.index('src="app-preload.js"'), html.index('src="app-start.js"'))

    def test_each_tab_it_fetches_and_draws(self) -> None:
        js = (UI / "app-preload.js").read_text(encoding="utf-8")
        for part in ("renderHeart", "renderRules", "renderPerformance", "startposLoad", "practiceLoad",
                     "goalsLoad", "adLoad", "replayPreload", "addonPreloadOne", "hr3dBuild", "renderLevels", "loadDifficultyIcons"):
            with self.subTest(part=part):
                self.assertIn(part, js)


class SaidInTheLoadingWindowTests(unittest.TestCase):
    """What the page says it's getting ready reaches the launcher's window (opening.py; the window
    itself: test_opening.py)."""

    def test_each_tab_then_each_add_on_until_the_window_is_up(self) -> None:
        import web_ui

        said = []
        _web_ui, app, done = make_app()
        try:
            with patch.object(web_ui.opening, "report", lambda *a: said.append(a)):
                app.preload_progress("tabs", 3, 12, "Goals")
                app.preload_progress("addons", 0, 2, "Phone")
                app.preload_progress("window", 1, 2, "not the page's to say")
                app.preload_progress("tabs", "x", None, 5)
                app._ui_ready = True
                app.preload_progress("tabs", 12, 12, "late")
        finally:
            done()
        self.assertEqual(said, [("tabs", 3, 12, "Goals"), ("addons", 0, 2, "Phone")])

    def test_a_slow_tab_never_takes_it_back_from_the_add_ons(self) -> None:
        js = (UI / "app-preload.js").read_text(encoding="utf-8")
        self.assertLess(js.index("moved = true;"), js.index('say("addons", i'))
        self.assertIn('if (!moved) say("tabs"', js)


class LightPageTests(unittest.TestCase):
    def test_the_levels_signature_is_worked_out_only_when_they_change(self) -> None:
        cfg = dict(BASE_CONFIG)
        cfg["level_profiles"] = {f"id:{i}": {"name": f"Level {i}", "level_id": str(i), "gd_attempts": i * 10, "gd_best": 50.0} for i in range(1, 40)}
        _web_ui, app, done = make_app(cfg)
        try:
            first = app.get_state(False, True)
            self.assertEqual(len(first["levels"]), 39)
            memo = app._levels_sig_memo
            second = app.get_state(False, True)
            self.assertIs(app._levels_sig_memo, memo, "the same list: its signature not worked out again")
            self.assertEqual(first["levels_sig"], second["levels_sig"])
        finally:
            done()

    def test_nothing_always_on_screen_repaints_every_frame(self) -> None:
        css = (UI / "styles.css").read_text(encoding="utf-8")
        tag = re.search(r"\.limited-tag\{[^}]*\}", css).group(0)
        self.assertNotIn("animation", tag, "the sidebar's Limited tag: a moving background there repainted the whole page")
        snow = re.search(r"@keyframes rp-banner-snow\{.*?\}\}", css).group(0)
        self.assertIn("transform", snow)
        self.assertNotIn("background-position", snow)


if __name__ == "__main__":
    unittest.main()
