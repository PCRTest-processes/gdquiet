"""The 7.9.0 look: a pinned sidebar bottom, the Overview's "Now" panel, the Levels list
first with headings and a ⋯ menu, Settings that save themselves, and the window size."""

from __future__ import annotations

import re
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "app"))
sys.path.insert(0, str(Path(__file__).resolve().parent))

import _isolation  # noqa: E402,F401

import web_ui  # noqa: E402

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
        self.assertNotIn('id="acct-signin-btn"', side)                    # (on Settings now)
        self.assertIn('id="acct-signin-btn"', view("settings"))
        self.assertIn(".app{display:grid;grid-template-columns:188px", CSS)

    def test_overview_shows_the_run_and_the_test_is_on_screen_capture(self) -> None:
        overview = view("overview")
        for part in ('id="now-pct"', 'id="now-level"', 'id="now-zone"', 'id="now-mark"'):
            self.assertIn(part, overview)
        self.assertNotIn('id="test-toggle-btn"', overview)
        self.assertIn('id="test-toggle-btn"', view("capture"))

    def test_levels_list_comes_first(self) -> None:
        levels = view("levels")
        self.assertLess(levels.index('id="lvl-settings"'), levels.index('id="lvl-list"'))
        self.assertIn('data-bool-key="level_overall_mute"', levels[levels.index('id="lvl-settings"'):levels.index("</details>")])
        self.assertIn('id="lvl-cols"', levels)
        self.assertRegex(levels, r'<details class="panel-group fold" id="lvl-setup"')
        self.assertIn("data-level-menu", JS)
        self.assertIn('>${armed ? "Click again to remove" : "Remove level"}</button>', JS)

    def test_settings_save_themselves(self) -> None:
        self.assertNotIn('class="apply"', view("settings"))
        self.assertEqual(len(re.findall(r'class="apply-state" data-state-for="', HTML)), 13)
        self.assertIn('inp.addEventListener("change"', JS)
        self.assertIn('if (e.key === "Enter") inp.blur();', JS)

    def test_no_discord_combo_wording_left(self) -> None:
        self.assertNotIn("key combination", view("deafen"))


if __name__ == "__main__":
    unittest.main()
