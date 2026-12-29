"""8.2.0: Windows notifications, the light theme and text size, settings search, the
keyboard shortcuts list, Troubleshooting (reset keeps your things, with Undo), and the
Tests / Dependabot setup."""

from __future__ import annotations

import json
import sys
import unittest
from pathlib import Path
from unittest.mock import MagicMock, patch

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "app"))
sys.path.insert(0, str(ROOT / "tests"))

import _isolation  # noqa: E402,F401

from _helpers import make_app  # noqa: E402

import app_notify  # noqa: E402
import config  # noqa: E402

UI = ROOT / "app" / "ui"
HTML = (UI / "index.html").read_text(encoding="utf-8")
CSS = (UI / "styles.css").read_text(encoding="utf-8")
JS = "\n".join(p.read_text(encoding="utf-8") for p in sorted(UI.glob("app*.js")) if "lang" not in p.name)


class NotifyTests(unittest.TestCase):
    def setUp(self) -> None:
        _web_ui, self.app, self.done = make_app(dict(config.DEFAULT_CONFIG))
        self.app.tray_icon = MagicMock()
        self.app._game_in_front = lambda: False   # (tests that need it patch it back)

    def tearDown(self) -> None:
        self.done()

    def test_only_while_the_window_is_out_of_sight(self) -> None:
        with patch.object(self.app, "_window_out_of_sight", return_value=False):
            self.assertFalse(self.app._notify("best", "New best!", "New best on {0}: {1}%", "Bloodbath", "50"))
        with patch.object(self.app, "_window_out_of_sight", return_value=True):
            self.assertTrue(self.app._notify("best", "New best!", "New best on {0}: {1}%", "Bloodbath", "50"))
        self.app.tray_icon.notify.assert_called_once_with("New best on Bloodbath: 50%", "New best!")

    def test_each_kind_can_be_switched_off_and_a_burst_is_one(self) -> None:
        with patch.object(self.app, "_window_out_of_sight", return_value=True):
            self.app.cfg["notify_goal"] = False
            self.assertFalse(self.app._notify("goal", "Goal reached", "Goal reached: {0}", "x"))
            self.app.cfg["notify_enabled"] = False
            self.assertFalse(self.app._notify("best", "New best!", "x"))
            self.app.cfg["notify_enabled"] = True
            self.assertTrue(self.app._notify("best", "New best!", "a"))
            self.assertFalse(self.app._notify("best", "New best!", "b"))     # a second within a few seconds
            self.assertTrue(self.app._notify("update", "GD Quiet update ready", "c"))

    def test_never_over_geometry_dash_while_you_play(self) -> None:
        with patch.object(self.app, "_window_out_of_sight", return_value=True), \
                patch.object(self.app, "_game_in_front", return_value=True), patch.object(app_notify, "NOTIFY_GAP_S", 0):
            self.assertFalse(self.app._notify("best", "Level beaten!", "{0} complete!", "Bloodbath"))
            self.app._notify_update("9.0.0")                      # put off, not forgotten
        self.app.tray_icon.notify.assert_not_called()
        with patch.object(self.app, "_window_out_of_sight", return_value=True), \
                patch.object(self.app, "_game_in_front", return_value=False), patch.object(app_notify, "NOTIFY_GAP_S", 0):
            self.app._notify_update("9.0.0")                      # the next check, after the run
        self.assertEqual(self.app.tray_icon.notify.call_count, 1)

    def test_each_problem_is_told_once_by_name(self) -> None:
        a = {"title": "Screen reading", "text": "Mutes early.", "status": "problems"}
        b = {"title": "Updating", "text": "Updates fail.", "status": "problems"}
        with patch.object(self.app, "_window_out_of_sight", return_value=True), \
                patch.object(self.app, "_game_in_front", return_value=False), patch.object(app_notify, "NOTIFY_GAP_S", 0):
            self.app._notify_problems({"items": [a], "sig": "a"})
            self.app._notify_problems({"items": [dict(a, text="Found the cause.")], "sig": "a2"})   # an update on A
            self.app._notify_problems({"items": [a, b], "sig": "ab"})                              # B is new
            self.app._notify_problems({"items": [a, b], "sig": "ab"})
            self.app.cfg["known_problems_hidden"] = "abc"
            self.app._notify_problems({"items": [a, b, dict(b, title="Clips")], "sig": "abc"})      # hidden by you
        texts = [c.args[0] for c in self.app.tray_icon.notify.call_args_list]
        self.assertEqual(texts, ["Screen reading: Mutes early.", "Updating: Updates fail."])

    def test_an_update_and_a_problem_are_told_once(self) -> None:
        with patch.object(self.app, "_window_out_of_sight", return_value=True), \
                patch.object(self.app, "_game_in_front", return_value=False), patch.object(app_notify, "NOTIFY_GAP_S", 0):
            self.app._notify_update("9.0.0")
            self.app._notify_update("9.0.0")
            known = {"items": [{"title": "Screen reading", "text": "Mutes early. Update to 9.0.1."}], "sig": "a"}
            self.app._notify_problems(known)
            self.app._notify_problems(known)
        texts = [c.args[0] for c in self.app.tray_icon.notify.call_args_list]
        self.assertEqual(texts, ["Version 9.0.0 is ready to install. Open GD Quiet to update.",
                                 "Screen reading: Mutes early. Update to 9.0.1."])

    def test_in_your_language(self) -> None:
        # Spanish downloaded (languages.py): the notification is in Spanish.
        import languages

        table = json.loads((Path(__file__).resolve().parent.parent / "languages" / "es.json").read_text(encoding="utf-8"))
        languages.pack_dir().mkdir(parents=True, exist_ok=True)
        languages.pack_path("es").write_text(json.dumps({"format": 1, "code": "es", "version": "x", "strings": table}),
                                             encoding="utf-8")
        self.addCleanup(languages.pack_path("es").unlink)
        self.app.cfg["language"] = "es"
        with patch.object(self.app, "_window_out_of_sight", return_value=True):
            self.app._notify("update", "GD Quiet update ready", "Version {0} is ready to install. Open GD Quiet to update.", "9.0.0")
        body, title = self.app.tray_icon.notify.call_args.args
        self.assertEqual(title, "Actualización de GD Quiet lista")
        self.assertIn("9.0.0", body)
        self.assertNotIn("{0}", body)

    def test_the_test_button_shows_one_even_with_the_window_in_front(self) -> None:
        with patch.object(self.app, "_window_out_of_sight", return_value=False):
            self.app.test_notification()
        self.app.tray_icon.notify.assert_called_once()


