"""Sidebar sub-tabs: Audio mixer under Apps to mute, Screen capture and Game memory under
Detection, Start positions, Practice and Goals under Levels, and Recording, Backup, Report a bug and
the Console under Settings (each behind an arrow that opens them)."""

from __future__ import annotations

import json
import re
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "app"))
sys.path.insert(0, str(Path(__file__).resolve().parent))

import _isolation  # noqa: E402,F401

import config  # noqa: E402

UI = Path(__file__).resolve().parent.parent / "app" / "ui"
HTML = (UI / "index.html").read_text(encoding="utf-8")
NAV = HTML[HTML.index("<nav>"):HTML.index("</nav>")]
JS = (UI / "app-nav.js").read_text(encoding="utf-8")

GROUPS = {
    "apps": ["mixer"],
    "detection": ["capture", "memory"],
    "levels": ["startpos", "practice", "goals", "platformer"],
    "addons": [],   # (each installed add-on's tab, put there by app-addons.js)
    "settings": ["recording", "messages", "preload", "winter", "watcher", "backup", "report", "console"],   # (messages, watcher and console: only while they're turned on)
    "staff": ["staffbugs", "staffapps", "stafftests", "staffstatus", "dev", "staffconsole", "owner"],   # (by the role in the GD Quiet Discord)
}


def view(page: str) -> str:
    start = HTML.index(f'<section class="view" id="view-{page}">')
    return HTML[start:HTML.index("</section>", start)]


class SubTabTests(unittest.TestCase):
    def test_each_group_has_an_arrow_and_its_sub_tabs_follow_it(self) -> None:
        for group, kids in GROUPS.items():
            with self.subTest(group=group):
                self.assertRegex(NAV, rf'<div class="nav-group" data-group="{group}">')
                self.assertRegex(NAV, rf'<button[^>]*class="nav-caret" data-caret="{group}"[^>]*aria-expanded="false"[^>]*hidden')
                after = NAV[NAV.index(f'data-caret="{group}"'):]
                found = re.findall(r'data-page="(\w+)"[^>]*data-parent="' + group + '"', after)
                self.assertEqual(found, kids)

    def test_the_page_script_knows_the_same_groups(self) -> None:
        for group, kids in GROUPS.items():
            listed = ", ".join(f'"{k}"' for k in kids)
            self.assertIn(f"  {group}: [{listed}],", JS)

    def test_top_level_tabs(self) -> None:
        top = re.findall(r'^      <button type="button"[^>]*data-page="(\w+)"', NAV, re.M)
        grouped = re.findall(r'^        <button type="button" data-page="(\w+)"', NAV, re.M)
        tops = [p for p in top if not any(p in kids for kids in GROUPS.values())] + grouped
        self.assertEqual(sorted(tops), sorted(["overview", "replay", "apps", "deafen", "levels", "heart", "rules",
                                               "processing", "obs", "addons", "settings", "staff"]))
        self.assertIn('id="nav-detection" data-open-group="detection"', NAV)   # (Detection: no page of its own)

    def test_settings_parts_moved_to_their_own_pages(self) -> None:
        self.assertIn("Audio in recordings", view("recording"))
        self.assertIn("Back up and move", view("backup"))
        self.assertIn("Configuration file", view("backup"))
        report = view("report")
        for part in ('id="bug-open-btn"', 'id="copy-diag-btn"', 'data-bool-key="share_lag_stats"',
                     'data-bool-key="send_crash_reports"'):
            self.assertIn(part, report)
        settings = view("settings")
        for gone in ("Audio in recordings", "Back up and move", "Configuration file", 'id="bug-open-btn"'):
            self.assertNotIn(gone, settings)
        for kept in ("Trigger &amp; muting", "Where GD Quiet reads from", "Sidebar"):
            self.assertIn(kept, settings)

    def test_every_id_is_still_there_once(self) -> None:
        ids = re.findall(r'\bid="([^"]+)"', HTML)
        dupes = sorted({i for i in ids if ids.count(i) > 1})
        self.assertEqual(dupes, [])

    def test_closed_groups_still_show_the_tab_you_are_on(self) -> None:
        self.assertIn('b.classList.toggle("nav-folded", parentShown && !open && page !== current);', JS)

    def test_settings_parts_are_not_in_the_sidebar_hide_list(self) -> None:
        self.assertIn('const NAV_SETTINGS_PARTS = [...NAV_GROUPS.settings, "staff", ...NAV_GROUPS.staff];', JS)


class MovedNoteTests(unittest.TestCase):
    def load(self, saved: dict | None) -> dict:
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "config.json"
            if saved is not None:
                path.write_text(json.dumps(saved), encoding="utf-8")
            with patch.object(config, "config_path", return_value=path):
                return config.load_config()

    def test_only_someone_updating_is_told(self) -> None:
        self.assertTrue(self.load({"mute_at_percent": 40})["subtabs_note"])   # settings from before 7.8.0
        self.assertFalse(self.load(None)["subtabs_note"])                     # a new install
        self.assertFalse(self.load({"subtabs_note": False})["subtabs_note"])  # closed: stays closed

    def test_closing_it_or_using_an_arrow_ends_it(self) -> None:
        self.assertIn('id="nav-note"', HTML)
        self.assertIn('$("nav-note-x").addEventListener("click", navNoteClose);', JS)
        self.assertIn('a.set_setting("subtabs_note", false)', JS)
        caret = JS[JS.index('caret.addEventListener("click"'):JS.index('$("nav-note-x")')]
        self.assertIn("navNoteClose();", caret)


class NarrowWindowTests(unittest.TestCase):
    """The tabs and the page stay side by side however narrow the window is. (Up to 8.7.3, from 960 px
    down the tabs filled the window and the page began under them, where nothing could scroll to it.)"""

    css = re.sub(r"/\*.*?\*/", "", (UI / "styles.css").read_text(encoding="utf-8"), flags=re.S)

    def narrow(self) -> list[tuple[str, str]]:
        """Each `@media` and `@container page` with a `max-width`, and what's in it."""
        found = []
        for m in re.finditer(r"@(?:media|container page)[^{]*max-width[^{]*\{", self.css):
            depth, at = 1, m.end()
            while depth:
                depth += {"{": 1, "}": -1}.get(self.css[at], 0)
                at += 1
            found.append((m.group(0), self.css[m.end():at - 1]))
        return found

    def test_no_rule_for_narrow_windows_moves_the_tabs_or_the_page(self) -> None:
        self.assertGreater(len(self.narrow()), 5)
        for query, inside in self.narrow():
            selectors = {s.strip() for rule in re.findall(r"([^{}]+)\{", inside) for s in rule.split(",")}
            self.assertEqual(selectors & {".app", ".sidebar", "main", "body", "nav"}, set(), query)
        self.assertRegex(self.css, r"\.app\{display:grid;grid-template-columns:188px minmax\(0,1fr\);grid-template-rows:minmax\(0,1fr\);height:")


if __name__ == "__main__":
    unittest.main()
