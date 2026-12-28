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
        self.assertIn(".app{display:grid;grid-template-columns:188px minmax(0,1fr);", CSS)   # (the same in every window: never wider)

    def test_an_add_ons_name_and_its_beta_tag_are_whole(self) -> None:
        """In the 188px there are for the tabs: a name that doesn't fit beside its tag goes on two lines."""
        self.assertIn("nav button > .beta-tag{flex:none;", CSS)              # (never squeezed or cut off)
        self.assertIn(":not(.beta-tag){white-space:nowrap;", CSS)
        name = CSS[CSS.index("nav button.nav-sub[data-addon] > span:first-of-type{"):]
        self.assertIn("white-space:normal", name[:name.index("}")])          # (too long for one line: on two)
        self.assertRegex(CSS, r"\.side-scroll\{[^}]*;scrollbar-gutter:stable\}")   # (the scrollbar takes no room from them)

    def test_a_pages_layout_goes_by_the_room_it_has(self) -> None:
        """Bigger text (Settings > Text size) leaves a page less room, which the window's own width doesn't
        show: up to 8.7.3 there were still two columns, too narrow for what's in them."""
        self.assertIn(".main-scroll{container:page / inline-size;", CSS)
        self.assertNotRegex(CSS, r"@media[^{]*(max|min)-width")
        # (Older WebView2s place what's `fixed` inside a container by it, not by the window: there's nothing like that in a page.)
        pages = HTML[HTML.index("<main>"):HTML.index("</main>")]
        for name in re.findall(r"^\.([\w-]+)\{[^}]*position:fixed", CSS, flags=re.M):
            self.assertNotRegex(pages, rf'class="(?:[^"]* )?{name}[ "]', name)

    def test_a_page_scrolls_smoothly_whatever_its_doing(self) -> None:
        """Up to 8.8.6 scrolling waited for the page's scripts, worst on Heart rate: without a background of its own,
        what scrolls is drawn by the page's main thread. And without a height for its row, everything was laid out twice."""
        self.assertRegex(CSS, r"\.main-scroll\{[^}]*background:var\(--bg\)")
        self.assertRegex(CSS, r"\.side-scroll\{[^}]*background:var\(--sidebar\)")
        self.assertIn("grid-template-columns:188px minmax(0,1fr);grid-template-rows:minmax(0,1fr);", CSS)
        for theme in (":root{", ':root[data-theme="light"]{'):                # (a see-through one doesn't count)
            colors = CSS[CSS.index(theme):]
            for name in ("bg", "sidebar"):
                self.assertRegex(colors[:colors.index("}")], rf"--{name}:#[0-9a-f]{{6}};")

    def test_a_long_levels_list_scrolls_smoothly(self) -> None:
        """Up to 8.8.7, with hundreds of levels: every row was drawn again while scrolling, all of them were made again to
        add more at the end, and the whole page's styles were worked out again each time any text changed."""
        self.assertRegex(CSS, r"\.lvl-row\{content-visibility:auto;contain-intrinsic-size:auto \d+px")
        self.assertIn(".lvl-row.menu-open{content-visibility:visible}", CSS)     # (its menu goes past the row)
        self.assertIn('" menu-open"', JS)
        self.assertNotRegex(JS, r"\blist\.innerHTML = \[?(\.\.\.sections|take\()")
        # What fills the workspace goes by the box's data-view: a :has() looking inside the page for it is what was slow.
        self.assertNotRegex(CSS, r"(main|\.main-scroll|\.app|body|html):has\(")
        for page in ("replay", "console", "staffconsole"):
            self.assertIn(f'[data-view="{page}"]', CSS)
        self.assertIn('document.querySelector(".app").dataset.view = page;', JS)

    def test_the_mixer_and_the_search_box_in_a_small_window(self) -> None:
        self.assertIn(".mxc-quick .ch-btn{flex:1;min-width:max-content;", CSS)       # ("Leave alone" stuck out of its button)
        rows = CSS[CSS.index("@container page (max-width:712px){\n  .mxr-scale,.mx-rows{"):]
        self.assertIn('.mx-rows{grid-template-areas:"who btns" "mid read"}', rows[:rows.index("\n}")])   # (the slider had no room left)
        self.assertRegex(CSS, r"\.lvl-filter \.lvl-search\{flex:1000 1 205px;")      # (its hint was cut off)
        self.assertRegex(view("levels"), r'(?s)class="lvl-search">.*?</div>\s*<div class="lvl-filter-more">.*?id="lvl-sort".*?id="lvl-cat-add-btn".*?id="lvl-select-btn"')

    def test_nothing_sticks_out_with_the_biggest_text(self) -> None:
        """In the smallest window a page then has 425px: rows that don't fit go on two lines."""
        little = CSS[CSS.index("@container page (max-width:640px){"):]
        self.assertIn(".step-top,.dc-row,.urlrow{flex-wrap:wrap}", little)
        self.assertIn(".prow-top,.sound-row,.ad-row,.ad-add:has(> .select-sm){flex-wrap:wrap}", little)
        self.assertIn(".lvl-filter{display:flex;flex-wrap:wrap;", CSS)       # (this one whatever the room: its search box was squeezed)
        self.assertIn(".lvl-row,.lvl-cols{flex-wrap:wrap;", little)
        used = HTML + JS + "".join(p.read_text(encoding="utf-8") for p in (UI.parent.parent / "addons").glob("*/ui/view.html"))
        for name in sorted(set(re.findall(r"\.([a-z][\w-]+)", little)) - {"inp"}):   # (still what they're called)
            self.assertRegex(used, rf"[\"' ]{name}[\"' $]", name)

    def test_two_columns_only_with_room_for_both(self) -> None:
        """The panels side by side need about 420px each: under that their settings were squeezed."""
        one = "@container page (max-width:860px){"
        self.assertRegex(CSS, re.escape(one) + r"\s*\.cols,\.test,\.cols-deafen,\.cols-cap,\.grid,\.cols-even\{grid-template-columns:1fr\}")
        self.assertIn(one + "#view-report .page-narrow > .stack{grid-template-columns:1fr}", CSS)

    def test_add_ons_pages_go_by_their_own_room(self) -> None:
        """Not by the window's width, which bigger text doesn't change, and not by the app's `page` container:
        an add-on goes to players whose GD Quiet doesn't have that one yet."""
        for path in sorted((UI.parent.parent / "addons").glob("*/ui/*.css")):
            css = path.read_text(encoding="utf-8")
            self.assertNotRegex(css, r"@media[^{]*(max|min)-width", path.name)
            for name in set(re.findall(r"@container ([\w-]*)", css)):
                self.assertRegex(css, rf"container:{name} / inline-size", f"{path.name}: {name or 'no name'}")

    def test_the_overlays_style_buttons_are_whole(self) -> None:
        """The line about the booster perk was beside them and left no room for Neon and Minimal."""
        self.assertRegex(view("obs"), r'(?s)id="ov-skin"[^<]*>(\s*<button [^<]*</button>){4}\s*</div>\s*<span class="sub-desc ov-perk-note"')
        self.assertIn(".ov-row:has(> .ov-perk-note:not([hidden])){flex-wrap:wrap}", CSS)
        self.assertRegex(CSS, r"\.ov-perk-note\{flex:1 1 100%;")            # (a line of its own, under them)
        self.assertRegex(CSS, r"\.ov-row \.seg\{[^}]*flex-wrap:wrap")       # (and when even that isn't enough, on two lines)

    def test_tags_can_be_read_in_the_light_theme(self) -> None:
        light = CSS[CSS.index(':root[data-theme="light"]{'):]
        back = dict(re.findall(r"--(sidebar|surface):#([0-9a-f]{6});", light))

        def bright(color: str) -> float:
            parts = [int(color[i:i + 2], 16) / 255 for i in (0, 2, 4)]
            return sum(w * (c / 12.92 if c <= .03928 else ((c + .055) / 1.055) ** 2.4) for w, c in zip((.2126, .7152, .0722), parts))
        ranks = sorted(set(re.findall(r"^\.side-acct-text \.side-rank\.([\w-]+)\{", CSS, flags=re.M)))
        self.assertGreaterEqual(len(ranks), 5)
        for name in ranks + ["beta"]:
            rule = r"nav button\.on > \.beta-tag,[^{]*" if name == "beta" else rf"\.side-rank\.{name}"
            found = re.search(r':root\[data-theme="light"\] ' + rule + r"\{color:#([0-9a-f]{6})", CSS)
            assert found, name
            for ground in back.values():
                self.assertGreaterEqual((bright(ground) + .05) / (bright(found[1]) + .05), 4.5, name)

    def test_the_troubleshooting_buttons_reach_the_edge(self) -> None:
        self.assertIn(".setrow.trouble-row{grid-template-columns:minmax(0,1fr) 108px;", CSS)
        self.assertIn('<div class="setrow langrow" id="set-profile-color-row"', HTML)   # (and the /profile card colour's Reset)

    def test_the_small_print_is_small_and_grey_on_every_page(self) -> None:
        small = ":where(section.view) .sub-desc{font-size:11.5px;color:var(--muted)}"
        self.assertIn(small, CSS)
        self.assertLess(CSS.index(small), CSS.index("/* ---------- titlebar"))   # (before the others: what has its own size or color keeps it)
        self.assertIn(':where(section.view p:not([role="status"])).sub-desc{color:var(--faint)}', CSS)
        self.assertIn(".bk-confirm .sub-desc,.cb-restore-note{font-size:12px;color:var(--ink)}", CSS)     # (what importing or restoring does isn't small print)

    def test_a_rule_shows_all_its_words(self) -> None:
        words = CSS[CSS.index(".rl-step > span{"):]
        self.assertNotRegex(words[:words.index("}")], "nowrap|ellipsis|max-width")
        self.assertIn(".rl-card-btns{grid-column:2;", CSS)                   # (its buttons are under it, not beside it)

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
        self.assertIn('if (name && hiddenCats.has(name) && !query) return [];', JS)   # search still finds them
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
