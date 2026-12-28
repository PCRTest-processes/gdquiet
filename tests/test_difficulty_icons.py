"""The difficulty faces (app/difficulty_icons.py): kept as big as the game's own, and an older,
smaller saved copy cut again, from the folder it remembers or Steam's, with the game closed."""

from __future__ import annotations

import base64
import io
import json
import os
import plistlib
import shutil
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "app"))
import _isolation  # noqa: E402,F401

import difficulty_icons as di  # noqa: E402
from PIL import Image  # noqa: E402

FACE = 120   # (about the size of a face in the game's UHD sheet)


def fake_game(folder: Path) -> Path:
    """A game folder with a UHD sheet holding every face, each 120 px."""
    res = folder / "Resources"
    res.mkdir(parents=True)
    names = [*di.ICON_FRAMES.values(), *dict.fromkeys(name for name, _colour in di.COIN_FRAMES.values())]
    sheet = Image.new("RGBA", (FACE * 4, FACE * 4), (0, 0, 0, 0))
    frames = {}
    for i, name in enumerate(names):
        x, y = (i % 4) * FACE, (i // 4) * FACE
        sheet.paste(Image.new("RGBA", (FACE, FACE), (20 * i % 255, 120, 200, 255)), (x, y))
        frames[name] = {"textureRect": f"{{{{{x},{y}}},{{{FACE},{FACE}}}}}", "textureRotated": False}
    sheet.save(res / "GJ_GameSheet03-uhd.png")
    with (res / "GJ_GameSheet03-uhd.plist").open("wb") as fh:
        plistlib.dump({"frames": frames}, fh)
    return folder


def size_of(data_url: str) -> tuple[int, int]:
    return Image.open(io.BytesIO(base64.b64decode(data_url.split(",", 1)[1]))).size


class FacesTests(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.tmp, ignore_errors=True)
        self.cache = self.tmp / "appdata"
        self.cache.mkdir()
        self.game = fake_game(self.tmp / "Geometry Dash")
        env = patch.dict(os.environ, {"GDQUIET_NO_GAME_ACCESS": ""})
        env.start()
        self.addCleanup(env.stop)

    def test_faces_are_kept_as_big_as_the_games(self) -> None:
        icons = di.icons_from_game_folder(self.game)
        self.assertEqual(len(icons), len(di.ALL_KEYS))
        self.assertEqual(size_of(icons["extreme_demon"]), (FACE, FACE), "not shrunk to 48 px any more")

    def test_an_old_small_copy_is_cut_again_from_steam_with_the_game_closed(self) -> None:
        small = {k: v for k, v in di.icons_from_game_folder(self.game).items()}
        # (The copy from before: plain {face: picture}, 48 px.)
        old = {}
        for k, v in small.items():
            im = Image.open(io.BytesIO(base64.b64decode(v.split(",", 1)[1])))
            im.thumbnail((48, 48))
            buf = io.BytesIO()
            im.save(buf, format="PNG")
            old[k] = "data:image/png;base64," + base64.b64encode(buf.getvalue()).decode()
        (self.cache / di.CACHE_FILE).write_text(json.dumps(old), encoding="utf-8")
        faces = di.DifficultyIcons(self.cache)
        with patch("font_reader.game_folder_for_process", return_value=None), patch.object(di, "steam_game_folders", return_value=[self.game]):
            icons = faces.get()
        self.assertEqual(size_of(icons["easy_demon"]), (FACE, FACE))
        saved = json.loads((self.cache / di.CACHE_FILE).read_text(encoding="utf-8"))
        self.assertEqual((saved["v"], saved["folder"]), (di.CACHE_VERSION, str(self.game)))

    def test_a_current_copy_is_used_without_reading_the_game(self) -> None:
        icons = di.icons_from_game_folder(self.game)
        (self.cache / di.CACHE_FILE).write_text(json.dumps({"v": di.CACHE_VERSION, "size": di.ICON_SIZE, "folder": "", "icons": icons}), encoding="utf-8")
        with patch.object(di, "icons_from_game_folder", side_effect=AssertionError("read the game")):
            self.assertEqual(di.DifficultyIcons(self.cache).get(), icons)

    def test_the_old_copy_still_shows_until_bigger_ones_can_be_cut(self) -> None:
        old = di.icons_from_game_folder(self.game)
        (self.cache / di.CACHE_FILE).write_text(json.dumps(old), encoding="utf-8")
        with patch("font_reader.game_folder_for_process", return_value=None), patch.object(di, "steam_game_folders", return_value=[]):
            self.assertEqual(di.DifficultyIcons(self.cache).get(), old)

    def test_a_coin_is_cut_without_the_rings_around_it(self) -> None:
        n, mid = 176, 87.5
        ring = lambda x, y: ((x - mid) ** 2 + (y - mid) ** 2) ** 0.5
        coin = Image.new("RGBA", (n, n))
        coin.putdata([(0, 0, 0, 0) if ring(x, y) > 88 else (255, 255, 255, 255) if ring(x, y) > 82 else (0, 0, 0, 255) if ring(x, y) > 75
                      else (235, 137, 0, 255) for y in range(n) for x in range(n)])
        got = di._coin_only(coin)
        self.assertEqual((got.width, got.getpixel((0, 0))[3], got.getpixel((got.width // 2, got.width // 2))), (152, 0, (235, 137, 0, 255)))
        seen = [p for p in got.getdata() if p[3] > 128]
        self.assertFalse([p for p in seen if p[:3] == (255, 255, 255)], "none of the white ring")
        self.assertGreater(sum(p[:3] == (235, 137, 0) for p in seen) / len(seen), 0.95)

    def test_the_copy_with_the_old_coins_is_cut_again_from_its_own_folder(self) -> None:
        old = {k: "data:image/png;base64,QQ==" for k in di.ALL_KEYS}
        (self.cache / di.CACHE_FILE).write_text(json.dumps({"v": 3, "size": 160, "folder": str(self.game), "icons": old}), encoding="utf-8")
        with patch("font_reader.game_folder_for_process", return_value=None), patch.object(di, "steam_game_folders", return_value=[]):
            self.assertEqual(di.DifficultyIcons(self.cache).get(), di.icons_from_game_folder(self.game))
            (self.cache / di.CACHE_FILE).write_text(json.dumps({"v": 3, "folder": str(self.tmp / "gone"), "icons": old}), encoding="utf-8")
            self.assertEqual(di.DifficultyIcons(self.cache).get(), old, "the game's gone: the old ones still show")

    def test_steam_libraries_are_found(self) -> None:
        steam = self.tmp / "Program Files (x86)" / "Steam"
        (steam / "steamapps").mkdir(parents=True)
        lib = self.tmp / "Games" / "SteamLibrary"
        fake_game(lib / "steamapps" / "common" / "Geometry Dash")
        vdf_path = str(lib).replace("\\", "\\\\")
        (steam / "steamapps" / "libraryfolders.vdf").write_text(
            f'"libraryfolders"\n{{\n "0"\n {{\n  "path"\t\t"{vdf_path}"\n }}\n}}\n', encoding="utf-8")
        with patch.dict(os.environ, {"ProgramFiles(x86)": str(self.tmp / "Program Files (x86)"), "ProgramFiles": str(self.tmp / "none")}):
            found = di.steam_game_folders()
        self.assertEqual([str(f).lower() for f in found], [str(lib / "steamapps" / "common" / "Geometry Dash").lower()])


if __name__ == "__main__":
    unittest.main()
