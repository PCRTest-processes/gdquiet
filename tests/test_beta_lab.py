"""The beta add-on's Beta lab (addons/beta/app/lab_*.py): lights, the focus sound, the
microphone, Twitch chat, spoken callouts, voice commands, the mini window, best-runs reels
and level details. Lights, Twitch, the microphone and speech are checked with stand-ins
(no real lights, network or sound here)."""

from __future__ import annotations

import json
import os
import struct
import sys
import tempfile
import time
import unittest
import wave
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parent.parent
ADDON = ROOT / "addons" / "beta"
sys.path.insert(0, str(ROOT / "app"))
sys.path.insert(0, str(ADDON / "app"))
sys.path.insert(0, str(Path(__file__).resolve().parent))

import _isolation  # noqa: E402,F401
from _helpers import make_app  # noqa: E402

import addons  # noqa: E402
import lab_levelinfo  # noqa: E402
import lab_lights  # noqa: E402
import lab_reel  # noqa: E402
import lab_sound  # noqa: E402
import lab_twitch  # noqa: E402
import lab_voice  # noqa: E402


class LabApp(unittest.TestCase):
    """A GD Quiet with the beta add-on in use, its worker running jobs straight away."""

    def setUp(self) -> None:
        os.environ[addons.DEV_DIR_ENV] = str(ADDON)
        addons.reset()
        self.web_ui, self.app, done = make_app()

        def finish() -> None:
            done()
            os.environ.pop(addons.DEV_DIR_ENV, None)
            addons.reset()

        self.addCleanup(finish)
        self.beta = self.app._addon_parts["beta"]
        self.beta.worker.put = lambda job: job()
        self.api = self.web_ui.WebApi(self.app)

    def on(self, **settings) -> None:
        with self.app.cfg_lock:
            self.app.cfg.update(settings)


class AddonTests(LabApp):
    def test_every_part_is_in_and_off_until_turned_on(self) -> None:
        for key in ("lab_lights_on", "lab_focus_on", "lab_mic_on", "lab_twitch_on", "lab_callouts_on", "lab_voice_on",
                    "lab_mini_on", "lab_levelinfo_on", "hp_on_mute"):
            self.assertIn(key, self.app.cfg)
        for key in [k for k in self.app.cfg if k.startswith("lab_") and k.endswith("_on")]:
            self.assertFalse(self.app.cfg[key], key)
        import backup

        self.assertIn("lab_lights_devices", backup.THIS_PC_KEYS)                # (pairing keys stay on this PC)
        self.assertIn("lab_twitch_tokens_enc", backup.CLOUD_LEAVE_OUT)
        self.assertIn("lab_state", self.beta.PAGE_METHODS)
        self.assertIn("lights_scan", self.beta.PAGE_METHODS)
        self.assertIn("get_headphones", self.beta.PAGE_METHODS)
        state = self.api.addon_call("beta", "lab_state", [])
        for part in ("lights", "twitch", "voice", "mini", "reel"):
            self.assertIn(part, state)

    def test_the_page_sets_only_what_it_may(self) -> None:
        self.api.set_setting("lab_focus_sound", "rain")
        self.assertEqual(self.app.cfg["lab_focus_sound"], "rain")
        self.api.set_setting("lab_focus_sound", "screaming")                        # not a choice
        self.assertEqual(self.app.cfg["lab_focus_sound"], "rain")
        self.api.set_setting("lab_lights_devices", [{"kind": "hue", "host": "evil"}])   # only the add-on sets it
        self.assertEqual(self.app.cfg["lab_lights_devices"], [])

    def test_events_reach_the_parts(self) -> None:
        self.on(lab_callouts_on=True)
        self.app._rules_event("new_best", percent=87.5)
        self.assertEqual(self.beta.callouts.waiting, ["New best, 87.5 percent"])


