"""The add-ons: bugs found in the 8.5.7 bug hunt (fixed in 8.5.8). No real lights, headphones,
microphone, sound, screens or network here: all stand-ins."""

from __future__ import annotations

import contextlib
import json
import os
import re
import sys
import tempfile
import time
import types
import unittest
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parent.parent
IDS = ("shots", "lights", "headphones", "dimmer", "mic", "levelinfo", "breaks", "callouts", "focus", "twitch", "notes",
       "warmup", "nextlevel")
FOLDERS = [ROOT / "addons" / i for i in IDS]
sys.path.insert(0, str(ROOT / "app"))
for folder in FOLDERS:
    sys.path.insert(0, str(folder / "app"))
sys.path.insert(0, str(Path(__file__).resolve().parent))

import _isolation  # noqa: E402,F401
from _helpers import make_app  # noqa: E402

import addons  # noqa: E402
import brk_remind  # noqa: E402
import dim_screens  # noqa: E402
import hp_protocols  # noqa: E402
import lab_focus  # noqa: E402
import lab_levelinfo  # noqa: E402
import lab_lights  # noqa: E402
import lab_mic  # noqa: E402
import lab_twitch  # noqa: E402
import sht_capture  # noqa: E402


class AddonApp(unittest.TestCase):
    """A GD Quiet with these add-ons in use (as from source). Their workers' jobs run straight
    away, and nothing ticks on its own."""

    def setUp(self) -> None:
        env = patch.dict(os.environ, {"APPDATA": tempfile.mkdtemp()})
        env.start()
        self.addCleanup(env.stop)
        os.environ[addons.DEV_DIR_ENV] = os.pathsep.join(str(f) for f in FOLDERS)
        addons.reset()
        self.web_ui, self.app, done = make_app()

        def finish() -> None:
            done()
            os.environ.pop(addons.DEV_DIR_ENV, None)
            addons.reset()

        self.addCleanup(finish)
        self.parts = self.app._addon_parts
        for part in self.parts.values():
            if getattr(part, "worker", None) is not None:
                part.worker.put = lambda job: job()

    def on(self, **settings) -> None:
        with self.app.cfg_lock:
            self.app.cfg.update(settings)


class ShotTests(AddonApp):
    def test_the_picture_is_of_the_best_not_the_next_attempt(self) -> None:
        self.on(sht_on=True)
        shots = self.parts["shots"]
        screen = {"pct": None, "run": 1}
        saved: list = []

        runs = types.SimpleNamespace(level="id:1", started_at=1.0, _started=True, completed=False)
        with patch.object(self.app, "runs", runs), patch.object(self.app, "_run_best_before", 20.0), \
                patch.object(shots, "_grab", side_effect=lambda: (screen["pct"], round(now, 2))), \
                patch.object(shots, "capture", side_effect=lambda pct, image=None: saved.append(image)), \
                patch.object(sht_capture.time, "monotonic", side_effect=lambda: now):
            now = 100.0

            def see(pct: float, steps: int) -> None:
                nonlocal now
                for _ in range(steps):
                    now += 0.05
                    screen["pct"] = pct
                    self.app._latest_reading = types.SimpleNamespace(percent=pct)
                    shots.watch_step(now)

            see(10.0, 10)                      # (stopped below the best: nothing to keep)
            self.assertIsNone(shots._held)
            see(40.0, 2)                       # (moving)
            see(54.4, 10)                      # died here, half a second before the next attempt
            runs.started_at = 2.0              # the next attempt has begun
            see(0.2, 2)
            self.app._addons_event("new_best", {"percent": 54.4})
            self.assertEqual([of for of, _at in saved], [54.4])
            self.app._addons_event("new_best", {"percent": 70.0})      # (none held for this one: said, not a wrong picture)
            self.assertEqual(len(saved), 1)
            self.assertIn("too quickly", shots.message)

            # Geometry Dash showing whole %s: 57% stands still for a second while you play, and the picture
            # has to be from after you died, not from when it became 57%.
            self.app._run_best_before = 54.4
            runs.started_at = 3.0
            see(56.0, 20)
            see(57.0, 16)                      # still playing
            died = now
            see(57.0, 10)
            runs.started_at = 4.0
            see(0.0, 2)
            self.app._addons_event("new_best", {"percent": 57.0})
            self.assertEqual(saved[1][0], 57.0)
            self.assertGreater(saved[1][1], died - 0.05)

            # Paused: a picture now and then is enough.
            runs.started_at = 5.0
            before = shots._grab.call_count
            see(60.0, 60 * 20)                 # (a minute)
            self.assertLess(shots._grab.call_count - before, 65)


