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
        self.assertLess(ready.index("await preloadAll("), ready.index("await paintUnseen()"))
        self.assertLess(ready.index("await paintUnseen()"), ready.index("ui_ready()"))
        self.assertLess(ready.index("applyState(first)"), ready.index("await preloadAll("))

    def test_the_preload_never_holds_the_window_back_long(self) -> None:
        import web_ui

        js = (UI / "app-preload.js").read_text(encoding="utf-8")
        app_cap = int(re.search(r"PRELOAD_MAX_MS = (\d+)", js).group(1))
        addons_cap = int(re.search(r"PRELOAD_ADDONS_MAX_MS = (\d+)", js).group(1))
        paint_cap = int(re.search(r"PAINT_MAX_MS = (\d+)", js).group(1))
        self.assertLessEqual(app_cap, 10000)
        self.assertLessEqual(addons_cap, 10000)
        # (Both, the wait for the add-ons' scripts and the page's own loading: well inside the
        # fallback that shows the window anyway.)
        self.assertLess((app_cap + addons_cap + paint_cap + 2000) / 1000 + 3, web_ui.GDQuietWebApp.UI_READY_FALLBACK_S)
        self.assertIn("Promise.race", js)
        # With every tab opened once ("full"), which waits longer. The launcher gives up on a GD Quiet
        # that says nothing for a minute, and that says which tab it's at.
        import launcher

        every_cap, tab_cap = (int(re.search(rf"{name} = (\d+)", js).group(1)) for name in ("PRELOAD_EVERY_MAX_MS", "PRELOAD_TAB_MAX_MS"))
        longest = (app_cap + every_cap + 2 * tab_cap + paint_cap + 2000) / 1000 + 3
        self.assertLess(longest, web_ui.GDQuietWebApp.UI_READY_EVERY_TAB_S)
        self.assertLess(web_ui.GDQuietWebApp.UI_READY_EVERY_TAB_S, launcher.APP_SILENT_S)

    def test_every_tab_only_goes_by_behind_the_loading_window(self) -> None:
        """Opened one after another, they'd all be seen if the page loaded again with GD Quiet open."""
        js = (UI / "app-preload.js").read_text(encoding="utf-8")
        self.assertIn('const full = much === "full" && Boolean(a.draw_unseen && await a.draw_unseen());', js)
        self.assertIn('if (page === "replay") document.querySelectorAll(".view")', js, "GD Replay isn't started, or marked as watched")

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

    def test_picking_something_else_sets_the_bars_pace(self) -> None:
        """However it's changed: its page, the console, everything reset (opening.preload_changed: test_opening.py)."""
        import web_ui

        told = []
        _web_ui, app, done = make_app()
        try:
            with patch.object(web_ui.opening, "preload_changed", lambda before, now, addons: told.append((before, now)) if before != now else None):
                app.set_setting("preload", "full")
                app.set_setting("preload", "all of it")   # (not one of them)
                app.set_setting("theme", "light")
                app.set_setting("preload", "off")
                app.reset_defaults()
        finally:
            done()
        self.assertEqual(told, [("all", "full"), ("full", "off"), ("off", "all")])

    def test_a_slow_tab_never_takes_it_back_from_the_add_ons(self) -> None:
        js = (UI / "app-preload.js").read_text(encoding="utf-8")
        js = js[js.index("async function preloadAll("):]
        self.assertLess(js.index("moved = true;"), js.index('say("addons", i'))
        self.assertIn('if (!moved) say("tabs"', js)


class NothingPopsInTests(unittest.TestCase):
    """The window opens complete: your role is known, and the page is drawn while it's still hidden."""

    def test_your_role_is_waited_for_but_not_long(self) -> None:
        import time

        _web_ui, app, done = make_app()
        try:
            asked: list = []

            def ask(after: float | None, known: dict) -> None:
                app._addon_staff, app._addon_staff_busy, start = None, False, time.monotonic()

                def status() -> dict:
                    asked.append(1)
                    app._addon_staff_busy = after is not None
                    if after is not None and time.monotonic() - start >= after:
                        app._addon_staff, app._addon_staff_busy = ("me", known), False
                    return {}

                app._discord_status = status

            with patch.object(app.auth, "user_id", return_value=""):
                self.assertFalse(app.preload_account())   # signed out: nothing to wait for
                self.assertEqual(asked, [])
            with patch.object(app.auth, "user_id", return_value="me"), patch.object(type(app), "ACCOUNT_WAIT_S", 0.4):
                ask(0.1, {"staff": True})
                self.assertTrue(app.preload_account())
                ask(0.1, {})
                self.assertFalse(app.preload_account())   # the helper didn't answer
                for after in (None, 60.0):                # never asked (offline), or no answer in time
                    ask(after, {})
                    began = time.monotonic()
                    self.assertFalse(app.preload_account())
                    self.assertLess(time.monotonic() - began, 3.0)
        finally:
            done()

    def test_the_page_is_drawn_before_its_window_shows(self) -> None:
        import types

        _web_ui, app, done = make_app()
        try:
            self.assertFalse(app.draw_unseen())   # (no window)
            controller = types.SimpleNamespace(IsVisible=False)
            field = types.SimpleNamespace(GetValue=lambda _view: controller)
            view = types.SimpleNamespace(GetType=lambda: types.SimpleNamespace(GetField=lambda name, _how: field if name == "_coreWebView2Controller" else None))
            ran: list = []
            form = types.SimpleNamespace(browser=types.SimpleNamespace(webview=view), Invoke=lambda work: ran.append(work()))
            system = types.ModuleType("System")
            system.Func, system.Type = {None: lambda work: work}, None
            reflection = types.ModuleType("System.Reflection")
            reflection.BindingFlags = types.SimpleNamespace(NonPublic=32, Instance=4)
            forms = types.ModuleType("webview.platforms.winforms")
            forms.BrowserView = types.SimpleNamespace(instances={"master": form})
            app.window = types.SimpleNamespace(uid="master")
            with patch.dict(sys.modules, {"System": system, "System.Reflection": reflection, "webview.platforms.winforms": forms}):
                self.assertTrue(app.draw_unseen())
                self.assertTrue(controller.IsVisible)
                app.window = types.SimpleNamespace(uid="another")
                self.assertFalse(app.draw_unseen())   # it can't: the page is drawn as the window shows, as before
                app._ui_ready = True
                self.assertFalse(app.draw_unseen())
            self.assertEqual(len(ran), 1)
        finally:
            app.window = None
            done()

    def test_the_library_still_has_what_that_needs(self) -> None:
        """(Its own name for the page's engine: a newer one could call it something else.)"""
        import importlib.util

        folder = Path(importlib.util.find_spec("webview").origin).parent / "lib"
        control = next(folder.rglob("Microsoft.Web.WebView2.WinForms.dll")).read_bytes()
        self.assertIn(b"_coreWebView2Controller", control)

    def test_the_page_waits_for_its_pictures_but_not_long(self) -> None:
        js = (UI / "app-preload.js").read_text(encoding="utf-8")
        paint = js[js.index("async function paintUnseen()"):js.index("async function preloadAll(")]
        for part in ("document.hidden && !late", "document.fonts.ready", ".decode()", "requestAnimationFrame", "preloadWait(PAINT_MAX_MS)"):
            self.assertIn(part, paint)
        self.assertIn('[t("Your account"), () => preloadAccount(a)]', js)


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