class LightsTests(LabApp):
    def test_messages(self) -> None:
        self.assertEqual(lab_lights.hue_color((255, 0, 0), 100), {"on": True, "hue": 0, "sat": 254, "bri": 254})
        self.assertEqual(json.loads(lab_lights.govee_color((1, 2, 3))), {"msg": {"cmd": "colorwc", "data": {"color": {"r": 1, "g": 2, "b": 3}, "colorTemInKelvin": 0}}})
        self.assertEqual(lab_lights.nanoleaf_color((0, 255, 0), 50)["hue"], {"value": 120})
        packet = lab_lights.openrgb_packet(151, b"GD Quiet best\x00")
        self.assertEqual(packet[:4], b"ORGB")
        self.assertEqual(struct.unpack("<III", packet[4:16]), (0, 151, 14))

    def test_pairing_a_hue_bridge(self) -> None:
        with patch.object(lab_lights, "_http", return_value=[{"error": {"type": 101, "description": "link button not pressed"}}]):
            self.assertIn("Press the button", lab_lights.pair_hue("192.168.1.2")[1])
        with patch.object(lab_lights, "_http", return_value=[{"success": {"username": "abc"}}]):
            self.assertEqual(lab_lights.pair_hue("192.168.1.2"), ("abc", ""))
            self.beta.lights.lights_pair("hue", "192.168.1.2", "Living room")
        self.assertEqual(self.app.cfg["lab_lights_devices"], [{"kind": "hue", "host": "192.168.1.2", "name": "Living room", "key": "abc"}])
        self.beta.lights.lights_pair("hue", "http://evil/x", "x")                    # not an address
        self.assertEqual(len(self.app.cfg["lab_lights_devices"]), 1)

    def test_they_follow_the_run(self) -> None:
        done = []
        lights = self.beta.lights
        with patch.object(lights, "_all", side_effect=lambda what: done.append(what)), \
                patch.object(lights, "_restore", side_effect=lambda: done.append("back")), \
                patch.object(lab_lights.time, "sleep"):
            lights.on_mute(True)                                                     # off: nothing
            self.assertEqual(done, [])
            self.on(lab_lights_on=True)
            lights.on_mute(True)
            lights.on_event("new_best", {})
            lights.on_mute(False)
            lights.on_event("died", {"percent": 30})
            self.on(lab_lights_deaths=False)
            lights.on_event("died", {"percent": 30})
        self.assertEqual(done, ["muted", "best", "muted", "back", "died", "back"])


class FocusAndCalloutTests(LabApp):
    def test_the_noise_loops_cleanly(self) -> None:
        for kind in lab_sound.SOUNDS:
            samples = lab_sound.noise_samples(kind, seconds=2.0)
            self.assertGreater(len(samples), 30000)
            self.assertLessEqual(max(abs(v) for v in samples), 32767)
            if kind != "white":   # (white noise jumps between any two samples anyway)
                self.assertLess(abs(samples[0] - samples[-1]), 6000, kind)          # (the end runs into the start)
        path = lab_sound.noise_file("brown")
        with wave.open(str(path)) as w:
            self.assertEqual((w.getnchannels(), w.getframerate()), (1, lab_sound.RATE))

    def test_it_plays_while_muted(self) -> None:
        sent = []
        with patch.object(lab_sound, "_mci", side_effect=lambda cmd: sent.append(cmd) or 0), patch.object(lab_sound.time, "sleep"):
            self.beta.focus.on_mute(True)
            self.assertEqual(sent, [])                                               # off
            self.on(lab_focus_on=True, lab_focus_sound="rain")
            self.beta.focus.on_mute(True)
            self.assertTrue(self.beta.focus.playing)
            self.beta.focus.on_mute(False)
        self.assertFalse(self.beta.focus.playing)
        self.assertTrue(any("gdquiet_focus_rain.wav" in c and c.startswith("open") for c in sent))
        self.assertIn(f"play {lab_sound.ALIAS} repeat", sent)
        self.assertEqual(sent[-1], f"close {lab_sound.ALIAS}")

    def test_callouts_wait_for_the_end_of_the_run(self) -> None:
        c = self.beta.callouts
        self.on(lab_callouts_on=True)
        c.on_event("new_best", {"percent": 54.0})
        c.on_event("new_best", {"percent": 61.25})
        self.assertEqual(c.spoken, [])                                               # never during the run
        c.on_event("died", {})
        self.assertEqual(c.spoken, ["New best, 61.25 percent"])
        self.app._active_level_name = "Bloodbath (10565740)"
        c.on_event("level_complete", {})
        self.assertEqual(c.spoken[-1], "You beat Bloodbath!")
        self.on(lab_callouts_best=False)
        c.on_event("new_best", {"percent": 70})
        c.on_event("died", {})
        self.assertEqual(len(c.spoken), 2)


