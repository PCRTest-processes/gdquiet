"""8.2.8: Settings > Windows notifications > Do not disturb while muted. Windows' own Do
not disturb goes on while GD Quiet mutes and off after; never one you set yourself.
(A fake stands in for Windows: the tests never touch the real switch.)"""

from __future__ import annotations

import os
import sys
import tempfile
import threading
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "app"))
sys.path.insert(0, str(Path(__file__).resolve().parent))

import _isolation  # noqa: E402,F401

import config  # noqa: E402
import dnd  # noqa: E402
from test_bug_hunt import make_app  # noqa: E402


class FakeQuietHours:
    def __init__(self, profile: str = dnd.PROFILE_OFF) -> None:
        self.profile = profile
        self.sets: list[str] = []
        self.thread = ""

    def get(self) -> str:
        self.thread = threading.current_thread().name
        return self.profile

    def set(self, profile: str) -> None:
        self.profile = profile
        self.sets.append(profile)


def settle(switch: dnd.DndSwitch) -> None:
    """Wait for the switch's thread to act on everything asked so far."""
    switch._q.put(None)
    switch._thread.join(3)
    assert not switch._thread.is_alive()
    switch._thread = None   # (the next want() starts it again)


class SwitchTests(unittest.TestCase):
    def setUp(self) -> None:
        self.dir = Path(tempfile.mkdtemp())
        self.marker = self.dir / "dnd_on.json"
        self.fake = FakeQuietHours()

    def switch(self) -> dnd.DndSwitch:
        return dnd.DndSwitch(self.marker, make=lambda: self.fake)

    def test_on_while_muted_and_off_after(self) -> None:
        s = self.switch()
        s.want(True)
        settle(s)
        self.assertEqual(self.fake.profile, dnd.PROFILE_ON)
        self.assertTrue(self.marker.is_file())
        self.assertTrue(s.is_ours)
        s.want(False)
        settle(s)
        self.assertEqual(self.fake.profile, dnd.PROFILE_OFF)
        self.assertFalse(self.marker.is_file())
        self.assertEqual(self.fake.thread, "dnd")   # never on the caller's thread

    def test_yours_already_on_is_left_alone(self) -> None:
        for yours in (dnd.PROFILE_ON, "Microsoft.QuietHoursProfile.AlarmsOnly"):
            with self.subTest(profile=yours):
                self.fake = FakeQuietHours(yours)
                s = self.switch()
                s.want(True)
                s.want(False)
                settle(s)
                self.assertEqual(self.fake.profile, yours)
                self.assertEqual(self.fake.sets, [])

    def test_yours_already_on_stays_on_after_a_real_mute(self) -> None:
        self.fake = FakeQuietHours(dnd.PROFILE_ON)
        s = self.switch()
        s.want(True)
        settle(s)
        s.want(False)
        settle(s)
        self.assertEqual(self.fake.profile, dnd.PROFILE_ON)
        self.assertEqual(self.fake.sets, [])

    def test_changed_by_you_while_muted_stays(self) -> None:
        s = self.switch()
        s.want(True)
        settle(s)
        self.fake.profile = "Microsoft.QuietHoursProfile.AlarmsOnly"   # you picked Alarms only
        s.want(False)
        settle(s)
        self.assertEqual(self.fake.profile, "Microsoft.QuietHoursProfile.AlarmsOnly")
        self.assertFalse(self.marker.is_file())

    def test_turned_off_by_you_while_muted(self) -> None:
        s = self.switch()
        s.want(True)
        settle(s)
        self.fake.profile = dnd.PROFILE_OFF
        s.want(False)
        settle(s)
        self.assertEqual(self.fake.sets, [dnd.PROFILE_ON])   # nothing more written

    def test_a_crash_that_left_it_on_is_undone_at_start(self) -> None:
        self.marker.write_text("{}", encoding="utf-8")
        self.fake.profile = dnd.PROFILE_ON
        s = self.switch()
        s.recover()
        settle(s)
        self.assertEqual(self.fake.profile, dnd.PROFILE_OFF)
        self.assertFalse(self.marker.is_file())

    def test_nothing_to_recover_does_nothing(self) -> None:
        s = self.switch()
        s.recover()
        self.assertIsNone(s._thread)

    def test_closing_turns_it_off(self) -> None:
        s = self.switch()
        s.want(True)
        s.stop()
        self.assertEqual(self.fake.profile, dnd.PROFILE_OFF)
        self.assertFalse(s._thread.is_alive())

    def test_only_the_last_wish_counts(self) -> None:
        gate = threading.Event()

        def slow():
            gate.wait(2)
            return self.fake

        s = dnd.DndSwitch(self.marker, make=slow)
        for on in (True, False, True, False):
            s.want(on)
        gate.set()
        settle(s)
        self.assertEqual(self.fake.sets, [])   # ended off, as it started

    def test_windows_without_it(self) -> None:
        def missing():
            raise OSError("Class not registered")

        s = dnd.DndSwitch(self.marker, make=missing)
        s.want(True)
        settle(s)
        self.assertIs(s.available, False)
        self.assertFalse(self.marker.is_file())

    def test_a_failed_switch_never_raises(self) -> None:
        class Broken(FakeQuietHours):
            def set(self, profile: str) -> None:
                raise OSError("denied")

        self.fake = Broken()
        s = self.switch()
        s.want(True)
        settle(s)
        self.assertIn("denied", s.last_error)
        self.assertFalse(s.is_ours)

    def test_tests_never_reach_the_real_switch(self) -> None:
        self.assertTrue(os.environ.get("GDQUIET_NO_DND"))
        with self.assertRaises(RuntimeError):
            dnd.QuietHours()


