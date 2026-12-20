"""Muting only once the % has really passed the mute % (a misread mustn't mute early)."""

from __future__ import annotations

import sys
import unittest
from pathlib import Path

APP_DIR = Path(__file__).resolve().parent.parent / "app"
sys.path.insert(0, str(APP_DIR))
import _isolation  # noqa: E402,F401

import screen_reader  # noqa: E402

STEP = 1 / 20   # a reading every 50 ms


class ConfirmTests(unittest.TestCase):
    def run_readings(self, values, confirm=True, threshold=15.0):
        deb = screen_reader.PercentStateDebouncer()
        out, t = [], 100.0
        for v in values:
            t += STEP
            muted, _playing = deb.update(v, threshold, True, now=t, confirm_mute=confirm)
            out.append((muted, deb.confirming))
        return out

    def test_never_mutes_below_the_mute_percent(self) -> None:
        out = self.run_readings([14.5, 14.6, 14.7, 14.76, 14.8, 14.9, 14.99])
        self.assertFalse(any(m for m, _c in out))

    def test_one_misread_past_it_does_not_mute(self) -> None:
        # 14.76 misread as 15.76 for one reading, then back to the real %.
        out = self.run_readings([14.7, 14.72, 15.76, 14.8, 14.85])
        self.assertEqual([m for m, _c in out], [False] * 5)
        self.assertEqual([c for _m, c in out], [False, False, True, False, False])

    def test_mutes_once_a_second_reading_agrees(self) -> None:
        out = self.run_readings([14.9, 14.98, 15.02, 15.07, 15.12])
        self.assertEqual([m for m, _c in out], [False, False, False, True, True])

    def test_whole_number_display(self) -> None:
        # Geometry Dash shows "15%" from 15.00 on (it cuts the decimals off, it doesn't round).
        out = self.run_readings([13.0, 14.0, 14.0, 15.0, 15.0])
        self.assertEqual([m for m, _c in out], [False, False, False, False, True])

    def test_a_big_jump_is_not_held_twice(self) -> None:
        # A jump already waits for its next reading: that one mutes (not a third).
        deb = screen_reader.PercentStateDebouncer()
        deb.update(10.0, 15.0, True, now=1.0, confirm_mute=True)
        self.assertFalse(deb.update(30.0, 15.0, True, now=1.05, confirm_mute=True)[0])
        self.assertTrue(deb.confirming)
        self.assertTrue(deb.update(30.1, 15.0, True, now=1.10, confirm_mute=True)[0])

    def test_game_memory_mutes_on_the_first_reading(self) -> None:
        out = self.run_readings([14.76, 14.9, 15.0], confirm=False)
        self.assertEqual([m for m, _c in out], [False, False, True])
        self.assertFalse(any(c for _m, c in out))

    def test_staying_muted_needs_no_new_confirmation(self) -> None:
        out = self.run_readings([14.9, 15.1, 15.2, 15.3, 15.4])
        self.assertEqual([m for m, _c in out], [False, False, True, True, True])

    def test_the_count_starts_over_below_the_mute_percent(self) -> None:
        out = self.run_readings([14.9, 15.05, 14.95, 15.1, 15.2])
        self.assertEqual([m for m, _c in out], [False, False, False, False, True])


def frames(deb, values, t0=100.0, dt=0.016, **kw):
    """Feed readings ~60 times a second; returns every (should_mute, is_playing)."""
    kw.setdefault("unmute_on_death", True)
    out, t = [], t0
    for pct in values:
        out.append(deb.update(pct, threshold=30.0, unmute_at_100=True, now=t, **kw))
        t += dt
    return out


class DeathScreenAtStartTests(unittest.TestCase):
    """GD Quiet started (an update) while Geometry Dash sat on the death screen at
    37.68%: it muted at once and stayed muted 38 s, until the next attempt."""

    def test_opening_on_a_death_screen_doesnt_mute(self) -> None:
        deb = screen_reader.PercentStateDebouncer()
        out = frames(deb, [37.68] * 200)              # about 3 s of the same %
        self.assertNotIn(True, [m for m, _p in out])
        self.assertTrue(all(p for _m, p in out))      # still in a level
        self.assertTrue(deb.stalled)                   # counts as stopped (dead or paused)

    def test_it_mutes_the_moment_the_percent_moves(self) -> None:
        deb = screen_reader.PercentStateDebouncer()
        frames(deb, [37.68] * 50)
        out = frames(deb, [37.70, 37.72], t0=101.0)   # resumed past the mute %
        self.assertEqual(out[0], (True, True))

    def test_a_respawn_from_the_death_screen_plays_normally(self) -> None:
        deb = screen_reader.PercentStateDebouncer()
        frames(deb, [37.68] * 50)
        run = [round(i * 0.06, 2) for i in range(700)]   # 0% -> 42% at about 1% per 0.27 s
        out = frames(deb, run, t0=101.0)
        self.assertEqual(out[0], (False, True))
        self.assertEqual(out[-1], (True, True))           # past 30%: muted as usual
        self.assertFalse(deb.stalled)

    def test_a_misread_jump_on_the_death_screen_isnt_play(self) -> None:
        deb = screen_reader.PercentStateDebouncer()
        out = frames(deb, [37.0, 37.0, 87.0, 37.0, 37.0, 37.0])   # one frame read as 87%
        self.assertNotIn(True, [m for m, _p in out])

    def test_paused_at_start_also_waits_with_only_unmute_on_pause(self) -> None:
        deb = screen_reader.PercentStateDebouncer()
        out = frames(deb, [50.0] * 150, unmute_on_death=False, unmute_on_pause=True)
        self.assertNotIn(True, [m for m, _p in out])

    def test_with_both_settings_off_it_still_mutes_straight_away(self) -> None:
        deb = screen_reader.PercentStateDebouncer()
        out = frames(deb, [50.0] * 5, unmute_on_death=False, unmute_on_pause=False)
        self.assertEqual(out[0], (True, True))
        self.assertEqual(out[-1], (True, True))

    def test_after_the_watcher_resets_it_waits_for_movement_again(self) -> None:
        deb = screen_reader.PercentStateDebouncer()
        run = [round(25 + i * 0.02, 2) for i in range(400)]
        self.assertEqual(frames(deb, run)[-1], (True, True))
        deb.reset()                                    # e.g. the game window was lost for a moment
        out = frames(deb, [33.0] * 30, t0=200.0)
        self.assertNotIn(True, [m for m, _p in out])


if __name__ == "__main__":
    unittest.main()
