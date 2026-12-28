"""The icons of the apps in Apps to mute and the Audio mixer (exe_icons.py)."""

from __future__ import annotations

import base64
import io
import json
import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from PIL import Image

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "app"))

import _isolation  # noqa: E402,F401
import exe_icons  # noqa: E402


def opened(url: str | None) -> Image.Image:
    assert url and exe_icons._PNG.fullmatch(url), str(url)[:60]
    return Image.open(io.BytesIO(base64.b64decode(url.split(",", 1)[1])))


class ExeIconTests(unittest.TestCase):
    def setUp(self) -> None:
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.folder = Path(tmp.name)

    def test_a_programs_own_icon(self) -> None:
        image = opened(exe_icons.from_exe(os.path.join(os.environ["SystemRoot"], "explorer.exe")))
        self.assertEqual(image.size, (48, 48))
        self.assertEqual(image.convert("RGBA").getchannel("A").getextrema(), (0, 255), "see-through around it")

    def test_nothing_to_find(self) -> None:
        (self.folder / "broken.exe").write_bytes(b"MZ nothing in here")
        for path in ("", str(self.folder), str(self.folder / "gone.exe"), str(self.folder / "broken.exe")):
            self.assertIsNone(exe_icons.from_exe(path), path)
        for name in ("", "nothere-gdquiet.exe", "..\\cmd.exe", "C:\\Windows\\explorer.exe", "a/b.exe", "notes.txt"):
            self.assertEqual(exe_icons.find_exe(name), "", name)

    def test_an_app_that_is_not_open(self) -> None:
        self.assertEqual(exe_icons.find_exe("Explorer.EXE").lower(), os.path.join(os.environ["SystemRoot"], "explorer.exe").lower())
        self.assertTrue(exe_icons.find_exe("taskmgr.exe"))
        obs = self.folder / "bin" / "64bit" / "obs64.exe"
        obs.parent.mkdir(parents=True)
        obs.write_bytes(b"")
        with mock.patch.object(exe_icons, "_registry", side_effect=lambda root, key, value="": str(self.folder) if key.endswith("OBS Studio") else ""):
            self.assertEqual(exe_icons.find_exe("obs64.exe"), str(obs))
        app = self.folder / "Spotify.exe"
        app.write_bytes(b"")
        with mock.patch.object(exe_icons, "_known", return_value=[]), mock.patch.object(exe_icons, "_packages", return_value=[str(self.folder / "none"), str(self.folder)]):
            self.assertEqual(exe_icons.find_exe("spotify.exe").lower(), str(app).lower())

    def test_a_store_apps_logo(self) -> None:
        exe = self.folder / "App" / "Player.exe"
        exe.parent.mkdir()
        exe.write_bytes(b"MZ")
        (self.folder / "Assets").mkdir()
        colors = {"Other.png": "blue", "Logo.scale-100.png": "red", "Logo.targetsize-24_altform-unplated.png": "red",
                  "Logo.targetsize-256_altform-unplated.png": "red", "Logo.targetsize-64_altform-unplated.png": "lime",
                  "Logo.targetsize-64.png": "red", "Logo.targetsize-64_contrast-white.png": "red"}
        for name, color in colors.items():
            size = int(name.split("targetsize-")[1][:3].strip("_.")) if "targetsize" in name else 44
            Image.new("RGBA", (size, size), color).save(self.folder / "Assets" / name)
        (self.folder / "AppxManifest.xml").write_text(
            '<Package><Applications><Application Id="A" Executable="Other.exe"><V Square44x44Logo="Assets\\Other.png"/></Application>'
            '<Application Id="B" Executable="App\\Player.exe"><V Square44x44Logo="Assets\\Logo.png"/></Application></Applications></Package>', encoding="utf-8")
        image = opened(exe_icons.from_exe(str(exe)))
        self.assertEqual((image.size, image.convert("RGB").getpixel((20, 20))), ((48, 48), (0, 255, 0)))

    def test_remembered_and_only_real_pictures(self) -> None:
        path = self.folder / "app_icons.json"
        icon = exe_icons._data_url(Image.new("RGBA", (64, 64), "red"))
        exe_icons.Kept(path).keep({"game.exe": icon})
        self.assertEqual(exe_icons.Kept(path).get("game.exe"), icon)
        self.assertEqual([p.name for p in self.folder.iterdir()], ["app_icons.json"])
        path.write_text(json.dumps({"a.exe": 'data:image/png;base64,AAAA" onerror="x', "b.exe": 5, "c.exe": icon}), encoding="utf-8")
        kept = exe_icons.Kept(path)
        self.assertEqual((kept.get("a.exe"), kept.get("b.exe"), kept.get("c.exe")), (None, None, icon))
        for broken in ("{", "[]", "null"):
            path.write_text(broken, encoding="utf-8")
            self.assertIsNone(exe_icons.Kept(path).get("c.exe"))
        many = exe_icons.Kept(self.folder / "many.json")
        many.keep({f"{i}.exe": icon for i in range(exe_icons.MOST + 5)})
        self.assertEqual((many.get("0.exe"), many.get(f"{exe_icons.MOST + 4}.exe")), (None, icon))

    def test_your_closed_apps_have_theirs(self) -> None:
        from web_ui import GDQuietWebApp

        app = GDQuietWebApp.__new__(GDQuietWebApp)
        app._icon_cache = {"open.exe": "OPEN"}
        app._icons_kept = mock.Mock(get=lambda name: "KEPT" if name == "game.exe" else None)
        with mock.patch.object(exe_icons, "find_exe", side_effect=lambda n: n if n == "obs64.exe" else ""), \
             mock.patch.object(exe_icons, "from_exe", side_effect=lambda p: "OBS" if p else None):
            app._icons_of_yours({"open.exe", "obs64.exe", "game.exe", "gone.exe"})
        # (gone.exe isn't noted as having none: once it's open, its icon is taken as usual.)
        self.assertEqual(app._icon_cache, {"open.exe": "OPEN", "obs64.exe": "OBS", "game.exe": "KEPT"})
        app._icons_kept.keep.assert_called_once_with({"game.exe": "KEPT", "obs64.exe": "OBS", "open.exe": "OPEN"})


if __name__ == "__main__":
    unittest.main()
