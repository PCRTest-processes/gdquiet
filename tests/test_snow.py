"""The snow in GD Quiet's window (app/ui/app-snow.js, Settings > Winter limited)."""

from __future__ import annotations

import json
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "app"))
sys.path.insert(0, str(Path(__file__).resolve().parent))

import _isolation  # noqa: E402,F401
import config  # noqa: E402
from _helpers import make_app  # noqa: E402

ROOT = Path(__file__).resolve().parent.parent
PAGE_TESTS = ROOT / "tests" / "page"


class SnowTests(unittest.TestCase):
    def setUp(self) -> None:
        _web_ui, self.app, done = make_app({**config.DEFAULT_CONFIG, "first_guide_done": True, "features_picked": True})
        self.addCleanup(done)

    def test_the_setting_only_takes_its_choices(self) -> None:
        self.assertEqual(self.app.cfg["snow"], "winter")
        for value, kept in (("always", "always"), ("off", "off"), ("blizzard", "off"), (True, "off"), ("winter", "winter")):
            self.app.set_setting("snow", value)
            self.assertEqual(self.app.cfg["snow"], kept, value)

    def test_how_much_piles_up_and_the_replays_switches(self) -> None:
        for value, kept in (("lots", "lots"), ("all of it", "lots"), (3, "lots"), ("none", "none")):
            self.app.set_setting("snow_pile", value)
            self.assertEqual(self.app.cfg["snow_pile"], kept, value)
        for key in ("replay_tab", "replay_banner", "replay_snow"):
            self.assertIs(self.app.cfg[key], True)
            self.app.set_setting(key, False)
            self.assertIs(self.app.cfg[key], False)

    @unittest.skipUnless(shutil.which("node") and (PAGE_TESTS / "node_modules" / "jsdom").is_dir(), "needs Node and jsdom (npm ci --prefix tests/page)")
    def test_on_the_page(self) -> None:
        with tempfile.TemporaryDirectory() as folder:
            data = Path(folder) / "data.json"
            data.write_text(json.dumps({"state": self.app.get_state(True, True)}, default=str), encoding="utf-8")
            out = subprocess.run(["node", str(PAGE_TESTS / "snow.mjs"), str(ROOT / "app" / "ui" / "index.html"), str(data)],
                                 cwd=PAGE_TESTS, capture_output=True, text=True, encoding="utf-8", timeout=120)
        self.assertEqual(out.returncode, 0, out.stderr[-3000:])
        result = json.loads(out.stdout)
        self.assertEqual(result["errors"], [], "\n".join(result["errors"]))
        saw = result["saw"]
        self.assertEqual([m + 1 for m, on in enumerate(saw["months"]) if on], [1, 2, 12])
        self.assertEqual(saw["july"], [True, False, False])
        self.assertEqual((saw["off"], saw["on"]), ([True, False, "off"], [False, True, "always"]))
        self.assertEqual(saw["saved"], [["snow", "off"], False])
        self.assertEqual(saw["pile"], [True, False, "normal", 15, ["lots", 25, 23], ["none", 0, 0], ["little", 8, 8], ["normal", 15, 15]])
        room = saw["room"]
        self.assertEqual((room["title"], room["under"], room["free"]), (5, 7, room["high"]), "it never covers what's above it")
        self.assertGreater(room["beside"], 20)
        self.assertLessEqual(room["walls"], 1.11)
        sweep = saw["sweep"]
        self.assertEqual(sweep["opened"], 0, "nothing lies there yet as GD Quiet opens")
        self.assertGreater(sweep["start"][0], 5)
        self.assertLess(sweep["swept"][0], 1.5)
        self.assertGreater(sweep["moved"], 10)
        self.assertTrue(sweep["near"], "12 px from the mouse, it stays")
        self.assertAlmostEqual(sweep["swept"][1], sweep["start"][1], places=3, msg="only where the mouse was")
        self.assertEqual((sweep["ahead"], sweep["kept"]), (True, True), "it's pushed ahead, not gone")
        self.assertLess(sweep["resized"][0], sweep["resized"][1], "a wider window: still swept in the same place")
        self.assertEqual(sweep["side"][:2], [True, True], "pushed off the end, all of it")
        self.assertLess(sweep["side"][2], 1)
        self.assertLess(sweep["wall"], 4, "never a wall at the end of it")
        self.assertEqual(saw["quick"], {"slow": [True, True, 0], "fast": [True, True, True], "over": [True] * 6, "landed": True, "gone": 0})
        self.assertEqual(sweep["heap"], [True, True], "heaped up higher than it falls, but never over a title")
        self.assertTrue(sweep["full"])
        self.assertEqual(sweep["ends"], 100, "it stands on the box, none of it over it")
        self.assertEqual(saw["blower"], {"soon": [False, False], "held": [True, True], "gone": [False, False, 0], "later": 1,
                                         "button": [False, False], "dragged": [False, False]})
        self.assertEqual(saw["ground"], {"found": [200, 200, 500, 500, 800], "feet": [200, 500, 200], "falling": True})
        self.assertEqual((saw["not"], saw["yes"], saw["lost"]), ([False, False, False, False], True, [True, False]))
        self.assertEqual(saw["away"], [True, True, True], "only while GD Quiet is the window you're in")
        self.assertEqual(saw["seen"], [[40, 20], [90, 10], None])
        self.assertEqual(saw["pace"], [2, 2, 1, 0, 1, 1, 0, 0])
        self.assertEqual(saw["blown"], [True, True, 0], "it only throws the snow it picked up")
        self.assertEqual(saw["through"], [True, True], "clicks go through it")


if __name__ == "__main__":
    unittest.main()
