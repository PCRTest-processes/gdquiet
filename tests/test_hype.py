"""The hype song (hype.py, app_sounds.py): the player's own sound or song when a level is beaten."""

from __future__ import annotations

import os
import sys
import tempfile
import time
import unittest
from pathlib import Path
from unittest.mock import patch

APP_DIR = Path(__file__).resolve().parent.parent / "app"
sys.path.insert(0, str(APP_DIR))
import _isolation  # noqa: E402,F401  (temp APPDATA, no log file, no game access, no online calls)
from _helpers import make_app  # noqa: E402
from screen_reader import ScreenReading  # noqa: E402

import app_sounds  # noqa: E402
import hype  # noqa: E402
from memory_reader import DIFFICULTIES  # noqa: E402


def reading(percent: float) -> ScreenReading:
    return ScreenReading(percent, f"{percent}%", False, True, "", None)


class LoudnessTests(unittest.TestCase):
    def test_the_harder_the_demon_the_louder(self) -> None:
        demons = [hype.loudness(d, 100) for d in DIFFICULTIES if d.endswith("_demon")]
        self.assertEqual(demons, [50, 60, 75, 90, 100])
        self.assertEqual({hype.loudness(d, 100) for d in DIFFICULTIES if not d.endswith("_demon")}, {40})
        self.assertEqual((hype.loudness(None, 100), hype.loudness("unrated", 50), hype.loudness("extreme_demon", 70)), (60, 30, 70))


class PlayerTests(unittest.TestCase):
    """What it asks Windows for (a pretend Windows: nothing is heard)."""

    def run_song(self, modes: list[str], stop_at: int | None = None) -> list[str]:
        said: list[str] = []
        player = hype.HypePlayer()

        def mci(command: str) -> tuple[int, str]:
            said.append(command)
            if command.endswith(" mode"):
                looks = sum(c.endswith(" mode") for c in said)
                if looks == stop_at:
                    player.stop()
                return 0, modes[min(looks, len(modes)) - 1]
            return 0, ""

        class Now:   # (its thread runs right here)
            def __init__(self, target, args, **_k): self.go = lambda: target(*args)   # type: ignore[no-untyped-def]
            def start(self) -> None: self.go()

        with patch.object(hype, "_mci", mci), patch.object(hype.threading, "Thread", Now), patch.object(hype.time, "sleep"), \
                patch.object(hype, "own_song", lambda: Path("own.wav")), patch.dict(os.environ):
            os.environ.pop("GDQUIET_NO_SOUNDS")
            player.play(None, 70)
        self.assertFalse(player.playing)
        return said

    def test_it_plays_to_its_end_and_closes(self) -> None:
        said = self.run_song(["playing", "playing", "stopped"])
        self.assertIn('open "own.wav" type mpegvideo', said[0])
        self.assertTrue(said[1].endswith("volume to 700"))
        self.assertTrue(said[2].startswith("play "))
        self.assertTrue(said[-1].startswith("close "))
        self.assertEqual(sum("setaudio" in c for c in said), 1)   # (it ended: nothing to fade)

    def test_stopped_it_fades_out(self) -> None:
        volumes = [int(c.rsplit(" ", 1)[1]) for c in self.run_song(["playing"], stop_at=2) if "setaudio" in c]
        self.assertEqual((volumes[0], volumes[-1]), (700, 0))
        self.assertEqual(volumes, sorted(volumes, reverse=True))

    def test_no_sound_from_the_tests(self) -> None:
        with patch.object(hype, "_mci") as mci:
            hype.HypePlayer().play(None, 100)
        mci.assert_not_called()

    def test_what_cant_be_one(self) -> None:
        song = Path(tempfile.mkdtemp()) / "song.mp3"
        self.assertIn(".mp3 or .wav", hype.problem(song.with_suffix(".txt")))
        self.assertIn("couldn't be opened", hype.problem(song))
        song.write_bytes(b"not music")
        with patch.object(hype, "MAX_BYTES", 3):
            self.assertIn("too big", hype.problem(song))
        with patch.object(hype, "_mci", return_value=(277, "")):
            self.assertIn("can't play", hype.problem(song))
        with patch.object(hype, "_mci", return_value=(0, "0")):
            self.assertIn("can't play", hype.problem(song))
        with patch.object(hype, "_mci", return_value=(0, "4000")):
            self.assertEqual(hype.problem(song), "")