class ResetTests(unittest.TestCase):
    def test_reset_keeps_your_things_and_can_be_undone(self) -> None:
        cfg = dict(config.DEFAULT_CONFIG, mute_at_percent=77.0, theme="light",
                   goals=[{"id": "g1", "kind": "runs", "level": "", "target": 5}],
                   practice_sections=[{"id": "p1", "level": "id:1", "from": 10, "to": 20}],
                   level_categories=[{"id": "c1", "name": "Grind"}], startpos_done={"id:1": [100.0]},
                   level_profiles={"id:1": {"name": "Bloodbath", "level_id": "1"}})
        _web_ui, app, done = make_app(cfg)
        try:
            app.reset_defaults()
            self.assertEqual(app.cfg["mute_at_percent"], config.DEFAULT_CONFIG["mute_at_percent"])
            self.assertEqual(app.cfg["theme"], "dark")
            for key in ("goals", "practice_sections", "level_categories", "startpos_done", "level_profiles"):
                self.assertEqual(app.cfg[key], cfg[key], key)
            saved = json.loads((config.app_data_dir() / "config.before-reset.json").read_text(encoding="utf-8"))
            self.assertEqual(saved["mute_at_percent"], 77.0)
            undo = app._undo_state()
            self.assertEqual(undo["text"], "Reset all settings")
            # Meanwhile a level was added and a start position checked off: Undo keeps them.
            app.cfg["level_profiles"] = {**app.cfg["level_profiles"], "id:2": {"name": "Sonic Wave", "level_id": "2"}}
            app.cfg["startpos_done"] = {"id:1": [100.0, 200.0]}
            app.undo_last(undo["id"])
            self.assertEqual(app.cfg["mute_at_percent"], 77.0)
            self.assertEqual(app.cfg["theme"], "light")
            self.assertIn("id:2", app.cfg["level_profiles"])
            self.assertEqual(app.cfg["startpos_done"], {"id:1": [100.0, 200.0]})
        finally:
            done()

    def test_undo_puts_back_the_overall_settings_of_a_level_being_played(self) -> None:
        _web_ui, app, done = make_app(dict(config.DEFAULT_CONFIG, mute_at_percent=85.0))
        try:
            app._overall_settings = {"mute_at_percent": 50.0}   # (a level at 85% stands in for the overall 50%)
            app._watch_auto_on = True
            app.reset_defaults()
            self.assertIsNone(app._overall_settings)
            app.undo_last(app._undo_state()["id"])
            self.assertEqual(app._overall_settings, {"mute_at_percent": 50.0})
            self.assertTrue(app._watch_auto_on)
        finally:
            done()

    def test_theme_and_text_size_only_take_their_choices(self) -> None:
        _web_ui, app, done = make_app(dict(config.DEFAULT_CONFIG))
        try:
            app.set_setting("theme", "light")
            app.set_setting("text_size", "125")
            app.set_setting("theme", "neon")
            app.set_setting("text_size", "900")
            self.assertEqual((app.cfg["theme"], app.cfg["text_size"]), ("light", "125"))
        finally:
            done()


