"""The % in another colour or font than Geometry Dash's own white one: some mods change it,
and some only once you pass your best. Drawn with Windows' fonts, never the game's."""

from __future__ import annotations

import random
import sys
import time
import unittest
from pathlib import Path
from unittest import mock

APP_DIR = Path(__file__).resolve().parent.parent / "app"
sys.path.insert(0, str(APP_DIR))
import _isolation  # noqa: E402,F401  (temp APPDATA, no log file, no game access)
from _helpers import some  # noqa: E402

from PIL import Image, ImageDraw, ImageFont  # noqa: E402

import font_reader as fr  # noqa: E402
import percent_ink as pi  # noqa: E402
import screen_reader as sr  # noqa: E402

COLOURS = {
    "white": (255, 255, 255), "green": (0, 255, 0), "gold": (255, 215, 0), "red": (255, 50, 50),
    "pinkish purple": (230, 90, 255), "purple": (170, 70, 255), "pink": (255, 110, 210), "cyan": (0, 255, 255),
}


def font(name: str, size: int = 36) -> ImageFont.FreeTypeFont | None:
    try:
        return ImageFont.truetype(name, size)
    except OSError:
        return None


HAVE_FONTS = all(font(n) for n in ("arialbd.ttf", "verdanab.ttf", "arial.ttf"))


def frame(text: str, colour=(255, 255, 255), face="arialbd.ttf", bg=(40, 90, 170), width=1920) -> Image.Image:
    """The top of the game's window: the progress bar, and the % right of it."""
    img = Image.new("RGB", (width, 130), bg)
    d = ImageDraw.Draw(img)
    mid = width // 2
    d.rounded_rectangle((mid - 350, 14, mid + 350, 44), radius=12, outline=(255, 255, 255), width=3, fill=(0, 0, 0))
    d.rectangle((mid - 340, 20, mid - 100, 38), fill=(60, 220, 255))
    d.text((mid + 370, 8), text, font=font(face), fill=colour, stroke_width=3, stroke_fill=(0, 0, 0))
    return img


def taught(face: str) -> dict[str, list]:
    reader = fr.FontPercentReader()
    for text in ("10.23%", "45.67%", "89.01%"):
        assert reader.learn(sr._extract_ink(frame(text, face=face).crop((1320, 0, 1700, 60))), text)
    return reader.learned


