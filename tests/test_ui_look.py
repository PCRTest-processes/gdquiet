"""The 7.9.0 look ("New"): a pinned sidebar bottom, the Overview's "Now" panel, the Levels
list first with headings and a ⋯ menu, Settings that save themselves, and the window size.
And Settings > Sidebar > UI style: Classic (the look from before 7.9.0) is the default."""

from __future__ import annotations

import re
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "app"))
sys.path.insert(0, str(Path(__file__).resolve().parent))

import _isolation  # noqa: E402,F401

import config  # noqa: E402
import web_ui  # noqa: E402
from test_bug_hunt import make_app  # noqa: E402

UI = Path(__file__).resolve().parent.parent / "app" / "ui"
HTML = (UI / "index.html").read_text(encoding="utf-8")
CSS = (UI / "styles.css").read_text(encoding="utf-8")
JS = "\n".join(p.read_text(encoding="utf-8") for p in sorted(UI.glob("app*.js")) if "lang" not in p.name)


def view(page: str) -> str:
    start = HTML.index(f'id="view-{page}"')
    return HTML[start:HTML.index("</section>", start)]


class LookTests(unittest.TestCase):
    def test_window_fits_the_screen(self) -> None:
        self.assertEqual(web_ui.window_size((1920, 1040)), (1240, 810))
        self.assertEqual(web_ui.window_size((1366, 728)), (1240, 691))     # a 1366 x 768 laptop
        self.assertEqual(web_ui.window_size((800, 600)), web_ui.WINDOW_MIN)

    def test_only_the_tabs_scroll(self) -> None:
        side = HTML[HTML.index('<aside class="sidebar">'):HTML.index("</aside>")]
        self.assertLess(side.index('class="side-scroll"'), side.index("<nav>"))
        self.assertIn('id="sidebar-restore-btn"', side[side.index('class="sidebar-bottom"'):])
        self.assertIn('id="acct-slot"', view("settings"))                   # New: sign-in on Settings
        self.assertIn('$("sidebar-bottom").prepend(acct)', JS)              # Classic: in the sidebar
        self.assertIn(".app{display:grid;grid-template-columns:188px", CSS)

    def test_overview_shows_the_run_and_the_test_is_on_screen_capture(self) -> None:
        overview = view("overview")
        for part in ('id="now-pct"', 'id="now-level"', 'id="now-zone"', 'id="now-mark"'):
            self.assertIn(part, overview)
        self.assertIn('id="test-toggle-btn"', view("capture"))              # (Classic moves it to the Overview)
        self.assertIn('(classic ? $("view-overview") : $("view-capture")).appendChild($("test-group"))', JS)

    def test_levels_list_comes_first(self) -> None:
        levels = view("levels")
        self.assertLess(levels.index('id="lvl-settings"'), levels.index('id="lvl-list"'))
        self.assertIn('data-bool-key="level_overall_mute"', levels[levels.index('id="lvl-settings"'):levels.index("</details>")])
        self.assertIn('id="lvl-cols"', levels)
        self.assertRegex(levels, r'<details class="panel-group fold" id="lvl-setup"')
        self.assertIn("data-level-menu", JS)
        self.assertIn('>${armed ? "Click again to remove" : "Remove level"}</button>', JS)

    def test_settings_save_themselves(self) -> None:
        self.assertEqual(len(re.findall(r'class="apply-state" data-state-for="', HTML)), 13)
        self.assertEqual(len(re.findall(r'<button type="button" class="apply" data-apply-key="', HTML)), 13)
        self.assertIn("body:not(.ui-classic) .setrow .apply{display:none}", CSS)   # New hides Apply
        self.assertIn(".ui-classic .apply-state{display:none}", CSS)               # Classic shows it
        self.assertIn('inp.addEventListener("change"', JS)
        self.assertIn('inp.dataset.enter = "1";', JS)

    def test_no_discord_combo_wording_left(self) -> None:
        self.assertNotIn("key combination", view("deafen"))


class UiStyleTests(unittest.TestCase):
    def test_classic_is_the_default_and_the_page_starts_in_it(self) -> None:
        self.assertEqual(config.DEFAULT_CONFIG["ui_style"], "classic")
        self.assertIn('<body class="ui-classic">', HTML)
        self.assertIn(".ui-classic .app{grid-template-columns:208px", CSS)
        self.assertIn(".ui-classic .now,.ui-classic .lvl-cols{display:none}", CSS)

    def test_only_classic_or_new(self) -> None:
        web, app, done = make_app(dict(config.DEFAULT_CONFIG))
        try:
            api = web.WebApi(app)
            api.set_setting("ui_style", "new")
            self.assertEqual(app.cfg["ui_style"], "new")
            api.set_setting("ui_style", "fancy")
            self.assertEqual(app.cfg["ui_style"], "new")
            api.set_setting("ui_style", "classic")
            self.assertEqual(app.cfg["ui_style"], "classic")
        finally:
            done()

    def test_classic_level_rows_keep_remove_on_the_row(self) -> None:
        self.assertIn('${classic ? `<button type="button" class="lvl-del', JS)
        self.assertIn('if (uiClassic() && !byEnter) return;', JS)


if __name__ == "__main__":
    unittest.main()