class LightTests(AddonApp):
    HUE = {"kind": "hue", "host": "10.0.0.2", "name": "Home", "key": "k"}

    def bridge(self):
        lamps = {"1": {"state": {"on": True, "bri": 100, "hue": 5, "sat": 6, "colormode": "hs", "reachable": True}},
                 "2": {"state": {"on": False, "bri": 7, "hue": 8, "sat": 9, "colormode": "hs", "reachable": True}}}
        rooms = {"4": {"name": "Gaming", "type": "Room", "lights": ["1"]}, "5": {"name": "TV", "type": "Entertainment"}}
        put: list = []

        def http(method, url, body=None, *_a, **_k):
            path = url.split("/api/k/")[1]
            if method == "PUT":
                put.append((path, body))
                return [{"success": {}}]
            return lamps if path == "lights" else rooms if path == "groups" else rooms[path.split("/")[1]]

        return put, patch.object(lab_lights, "_http", side_effect=http)

    def test_each_hue_lamp_gets_its_own_state_back(self) -> None:
        put, http = self.bridge()
        self.on(lab_lights_on=True, lab_lights_devices=[dict(self.HUE)])
        lights = self.parts["lights"]
        with http:
            lights.on_mute(True)
            lights.on_mute(False)
        self.assertEqual(put[0][0], "groups/0/action")
        back = dict(put[1:])
        self.assertEqual(sorted(back), ["lights/1/state", "lights/2/state"])
        self.assertEqual((back["lights/1/state"]["bri"], back["lights/1/state"]["hue"]), (100, 5))
        self.assertEqual(back["lights/2/state"], {"on": False})

    def test_only_the_room_you_picked(self) -> None:
        put, http = self.bridge()
        self.on(lab_lights_on=True, lab_lights_devices=[dict(self.HUE)])
        lights = self.parts["lights"]
        with http:
            self.assertEqual(lights.lights_rooms()["devices"][0]["rooms"], [{"id": "4", "name": "Gaming"}])
            lights.lights_room("10.0.0.2", "4")
            lights.on_mute(True)
            lights.on_mute(False)
        self.assertEqual([p for p, _b in put], ["groups/4/action", "lights/1/state"])

    def test_they_go_back_when_its_turned_off_or_gd_quiet_closes(self) -> None:
        for how in ("off", "close"):
            put, http = self.bridge()
            self.on(lab_lights_on=True, lab_lights_devices=[dict(self.HUE)])
            lights = self.parts["lights"]
            with http:
                lights.on_mute(True)
                put.clear()
                if how == "off":
                    self.on(lab_lights_on=False)
                    lights.tick()
                else:
                    lights.close()
            self.assertEqual([p for p, _b in put], ["lights/1/state", "lights/2/state"], how)

    def test_a_govee_light_goes_back_to_how_it_was(self) -> None:
        def said(messages):
            return [(m["msg"]["cmd"], m["msg"]["data"]) for m in map(json.loads, messages)]

        off = {"onOff": 0, "brightness": 40, "color": {"r": 1, "g": 2, "b": 3}, "colorTemInKelvin": 0}
        self.assertEqual(said(lab_lights.govee_restore(off)), [
            ("colorwc", {"color": {"r": 1, "g": 2, "b": 3}, "colorTemInKelvin": 0}), ("brightness", {"value": 40}), ("turn", {"value": 0})])
        self.assertEqual(said(lab_lights.govee_restore({"onOff": 1, "colorTemInKelvin": 3000}))[0][1]["colorTemInKelvin"], 3000)

    def test_one_light_offline_doesnt_hold_up_the_rest(self) -> None:
        self.on(lab_lights_on=True, lab_lights_deaths=True, lab_lights_devices=[dict(self.HUE)])
        lights = self.parts["lights"]
        jobs: list = []
        lights.worker.put = jobs.append
        for _ in range(20):
            lights.on_event("died", {"percent": 30})
        self.assertEqual(len(jobs), 1, "one flash waits, not twenty")
        with patch.object(lab_lights, "_http", side_effect=OSError("no answer")) as http, patch.object(lab_lights.time, "sleep"):
            for _ in range(5):
                jobs.clear()
                lights.on_event("died", {"percent": 30})
                for job in jobs:
                    job()
        self.assertLessEqual(http.call_count, 2, "left out for a while after it didn't answer")


