"""The window with GD Quiet open next to the Watcher (#bgc-table in app/ui/index.html, app-background.js): all the
Watcher notes is on it, nothing it never does is ticked, and its side goes by the player's switches."""

from __future__ import annotations

import json
import re
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "app"))
sys.path.insert(0, str(ROOT / "tests"))
import _isolation  # noqa: E402,F401

from _helpers import BASE_CONFIG, make_app  # noqa: E402

import background  # noqa: E402

PAGE = ROOT / "app" / "ui" / "index.html"
PAGE_TESTS = ROOT / "tests" / "page"


class TableTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        table = re.search(r'<table class="boost-table" id="bgc-table">.*?</table>', PAGE.read_text(encoding="utf-8"), re.S).group(0)
        cls.rows = re.findall(r'<tr><th scope="row">(.*?)</th><td>(.*?)</td><td class="bt-on"(.*?)>(.*?)</td></tr>', table)

    def test_everything_it_notes_is_there(self) -> None:
        keys = set(re.findall(r'data-bgc="(\w+)"', " ".join(r[2] for r in self.rows)))
        notes = {k for k in re.findall(r'key: "(background_\w+)"', (ROOT / "app" / "ui" / "app-watcher.js").read_text(encoding="utf-8"))}
        self.assertLessEqual(set(background.KEEPS.values()) | notes, keys)
        self.assertEqual(keys - notes, {"memory", "autostart", "background_messages"})

    def test_what_it_never_does_is_not_ticked(self) -> None:
        """(As its terms say: it never mutes, deafens, runs rules, saves clips or looks at the screen.)"""
        said = 0
        for name, app, _, watcher in self.rows:
            if re.search(r"Mutes|deafen|rules|clips|add-on|from the screen|heart rate|FPS|on Discord$", name):
                said += 1
                self.assertIn('class="bp no"', watcher, name)
                self.assertIn('class="bp yes"', app, name)
        self.assertEqual(said, 9)


@unittest.skipUnless(shutil.which("node") and (PAGE_TESTS / "node_modules" / "jsdom").is_dir(), "needs Node and jsdom (npm ci --prefix tests/page)")
class PageTests(unittest.TestCase):
    def test_it_goes_by_your_switches(self) -> None:
        _web_ui, app, done = make_app({**BASE_CONFIG, "first_guide_done": True, "features_picked": True})
        try:
            state, view = app.get_state(True, True), app.get_background()
        finally:
            done()
        on = {"on": True, "autostart": True}
        memory = {k: False for k in ("background_runs", "background_numbers", "background_time")}
        who = [["off", {}, {}], ["on", on, {}], ["paused", {**on, "paused_until": 4_000_000_000}, {"background_messages": True}],
               ["no memory", {**on, "autostart": False}, memory], ["no coins", on, {"background_coins": False}]]
        with tempfile.TemporaryDirectory() as folder:
            (Path(folder) / "data.json").write_text(json.dumps({"state": state, "background": view, "who": who}, default=str), encoding="utf-8")
            out = subprocess.run(["node", str(PAGE_TESTS / "watcher_table.mjs"), str(PAGE), str(Path(folder) / "data.json")],
                                 cwd=PAGE_TESTS, capture_output=True, text=True, encoding="utf-8", timeout=120)
        self.assertEqual(out.returncode, 0, out.stderr[-3000:])
        result = json.loads(out.stdout)
        self.assertEqual(result["errors"], [], "\n".join(result["errors"]))
        saw = result["saw"]
        self.assertEqual(sorted(saw["buttons"]), ["view-settings", "view-watcher"])
        self.assertEqual({n: (s["open"], s["mine"], s["go"]) for n, s in saw["who"].items()},
                         {"off": (True, "", True), "on": (True, "On", False), "paused": (True, "Paused", False), "no memory": (True, "On", False), "no coins": (True, "On", False)})
        ticks = {k: "tick" for k in ("background_runs", "background_numbers", "background_open", "background_time", "background_coins", "memory", "autostart")}
        usual = {**ticks, "background_messages": "If you want"}
        self.assertEqual({n: s["cells"] for n, s in saw["who"].items()}, {
            "off": usual, "on": usual, "paused": {**ticks, "background_messages": "tick"},
            "no memory": {**usual, **{k: "Switched off" for k in (*memory, "autostart")}, "memory": "No"},
            "no coins": {**usual, "background_coins": "Switched off"}})
        self.assertEqual((saw["closed"], saw["terms"]), ([True, True, True, False], [True, True, True]))


if __name__ == "__main__":
    unittest.main()