@unittest.skipUnless(HAVE_FONTS, "Windows' fonts aren't here")
class ColourTests(unittest.TestCase):
    def ocr(self) -> sr.WinRtPercentOcr:
        ocr = sr.WinRtPercentOcr()
        self.addCleanup(ocr.close)
        return ocr

    def test_known_shapes_are_read_in_every_colour(self) -> None:
        ocr = self.ocr()
        ocr.font = fr.FontPercentReader(learned=taught("arialbd.ttf"))
        with mock.patch.object(ocr, "recognize_gray", return_value=""):     # no Windows OCR: just the shapes
            for name, colour in COLOURS.items():
                for bg in ((40, 90, 170), (12, 12, 20), (120, 120, 120)):
                    with self.subTest(colour=name, bg=bg):
                        ocr._tint = ocr._row = None
                        pct, _text, box, _luma = ocr.read_percent_with_meta(frame("47.31%", colour, bg=bg), 47.2)
                        self.assertEqual(pct, 47.31)
                        self.assertGreater(some(box)[0], 1300)      # where it is, for the next read
                        self.assertEqual(ocr.last_source, "font")

    def test_a_percent_that_changes_past_your_best_stays_read(self) -> None:
        ocr = self.ocr()
        ocr.font = fr.FontPercentReader(learned=taught("arialbd.ttf"), more_seeds=[
            {ch: shapes[0] for ch, shapes in taught("verdanab.ttf").items()}])
        last = None
        with mock.patch.object(ocr, "recognize_gray", return_value=""):
            for i in range(24):
                value = 38 + i * 0.27
                past = 40 <= value < 43     # and back to the first one after dying
                shown = frame(f"{value:.2f}%", COLOURS["pinkish purple"] if past else COLOURS["white"],
                              "verdanab.ttf" if past else "arialbd.ttf")
                pct = ocr.read_percent_with_meta(shown, last)[0]
                self.assertEqual(pct, round(value, 2))
                last = pct

    def test_what_isnt_a_number_has_no_percent(self) -> None:
        ocr = self.ocr()
        ocr.font = fr.FontPercentReader(learned=taught("arialbd.ttf"))
        for text in ("Attempt 12", "FPS 240", "240", "x2", "Paused"):
            for colour in (COLOURS["white"], COLOURS["green"]):
                self.assertIsNone(ocr.read_percent_with_meta(frame(text, colour))[0], text)

    def test_windows_ocr_reads_an_unknown_font_in_a_colour(self) -> None:
        ocr = self.ocr()
        if not ocr.available():
            self.skipTest("Windows OCR unavailable")
        right = 0
        cases = [(c, f, t) for c in ("green", "gold", "pinkish purple") for f in ("arialbd.ttf", "verdanab.ttf")
                 for t in ("26%", "8%", "47.31%", "90.05%")]
        for colour, face, text in cases:
            ocr._tint = ocr._row = ocr.decimal_places = None
            want = float(text[:-1])
            pct = ocr.read_percent_with_meta(frame(text, COLOURS[colour], face), want - 0.1)[0]
            self.assertIn(pct, (want, None))        # nothing rather than something wrong
            right += pct == want
        self.assertGreaterEqual(right, len(cases) - 3)

    def test_a_very_wide_screen_can_be_read(self) -> None:
        ocr = self.ocr()
        img = Image.new("RGB", (7680, 90), (20, 20, 30))
        ImageDraw.Draw(img).line((5, 40, 7670, 40), fill=(255, 255, 255), width=4)
        gray, _box = sr._prepare_ocr_gray(img)
        self.assertLessEqual(max(some(gray).size), sr.OCR_LARGEST)
        self.assertIsNone(ocr.read_percent_with_meta(img)[0])
        ocr.recognize_text(Image.new("L", (12000, 40), 255))        # Windows OCR refuses this one as it is

    def test_menus_try_the_colours_only_now_and_then(self) -> None:
        ocr = self.ocr()
        with mock.patch.object(ocr, "recognize_gray", return_value="") as read, \
                mock.patch.object(pi, "tints", wraps=pi.tints) as tints:
            for _ in range(9):
                ocr.read_percent_with_meta(frame("Paused"), quick=True)
        self.assertEqual(tints.call_count, 3)
        self.assertLessEqual(read.call_count, 18)


class NumberTests(unittest.TestCase):
    def row(self, digits: int, point_at: int | None = None) -> pi.Row:
        return pi.Row(1.0, (0, 0, 10, 10), digits, point_at)

    def test_the_shapes_say_how_many_digits_there_are(self) -> None:
        read = pi.number_from_strip
        self.assertEqual(read("Progress is 26% and 26%", self.row(2)), ("26%", True))
        self.assertEqual(read("Progress is 260/0 and 260/0", self.row(2)), ("26%", True))
        self.assertEqual(read("Progress is 4731% and", self.row(4, 2)), ("47.31%", True))   # the point was dropped
        self.assertEqual(read("Progress is es.29%", self.row(4, 2)), ("65.29%", True))
        self.assertIsNone(read("Progress is 3.0% and 3.0%", self.row(3, 2)))                # 33.0: one is missing
        self.assertEqual(read("Progress is 74.14%", self.row(3, 1)), ("74.14%", True))      # 7 and 4 touch
        self.assertIsNone(read("Progress is 301%", self.row(2)))
        self.assertEqual(read("Progress is 5370", self.row(2)), ("53%", False))             # a % read as 70: not sure
        for text in ("", "Progress is and", "Progress is 240 and 240", "Progress is Attempt"):
            self.assertIsNone(read(text, self.row(2)), text)

    def test_colours_found_are_the_ones_there(self) -> None:
        img = Image.new("RGB", (400, 60), (20, 60, 200))
        ImageDraw.Draw(img).rectangle((50, 10, 150, 40), fill=(230, 90, 255))
        found = [t.rgb for t in pi.tints(img) if t.hue is None]
        self.assertTrue(any(pi._apart(c, (230, 90, 255)) <= 16 for c in found), found)
        ink = pi.ink(img, pi.Tint((230, 90, 255)))
        self.assertLess(ink.getpixel((100, 25)), 40)
        self.assertGreater(ink.getpixel((300, 25)), 215)