class HeadphoneTests(AddonApp):
    def test_a_lost_answer_doesnt_block_what_comes_after(self) -> None:
        p = hp_protocols.SonyProtocol(version=1)
        first = p.set_mode("anc")
        self.assertEqual(len(first), 1)
        self.assertEqual(p.set_mode("ambient"), [])             # (waits for the answer)
        self.assertEqual(p.set_mode("off"), [])                 # (only the newest of these is sent)
        self.assertEqual(p.overdue(10.0, 2.5), [])
        self.assertEqual(p.overdue(11.0, 2.5), [])
        self.assertEqual(p.overdue(13.0, 2.5), first, "sent once more")
        after = p.overdue(16.0, 2.5)
        self.assertEqual(len(after), 1)
        _kind, _seq, payload = hp_protocols.sony_unframe(after[0])
        self.assertEqual(payload, p.encode_mode("off"))

    def test_it_reconnects_and_goes_back_without_its_tab_open(self) -> None:
        part = self.parts["headphones"]
        with patch.object(part.headphones, "tick") as tick:
            part.tick()
            tick.assert_called_once()
        part._switched = True
        with patch.object(part, "on_mute") as back, patch("time.sleep"):
            part.close()
        back.assert_called_once_with(False)
        part._switched = False

    def test_soundcore_speakers_arent_headphones(self) -> None:
        for name in ("Soundcore Motion+", "soundcore Boom 2", "Soundcore 3", "Soundcore Flare 2", "Anker Soundcore mini"):
            self.assertIsNone(hp_protocols.identify(name), name)
        for name in ("Soundcore Life Q30", "Life Q35", "soundcore Q20i", "Soundcore Liberty 4 NC", "soundcore Space One", "soundcore P40i"):
            self.assertIsNotNone(hp_protocols.identify(name), name)


class DimTests(AddonApp):
    def setUp(self) -> None:
        super().setUp()
        self.dim = self.parts["dimmer"]
        self.on(dim_on=True, dim_when="muted")
        user32 = types.SimpleNamespace(MonitorFromWindow=lambda *_a: 1, GetForegroundWindow=lambda: 1)
        for p in (patch.object(dim_screens, "monitors", return_value=[(1, (0, 0, 1, 1)), (2, (1, 0, 2, 1))]),
                  patch.object(dim_screens.ctypes, "windll", types.SimpleNamespace(user32=user32), create=True),
                  patch.object(self.dim, "_run"), patch.object(dim_screens._Session, "end")):
            p.start()
            self.addCleanup(p.stop)

    def test_changing_when_while_dimmed(self) -> None:
        self.dim.on_mute(True)
        self.assertTrue(self.dim.dimmed)
        self.on(dim_when="level")
        self.dim.on_mute(False)
        self.assertFalse(self.dim.dimmed)
        self.dim.on_event("level_starts", {})
        self.on(dim_when="muted")
        self.dim.on_event("level_ends", {})
        self.assertFalse(self.dim.dimmed)
        self.dim.on_mute(True)
        self.on(dim_when="level")
        with patch.object(self.app, "_in_level_now", return_value=False):
            self.dim.tick()
        self.assertFalse(self.dim.dimmed)

    def test_try_it_doesnt_end_a_real_dim(self) -> None:
        class Timer:
            def __init__(self, _s, run): self.run = run

            def start(self): pass

            def cancel(self): pass

        with patch.object(dim_screens.threading, "Timer", Timer):
            self.dim.dim_test()
            self.dim._timer.run()
            self.assertFalse(self.dim.dimmed)
            self.dim.dim_test()
            self.dim.on_mute(True)
            self.dim._timer.run()
            self.assertTrue(self.dim.dimmed)
        self.dim.on_mute(False)
        self.assertFalse(self.dim.dimmed)


