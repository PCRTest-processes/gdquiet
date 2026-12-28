"""Settings > Boost perks (app/ui/app-boost.js, its table in index.html): every perk there is has its row, the
numbers are the ones the server goes by, nothing GD Quiet does is on it as something to pay for, and what it says
and does for each player."""

from __future__ import annotations

import json
import re
import shutil
import subprocess
import sys
import tempfile
import unittest
from html.parser import HTMLParser
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "app"))
sys.path.insert(0, str(ROOT / "tests"))
import _isolation  # noqa: E402,F401

from _helpers import BASE_CONFIG, make_app  # noqa: E402

PAGE = ROOT / "app" / "ui" / "index.html"
PAGE_TESTS = ROOT / "tests" / "page"
SERVER = ROOT / "cloudflare" / "src"
WITH_A_BOOST = {"theme", "badge"}   # what comes with boosting itself, not one of the server's perks


class Table(HTMLParser):
    """The rows of #boost-table's body: (its data-perk, what it's called with the small text under it, Free, Booster).
    A cell is its text, or what its tick or cross says."""

    def __init__(self) -> None:
        super().__init__()
        self.rows: list[tuple[str, str, str, str]] = []
        self.on = False
        self.perk = ""
        self.cells: list[str] = []

    def handle_starttag(self, tag, attrs) -> None:
        a = dict(attrs)
        if tag == "table" and a.get("id") == "boost-table":
            self.on = True
        if not self.on:
            return
        if tag == "tr":
            self.perk, self.cells = a.get("data-perk", ""), []
        elif tag in ("td", "th"):
            self.cells.append("")
        elif tag == "span" and self.cells:
            self.cells[-1] += a.get("aria-label") or " "

    def handle_data(self, data) -> None:
        if self.on and self.cells:
            self.cells[-1] += data

    def handle_endtag(self, tag) -> None:
        if tag == "table":
            self.on = False
        elif tag == "tr" and self.on and len(self.cells) == 3:
            self.rows.append((self.perk, *(c.strip() for c in self.cells)))


def number(file: str, name: str) -> int:
    return int(re.search(rf"\b{name}\b\s*[:=]\s*(\d+)", (SERVER / file).read_text(encoding="utf-8")).group(1))


class TableTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        table = Table()
        table.feed(PAGE.read_text(encoding="utf-8"))
        cls.rows = [r for r in table.rows if r[2] or r[3]][1:]   # (without the headings)

    def cells(self, perk: str) -> list[tuple[str, str, str]]:
        return [r[1:] for r in self.rows if r[0] == perk]

    def test_every_perk_has_its_row(self) -> None:
        perks = set(re.findall(r'"(\w+)"', re.search(r"export const PERKS = \[(.*?)\]", (SERVER / "staff.js").read_text(encoding="utf-8")).group(1)))
        self.assertGreaterEqual(len(perks), 7)
        self.assertEqual({r[0] for r in self.rows if r[0]}, perks | WITH_A_BOOST)

    def test_everyone_has_what_gd_quiet_does(self) -> None:
        everyone = [r for r in self.rows if not r[0]]
        self.assertGreaterEqual(len(everyone), 5)
        for _, name, free, boost in everyone:
            self.assertEqual((free, boost), ("Included", "Included"), name)
        for perk, name, free, boost in self.rows:
            if perk:   # (an extra is only ever more)
                self.assertNotEqual(free, "Included", name)
                self.assertNotIn(boost, ("Not included", ""), name)
                self.assertTrue(free.isdigit() == boost.isdigit() and (not free.isdigit() or int(free) < int(boost)), name)

    def test_the_numbers_are_the_servers(self) -> None:
        self.assertEqual([c[1:] for c in self.cells("big_races")], [(str(number("races.js", "MAX_MEMBERS")), str(number("races.js", "BIG_MEMBERS"))),
                                                                   (str(number("races.js", "MAX_ACTIVE")), str(number("races.js", "BIG_ACTIVE")))])
        self.assertEqual(self.cells("online_saves")[0][2], f"Your newest {number('saves.js', 'KEEP')}")
        (name, _, days), = self.cells("history")
        self.assertEqual(days, f"Last {number('history.js', 'levels')} days")
        self.assertIn(f"the last {number('history.js', 'settings')} copies of your settings", name)
        looks = {m for m in re.findall(r"skin-(\w+)", (ROOT / "app" / "obs_overlay.py").read_text(encoding="utf-8"))} - {"standard"}
        self.assertEqual((looks, self.cells("overlay_styles")[0][1:]), ({"glass", "neon", "minimal"}, ("1", str(1 + len(looks)))))


@unittest.skipUnless(shutil.which("node") and (PAGE_TESTS / "node_modules" / "jsdom").is_dir(), "needs Node and jsdom (npm ci --prefix tests/page)")
class PageTests(unittest.TestCase):
    def test_what_it_says_to_each_player(self) -> None:
        _web_ui, app, done = make_app({**BASE_CONFIG, "first_guide_done": True, "features_picked": True})
        try:
            state = app.get_state(True, True)
        finally:
            done()
        inn = {"account": {**state["account"], "status": "signed_in"}}
        perks = {**inn, "discord_member": True, "discord_perks": ["accent"]}
        who = [["signed out", {}], ["signed in", {**inn, "discord_member": False}], ["not known yet", {**inn, "discord_member": None}], ["a member", {**inn, "discord_member": True}],
               ["boosting", {**perks, "discord_booster": True}], ["a gift", {**perks, "discord_gifted": True}], ["the team", perks]]
        with tempfile.TemporaryDirectory() as folder:
            (Path(folder) / "data.json").write_text(json.dumps({"state": state, "who": who}, default=str), encoding="utf-8")
            out = subprocess.run(["node", str(PAGE_TESTS / "boost.mjs"), str(PAGE), str(Path(folder) / "data.json")],
                                 cwd=PAGE_TESTS, capture_output=True, text=True, encoding="utf-8", timeout=120)
        self.assertEqual(out.returncode, 0, out.stderr[-3000:])
        result = json.loads(out.stdout)
        self.assertEqual(result["errors"], [], "\n".join(result["errors"]))
        saw = result["saw"]
        invite = state["discord_invite"]
        self.assertTrue(saw["last_in_settings"], "at the bottom of the Settings screen")
        self.assertTrue(all(s["open"] for s in saw["who"].values()))
        steps = {name: (s["button"], s["did"], s["done"]) for name, s in saw["who"].items() if s["button"]}
        self.assertEqual(steps, {"signed out": ("Sign in with Discord", ["sign in"], [False, False, False]), "signed in": ("Join the Discord", [invite], [True, False, False]),
                                 "not known yet": ("Join the Discord", [invite], [True, False, False]), "a member": ("Boost in Discord", [invite], [True, True, False])})
        for name, s in saw["who"].items():
            has = name in ("boosting", "a gift", "the team")
            self.assertEqual((s["mine"], s["how"], bool(s["thanks"])), ([not has, has], not has, has), name)
        self.assertEqual([saw["who"][n]["thanks"] for n in ("boosting", "a gift", "the team")],
                         ["You're boosting the GD Quiet Discord. Thank you!", "You have these without boosting: a gift from the GD Quiet team.", "You have these for helping out with GD Quiet."])
        self.assertEqual(saw["closed"], [True, True, False, True])


if __name__ == "__main__":
    unittest.main()
