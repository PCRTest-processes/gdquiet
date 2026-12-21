"""GD Quiet's look (7.9.2): a pinned sidebar bottom, the Levels list first with headings and
a ⋯ menu, Settings that save themselves, the window size, and the 7.9.2 changes."""

from __future__ import annotations

import re
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "app"))
sys.path.insert(0, str(Path(__file__).resolve().parent))

import _isolation  # noqa: E402,F401

from _helpers import make_app  # noqa: E402

import config  # noqa: E402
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
        self.assertIn('id="acct-signin-btn"', view("settings"))             # (sign-in is on Settings)
        self.assertIn(".app{display:grid;grid-template-columns:188px", CSS)

    def test_overview_shows_the_run_and_the_test_is_on_screen_capture(self) -> None:
        overview = view("overview")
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
        self.assertEqual(len(re.findall(r'class="apply-state" data-state-for="', HTML)), 16)   # (16: the Platformer tab's seconds and checkpoints)
        self.assertNotIn('class="apply" data-apply-key=', HTML)
        self.assertIn('inp.addEventListener("change"', JS)
        self.assertIn('if (e.key === "Enter") inp.blur();', JS)

    def test_no_discord_combo_wording_left(self) -> None:
        self.assertNotIn("key combination", view("deafen"))


class MixTests(unittest.TestCase):
    """7.9.2: one look (no Classic/New setting), the Overview's level details, the sidebar's
    level card, Discord's "Right now", category order, level columns, the new overlay."""

    def test_no_ui_style_setting(self) -> None:
        self.assertNotIn("ui_style", config.DEFAULT_CONFIG)
        self.assertIn("ui_style", config._LEGACY_KEYS)
        self.assertNotIn("ui-classic", HTML + CSS + JS)

    def test_overview_level_details_and_sidebar_card(self) -> None:
        overview = view("overview")
        for part in ('id="ovl-name"', 'id="ovl-best"', 'id="ovl-zone"', 'id="ovl-chart"'):
            self.assertIn(part, overview)
        self.assertNotIn('class="now"', overview)
        side = HTML[HTML.index('<div class="side-scroll">'):HTML.index('id="sidebar-bottom"')]
        self.assertIn('id="side-level"', side)
        # Biggest card that fits, then your pick as one line, then the short rows, then just
        # the name and best, then none.
        self.assertIn('const SIDE_TIERS = ["full", "line", "short", "base", "mini"];', JS)
        self.assertIn('card.classList.add("no-room");', JS)
        self.assertIn('id="side-extra"', HTML)
        self.assertIn('id="side-extra-line"', HTML)

    def test_sidebar_card_never_squeezes_the_level_name(self) -> None:
        # A growing card squeezed the name to a sliver of dashes: only the chart part may give way.
        self.assertIn(".side-level > :not(.side-extra){flex-shrink:0}", CSS)
        # Smaller cards show it on one line, with the whole name on hover.
        self.assertIn('.side-level:not([data-tier="full"]) .side-level-name{-webkit-line-clamp:1}', CSS)
        self.assertIn('$("side-level-name").title = l.name;', JS)

    def test_sidebar_card_stays_when_a_tab_group_is_open(self) -> None:
        # On a Settings sub-tab in a normal-size window (after restoring from maximized),
        # the open group left no room for even the short card: the smallest keeps the
        # name and best, with the kicker, Mutes, extra rows and your pick hidden.
        self.assertIn('.side-level[data-tier="mini"] .side-level-k,.side-level[data-tier="mini"] .side-mute', CSS)
        self.assertIn('class="side-level-row side-mute"', HTML)
        self.assertIn("new ResizeObserver(", JS)
        self.assertIn('window.addEventListener("resize", sideLevelFit);', JS)

    def test_level_card_pick_from_the_card(self) -> None:
        # Right-click the card to pick what it shows, at any size: the same choices as Settings.
        menu = HTML[HTML.index('id="side-ctx"'):]
        menu = menu[:menu.index("</div>")]
        setting = HTML[HTML.index('id="set-side-card"'):]
        setting = setting[:setting.index("</select>")]
        import re
        self.assertEqual(re.findall(r'data-kind="(\w+)"', menu), re.findall(r'option value="(\w+)"', setting))
        self.assertIn('card.addEventListener("contextmenu"', JS)

    def test_quick_controls_line_is_honest(self) -> None:
        # Switched off, the line shows the switch instead of a % that wouldn't mute; the % falls back to the overall
        # one, where - and + start from; one try isn't "1 tries".
        self.assertIn(">Use this level<", JS)
        self.assertIn("pct = ((latestState && latestState.cfg) || {}).mute_at_percent;", JS)
        self.assertIn('d.tries === 1 ? "1 try"', JS)
        # Coming back into view, your pick is fetched right away.
        self.assertIn("if (fits && !showedExtra && SIDE_EXTRA_TIERS.has(card.dataset.tier) && !sideKick)", JS)

    def test_level_card_pick_shows_in_the_short_card(self) -> None:
        # Every pick has a one-line version, and it's fetched whenever it shows.
        for label in ('"Last run"', '"This session"', '"Latest day"', '"Goal"', '"Most deaths"', '>Mute at<'):
            self.assertIn(label, JS)
        self.assertIn("SIDE_EXTRA_TIERS.has(card.dataset.tier) && !pageHidden()", JS)
        self.assertIn('.side-level[data-tier="line"] .side-extra-line', CSS)

    def test_discord_says_if_you_are_deafened(self) -> None:
        self.assertIn('id="dfn-now-head"', view("deafen"))

    def test_categories_can_move(self) -> None:
        web, app, done = make_app(dict(config.DEFAULT_CONFIG, level_categories=["A", "B", "C"]))
        try:
            api = web.WebApi(app)
            self.assertEqual(api.move_level_category("c", -1)["level_categories"], ["A", "C", "B"])
            self.assertEqual(api.move_level_category("A", -1)["level_categories"], ["A", "C", "B"])   # (already first)
            self.assertEqual(api.move_level_category("A", 1)["level_categories"], ["C", "A", "B"])
        finally:
            done()

    def test_categories_can_be_hidden(self) -> None:
        self.assertIn('id="lvl-hidden-cats"', view("levels"))
        self.assertIn('data-cat-hide', JS)
        self.assertIn('if (name && hiddenCats.has(name) && !query) return "";', JS)   # search still finds them
        self.assertIn('prefSet("gdq-hidden-categories"', JS)

    def test_rules_and_settings_keep_their_columns_level(self) -> None:
        for page in ("rules", "settings"):
            self.assertIn("data-balance", view(page))
        self.assertIn("box.contains(document.activeElement)", JS)   # never while you type in one

    def test_overlay_is_a_hud(self) -> None:
        import obs_overlay
        html = obs_overlay.OVERLAY_HTML
        self.assertNotIn("GD QUIET", html)
        for part in ('id="level-name"', 'id="zone"', 'id="percent"', 'id="state"', 'id="watch-button"'):
            self.assertIn(part, html)


if __name__ == "__main__":
    unittest.main()
