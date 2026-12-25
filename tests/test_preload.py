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
        js = (UI / "app-preload.js").read_text(encoding="utf-8")
        cap = int(re.search(r"PRELOAD_MAX_MS = (\d+)", js).group(1))
        self.assertLessEqual(cap, 10000)
        self.assertIn("Promise.race", js)

    def test_its_script_is_on_the_page_before_the_start(self) -> None:
        html = (UI / "index.html").read_text(encoding="utf-8")
        self.assertLess(html.index('src="app-preload.js"'), html.index('src="app-start.js"'))

    def test_each_tab_it_fetches_and_draws(self) -> None:
        js = (UI / "app-preload.js").read_text(encoding="utf-8")
        for part in ("renderHeart", "renderTracker", "renderRules", "renderPerformance", "startposLoad", "practiceLoad",
                     "goalsLoad", "adLoad", "replayPreload", "addonsPreload", "hr3dBuild", "renderLevels", "loadDifficultyIcons"):
            with self.subTest(part=part):
                self.assertIn(part, js)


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
