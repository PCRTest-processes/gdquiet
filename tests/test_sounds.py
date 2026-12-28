"""Settings > Sounds: the player's own .wav for a new best, muting and unmuting."""

from __future__ import annotations

import sys
import tempfile
import unittest
import wave
from pathlib import Path
from unittest.mock import patch

APP_DIR = Path(__file__).resolve().parent.parent / "app"
sys.path.insert(0, str(APP_DIR))
import _isolation  # noqa: E402,F401  (temp APPDATA, no log file, no game access, no online calls)
from _helpers import make_app  # noqa: E402

import app_sounds  # noqa: E402
import backup  # noqa: E402
import sounds  # noqa: E402


def write_wav(path: Path, frames: int = 800) -> Path:
    with wave.open(str(path), "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(8000)
        w.writeframes(b"\x00\x01" * frames)
    return path


class WavCheckTests(unittest.TestCase):
    def setUp(self) -> None:
        self.dir = Path(tempfile.mkdtemp())

    def test_a_plain_wav_is_fine(self) -> None:
        self.assertEqual(sounds.wav_problem(write_wav(self.dir / "yay.wav")), "")

    def test_what_windows_cant_play_is_refused(self) -> None:
        mp3 = self.dir / "song.mp3"
        mp3.write_bytes(b"ID3" + b"\x00" * 100)
        self.assertIn(".wav", sounds.wav_problem(mp3))
        fake = self.dir / "renamed.wav"
        fake.write_bytes(b"ID3" + b"\x00" * 100)        # an MP3 renamed to .wav
        self.assertIn("isn't a .wav", sounds.wav_problem(fake))
        self.assertIn("empty", sounds.wav_problem(write_wav(self.dir / "empty.wav", frames=0)))
        self.assertIn("couldn't be opened", sounds.wav_problem(self.dir / "missing.wav"))
        with patch.object(sounds, "MAX_SOUND_BYTES", 10):
            self.assertIn("too big", sounds.wav_problem(write_wav(self.dir / "big.wav")))


class CustomSoundTests(unittest.TestCase):
    def setUp(self) -> None:
        self.web_ui, self.app, done = make_app()
        self.addCleanup(done)
        self.api = self.web_ui.WebApi(self.app)
        self.dir = Path(tempfile.mkdtemp())

    def test_pick_play_and_go_back_to_the_chime(self) -> None:
        src = write_wav(self.dir / "yay.wav")
        with patch.object(self.app, "_file_dialog", return_value=str(src)) as dialog:
            self.api.choose_custom_sound("best")
        self.assertEqual(dialog.call_args.kwargs["file_types"], app_sounds.SOUND_FILE_TYPES)
        self.assertEqual(self.app.get_state(False, True)["sounds"], {"best": "yay.wav", "mute": "", "unmute": "", "hype": ""})
        kept = app_sounds.sound_dir() / "best.wav"
        self.assertTrue(kept.is_file())
        src.unlink()                                          # the original can go: GD Quiet kept a copy
        self.assertEqual(self.app._custom_sound("best"), kept)
        with patch.object(app_sounds, "play_chime") as played:
            self.api.test_sound("best")
        played.assert_called_once_with("best", kept)
        self.api.clear_custom_sound("best")
        self.assertIsNone(self.app._custom_sound("best"))
        self.assertFalse(kept.exists())

    def test_a_bad_file_is_refused_and_nothing_changes(self) -> None:
        bad = self.dir / "x.wav"
        bad.write_bytes(b"nope")
        with patch.object(self.app, "_file_dialog", return_value=str(bad)):
            self.api.choose_custom_sound("mute")
        self.assertIn(".wav", self.app._footer_message)
        self.assertEqual(self.app.get_state(False, True)["sounds"]["mute"], "")
        self.api.choose_custom_sound("not-a-kind")               # (only best, mute, unmute)

    def test_the_sounds_play_where_the_chimes_did(self) -> None:
        for path in ("app_runs.py", "app_screen.py", "app_rules.py"):
            self.assertIn("self._custom_sound(", (APP_DIR / path).read_text(encoding="utf-8"), path)

    def test_kept_on_this_pc(self) -> None:
        self.assertIn("custom_sounds", backup.THIS_PC_KEYS)


if __name__ == "__main__":
    unittest.main()
