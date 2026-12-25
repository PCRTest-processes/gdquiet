"""Opening GD Quiet with everything ready (app/ui/app-preload.js), and keeping the page light: the
level list's signature worked out only when it changes, and nothing always on screen repainting the
whole page every frame."""

from __future__ import annotations

import re
import sys
import unittest
from pathlib import Path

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

    def test_its_script_is_on_the_page_before_the_start(self) -> None:
        html = (UI / "index.html").read_text(encoding="utf-8")
        self.assertLess(html.index('src="app-preload.js"'), html.index('src="app-start.js"'))

    def test_each_tab_it_fetches_and_draws(self) -> None:
        js = (UI / "app-preload.js").read_text(encoding="utf-8")
        for part in ("renderHeart", "renderTracker", "renderRules", "renderPerformance", "startposLoad", "practiceLoad",
                     "goalsLoad", "adLoad", "replayPreload", "addonPreloadOne", "hr3dBuild", "renderLevels", "loadDifficultyIcons"):
            with self.subTest(part=part):
                self.assertIn(part, js)


class LoadingWindowTests(unittest.TestCase):
    def test_its_page_and_never_the_title_the_launcher_waits_for(self) -> None:
        import web_ui

        page = (UI / "splash.html").read_text(encoding="utf-8")
        self.assertIn("function setProgress(done, total, label, title, version)", page)
        self.assertNotEqual(web_ui.GDQuietWebApp.SPLASH_TITLE, web_ui.GDQuietWebApp.WINDOW_TITLE)

    def test_made_after_gd_quiets_own_window_and_not_when_starting_minimized(self) -> None:
        src = (ROOT / "app" / "web_ui.py").read_text(encoding="utf-8")
        run = src[src.index("def run_web_app"):]
        self.assertLess(run.index("GDQuietWebApp.STARTING_TITLE,"), run.index("GDQuietWebApp.SPLASH_TITLE,"))
        self.assertIn("not starts_minimized and splash_page.is_file()", run)

    def test_it_shows_the_progress_and_closes_when_gd_quiet_opens(self) -> None:
        calls = []

        class Win:
            def __init__(self, name: str) -> None:
                self.name = name

            def evaluate_js(self, code: str) -> None:
                calls.append((self.name, "js", code))

            def destroy(self) -> None:
                calls.append((self.name, "destroy"))

            def set_title(self, title: str) -> None:
                calls.append((self.name, "title", title))

            def show(self) -> None:
                calls.append((self.name, "show"))

            def minimize(self) -> None:
                pass

        _web_ui, app, done = make_app()
        try:
            app._splash = Win("splash")
            app.preload_progress(3, 12, "Heart rate", "Getting GD Quiet ready")
            self.assertTrue(calls[-1][2].startswith('setProgress(3,12,"Heart rate","Getting GD Quiet ready",'))
            app.window = Win("main")
            app._ui_ready = False
            app._show_on_ready = True
            app._bring_to_front = lambda: None
            app.ui_ready()
            order = [c[:2] for c in calls if c[1] in ("show", "destroy")]
            self.assertEqual(order, [("main", "show"), ("splash", "destroy")], "GD Quiet's window first, then the loading one goes")
            self.assertIsNone(app._splash)
            app.preload_progress(5, 12)   # (after: nothing to tell)
        finally:
            done()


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