@unittest.skipUnless(HAVE_FONTS, "Windows' fonts aren't here")
class FontTests(unittest.TestCase):
    def ink(self, text: str, face: str = "arialbd.ttf") -> Image.Image:
        return sr._extract_ink(frame(text, face=face).crop((1320, 0, 1700, 60)))

    def test_a_half_learned_font_doesnt_guess(self) -> None:
        reader = fr.FontPercentReader()
        for text in ("10.23%", "45.07%", "31.52%"):
            self.assertTrue(reader.learn(self.ink(text), text))
        for text in ("16.23%", "40.86%", "19.92%"):     # 6, 8 and 9 weren't seen yet
            self.assertIsNone(reader.read(self.ink(text)), text)
        self.assertEqual(some(reader.read(self.ink("13.52%")))[0], "13.52%")

    def test_both_fonts_stay_learned(self) -> None:
        reader = fr.FontPercentReader()
        rng = random.Random(3)
        for face in ("arialbd.ttf", "verdanab.ttf"):
            for _ in range(20):
                text = f"{rng.uniform(10, 99):.2f}%"
                reader.learn(self.ink(text, face), text)
        for face in ("arialbd.ttf", "verdanab.ttf"):
            self.assertEqual(some(reader.read(self.ink("47.31%", face)))[0], "47.31%")

    def test_the_games_other_fonts_are_loaded_once_and_only_when_wanted(self) -> None:
        seeds = {ch: shapes[0] for ch, shapes in taught("verdanab.ttf").items()}
        reader = fr.FontPercentReader(seeds={ch: s[0] for ch, s in taught("arialbd.ttf").items()})
        reader.want_spare()                 # the game's folder isn't known: nothing to load
        reader.folder = Path("somewhere")
        with mock.patch.object(fr, "spare_fonts", return_value=[seeds]) as load:
            self.assertIsNone(reader.read_spare(self.ink("47.31%", "verdanab.ttf")))
            reader.want_spare()
            reader.want_spare()
            until = time.monotonic() + 5
            while not reader.spare and time.monotonic() < until:
                time.sleep(0.01)
        load.assert_called_once()
        self.assertEqual(some(reader.read_spare(self.ink("47.31%", "verdanab.ttf")))[0], "47.31%")
        self.assertIs(reader.more_seeds[0], seeds)      # kept: the next read has it at once


class UpdatePackTests(unittest.TestCase):
    def test_the_app_only_needs_what_older_apps_came_with(self) -> None:
        # Pillow's drawing parts aren't in the apps before 8.8.9: with an update pack that needs them, they couldn't start.
        for path in sorted((Path(__file__).resolve().parents[1] / "app").glob("*.py")):
            for part in ("ImageDraw", "ImageFont"):
                self.assertNotRegex(path.read_text(encoding="utf-8"), rf"import .*\b{part}\b", path.name)

    def test_the_words_around_the_number(self) -> None:
        for text in (pi._BEFORE, pi._BETWEEN):
            word = pi._word(text)
            self.assertEqual((word.height, word.getextrema()), (pi._STRIP_H * 2, (0, 255)), text)


if __name__ == "__main__":
    unittest.main()
