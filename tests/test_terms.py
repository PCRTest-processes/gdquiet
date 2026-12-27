"""GD Quiet's additional terms (app_terms.py): the website's text file, asking a player to agree to what's
new in it, and the Setup's terms saying that it counts."""

from __future__ import annotations

import json
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "app"))
import _isolation  # noqa: E402,F401
from _helpers import BASE_CONFIG, make_app  # noqa: E402

import app_terms  # noqa: E402
import backup  # noqa: E402
import online_api  # noqa: E402
from app_terms import parse_terms  # noqa: E402

ROOT = Path(__file__).resolve().parent.parent
PAGE_TESTS = ROOT / "tests" / "page"
SETUP_TERMS = (ROOT / "installer" / "TERMS.txt").read_text(encoding="utf-8")

FILE = """# How to add one:
#   --- 2027-01-05 | An example
#   Not a real one.

--- 2027-02-10 | Online races
Races are played online,
against other players.

What's kept:
- your name
- your best %,
  and your attempts
# (a note)

---2027-01-05|<img src=x onerror=alert(1)>
Only text.
"""
RACES, IMG = "2027-02-10 Online races", "2027-01-05 <img src=x onerror=alert(1)>"


class FileTests(unittest.TestCase):
    def test_what_the_file_holds(self) -> None:
        races, img = parse_terms(FILE)
        self.assertEqual(races, {"id": RACES, "date": "2027-02-10", "title": "Online races", "text": [
            "Races are played online, against other players.", "What's kept:", "- your name", "- your best %, and your attempts"]})
        self.assertEqual((img["id"], img["text"]), (IMG, ["Only text."]))
        self.assertEqual(parse_terms("\ufeff" + FILE.replace("\n", "\r\n")), [races, img])   # (saved by Notepad)

    def test_what_cant_be_read_is_left_out_and_the_rest_isnt(self) -> None:
        good = "--- 2027-01-05 | Good\nYes.\n"
        for bad in ("--- January 5 | Title\nText\n", "--- 2027-02-30 | Not a day\nText\n", "--- 2027-01-06 |\nText\n", "---\nText\n",
                    "--- 2027-01-06 | No text\n\n", "--- 2027-01-05 | Good\nThe same one again.\n", "Text before any title\n"):
            for text in (bad + good, good + bad):
                titles = [t["title"] for t in parse_terms(text)]
                self.assertEqual(titles, ["Good"], bad)
        for nothing in ("", "# only notes\n", "<!DOCTYPE html><html><body>Sign in to the school Wi-Fi</body></html>"):
            self.assertEqual(parse_terms(nothing), [])
        self.assertEqual(len(parse_terms("".join(f"--- 2027-01-05 | {n}\nText\n" for n in range(500)))), app_terms.MAX_TERMS)


class Answer:
    def __init__(self, text: str) -> None:
        self.data = text.encode("utf-8")

    def __enter__(self) -> "Answer":
        return self

    def __exit__(self, *_a: object) -> bool:
        return False

    def read(self, limit: int) -> bytes:
        return self.data[:limit]


class AgreeTests(unittest.TestCase):
    def setUp(self) -> None:
        self.web_ui, self.app, done = make_app(dict(BASE_CONFIG))
        self.addCleanup(done)
        self.api = self.web_ui.WebApi(self.app)
        self.asked: list = []

    def look(self, text: str) -> list[str]:
        def answer(req, timeout=0):
            self.asked.append(req)
            return Answer(text)
        with patch.object(online_api, "allowed", return_value=True), patch("app_terms.urllib.request.urlopen", side_effect=answer):
            self.app._check_terms()
        return self.app.get_state()["terms_new"]

    def test_asked_once_and_again_only_for_something_new(self) -> None:
        self.assertEqual(self.app.get_state()["terms_new"], [])
        self.assertEqual(self.look("# nothing yet\n"), [])
        one = "--- 2027-01-05 | One\nThe frist one.\n"
        self.assertEqual(self.look(one), ["One"])
        shown = self.api.get_terms()
        self.assertEqual((shown["page"], [t["id"] for t in shown["terms"]]), ("https://plugtopower.com/gdquiet/terms", ["2027-01-05 One"]))
        # One more is added while they read: agreeing is for what was on screen.
        self.look("--- 2027-01-09 | Two\nThe second.\n" + one)
        self.assertEqual(self.api.accept_terms(["2027-01-05 One"])["terms_new"], ["Two"])
        self.assertEqual(self.api.accept_terms(["2027-01-09 Two"])["terms_new"], [])
        self.assertEqual(set(self.app.cfg["terms_agreed"]), {"2027-01-05 One", "2027-01-09 Two"})
        self.assertGreater(min(self.app.cfg["terms_agreed"].values()), 1_700_000_000)     # (when)
        self.assertEqual(self.look("--- 2027-01-05 | One\nThe first one.\n"), [])         # a typo fixed
        self.assertEqual(self.look("--- 2027-03-01 | One\nNow it says more.\n"), ["One"])  # a new date

    def test_only_what_was_shown_can_be_agreed_to(self) -> None:
        self.look("--- 2027-01-05 | One\nText\n")
        for wrong in (None, "2027-01-05 One", [], ["2099-01-01 Something else"], [["x"]], {"2027-01-05 One": 1}):
            self.assertEqual(self.api.accept_terms(wrong)["terms_new"], ["One"], wrong)
        self.api.set_setting("terms_agreed", {"2027-01-05 One": 1})
        self.assertEqual((self.app.cfg["terms_agreed"], self.app.get_state()["terms_new"]), ({}, ["One"]))
        self.app.cfg["terms_agreed"] = "damaged"
        self.assertEqual(self.app.get_state()["terms_new"], ["One"])
        self.assertEqual(self.api.accept_terms(["2027-01-05 One"])["terms_new"], [])

    def test_someone_elses_settings_dont_agree_for_you(self) -> None:
        self.assertIn("terms_agreed", backup.THIS_PC_KEYS)
        self.assertNotIn("terms_agreed", backup.cloud_settings({"terms_agreed": {"2027-01-05 One": 1}, "theme": "dark"}))

    def test_what_is_asked_and_when_it_fails(self) -> None:
        self.look("--- 2027-01-05 | One\nText\n")
        req = self.asked[0]
        self.assertEqual((req.full_url, req.get_method(), req.data), ("https://plugtopower.com/gdquiet/terms.txt", "GET", None))
        self.assertEqual({k.lower() for k in req.headers}, {"accept", "user-agent"})
        self.assertRegex(req.get_header("User-agent"), r"^GDQuiet/[\d.]+$")
        with patch.object(online_api, "allowed", return_value=True), patch("app_terms.urllib.request.urlopen", side_effect=OSError("offline")):
            self.assertRaises(OSError, self.app._check_terms)                            # (the loop that calls it writes it down)
        self.assertEqual(self.app.get_state()["terms_new"], ["One"])                     # what it knew stays
        with patch("app_terms.urllib.request.urlopen", side_effect=AssertionError("asked")):
            self.app._check_terms()                                                      # switched off (as in every test)

    def test_the_page_can_open_the_terms(self) -> None:
        with patch("web_ui.webbrowser.open") as opened:
            self.assertTrue(self.app.open_url("https://plugtopower.com/gdquiet/terms"))
            self.assertFalse(self.app.open_url("https://plugtopower.com/"))
        opened.assert_called_once()