class MicTests(LabApp):
    def test_muted_with_gd_quiet_and_back(self) -> None:
        mic = self.beta.mic
        mic.on_mute(True)
        self.assertFalse(mic.muted_by_us)                                            # off
        self.on(lab_mic_on=True)
        mic.on_mute(True)
        self.assertTrue(mic.muted_by_us)
        mic.on_mute(False)
        self.assertFalse(mic.muted_by_us)


class TwitchTests(LabApp):
    def test_chat_lines(self) -> None:
        self.assertEqual(lab_twitch.parse_line(":viewer!viewer@viewer.tmi.twitch.tv PRIVMSG #streamer :!best please"),
                         ("viewer", "streamer", "!best please"))
        self.assertEqual(lab_twitch.parse_line("@badge-info=;color=#FF0000 :a!a@a.tmi.twitch.tv PRIVMSG #b :hi"), ("a", "b", "hi"))
        self.assertIsNone(lab_twitch.parse_line(":tmi.twitch.tv 001 me :Welcome"))
        info = {"level": "Bloodbath", "difficulty": "Extreme Demon", "best": 54.5, "attempts": 12345}
        self.assertEqual(lab_twitch.answer("!level", info), "Playing Bloodbath · Extreme Demon")
        self.assertEqual(lab_twitch.answer("!best", info), "Best on Bloodbath: 54.5%")
        self.assertEqual(lab_twitch.answer("!attempts", info), "Bloodbath: 12,345 attempts")
        self.assertEqual(lab_twitch.answer("!best", {}), "Not in a level right now.")

    def test_answers_with_a_cooldown_and_pongs(self) -> None:
        tw = self.beta.twitch
        sent = []
        tw._send_raw = sent.append
        self.on(lab_twitch_login="streamer", lab_twitch_commands=True)
        with patch.object(tw, "_info", return_value={"level": "Bloodbath", "best": 54.5}):
            tw._line(":v!v@v.tmi.twitch.tv PRIVMSG #streamer :!best", "streamer")
            tw._line(":w!w@w.tmi.twitch.tv PRIVMSG #streamer :!best", "streamer")   # (cooldown)
        tw._line("PING :tmi.twitch.tv", "streamer")
        self.assertEqual(sent, ["PRIVMSG #streamer :Best on Bloodbath: 54.5%", "PONG :tmi.twitch.tv"])

    def test_without_gd_quiets_twitch_app_it_says_so(self) -> None:
        with patch.object(lab_twitch, "TWITCH_CLIENT_ID", ""):
            self.assertEqual(self.beta.twitch.twitch_sign_in()["status"], "needs_app")
            self.on(lab_twitch_on=True, lab_twitch_login="x")
            self.assertFalse(self.beta.twitch.wanted())


class VoiceAndMiniTests(LabApp):
    def test_phrases(self) -> None:
        self.assertEqual(lab_voice.action_for("Quiet mute", 0), "mute")
        self.assertEqual(lab_voice.action_for("quiet, clip that", 1), "clip")
        self.assertIsNone(lab_voice.action_for("quiet mute", 2))                     # not sure enough
        self.assertIsNone(lab_voice.action_for("mute", 0))                            # (needs "quiet" first)
        with patch.object(self.app, "_deck_do", return_value=(True, "Watching paused")) as deck:
            self.beta.voice.heard_phrase("quiet pause", 0)
        deck.assert_called_once_with("pause", "")
        self.assertEqual(self.beta.voice.message, "Watching paused")

    def test_the_mini_window_shows_the_live_numbers(self) -> None:
        import lab_mini

        got = lab_mini.MiniApi(self.app).get_mini()
        for key in ("percent", "muted", "watching", "level", "best", "attempts", "mute_at", "theme"):
            self.assertIn(key, got)
        self.assertTrue((ADDON / "ui" / "mini.html").is_file())
        self.assertFalse(self.beta.mini.state()["open"])                             # off