class AppTests(unittest.TestCase):
    def setUp(self) -> None:
        cfg = dict(config.DEFAULT_CONFIG)
        self.w, self.app, self.done = make_app(cfg)
        self.wants: list[bool] = []
        self.app.dnd.want = self.wants.append

    def tearDown(self) -> None:
        self.done()

    def test_off_by_default(self) -> None:
        self.assertFalse(config.DEFAULT_CONFIG["dnd_while_muted"])
        self.app._dnd_on_mute(True)
        self.app._dnd_on_mute(False)
        self.assertEqual(self.wants, [])

    def test_follows_the_mute(self) -> None:
        self.app.cfg["dnd_while_muted"] = True
        self.app._apply_mute_state(True)
        self.app._apply_mute_state(True)    # (no change: asked once)
        self.app._apply_mute_state(False)
        self.assertEqual(self.wants, [True, False])

    def test_switched_on_while_muted(self) -> None:
        self.app.current_want_mute = True
        self.app.set_setting("dnd_while_muted", True)
        self.assertEqual(self.wants, [True])
        self.app.set_setting("dnd_while_muted", False)
        self.assertEqual(self.wants, [True, False])

    def test_switched_on_while_not_muted(self) -> None:
        self.app.current_want_mute = False
        self.app.set_setting("dnd_while_muted", True)
        self.assertEqual(self.wants, [False])

    def test_switched_off_while_muted_still_turns_ours_off(self) -> None:
        self.app.cfg["dnd_while_muted"] = False
        self.app.dnd._ours = True
        self.app._dnd_on_mute(False)
        self.assertEqual(self.wants, [False])

    def test_state_says_whether_windows_allows_it(self) -> None:
        self.assertIn("dnd_available", self.app.get_state())

    def test_the_page_has_the_switch(self) -> None:
        html = (Path(__file__).resolve().parent.parent / "app" / "ui" / "index.html").read_text(encoding="utf-8")
        self.assertIn('data-bool-key="dnd_while_muted"', html)
        self.assertIn('id="dnd-status"', html)


if __name__ == "__main__":
    unittest.main()