class SetupTests(unittest.TestCase):
    def test_the_setups_terms_say_that_the_page_counts(self) -> None:
        added = SETUP_TERMS[SETUP_TERMS.index("11. ADDITIONAL TERMS"):]
        self.assertIn(app_terms.TERMS_PAGE, added)
        self.assertIn("part of this agreement", added)
        self.assertIn("asks you to agree", " ".join(added.split()))
        self.assertIn("reads the list of them from plugtopower.com", SETUP_TERMS)        # (what it does online is listed there)
        self.assertLess(SETUP_TERMS.index("section 11"), 1000)                           # said before "I accept" too


@unittest.skipUnless(shutil.which("node") and (PAGE_TESTS / "node_modules" / "jsdom").is_dir(), "needs Node and jsdom (npm ci --prefix tests/page)")
class PageTests(unittest.TestCase):
    def test_reading_and_agreeing_on_the_page(self) -> None:
        _web_ui, app, done = make_app(dict(BASE_CONFIG))
        try:
            app._terms = parse_terms(FILE)
            data = {"state": app.get_state(True, True), "terms": app.get_terms(),
                    "spanish": json.loads((ROOT / "languages" / "es.json").read_text(encoding="utf-8"))}
        finally:
            done()
        with tempfile.TemporaryDirectory() as folder:
            (Path(folder) / "data.json").write_text(json.dumps(data, default=str), encoding="utf-8")
            out = subprocess.run(["node", str(PAGE_TESTS / "terms.mjs"), str(ROOT / "app" / "ui" / "index.html"), str(Path(folder) / "data.json")],
                                 cwd=PAGE_TESTS, capture_output=True, text=True, encoding="utf-8", timeout=120)
        self.assertEqual(out.returncode, 0, out.stderr[-3000:])
        result = json.loads(out.stdout)
        self.assertEqual(result["errors"], [], "\n".join(result["errors"]))
        saw = result["saw"]
        img = "<img src=x onerror=alert(1)>"
        self.assertEqual((saw["nothing_new"][0], saw["note"], saw["open"]), (False, [True, f"Online races · {img}"], True))
        self.assertEqual(saw["list"], ["H3: Online races", "P: Applies from February 10, 2027", "P: Races are played online, against other players.",
                                       "P: What's kept:", "LI: your name", "LI: your best %, and your attempts",
                                       f"H3: {img}", "P: Applies from January 5, 2027", "P: Only text."])
        self.assertEqual(saw["pictures"], 0, "what the file says never becomes a part of the page")
        self.assertEqual((saw["later"], saw["escape"]), ([True, True, 0], True), "Not now and Escape leave the note there")
        self.assertEqual(saw["agreed"], [True, False, [[RACES, IMG]]])
        self.assertEqual(saw["opened"], ["https://plugtopower.com/gdquiet/terms"] * 2)
        title, agree, spanish = saw["spanish"]
        self.assertEqual((title, agree), ("Novedades en los términos de GD Quiet", "Acepto"))
        self.assertEqual((spanish[0], spanish[1]), ("H3: Online races", "P: Se aplica desde el 10 de febrero de 2027"))


if __name__ == "__main__":
    unittest.main()
