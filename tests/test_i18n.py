"""Settings > Language: the Spanish and Portuguese tables (languages/*.json, downloaded when picked)."""

from __future__ import annotations

import json
import re
import shutil
import subprocess
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "scripts"))
sys.path.insert(0, str(ROOT / "app"))
sys.path.insert(0, str(Path(__file__).resolve().parent))
import _isolation  # noqa: E402,F401

import i18n_strings as I  # noqa: E402

LANGS = ("es", "pt")
# Page text that stays as it is: a link's shape, the version's "v", and a line the page
# fills in with numbers as soon as it loads.
NOT_TRANSLATED = {
    "https://discord.com/api/webhooks/...",
    "v",
    "<0>0 apps selected</0> · <1>Threshold</1>: <2>50%</2>",
}


def parts(text: str) -> tuple[list[str], list[str], list[str]]:
    return (sorted(re.findall(r"\{\d+\}", text)), sorted(re.findall(r"</?\d+/?>", text)),
            sorted(re.findall(r"\{[A-Za-z_.]+\}", text)))


class TableTests(unittest.TestCase):
    def test_every_entry_keeps_its_blanks_and_parts(self) -> None:
        for code in LANGS:
            for key, value in I.load_table(code).items():
                self.assertIsInstance(value, str, (code, key))
                self.assertTrue(value.strip(), (code, key))
                self.assertEqual(parts(key), parts(value), f"{code}: {key!r} -> {value!r}")

    def test_every_piece_of_page_text_is_translated(self) -> None:
        page = I.html_strings()
        wanted = (page["text"] | page["attr"] | page["rich"]) - NOT_TRANSLATED
        for code in LANGS:
            missing = sorted(wanted - set(I.load_table(code)))
            self.assertEqual(missing, [], f"{code}: translate these in languages/{code}.json "
                                          f"(python scripts/i18n_strings.py missing {code} html rich)")

    def test_the_same_keys_in_both_languages(self) -> None:
        self.assertEqual(sorted(I.load_table("es")), sorted(I.load_table("pt")))


@unittest.skipUnless(shutil.which("node"), "Node.js isn't installed")
class TranslatorTests(unittest.TestCase):
    def test_lookup(self) -> None:
        script = r"""
const fs = require("fs"), vm = require("vm");
const ctx = { console };
vm.createContext(ctx);
vm.runInContext(fs.readFileSync(process.argv[1] + "/app-i18n.js", "utf8"), ctx);
ctx.LANG_ES = JSON.parse(fs.readFileSync(process.argv[2], "utf8"));
vm.runInContext(`
  i18nTable = i18nBuild({ "Completed": "Completado", "Attempt {0} · {1}": "Intento {0} · {1}",
    "Died at {0}%": "Murió al {0}%", "{0}% of {1}%": "{0}% de {1}%", "Got through {0} of {1} ({2}%)": "Pasaste {0} de {1} ({2}%)",
    "Kept <0>Save</0> here": "Guardado <0>Guardar</0> aquí", "Peak {0} BPM": "Máximo {0} BPM", "Off": "Apagado" });
  out = [i18nLookup("Completed"), i18nLookup("  Attempt 12 · Dec 6 "), i18nLookup("Attempt 3 · Completed"),
         i18nLookup("Died at 45.5%"), i18nLookup("62% of 80%"), i18nLookup("Got through 3 of 4 (75%)"),
         i18nLookup("12"), i18nLookup("Bloodbath"), i18nLookup("Kept <0>Save</0> here"), i18nLookup("Peak 171 BPM")];
  real = i18nBuild(LANG_ES);
`, ctx);
console.log(JSON.stringify({ out: ctx.out, rich: ctx.real.rich.size, pats: ctx.real.pats.length, text: ctx.real.text.size }));
"""
        res = subprocess.run(["node", "-e", script, str(ROOT / "app" / "ui"), str(ROOT / "languages" / "es.json")], capture_output=True, text=True,
                             timeout=60, encoding="utf-8")
        self.assertEqual(res.returncode, 0, res.stderr)
        data = json.loads(res.stdout)
        self.assertEqual(data["out"], ["Completado", "Intento 12 · Dec 6", "Intento 3 · Completado", "Murió al 45.5%",
                                       "62% de 80%", "Pasaste 3 de 4 (75%)", None, None, None, "Máximo 171 BPM"])
        self.assertGreater(data["rich"], 60)
        self.assertGreater(data["pats"], 300)
        self.assertGreater(data["text"], 1000)


class SettingTests(unittest.TestCase):
    def test_only_known_languages_are_saved(self) -> None:
        from _helpers import make_app

        web_ui, app, done = make_app()
        try:
            api = web_ui.WebApi(app)
            self.assertEqual(app.get_state(False, True)["cfg"]["language"], "")
            api.set_setting("language", "es")
            self.assertEqual(app.cfg["language"], "es")
            api.set_setting("language", "xx")
            self.assertEqual(app.cfg["language"], "es")
            api.set_setting("language", "en")
            self.assertEqual(app.cfg["language"], "en")
            self.assertIn(app.get_state(False, True)["windows_language"], ("", "en", "es", "pt"))
        finally:
            done()

    def test_ui_tabs_default_or_ultimate(self) -> None:
        from _helpers import make_app

        web_ui, app, done = make_app()
        try:
            api = web_ui.WebApi(app)
            self.assertEqual(app.get_state(False, True)["cfg"]["ui_tabs"], "default")
            api.set_setting("ui_tabs", "ultimate")
            self.assertEqual(app.cfg["ui_tabs"], "ultimate")
            api.set_setting("ui_tabs", "everything")
            self.assertEqual(app.cfg["ui_tabs"], "ultimate")
            api.set_setting("ui_tabs", "default")
            self.assertEqual(app.cfg["ui_tabs"], "default")
        finally:
            done()


if __name__ == "__main__":
    unittest.main()
