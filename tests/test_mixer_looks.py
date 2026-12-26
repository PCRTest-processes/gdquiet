"""The Audio mixer's looks (Look, above the mixer): nine ways to show the same mixer, picked by the
player and kept with the page's other choices. The sliders and layouts run in Node (mixer_looks_check.js)."""

from __future__ import annotations

import re
import shutil
import subprocess
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
UI = ROOT / "app" / "ui"
sys.path.insert(0, str(ROOT / "app"))
sys.path.insert(0, str(ROOT / "tests"))

import _isolation  # noqa: E402,F401
from _helpers import make_app  # noqa: E402


def _looks() -> list[str]:
    src = (UI / "app-mixer.js").read_text(encoding="utf-8")
    block = src[src.index("const MIX_LOOKS = ["):]
    block = block[:block.index("];")]
    return re.findall(r'\["([a-z]+)",', block)


class MixerLookTests(unittest.TestCase):
    @unittest.skipUnless(shutil.which("node"), "Node.js isn't installed")
    def test_its_sliders_and_every_looks_layout(self) -> None:
        out = subprocess.run(["node", str(ROOT / "tests" / "mixer_looks_check.js"), str(UI / "app-mixer.js")],
                             capture_output=True, text=True, timeout=60)
        self.assertEqual(out.returncode, 0, out.stdout + out.stderr)
        self.assertNotIn("FAIL", out.stdout)

    def test_the_picker_offers_every_look_classic_first(self) -> None:
        html = (UI / "index.html").read_text(encoding="utf-8")
        sel = html[html.index('id="mix-look"'):]
        sel = sel[:sel.index("</select>")]
        self.assertEqual(re.findall(r'<option value="([a-z]+)">', sel), _looks())
        self.assertEqual(_looks()[0], "classic")

    def test_each_look_has_its_own_styles(self) -> None:
        css = (UI / "styles.css").read_text(encoding="utf-8")
        for look in _looks()[1:]:
            with self.subTest(look=look):
                self.assertIn(f"#mix-console.look-{look}", css)

    def test_the_pick_is_kept_with_the_pages_choices(self) -> None:
        src = (UI / "app-mixer.js").read_text(encoding="utf-8")
        key = re.search(r'const MIX_LOOK_PREF = "([^"]+)"', src).group(1)
        w, app, done = make_app()
        try:
            self.assertTrue(app.set_page_pref(key, "orbs"))
            self.assertEqual(app.get_page_prefs().get(key), "orbs")
        finally:
            done()


if __name__ == "__main__":
    unittest.main()
