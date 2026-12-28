"""Nerves mode (nerves.py): the heart rate jumps close to the level's best, and the apps go down bit
by bit on the way to the mute % instead of cutting out there."""

from __future__ import annotations

import sys
import time
import unittest
from pathlib import Path
from unittest.mock import patch

APP_DIR = Path(__file__).resolve().parent.parent / "app"
sys.path.insert(0, str(APP_DIR))
import _isolation  # noqa: E402,F401  (temp APPDATA, no log file, no game access, no online calls)
from _helpers import make_app  # noqa: E402
from screen_reader import ScreenReading  # noqa: E402

from nerves import Nerves  # noqa: E402


def calm(n: Nerves, bpm: int = 90, seconds: int = 60) -> float:
    for s in range(seconds):
        n.heart(float(s), bpm)
    return float(seconds)


class NervesTests(unittest.TestCase):
    def setUp(self) -> None:
        self.n = Nerves()
        self.now = calm(self.n)

    def at(self, percent: float | None, bpm: int, threshold: float = 80, best: float = 82) -> float | None:
        self.now += 1
        self.n.heart(self.now, bpm)
        return self.n.fade(self.now, percent, threshold, best)

    def test_it_goes_down_bit_by_bit_and_ends_at_the_mute_percent(self) -> None:
        self.assertIsNone(self.at(66, 92))
        self.assertEqual(self.at(70, 110), 100.0)
        seen = [self.at(p, 112) for p in (72, 75, 79, 79.9)]
        self.assertEqual([round(v, 1) for v in seen], [80.0, 50.0, 10.0, 1.0])
        self.assertIsNone(self.at(80, 112))   # (muted from here, by the mute % itself)

    def test_calming_down_never_brings_it_back_up_in_the_same_run(self) -> None:
        self.at(70, 110)
        self.assertEqual(self.at(75, 85), 50.0)
        self.assertEqual(self.at(75, None), 50.0)   # (no signal for a moment)

    def test_the_next_run_starts_over(self) -> None:
        self.at(70, 110)
        self.assertIsNone(self.at(2, 95))
        self.assertIsNone(self.at(70, 95))

    def test_not_when_the_heart_rate_is_what_it_always_is(self) -> None:
        self.assertIsNone(self.at(75, 101))
        fast = Nerves()                                # always at 130: that's their usual
        now = calm(fast, 130)
        fast.heart(now, 132)
        self.assertIsNone(fast.fade(now, 75, 80, 82))

    def test_not_far_from_the_best_nor_far_from_the_mute_percent_nor_without_a_best(self) -> None:
        self.assertIsNone(self.at(45, 120, threshold=50, best=90))
        self.assertIsNone(self.at(40, 120, threshold=80, best=45))
        self.assertIsNone(self.at(75, 120, best=0))
        self.assertIsNone(self.at(None, 120))
        self.assertIsNone(self.at(5, 120, threshold=0))

    def test_too_early_to_say_whats_usual_or_an_old_reading(self) -> None:
        new = Nerves()
        now = calm(new, seconds=10)
        new.heart(now, 140)
        self.assertIsNone(new.fade(now, 75, 80, 82))
        self.n.heart(self.now, 120)
        self.assertIsNone(self.n.fade(self.now + 30, 75, 80, 82))   # (the monitor went quiet half a minute ago)


class InTheAppTests(unittest.TestCase):
    def setUp(self) -> None:
        self.web_ui, self.app, done = make_app()
        self.addCleanup(done)
        self.app.cfg.update(heart_rate_accepted=True, heart_rate_enabled=True, heart_nerves=True, fade_in_mode="off",
                            level_label_enabled=False, mute_at_percent=80.0, watch_enabled=True)
        self.applied: list[tuple[bool, float | None]] = []
        real = self.app._apply_mute_state

        def note(muted, *a, **k):   # type: ignore[no-untyped-def]
            self.applied.append((muted, k.get("fade_volume")))
            return real(muted, *a, **k)

        patcher = patch.object(self.app, "_apply_mute_state", note)
        patcher.start()
        self.addCleanup(patcher.stop)
        start = time.monotonic() - 100
        for s in range(60):
            self.app.nerves.heart(start + s, 90)

    def read(self, percent: float, bpm: int, stalled: bool = False) -> None:
        self.app.nerves._bpm.append((time.monotonic(), bpm))
        self.app._last_audio_enforce_at = 0.0
        with patch.object(self.app, "_saved_best", return_value=82.0), patch.object(self.app, "_level_allows_mute", return_value=True), \
                patch.object(self.app, "_run_allows_mute", return_value=True):
            self.app._on_screen_reading(ScreenReading(percent, f"{percent}%", percent >= 80, True, "", None, stalled=stalled))

    def test_the_apps_fade_then_mute(self) -> None:
        self.read(65, 91)
        self.assertFalse(self.applied)
        for percent in (70, 75, 80):
            self.read(percent, 115)
        self.assertEqual(self.applied, [(False, 100.0), (False, 50.0), (True, None)])

    def test_off_or_without_heart_rate_nothing_changes(self) -> None:
        for change in ({"heart_nerves": False}, {"heart_nerves": True, "heart_rate_enabled": False}, {"heart_rate_accepted": False}):
            self.app.cfg.update(change)
            self.read(75, 120)
        self.assertFalse(self.applied)

    def test_dead_or_paused_it_keeps_its_place_if_the_apps_stay_down_then(self) -> None:
        for on, volume in ((False, 50.0), (True, None)):
            self.app.cfg.update(unmute_on_death=on, unmute_on_pause=on)
            self.app.nerves.run_over()
            self.read(70, 115)
            self.read(75, 115)
            self.assertEqual(self.app._current_fade_volume, 50.0)
            self.read(75, 115, stalled=True)
            self.assertEqual(self.app._current_fade_volume, volume, on)
            self.read(2, 90)

    def test_none_starts_while_dead_or_paused(self) -> None:
        self.app.cfg.update(unmute_on_death=False, unmute_on_pause=False)
        self.read(75, 90)
        self.read(75, 125, stalled=True)
        self.assertFalse(self.app.nerves.fading)

    def test_the_quieter_of_the_two_fades_wins(self) -> None:
        self.app.cfg["fade_in_mode"] = "fast"          # (75 to 80)
        self.read(70, 115)
        self.read(76, 115)
        self.assertEqual(self.applied[-1], (False, 40.0))


if __name__ == "__main__":
    unittest.main()