class MicTests(AddonApp):
    def setUp(self) -> None:
        super().setUp()

        class Volume:
            def __init__(self, muted: int) -> None:
                self.muted, self.refuse = muted, 0

            def GetMute(self): return self.muted

            def SetMute(self, value, _ctx):
                if self.refuse:
                    self.refuse -= 1
                    raise OSError("busy")
                self.muted = value

        self.mics = {i: types.SimpleNamespace(id=i, EndpointVolume=Volume(0)) for i in ("old", "new")}
        self.default = "old"
        fake = types.ModuleType("audio_common")
        fake.com_scope = contextlib.nullcontext
        env = {k: v for k, v in os.environ.items() if k != "GDQUIET_NO_SOUNDS"}
        for p in (patch.object(lab_mic, "_microphone", side_effect=lambda device_id="": self.mics[device_id or self.default]),
                  patch.dict(sys.modules, {"audio_common": fake}), patch.dict(os.environ, env, clear=True)):
            p.start()
            self.addCleanup(p.stop)
        self.on(lab_mic_on=True)
        self.mic = self.parts["mic"]

    def test_the_default_microphone_changes_during_a_mute(self) -> None:
        self.mic.on_mute(True)
        self.assertEqual(self.mics["old"].EndpointVolume.muted, 1)
        self.mics["new"].EndpointVolume.muted = 1       # (you had muted that one yourself)
        self.default = "new"
        self.mic.on_mute(False)
        self.assertEqual((self.mics["old"].EndpointVolume.muted, self.mics["new"].EndpointVolume.muted), (0, 1))
        # Noticed during the mute too.
        self.default, self.mics["new"].EndpointVolume.muted = "old", 0
        self.mic.on_mute(True)
        self.default = "new"
        self.mic.tick()
        self.assertEqual((self.mics["old"].EndpointVolume.muted, self.mics["new"].EndpointVolume.muted), (0, 1))
        self.mic.on_mute(False)
        self.assertEqual(self.mics["new"].EndpointVolume.muted, 0)

    def test_a_refused_unmute_is_tried_again(self) -> None:
        self.mic.on_mute(True)
        self.mics["old"].EndpointVolume.refuse = 1
        self.mic.on_mute(False)
        self.assertEqual(self.mics["old"].EndpointVolume.muted, 1)
        self.mic.tick()
        self.assertEqual(self.mics["old"].EndpointVolume.muted, 0)


class LevelInfoTests(AddonApp):
    def test_a_deleted_level_is_asked_for_once(self) -> None:
        self.on(lab_levelinfo_on=True)
        info = self.parts["levelinfo"]
        asked: list[str] = []

        def fetch(level_id):
            asked.append(level_id)
            if level_id == "3":
                raise OSError("no internet")
            return None if level_id == "1" else {"creator": "x"}

        def settle() -> None:
            end = time.monotonic() + 5
            while info._busy and time.monotonic() < end:
                time.sleep(0.01)

        with patch.object(info, "_fetch", side_effect=fetch), patch.object(lab_levelinfo, "GAP_S", 0.0):
            for _ in range(6):
                info.level_details(["1", "2", "3"])
                settle()
            self.assertEqual(sorted(asked), ["1", "2", "3"])
            with info._lock:
                info._not_before["3"] = 0.0     # (a quarter of an hour later)
            info.level_details(["1", "2", "3"])
            settle()
        self.assertEqual(sorted(asked), ["1", "2", "3", "3"])


class BreakTests(AddonApp):
    def test_time_away_is_a_break(self) -> None:
        self.on(brk_on=True, brk_minutes=30, brk_attempts=0)
        breaks = self.parts["breaks"]
        now = [1000.0]
        front = [True]
        with patch.object(brk_remind.time, "monotonic", side_effect=lambda: now[0]), \
                patch.object(self.app, "_game_in_front", side_effect=lambda: front[0]):
            breaks._last = now[0]

            def go(seconds: float) -> None:
                for _ in range(int(seconds / 2)):
                    now[0] += 2.0
                    breaks.tick()

            go(29 * 60)
            front[0] = False
            go(60)                                 # (a minute in Discord isn't one)
            self.assertGreater(breaks.played_s, 28 * 60)
            go(3600)
            front[0] = True
            go(120)
            self.assertFalse(breaks.due)
            self.assertLess(breaks.played_s, 200)
            now[0] += 5 * 3600                     # the PC slept, with the game in front
            breaks.tick()
            self.assertLess(breaks.played_s, 20)
            go(30 * 60)
            self.assertTrue(breaks.due)


