"""Settings > Language: only English comes with GD Quiet; the language picked (and only that
one) is downloaded, kept on this PC, and handed to the page (languages.py, app_languages.py)."""

from __future__ import annotations

import json
import sys
import time
import unittest
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parent.parent
APP_DIR = ROOT / "app"
sys.path.insert(0, str(APP_DIR))
import _isolation  # noqa: E402,F401  (temp APPDATA, no log file, no game access, no online calls)
from _helpers import make_app  # noqa: E402

import languages  # noqa: E402
from test_obs_clips import wait_for  # noqa: E402

TABLE = {f"English text {i}": f"Texto {i}" for i in range(80)}


def fake_github(tables: dict[str, object]):
    """A fetch that answers from `tables` (url -> table, or an Exception to raise)."""
    asked: list[str] = []

    def fetch(url: str) -> bytes:
        asked.append(url)
        answer = tables.get(url, OSError("404"))
        if isinstance(answer, Exception):
            raise answer
        return json.dumps(answer).encode("utf-8")

    return fetch, asked


class LanguageFileTests(unittest.TestCase):
    def tearDown(self) -> None:
        for code in languages.DOWNLOADED:
            languages.pack_path(code).unlink(missing_ok=True)

    def test_only_english_comes_with_gd_quiet(self) -> None:
        self.assertEqual(sorted(p.name for p in (APP_DIR / "ui").glob("app-lang-*")), [])
        self.assertNotIn("app-lang-", (APP_DIR / "ui" / "index.html").read_text(encoding="utf-8"))
        for code in languages.DOWNLOADED:
            table = json.loads((ROOT / "languages" / f"{code}.json").read_text(encoding="utf-8"))
            self.assertEqual(languages.clean_table(table), table)   # every table in the repo is a good one

    def test_this_versions_table_first_then_the_newest(self) -> None:
        self.assertEqual(languages.urls("es", "8.4.0-beta.7"), [
            "https://raw.githubusercontent.com/PCRTest-processes/gdquiet/v8.4.0-beta.7/languages/es.json",
            "https://raw.githubusercontent.com/PCRTest-processes/gdquiet/main/languages/es.json",
        ])
        fetch, asked = fake_github({languages.urls("es", "8.4.0")[1]: TABLE})   # this version's isn't there
        pack = languages.download_pack("es", "8.4.0", fetch=fetch)
        self.assertEqual(len(asked), 2)
        self.assertEqual(pack["strings"], TABLE)
        self.assertEqual(languages.load_pack("es"), {"version": "8.4.0", "strings": TABLE})
        self.assertEqual(languages.translate("English text 3", "es"), "Texto 3")
        self.assertEqual(languages.translate("Not in it", "es"), "Not in it")

    def test_a_bad_download_is_never_kept(self) -> None:
        for bad in (["a list"], {"too": "small"}, {f"k{i}": 5 for i in range(80)}):
            fetch, _ = fake_github({u: bad for u in languages.urls("pt", "1.0.0")})
            with self.assertRaises(languages.LanguageError):
                languages.download_pack("pt", "1.0.0", fetch=fetch)
        self.assertIsNone(languages.load_pack("pt"))
        fetch, _ = fake_github({})
        with self.assertRaises(languages.LanguageError) as err:
            languages.download_pack("pt", "1.0.0", fetch=fetch)
        self.assertIn("tries again later", str(err.exception))

    def test_only_languages_gd_quiet_has(self) -> None:
        with self.assertRaises(languages.LanguageError):
            languages.download_pack("xx", "1.0.0", fetch=lambda url: b"{}")
        self.assertIsNone(languages.load_pack("../config"))


class LanguageAppTests(unittest.TestCase):
    def setUp(self) -> None:
        self.web_ui, self.app, done = make_app()
        self.addCleanup(done)
        self.api = self.web_ui.WebApi(self.app)
        self.app._lang_error, self.app._lang_failed_at = {}, {}

    def tearDown(self) -> None:
        for code in languages.DOWNLOADED:
            languages.pack_path(code).unlink(missing_ok=True)

    def test_picking_a_language_downloads_it_and_the_page_gets_it(self) -> None:
        def download(code, version, fetch=None):
            time.sleep(0.2)
            languages.pack_dir().mkdir(parents=True, exist_ok=True)
            languages.pack_path(code).write_text(json.dumps(
                {"format": 1, "code": code, "version": version, "strings": TABLE}), encoding="utf-8")
            return {"version": version, "strings": TABLE}

        with patch.object(languages, "download_pack", side_effect=download) as dl:
            self.api.set_setting("language", "es")
            self.assertEqual(self.app.get_state(False, True)["language_pack"]["status"], "downloading")
            self.assertTrue(wait_for(lambda: self.app.get_state(False, True)["language_pack"]["status"] == "ready"))
        dl.assert_called_once()
        self.assertEqual(dl.call_args.args[0], "es")
        self.assertEqual(self.api.get_language_pack("es")["strings"], TABLE)
        self.assertIsNone(self.api.get_language_pack("pt")["strings"])          # only the one picked
        self.assertFalse(languages.pack_path("pt").exists())
        names = [l["code"] for l in self.app.get_state(False, True)["language_pack"]["languages"]]
        self.assertEqual(names, ["en", "es", "pt"])

    def test_english_downloads_nothing(self) -> None:
        with patch.object(languages, "download_pack") as dl:
            self.api.set_setting("language", "en")
            time.sleep(0.05)
        dl.assert_not_called()
        self.assertEqual(self.app.get_state(False, True)["language_pack"]["status"], "ready")

    def test_a_failed_download_says_why_and_can_be_tried_again(self) -> None:
        with patch.object(languages, "download_pack", side_effect=languages.LanguageError("Couldn't download Español: x")):
            self.api.set_setting("language", "es")
            self.assertTrue(wait_for(lambda: self.app.get_state(False, True)["language_pack"]["status"] == "failed"))
        self.assertIn("Couldn't download", self.app.get_state(False, True)["language_pack"]["error"])
        with patch.object(languages, "download_pack", return_value={"version": "x", "strings": TABLE}) as dl:
            self.app._want_language("es")              # too soon after failing: not tried by itself
            time.sleep(0.05)
            dl.assert_not_called()
            self.api.retry_language_download()           # "Try again"
            self.assertTrue(wait_for(lambda: dl.called))

    def test_an_older_versions_table_is_used_while_the_new_one_downloads(self) -> None:
        languages.pack_dir().mkdir(parents=True, exist_ok=True)
        languages.pack_path("pt").write_text(json.dumps(
            {"format": 1, "code": "pt", "version": "0.0.1", "strings": TABLE}), encoding="utf-8")
        self.app.cfg["language"] = "pt"
        with patch.object(languages, "download_pack", side_effect=lambda *a, **k: time.sleep(0.3)) as dl:
            self.app._want_language("pt")
            self.assertEqual(self.app.get_state(False, True)["language_pack"]["status"], "ready")   # (the old one)
            self.assertTrue(wait_for(lambda: dl.called))


if __name__ == "__main__":
    unittest.main()