class LetGoTests(unittest.TestCase):
    def test_it_waits_for_one_thats_fading_out(self) -> None:
        player, open_now = hype.HypePlayer(), []

        def mci(command: str) -> tuple[int, str]:
            if command.startswith("open"):
                open_now.append(command)
            if command.startswith("close"):
                open_now.clear()
            return 0, "playing" if command.endswith(" mode") else ""

        with patch.object(hype, "_mci", mci), patch.object(hype, "own_song", lambda: Path("own.wav")), patch.object(hype, "FADE_S", 0.3), patch.dict(os.environ):
            os.environ.pop("GDQUIET_NO_SOUNDS")
            player.play(None, 70)
            while not open_now:
                time.sleep(0.01)
            player.stop()
            self.assertTrue(open_now)
            player.let_go()
            self.assertFalse(open_now)


class InTheAppTests(unittest.TestCase):
    def setUp(self) -> None:
        self.web_ui, self.app, done = make_app()
        self.addCleanup(done)
        self.api = self.web_ui.WebApi(self.app)
        self.dir = Path(tempfile.mkdtemp())

    def choose(self, name: str, problem: str = "") -> None:
        src = self.dir / name
        src.write_bytes(name.encode())
        with patch.object(self.app, "_file_dialog", return_value=str(src)), patch.object(hype, "problem", return_value=problem):
            self.api.choose_custom_sound("hype")

    def shown(self) -> str:
        return self.app.get_state(False, True)["sounds"]["hype"]

    def test_pick_change_and_go_back_to_gd_quiets_own(self) -> None:
        self.choose("My Song.MP3")
        self.assertEqual((self.shown(), self.app._hype_file()), ("My Song.MP3", app_sounds.sound_dir() / "hype.mp3"))
        self.choose("x" * 200 + ".wav")
        self.assertEqual(self.app._hype_file(), app_sounds.sound_dir() / "hype.wav")
        self.assertFalse((app_sounds.sound_dir() / "hype.mp3").exists())
        self.choose("broken.mp3", problem="Windows can't play that file.")
        self.assertEqual(self.app._hype_file(), app_sounds.sound_dir() / "hype.wav")
        self.assertIn("can't play", self.app._footer_message)
        self.api.clear_custom_sound("hype")
        self.assertEqual((self.shown(), self.app._hype_file()), ("", None))
        self.assertEqual([p.name for p in app_sounds.sound_dir().glob("*hype*")], [])

    def test_a_new_one_while_the_old_one_plays_waits_until_its_file_is_let_go(self) -> None:
        order: list[str] = []
        with patch.object(self.app.hype, "let_go", side_effect=lambda: order.append("let go")), \
                patch.object(app_sounds.shutil, "copyfile", side_effect=lambda src, to: order.append("copied") or Path(to).write_bytes(b"x")):
            self.choose("Next.mp3")
            self.api.clear_custom_sound("hype")
        self.assertEqual(order, ["let go", "copied", "let go"])

    def test_beating_a_level_plays_it_instead_of_the_chime(self) -> None:
        self.app.cfg.update(alert_new_best_sound=True, hype_song=True, hype_volume=80)
        self.app._active_level_difficulty = "insane_demon"
        with patch.object(self.app, "hype") as player, patch("app_runs.play_chime") as chime:
            self.beat()
            player.play.assert_called_once_with(None, 72)
            chime.assert_not_called()
            self.app.cfg["hype_song"] = False
            self.app.runs.__init__()
            self.beat()
            player.play.assert_called_once()
            chime.assert_called_once()

    def beat(self) -> None:
        now = [1000.0]
        with patch("app_screen.time.monotonic", lambda: now[0]):
            for percent in (0.0, *range(2, 101, 2)):
                now[0] += 0.5
                self.app._follow_runs(reading(float(percent)))
            for _ in range(3):
                now[0] += 0.5
                self.app._follow_runs(reading(100.0))

    def test_the_next_run_stops_it_the_end_screen_doesnt(self) -> None:
        self.app.cfg["hype_song"] = True
        with patch.object(self.app, "hype") as player:
            self.beat()
            player.stop.reset_mock()
            now = [1100.0]
            with patch("app_screen.time.monotonic", lambda: now[0]):
                self.app._follow_runs(reading(100.0))
                player.stop.assert_not_called()
                for percent in (0.0, 1.0, 2.0):
                    now[0] += 0.5
                    self.app._follow_runs(reading(percent))
            player.stop.assert_called()

    def test_play_pressed_again_stops_it(self) -> None:
        with patch.object(self.app, "hype") as player:
            player.playing = False
            self.api.test_sound("hype")
            player.play.assert_called_once_with(None, 70)
            player.playing = True
            self.api.test_sound("hype")
            player.stop.assert_called_once()
            player.play.assert_called_once()


if __name__ == "__main__":
    unittest.main()