class PageTests(unittest.TestCase):
    def test_light_theme_and_high_contrast(self) -> None:
        self.assertIn(':root[data-theme="light"]{', CSS)
        self.assertIn("@media (forced-colors:active)", CSS)
        # Hover overlays follow the theme (white on dark, black on light).
        self.assertIn("nav button:hover{background:rgba(var(--hl),.045)", CSS)
        self.assertIn("--hl:0,0,0;", CSS)
        self.assertIn('<select class="inp" id="set-theme"', HTML)
        for value in ("dark", "light", "system"):
            self.assertIn(f'<option value="{value}">', HTML[HTML.index('id="set-theme"'):HTML.index('id="set-text-size"')])

    def test_text_size_keeps_the_window_layout(self) -> None:
        self.assertIn("height:calc(100vh / var(--zoom, 1) - 32px)", CSS)
        # Menus and tips placed at the mouse or a chart's screen size take the zoom off.
        for script in ("app-overview.js", "app-processing.js", "app-charts.js", "app-heart.js"):
            self.assertIn("uiZoom()", (UI / script).read_text(encoding="utf-8"), script)

    def test_highlights_on_colored_surfaces_stay_white(self) -> None:
        self.assertNotIn("inset 0 1px 0 rgba(var(--hl),", CSS)
        self.assertIn(".btn.primary kbd{background:rgba(0,0,0,.22);border-color:rgba(255,255,255,.22)", CSS)

    def test_a_theme_change_redraws_the_charts(self) -> None:
        look = (UI / "app-look.js").read_text(encoding="utf-8")
        self.assertIn("heartHistAt = 0", look)
        self.assertIn("setTimeout(() => showPage(page), 0)", look)

    def test_charts_follow_the_theme(self) -> None:
        self.assertIn("function chReadTheme()", JS)
        for color in ('"#16171a"', '"#2a2d33"', '"#8d94a2"', 'stroke="#82d1e0"'):
            self.assertNotIn(color, JS.split("function chReadTheme()")[1])

    def test_settings_search_and_shortcuts(self) -> None:
        self.assertIn('id="set-search"', HTML)
        self.assertIn('role="listbox"', HTML)
        self.assertIn('id="keys-modal"', HTML)
        self.assertIn('e.key === "/" || e.code === "Slash"', JS)
        self.assertIn("lookBind();", (UI / "app-start.js").read_text(encoding="utf-8"))
        self.assertIn("renderLook(cfg);", (UI / "app-state.js").read_text(encoding="utf-8"))

    def test_notification_switches_are_settings(self) -> None:
        for kind in ("enabled", *app_notify.NOTIFY_KINDS):
            self.assertIn(f'data-bool-key="notify_{kind}"', HTML)
            self.assertTrue(config.DEFAULT_CONFIG[f"notify_{kind}"])


class RepoTests(unittest.TestCase):
    def test_tests_run_on_every_push_and_dependabot_watches_the_libraries(self) -> None:
        tests = (ROOT / ".github" / "workflows" / "tests.yml").read_text(encoding="utf-8")
        self.assertIn("branches: [main, tests]", tests)
        self.assertIn("pull_request:", tests)
        for way in ("together", "apart"):
            self.assertIn(f"way: {way}", tests)
        self.assertIn("python scripts/test_all.py ${{ matrix.way }}", tests)
        self.assertEqual(tests.count("if: needs.before.outputs.passed != 'true'"), 1)   # (not again for a commit that passed)
        dependabot = (ROOT / ".github" / "dependabot.yml").read_text(encoding="utf-8")
        self.assertIn("package-ecosystem: pip", dependabot)
        self.assertIn("directory: /app", dependabot)
        self.assertIn("package-ecosystem: github-actions", dependabot)


if __name__ == "__main__":
    unittest.main()