def make_video(path: Path, seconds: float = 1.0, size: tuple[int, int] = (64, 48)) -> None:
    import av

    with av.open(str(path), "w") as out:
        stream = out.add_stream("mpeg4", rate=10)
        stream.width, stream.height = size
        stream.pix_fmt = "yuv420p"
        for i in range(int(seconds * 10)):
            frame = av.VideoFrame(size[0], size[1], "yuv420p")
            for plane in frame.planes:
                plane.update(bytes([i * 20 % 256]) * plane.buffer_size)
            for pkt in stream.encode(frame):
                out.mux(pkt)
        for pkt in stream.encode():
            out.mux(pkt)


class ReelTests(LabApp):
    def test_clips_are_kept_and_joined(self) -> None:
        folder = Path(tempfile.mkdtemp())
        clips = [folder / f"clip{i}.mp4" for i in range(3)]
        for c in clips:
            make_video(c)
        for c in clips:
            self.app._addons_event("clip_saved", {"path": str(c), "reason": "new best", "level": "Bloodbath (1)"})
        listed = self.beta.reel.reel_list()
        self.assertEqual(listed["levels"], [{"level": "Bloodbath", "clips": 3}])
        self.assertEqual(listed["week"], 3)
        length = lab_reel.join_clips(clips, folder / "reel.mp4")
        self.assertAlmostEqual(length, 3.0, delta=0.4)
        import av

        with av.open(str(folder / "reel.mp4")) as joined:
            self.assertAlmostEqual(float(joined.duration or 0) / 1_000_000, 3.0, delta=0.4)

    def test_clips_made_differently_arent_joined(self) -> None:
        folder = Path(tempfile.mkdtemp())
        make_video(folder / "a.mp4")
        make_video(folder / "b.mp4", size=(80, 48))
        with self.assertRaises(ValueError):
            lab_reel.join_clips([folder / "a.mp4", folder / "b.mp4"], folder / "out.mp4")
        self.assertFalse((folder / "out.mp4").exists())


class LevelInfoTests(LabApp):
    ANSWER = ("1:10565740:2:Bloodbath:5:3:6:503085:8:10:9:50:10:1:12:0:13:21:14:1:17:1:43:6:25::18:10:19:0:42:0:45:24180:"
              "3:x:15:3:30:0:31:0:28:5:29:3:35:467339:37:3:38:1:39:0:46:1:47:2:40:0:27:Aw=="
              "#503085:Riot:37415#1~|~467339~|~2~|~At the Speed of Light~|~3~|~9~|~4~|~Dimrain47~|~5~|~9.56#9999:0:10")

    def test_reading_the_servers_answer(self) -> None:
        self.assertEqual(lab_levelinfo.parse_details(self.ANSWER),
                         {"creator": "Riot", "song": "At the Speed of Light by Dimrain47", "length": "Long", "objects": 24180})
        self.assertEqual(lab_levelinfo.parse_details("1:1:2:Stereo Madness:6:0:12:0:35:0:15:1:45:300")["song"], "Stereo Madness")
        self.assertIsNone(lab_levelinfo.parse_details("-1"))

    def test_asked_for_once_and_kept(self) -> None:
        info = self.beta.levelinfo
        self.assertEqual(info.level_details(["1"]), {"on": False, "details": {}})   # off
        self.on(lab_levelinfo_on=True)
        with patch.object(lab_levelinfo.LevelInfo, "_fetch", return_value={"creator": "Riot", "song": "x", "length": "Long", "objects": 1}), \
                patch.object(lab_levelinfo.time, "sleep"):
            info.level_details(["10565740", "nope"])
            for _ in range(50):
                if "10565740" in info.cache:
                    break
                time.sleep(0.02)
        self.assertEqual(info.level_details(["10565740"])["details"]["10565740"]["creator"], "Riot")