class CalloutTests(AddonApp):
    def test_what_is_said_at_the_end(self) -> None:
        self.on(lab_callouts_on=True, lab_callouts_best=True, lab_callouts_goal=True, lab_callouts_complete=True)
        part = self.parts["callouts"]
        self.app._active_level_name = "Bloodbath"
        said: list[str] = []
        with patch.object(part, "say", side_effect=said.append):
            part.on_event("level_complete", {"percent": 100, "full": False})    # (from a start position)
            self.assertEqual(said, [])
            part.on_event("new_best", {"percent": 100})
            part.on_event("goal_reached", {})
            part.on_event("level_complete", {"percent": 100, "full": True})
        self.assertEqual(said, ["You beat Bloodbath!", "Goal reached"])


class FocusTests(AddonApp):
    def test_volume_listen_and_switching_off(self) -> None:
        self.on(lab_focus_on=True, lab_focus_volume=0)
        focus = self.parts["focus"]
        self.assertEqual(focus._settings()[2], 0)

        def start(kind, volume): focus.playing = True

        def stop(): focus.playing = False

        with patch.object(focus, "_start", side_effect=start), patch.object(focus, "_stop", side_effect=stop):
            focus.on_mute(True)
            with patch.object(lab_focus.time, "sleep", side_effect=lambda _s: focus.on_mute(False)):
                focus.focus_test()                     # the run ends while you listen
            self.assertFalse(focus.playing)
            focus.on_mute(True)
            self.assertTrue(focus.playing)
            self.on(lab_focus_on=False)
            focus.tick()
            self.assertFalse(focus.playing)


class TwitchTests(AddonApp):
    def test_a_problem_at_twitch_isnt_a_sign_out(self) -> None:
        twitch = self.parts["twitch"]
        with patch.object(twitch, "_tokens", return_value={"access": "a", "refresh": "r"}):
            for answer, over in (({"_status": 503}, False), ({"_status": 400, "message": "Invalid refresh token"}, True)):
                with patch.object(lab_twitch, "_post", return_value=answer):
                    if over:
                        self.assertEqual(twitch._refresh(), "")
                    else:
                        with self.assertRaises(OSError):
                            twitch._refresh()

    def test_the_wait_is_short_again_after_a_good_connection(self) -> None:
        twitch = self.parts["twitch"]
        self.on(lab_twitch_on=True, lab_twitch_login="me")
        waits: list[float] = []

        class Stop:
            def __init__(self): self.ended = False

            def is_set(self): return self.ended

            def wait(self, seconds):
                waits.append(seconds)
                self.ended = len(waits) >= 6

            def set(self): self.ended = True

            def clear(self): pass

        good = [False, False, False, True, False, False]

        class Sock:
            def __init__(self, ok): self.answers = [b":x 366 me #me :End\r\n"] if ok else []

            def sendall(self, _b): pass

            def settimeout(self, _s): pass

            def recv(self, _n): return self.answers.pop(0) if self.answers else b""

            def close(self): pass

        context = types.SimpleNamespace(wrap_socket=lambda raw, server_hostname: raw)
        with patch.object(twitch, "_stop", Stop()), patch.object(twitch, "wanted", return_value=True), \
                patch.object(twitch, "_tokens", return_value={"access": "a"}), \
                patch.object(lab_twitch.socket, "create_connection", side_effect=lambda *a, **k: Sock(good.pop(0))), \
                patch.object(lab_twitch.ssl, "create_default_context", return_value=context):
            twitch._run()
        self.assertEqual(waits, [5.0, 10.0, 20.0, 5.0, 10.0, 20.0])


class NoteTests(unittest.TestCase):
    def test_a_deleted_levels_note_can_be_edited(self) -> None:
        source = (ROOT / "addons" / "notes" / "ui" / "notes.js").read_text(encoding="utf-8")
        self.assertIn("ntsPick(b.dataset.ntsEdit)", source)
        self.assertRegex(source, r"function ntsPick\(key\) \{[^}]*sel\.value === key\) return;")


class VersionTests(unittest.TestCase):
    def test_the_changed_add_ons_are_new_versions(self) -> None:
        for addon_id in IDS:
            man = json.loads((ROOT / "addons" / addon_id / "addon.json").read_text(encoding="utf-8"))
            self.assertTrue(re.fullmatch(r"\d\.\d\.\d", man["version"]) or re.fullmatch(r"\d+\.\d\.\d", man["version"]), addon_id)
            self.assertTrue(man["notes"], addon_id)


if __name__ == "__main__":
    unittest.main()
