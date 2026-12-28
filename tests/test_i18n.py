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
SHORT = "|short"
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
        es, pt = ({k for k in I.load_table(code) if not k.endswith(SHORT)} for code in LANGS)
        self.assertEqual(sorted(es), sorted(pt))   # (each has the shorter texts it needs)

    def test_shorter_texts(self) -> None:
        """Settings > Language > Long texts: "<English>|short" says the same in fewer words."""
        for code in LANGS:
            table = I.load_table(code)
            shorter = [k for k in table if k.endswith(SHORT)]
            self.assertGreater(len(shorter), 10, code)
            for key in shorter:
                whole = key[:-len(SHORT)]
                self.assertIn(whole, table, f"{code}: {key!r} has no full text")
                self.assertLess(len(table[key]), len(table[whole]), f"{code}: {key!r} isn't shorter")

    def test_a_tab_or_button_is_called_the_same_everywhere(self) -> None:
        """The short name of a tab or a button is the one every other text calls it by too."""
        for code in LANGS:
            table = I.load_table(code)
            for name in ("Apps to mute", "Unmute & undeafen all"):
                for key in [k for k in table if name in k and k != name and not k.endswith(SHORT)]:
                    self.assertIn(table[name], table[key], f"{code}: {key!r}")
                    self.assertIn(table[name + SHORT], table.get(key + SHORT, ""), f"{code}: {key!r} needs a shorter text too")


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
  const words = { "Save": "Guardar todo", "Save|short": "Guardar", "Full <0>560</0>": "Completo <0>560</0>", "Full <0>560</0>|short": "Grande <0>560</0>",
    "Ends in {0}": "Termina dentro de {0}", "Ends in {0}|short": "Acaba en {0}", "Off": "Apagado" };
  const texts = () => [i18nLookup("Save"), i18nTable.rich.get("Full <0>560</0>"), i18nLookup("Ends in 3d"), i18nLookup("Off"), i18nLookup("Save|short")];
  i18nTable = i18nBuild(words, true); short = texts();
  i18nTable = i18nBuild(words, false); whole = texts();
`, ctx);
console.log(JSON.stringify({ out: ctx.out, rich: ctx.real.rich.size, pats: ctx.real.pats.length, text: ctx.real.text.size, short: ctx.short, whole: ctx.whole }));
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
        # Long texts: the shorter ones where there are any, or all of them whole.
        self.assertEqual(data["short"], ["Guardar", "Grande <0>560</0>", "Acaba en 3d", "Apagado", None])
        self.assertEqual(data["whole"], ["Guardar todo", "Completo <0>560</0>", "Termina dentro de 3d", "Apagado", None])

    def test_a_text_thats_already_there_isnt_set_again(self) -> None:
        """Every refresh sets all of its texts: the same one again had the browser go over the whole page."""
        script = r"""
const fs = require("fs"), vm = require("vm");
let sets = 0;
class Text { constructor(data) { this.data = data; this.nodeType = 3; this.nextSibling = null; } }
class Node { get textContent() { return this.kids.map((k) => k.data).join(""); } set textContent(v) { sets += 1; this.kids = v ? [new Text(v)] : []; } }
class Element extends Node { constructor() { super(); this.kids = []; this.nodeType = 1; } get firstChild() { return this.kids[0] || null; } }
const ctx = { console, Node, Element };
vm.createContext(ctx);
vm.runInContext(fs.readFileSync(process.argv[1] + "/app-i18n.js", "utf8") + "; this.i18nText = i18nText; i18nSkipSame();", ctx);
const el = new Element(), out = [];
const set = (text) => { const was = sets; el.textContent = text; out.push([sets - was, el.textContent]); };
set("");                                                     // nothing there, and nothing to be there
set("Saved"); set("Saved"); set("Save"); set("Save");
el.kids[0].data = "Guardar"; ctx.i18nText.set(el.kids[0], ["Save", "Guardar"]);     // (translated)
set("Save"); set("Guardar"); set("Guardar"); set(12); set(12); set(null); set(undefined);
el.kids = [new Text("a"), new Text("b")]; el.kids[0].nextSibling = el.kids[1];
set("ab"); set("ab");                                        // (two parts, made one)
console.log(JSON.stringify(out));
"""
        res = subprocess.run(["node", "-e", script, str(ROOT / "app" / "ui")], capture_output=True, text=True, timeout=60, encoding="utf-8")
        self.assertEqual(res.returncode, 0, res.stderr)
        self.assertEqual(json.loads(res.stdout), [
            [0, ""], [1, "Saved"], [0, "Saved"], [1, "Save"], [0, "Save"],
            [0, "Guardar"], [1, "Guardar"], [0, "Guardar"], [1, "12"], [0, "12"], [1, ""], [0, ""],
            [1, "ab"], [0, "ab"]])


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

    def test_long_texts_short_or_full(self) -> None:
        from _helpers import make_app

        web_ui, app, done = make_app()
        try:
            api = web_ui.WebApi(app)
            self.assertEqual(app.get_state(False, True)["cfg"]["long_texts"], "short")
            api.set_setting("long_texts", "full")
            self.assertEqual(app.cfg["long_texts"], "full")
            for wrong in ("everything", "", 5, None, ["full"]):
                api.set_setting("long_texts", wrong)
                self.assertEqual(app.cfg["long_texts"], "full")
            api.set_setting("long_texts", "short")
            self.assertEqual(app.cfg["long_texts"], "short")
        finally:
            done()
        # The page offers those two, and only shows the choice for a language that has shorter texts.
        page = (ROOT / "app" / "ui" / "index.html").read_text(encoding="utf-8")
        choice = re.search(r'<select class="inp" id="set-long-texts".*?</select>', page).group(0)
        self.assertEqual(tuple(re.findall(r'<option value="(\w+)"', choice)), web_ui.LONG_TEXTS)
        self.assertRegex(page, r'id="long-texts-row" hidden>')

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