class ReviewFixTests(LabApp):
    def test_an_unmute_while_the_mute_still_waits_isnt_lost(self) -> None:
        jobs = []
        self.beta.worker.put = jobs.append                                        # (the worker busy: jobs wait)
        self.on(lab_mic_on=True, lab_focus_on=True)
        with patch.object(lab_sound, "_mci", return_value=0), patch.object(lab_sound.time, "sleep"):
            self.beta.mic.on_mute(True)
            self.beta.focus.on_mute(True)
            self.beta.mic.on_mute(False)
            self.beta.focus.on_mute(False)
            for job in jobs:
                job()
        self.assertFalse(self.beta.mic.muted_by_us)
        self.assertFalse(self.beta.focus.playing)

    def test_twitch_and_voice_stay_stopped_after_they_failed(self) -> None:
        tw = self.beta.twitch
        self.on(lab_twitch_on=True, lab_twitch_login="me")
        with patch.object(tw, "start") as start:
            tw._gave_up = tw._key()
            tw.sync()
            start.assert_not_called()
            self.on(lab_twitch_login="me2")                                       # (signed in again)
            tw.sync()
            start.assert_called_once()
        voice = self.beta.voice
        voice._gave_up = True
        self.on(lab_voice_on=True)
        voice.sync()
        self.assertIsNone(voice._thread)
        self.on(lab_voice_on=False)
        voice.sync()
        self.assertFalse(voice._gave_up)                                           # (turned off: tried again when on)

    def test_a_twitch_sign_in_that_fails_says_so(self) -> None:
        tw = self.beta.twitch
        with patch.object(lab_twitch, "_post", side_effect=OSError("offline")):
            self.assertEqual(tw.twitch_sign_in()["status"], "error")
        tw.code, tw.status = {"user_code": "ABC"}, "signing_in"
        with patch.object(tw, "_poll_until_done", side_effect=OSError("timed out")):
            tw._poll({})
        self.assertIsNone(tw.code)
        self.assertEqual(tw.status, "error")

    def test_the_mini_window_closed_from_outside_turns_it_off(self) -> None:
        window = object()
        self.on(lab_mini_on=True)
        self.beta.mini.window = window
        self.beta.mini._closed_outside(window)
        self.assertIsNone(self.beta.mini.window)
        self.assertFalse(self.app.cfg["lab_mini_on"])

    def test_lights_go_back_the_way_they_were(self) -> None:
        saved = {"on": True, "bri": 120, "hue": 46000, "sat": 200, "ct": 366, "xy": [0.2, 0.3], "colormode": "hs"}
        self.assertEqual(lab_lights.hue_restore(saved), {"on": True, "bri": 120, "hue": 46000, "sat": 200})
        self.assertEqual(lab_lights.hue_restore(saved | {"colormode": "xy"}), {"on": True, "bri": 120, "xy": [0.2, 0.3]})
        self.assertEqual(lab_lights.hue_restore(saved | {"colormode": "ct"}), {"on": True, "bri": 120, "ct": 366})
        off = {"effect": "*Solid*", "state": {"on": False, "brightness": 40, "hue": 200, "sat": 80, "colorMode": "hs"}}
        self.assertEqual(lab_lights.nanoleaf_restore(off), [("state", {"hue": {"value": 200}, "sat": {"value": 80}}),
                                                            ("state", {"brightness": {"value": 40}}), ("state", {"on": {"value": False}})])
        self.assertEqual(lab_lights.nanoleaf_restore({"effect": "Northern Lights", "state": {"on": True, "brightness": 90}})[0],
                         ("effects", {"select": "Northern Lights"}))


class TranslationTests(unittest.TestCase):
    def test_every_piece_of_the_add_ons_tabs_is_translated(self) -> None:
        sys.path.insert(0, str(ROOT / "scripts"))
        import i18n_strings as I

        wanted: set[str] = set()
        for name in ("view.html", "nav.html", "lab-view.html", "lab-nav.html"):
            h = I.html_strings(ADDON / "ui" / name)
            wanted |= h["text"] | h["attr"] | h["rich"]
        for code in ("es", "pt"):
            table = {**I.load_table(code), **json.loads((ADDON / "ui" / "i18n" / f"{code}.json").read_text(encoding="utf-8"))}
            self.assertEqual(sorted(w for w in wanted if w not in table), [], code)


if __name__ == "__main__":
    unittest.main()
