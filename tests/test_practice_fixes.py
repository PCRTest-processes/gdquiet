"""Practice tab fixes (7.9.6): no flicker while playing, honest rates, parts that can't
get stranded, and the level following what you play until you pick one."""

from __future__ import annotations

import subprocess
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "app"))
sys.path.insert(0, str(Path(__file__).resolve().parent))

import _isolation  # noqa: E402,F401

import config  # noqa: E402
from test_bug_hunt import make_app  # noqa: E402

UI = Path(__file__).resolve().parent.parent / "app" / "ui"
JS = (UI / "app-practice.js").read_text(encoding="utf-8")


class PracticeBackendTests(unittest.TestCase):
    def test_a_part_on_a_level_thats_gone_can_still_be_seen_and_removed(self) -> None:
        cfg = dict(config.DEFAULT_CONFIG, practice_sections=[
            {"id": "abc123", "level": "id:999", "from": 40.0, "to": 60.0, "with_full": False, "created": 1},
        ])
        web, app, done = make_app(cfg)
        try:
            api = web.WebApi(app)
            p = api.get_practice("id:999")
            self.assertEqual(p["level"], "id:999")
            self.assertEqual([s["id"] for s in p["sections"]], ["abc123"])
            self.assertIn("id:999", [lv["key"] for lv in p["levels"]])
            r = api.remove_practice_section("abc123")
            self.assertTrue(r["ok"])
            self.assertEqual(app.cfg["practice_sections"], [])
        finally:
            done()


class PracticePageTests(unittest.TestCase):
    def test_the_live_run_doesnt_rebuild_the_cards(self) -> None:
        self.assertIn('const listSig = JSON.stringify([d.sections, list.clientWidth]);', JS)
        self.assertIn('card.classList.toggle("live", live);', JS)
        # Drawn in one go: no tiles or charts filled in a moment later.
        self.assertNotIn("setTimeout(() => {\n    if (!document.getElementById(tiles.id))", JS)
        self.assertIn("made.forEach((m) => m.fill());", JS)

    def test_rates_never_round_up_to_100(self) -> None:
        line = next(ln for ln in JS.splitlines() if ln.startswith("const prRate"))
        script = line + "\nconsole.log([prRate(0.995), prRate(1), prRate(0.5), prRate(null)].join(','));"
        out = subprocess.run(["node", "-e", script], capture_output=True, text=True, timeout=30)
        self.assertEqual(out.stdout.strip(), "99,100,50,-")

    def test_level_follows_what_you_play_until_you_pick(self) -> None:
        self.assertIn('api().get_practice(prPicked ? prLevel : "")', JS)
        self.assertIn("prPicked = true;", JS)


if __name__ == "__main__":
    unittest.main()
