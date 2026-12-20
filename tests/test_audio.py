"""Muting and turning down apps, moving them to the recording output, Geometry Dash's own sound, pausing music, and the audio worker."""

from __future__ import annotations

import json
import sys
import tempfile
import threading
import time
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch, PropertyMock

APP_DIR = Path(__file__).resolve().parent.parent / "app"
sys.path.insert(0, str(APP_DIR))
import _isolation  # noqa: E402,F401  (temp APPDATA, no log file, no game access, no online calls)
from _helpers import Device, fake, make_app, Policy, stop_worker  # noqa: E402

import config  # noqa: E402
import media_control  # noqa: E402
import window_audio  # noqa: E402
from test_app import web_app  # noqa: E402
from test_obs_clips import wait_for  # noqa: E402


class Session:
    def __init__(self, aumid: str) -> None:
        self.source_app_user_model_id = aumid
        self.playing = True
        self.calls: list[str] = []

    def get_playback_info(self):
        return SimpleNamespace(playback_status=media_control.PLAYING if self.playing else 5)

    async def try_pause_async(self) -> bool:
        self.calls.append("pause")
        self.playing = False
        return True

    async def try_play_async(self) -> bool:
        self.calls.append("play")
        self.playing = True
        return True


class FakeSession:
    def __init__(self, aumid: str, playing: bool = True) -> None:
        self.source_app_user_model_id = aumid
        self.playing = playing
        self.calls: list[str] = []

    def get_playback_info(self):
        return type("Info", (), {"playback_status": media_control.PLAYING if self.playing else 5})()

    async def try_pause_async(self) -> bool:
        self.calls.append("pause")
        self.playing = False
        return True

    async def try_play_async(self) -> bool:
        self.calls.append("play")
        self.playing = True
        return True


def manager_of(sessions):
    async def factory():
        return type("Manager", (), {"get_sessions": lambda _self: sessions})()

    return factory


class WorkerSurvivalTests(unittest.TestCase):
    def test_audio_worker_survives_a_failing_audio_call(self) -> None:
        import comtypes

        _web_ui, app, done = make_app()
        try:
            calls = {"n": 0}

            def flaky(levels):
                calls["n"] += 1
                if calls["n"] == 1:
                    raise comtypes.COMError(-2147023728, "Element not found (no output device)", None)  # type: ignore[attr-defined, arg-type]

            with patch.object(app.audio_ctrl, "apply_levels", side_effect=flaky), patch.object(
                app.audio_ctrl, "restore"
            ) as restore, patch.object(app, "_mixer_profile", return_value=None), patch(
                "app_worker.mute_levels", return_value={"spotify.exe": None}
            ):
                app._apply_mute_state(True)
                deadline = time.monotonic() + 5
                while calls["n"] < 2 and time.monotonic() < deadline:
                    time.sleep(0.05)
                self.assertGreaterEqual(calls["n"], 2)        # retried after the failure
                self.assertTrue(app._apply_thread.is_alive())  # and the worker is still there
                app._apply_mute_state(False)
                deadline = time.monotonic() + 3
                while not restore.called and time.monotonic() < deadline:
                    time.sleep(0.05)
                self.assertTrue(restore.called)               # it can still unmute
        finally:
            done()


class ChromeStaysMutedTests(unittest.TestCase):
    """Windows remembers an app's mute and hands it to the app's next session."""

    class Vol:
        def __init__(self, muted: bool = False) -> None:
            self.muted, self.volume = int(muted), 1.0

        def GetMute(self):
            return self.muted

        def SetMute(self, m, _ctx):
            self.muted = int(m)

        def GetMasterVolume(self):
            return self.volume

        def SetMasterVolume(self, v, _ctx):
            self.volume = v

    class Session:
        def __init__(self, name: str, pid: int, muted: bool = False, sid: str = "") -> None:
            from types import SimpleNamespace

            self.Process = SimpleNamespace(name=lambda: name, pid=pid)
            self.SimpleAudioVolume = ChromeStaysMutedTests.Vol(muted)
            self.ProcessId = pid
            self._sid = sid or f"{name}-{pid}"
            self._ctl = SimpleNamespace(GetSessionInstanceIdentifier=lambda: self._sid)

    def _run(self, ctl, sessions):
        with patch.object(window_audio.AudioUtilities, "GetAllSessions", return_value=sessions), \
                patch.object(window_audio.psutil, "pid_exists", return_value=False):
            yield

    def test_chrome_sessions_that_come_and_go_end_up_unmuted(self) -> None:
        S = self.Session
        ctl = window_audio.AudioMuteController()
        tab1 = S("chrome.exe", 100)
        mine = S("spotify.exe", 200, muted=True)            # you muted Spotify yourself
        with patch.object(window_audio.AudioUtilities, "GetAllSessions", return_value=[tab1, mine]):
            ctl.apply_levels({"chrome.exe": None, "spotify.exe": None})
        self.assertEqual(tab1.SimpleAudioVolume.muted, 1)
        # Mid-run: the first tab's session ends; a new one starts muted (Windows' memory of our mute).
        tab2 = S("chrome.exe", 101, muted=True)
        with patch.object(window_audio.AudioUtilities, "GetAllSessions", return_value=[tab2, mine]):
            ctl.apply_levels({"chrome.exe": None, "spotify.exe": None})
        # You die: unmute.
        with patch.object(window_audio.AudioUtilities, "GetAllSessions", return_value=[tab2, mine]), \
                patch.object(window_audio.psutil, "pid_exists", return_value=False):
            ctl.restore()
        self.assertEqual(tab2.SimpleAudioVolume.muted, 0)    # was left muted before the fix
        self.assertEqual(mine.SimpleAudioVolume.muted, 1)    # yours: untouched
        self.assertFalse(ctl.has_active_effect)

    def test_a_session_that_ended_while_muted_is_unmuted_when_it_comes_back(self) -> None:
        S = self.Session
        ctl = window_audio.AudioMuteController()
        tab = S("chrome.exe", 100)
        with patch.object(window_audio.AudioUtilities, "GetAllSessions", return_value=[tab]):
            ctl.apply_levels({"chrome.exe": None})
        with patch.object(window_audio.AudioUtilities, "GetAllSessions", return_value=[]), \
                patch.object(window_audio.psutil, "pid_exists", return_value=False):
            ctl.restore()                                     # no Chrome session right now
        later = S("chrome.exe", 300, muted=True)              # in the menus: starts muted
        with patch.object(window_audio.AudioUtilities, "GetAllSessions", return_value=[later]):
            self.assertEqual(ctl.retry_pending_unmute(), ["chrome.exe"])
        self.assertEqual(later.SimpleAudioVolume.muted, 0)
        # Once seen, its mute is yours again: muting it yourself later sticks.
        later.SimpleAudioVolume.muted = 1
        with patch.object(window_audio.AudioUtilities, "GetAllSessions", return_value=[later]):
            self.assertEqual(ctl.retry_pending_unmute(), [])
        self.assertEqual(later.SimpleAudioVolume.muted, 1)


class GameAudioTests(unittest.TestCase):
    def test_8_the_recording_output_becoming_your_default_is_unmuted(self) -> None:
        devices = {"{rec}": Device(muted=0)}
        hider = window_audio.GameAudioHider()
        policy = Policy()
        hider._policy = fake(policy)
        default = {"on": False}
        with patch.object(window_audio, "_output_device_by_id", side_effect=lambda i: devices.get(i)), \
                patch.object(window_audio, "_is_default_output", side_effect=lambda i: default["on"]), \
                patch.object(window_audio.GameAudioHider, "_game_pids", staticmethod(lambda: [42])), \
                patch.object(window_audio.AudioUtilities, "GetAllSessions", return_value=[]):
            hider.apply("{rec}")
            self.assertTrue(devices["{rec}"].muted)
            default["on"] = True                      # headphones unplugged: Windows switched to it
            hider.apply("{rec}")
            self.assertFalse(devices["{rec}"].muted)  # you can hear things again
            self.assertEqual(policy.outputs[42], "")  # and Geometry Dash plays there normally
            self.assertIn("also where you listen", hider.status)
            default["on"] = False                     # headphones back
            hider.apply("{rec}")
            self.assertTrue(devices["{rec}"].muted)
            hider.release()
            self.assertFalse(devices["{rec}"].muted)  # it wasn't muted before GD Quiet


class MusicTests(unittest.TestCase):
    def test_2_resuming_just_some_apps(self) -> None:
        spotify, chrome = Session("Spotify.exe"), Session("Chrome")

        async def manager():
            return SimpleNamespace(get_sessions=lambda: [spotify, chrome])

        pauser = media_control.MediaPauser(manager_factory=manager)
        self.assertEqual(pauser.pause(["spotify.exe", "chrome.exe"]), ["chrome.exe", "spotify.exe"])
        self.assertEqual(pauser.resume(["chrome.exe"]), ["chrome.exe"])
        self.assertEqual((spotify.calls, chrome.calls), (["pause"], ["pause", "play"]))
        self.assertEqual(pauser.paused_apps, ["spotify.exe"])
        self.assertEqual(pauser.resume(), ["spotify.exe"])

    def test_2_unticking_an_app_mid_run_plays_its_music_again(self) -> None:
        with web_app() as (app, api):
            calls: list = []
            app.media = fake(SimpleNamespace(
                pause=lambda apps: calls.append(("pause", sorted(apps))) or [],
                resume=lambda apps=None: calls.append(("resume", sorted(apps) if apps else None)) or [],
            ))
            app._sync_media_pause(frozenset({"spotify.exe", "chrome.exe"}))
            app._sync_media_pause(frozenset({"spotify.exe"}))          # chrome taken off the list
            self.assertEqual(calls[-1], ("resume", ["chrome.exe"]))
            api.clear_selected_apps()
            self.assertEqual(calls[-1], ("resume", None))               # everything plays again


class RenameTests(unittest.TestCase):
    def test_9_renaming_a_second_output_gives_the_first_its_name_back(self) -> None:
        import web_ui

        names = {"{a}": "Speakers (Realtek)", "{b}": "Headphones (USB)"}

        def rename(device_id, name):
            names[device_id] = name
            return True

        with web_app() as (app, api), \
                patch("app_audio.rename_output_device", side_effect=rename), \
                patch("app_audio.get_output_label", side_effect=lambda d: names.get(d)):
            api.name_recording_output("{a}")
            self.assertEqual(names["{a}"], "GD Quiet")
            api.name_recording_output("{b}")
            self.assertEqual(names["{a}"], "Speakers (Realtek)")      # its own name is back
            self.assertEqual(names["{b}"], "GD Quiet")
            api.restore_recording_output_name()
            self.assertEqual(names["{b}"], "Headphones (USB)")

    def test_10_renaming_leaves_keep_audio_off_when_only_hiding_the_game(self) -> None:
        import web_ui

        cfg = dict(config.DEFAULT_CONFIG, hide_game_audio=True, keep_audio_in_recordings=False,
                   keep_audio_in_recordings_chosen=True)
        with web_app(cfg) as (app, api), \
                patch("app_audio.rename_output_device", return_value=True), \
                patch("app_audio.get_output_label", return_value="Speakers"):
            api.name_recording_output("{a}")
            self.assertFalse(app.cfg["keep_audio_in_recordings"])
            self.assertEqual(app.cfg["recording_output_id"], "{a}")

    def test_10_without_hiding_the_game_renaming_still_turns_keep_audio_on(self) -> None:
        import web_ui

        cfg = dict(config.DEFAULT_CONFIG, keep_audio_in_recordings=False, keep_audio_in_recordings_chosen=True)
        with web_app(cfg) as (app, api), \
                patch("app_audio.rename_output_device", return_value=True), \
                patch("app_audio.get_output_label", return_value="Speakers"):
            api.name_recording_output("{a}")
            self.assertTrue(app.cfg["keep_audio_in_recordings"])


class RecordingOutputTests(unittest.TestCase):
    def patch_devices(self, devices: dict[str, Device]) -> None:
        for p in (
            patch.object(window_audio, "_output_device_by_id", side_effect=lambda i: devices.get(i)),
            patch.object(window_audio, "_is_default_output", return_value=False),
            patch.object(window_audio.AudioUtilities, "GetAllSessions", return_value=[]),
        ):
            p.start()
            self.addCleanup(p.stop)

    def test_switching_the_recording_output_mid_mute_unmutes_the_old_one(self) -> None:
        devices = {"{old}": Device(muted=0), "{new}": Device(muted=0)}
        self.patch_devices(devices)
        route = window_audio.AppRouteController()
        route._policy = fake(Policy())
        route.set_target("{old}")
        route.apply(["chrome.exe"])                   # a mute: the old output is muted
        self.assertTrue(devices["{old}"].muted)
        route.set_target("{new}")                     # the recording output changed mid-mute
        self.assertFalse(devices["{old}"].muted)      # put back how it was (it stayed muted before)
        self.assertFalse(devices["{new}"].muted)      # and the new one isn't touched
        self.assertEqual(route.target_id, "{new}")

    def test_same_output_again_changes_nothing(self) -> None:
        devices = {"{rec}": Device(muted=0)}
        self.patch_devices(devices)
        route = window_audio.AppRouteController()
        route._policy = fake(Policy())
        route.set_target("{rec}")
        route.apply(["chrome.exe"])
        route.set_target("{rec}")
        self.assertTrue(devices["{rec}"].muted)       # the mute carries on

    def test_recording_mode_waits_for_the_audio_worker(self) -> None:
        with web_app() as (app, _api):
            app.apply_lock.acquire()
            try:
                t = threading.Thread(target=app._apply_recording_mode, daemon=True)
                t.start()
                t.join(0.2)
                self.assertTrue(t.is_alive())        # it waits instead of racing a mute
            finally:
                app.apply_lock.release()
            t.join(2.0)
            self.assertFalse(t.is_alive())

    def test_self_test_says_nothing_reached_the_output_when_apps_did_move(self) -> None:
        class Route:
            target_id = "{rec}"

            def __init__(self) -> None:
                self._routed = False

            def apply(self, _apps) -> None:
                self._routed = True

            def restore(self) -> None:
                self._routed = False

            @property
            def routed_apps(self) -> list[str]:
                return ["chrome.exe"] if self._routed else []

        session = SimpleNamespace(Process=SimpleNamespace(name=lambda: "chrome.exe"))
        with (
            patch.object(window_audio, "_output_device_by_id", return_value=SimpleNamespace(FriendlyName="Speakers")),
            patch.object(window_audio.AudioUtilities, "GetAllSessions", return_value=[session]),
            patch.object(window_audio, "_session_peak", return_value=0.5),
            patch.object(window_audio, "_loopback_peak", return_value=0.0),
            patch.object(window_audio.time, "sleep"),
        ):
            result, message = window_audio.run_route_self_test(fake(Route()), ["chrome.exe"])
        self.assertEqual(result, "fail")
        self.assertIn("Nothing reached Speakers", message)   # not "the apps didn't move"

    def test_self_test_explains_itself_with_only_the_game_hidden(self) -> None:
        with web_app() as (app, api):
            stop_worker(app)
            app.audio_ctrl.route_mode = False
            app.audio_ctrl.game.target_id = "{rec}"   # "Hear Geometry Dash only in recordings" is on
            try:
                api.run_recording_test()
                self.assertTrue(wait_for(lambda: (app._recording_test or {}).get("result") != "running"))
                self.assertIn("This test is for Keep audio in recordings", (app._recording_test or {}).get("message", ""))
            finally:
                app.audio_ctrl.game.target_id = None


class GameAudioTimingTests(unittest.TestCase):
    def test_drifted_notices_the_game_back_on_the_headphones(self) -> None:
        devices = {"{rec}": Device(muted=0)}
        policy = Policy()
        hider = window_audio.GameAudioHider()
        hider._policy = fake(policy)
        for p in (
            patch.object(window_audio, "_output_device_by_id", side_effect=lambda i: devices.get(i)),
            patch.object(window_audio, "_is_default_output", return_value=False),
            patch.object(window_audio.GameAudioHider, "_game_pids", staticmethod(lambda: [42])),
            patch.object(window_audio.AudioUtilities, "GetAllSessions", return_value=[]),
        ):
            p.start()
            self.addCleanup(p.stop)
        self.assertFalse(hider.drifted())             # nothing moved yet
        hider.apply("{rec}")
        self.assertFalse(hider.drifted())
        policy.outputs[42] = ""                       # Windows put it back (a level starting)
        self.assertTrue(hider.drifted())
        hider.apply("{rec}")
        self.assertFalse(hider.drifted())
        hider.release()
        self.assertFalse(hider.drifted())

    def test_the_quick_check_moves_it_back_within_half_a_second(self) -> None:
        with web_app() as (app, api):
            calls: list = []
            app.audio_ctrl.hide_game = fake(lambda target: calls.append(target))
            api.set_setting("recording_output_id", "{rec}")
            api.set_setting("hide_game_audio", True)
            stop_worker(app)
            calls.clear()
            drifted = [False]
            app.audio_ctrl.game.drifted = fake(lambda: drifted[0])
            app._game_audio_checked_at = time.monotonic()   # a full check just ran
            app._game_audio_quick_at = 0.0
            app._check_game_audio()
            self.assertEqual(calls, [])                      # still there: left alone
            drifted[0] = True
            app._check_game_audio()                          # too soon after the last look
            self.assertEqual(calls, [])
            app._game_audio_quick_at = 0.0
            app._check_game_audio()
            self.assertEqual(calls, ["{rec}"])               # moved back without waiting for the full check

    def test_the_worker_wakes_often_only_while_the_game_is_hidden(self) -> None:
        with web_app() as (app, _api):
            stop_worker(app)
            self.assertEqual(app._worker_wait_s(), app.PENDING_UNROUTE_RETRY_S)
            app.audio_ctrl.game.target_id = "{rec}"
            try:
                self.assertEqual(app._worker_wait_s(), app.GAME_AUDIO_QUICK_S)
            finally:
                app.audio_ctrl.game.target_id = None


class AudioWorkerTests(unittest.TestCase):
    def test_a_waiting_mute_goes_on_before_the_regular_checks(self) -> None:
        """The game-audio check (several Windows audio calls every 3 s) ran first,
        so a mute arriving at your % waited on it."""
        with web_app() as (app, _api):
            seen: list = []
            app._check_game_audio = lambda: seen.append(app._pending_mute)
            app._check_clip_recording = lambda: None
            app._apply_mute_state(True)
            self.assertTrue(wait_for(lambda: bool(seen)))
            self.assertTrue(all(p is None for p in seen), seen)   # never with the mute still waiting
            app._apply_mute_state(False)

    def test_clearing_the_apps_waits_for_a_mute_in_progress(self) -> None:
        with web_app() as (app, api):
            stop_worker(app)
            calls: list[str] = []
            app.audio_ctrl.restore = lambda: calls.append("restore")
            with patch.object(type(app.audio_ctrl), "has_active_effect", new_callable=PropertyMock, return_value=True):
                app.apply_lock.acquire()
                try:
                    t = threading.Thread(target=api.clear_selected_apps, daemon=True)
                    t.start()
                    t.join(0.2)
                    self.assertEqual(calls, [])   # not while the worker is mid-mute
                finally:
                    app.apply_lock.release()
                t.join(2.0)
            self.assertEqual(calls, ["restore"])

    def test_unticking_an_app_waits_for_a_mute_in_progress(self) -> None:
        with web_app() as (app, api):
            stop_worker(app)
            with app.cfg_lock:
                app.cfg["selected_apps"] = ["chrome.exe"]
            calls: list[str] = []
            app.audio_ctrl.restore_process = fake(lambda name: calls.append(name))
            with patch.object(type(app.audio_ctrl), "has_active_effect", new_callable=PropertyMock, return_value=True):
                app.apply_lock.acquire()
                try:
                    t = threading.Thread(target=api.toggle_app, args=("chrome.exe",), daemon=True)
                    t.start()
                    t.join(0.2)
                    self.assertEqual(calls, [])
                finally:
                    app.apply_lock.release()
                t.join(2.0)
            self.assertEqual(calls, ["chrome.exe"])


class DiscordBeforeMusicTests(unittest.TestCase):
    def test_discord_is_undeafened_before_the_music_plays_again(self) -> None:
        """Pressing play goes through Windows' media controls and the app (up to a
        few seconds): Discord's undeafen used to wait for it."""
        with web_app() as (app, _api):
            order: list[str] = []
            app.discord_ctrl.set_deafened = fake(lambda want, *_a: order.append(f"discord {want}"))
            app._sync_media_pause = lambda wanted: order.append(f"music {bool(wanted)}")
            app._apply_mute_state(False)
            self.assertTrue(wait_for(lambda: len(order) >= 2))
            self.assertEqual(order[:2], ["discord False", "music False"])

    def test_unmute_and_undeafen_all_does_discord_first_too(self) -> None:
        with web_app() as (app, api):
            order: list[str] = []
            app.discord_ctrl.set_deafened = fake(lambda want, *_a: order.append("discord"))
            app._sync_media_pause = lambda wanted: order.append("music")
            api.force_restore_all()
            self.assertLess(order.index("discord"), order.index("music"))


class GameAudioBugTests(unittest.TestCase):
    def hider(self, devices: dict[str, Device], marker: Path | None = None) -> window_audio.GameAudioHider:
        hider = window_audio.GameAudioHider(marker)
        hider._policy = fake(Policy())
        for p in (
            patch.object(window_audio, "_output_device_by_id", side_effect=lambda i: devices.get(i)),
            patch.object(window_audio, "_is_default_output", return_value=False),
            patch.object(window_audio.GameAudioHider, "_game_pids", staticmethod(lambda: [42])),
            patch.object(window_audio.AudioUtilities, "GetAllSessions", return_value=[]),
        ):
            p.start()
            self.addCleanup(p.stop)
        return hider

    def test_4_switching_recording_output_puts_the_old_one_back(self) -> None:
        devices = {"{old}": Device(muted=0), "{new}": Device(muted=1)}
        hider = self.hider(devices)
        hider.apply("{old}")
        self.assertTrue(devices["{old}"].muted)
        hider.apply("{new}")
        self.assertFalse(devices["{old}"].muted)         # unmuted again: it was unmuted before
        self.assertTrue(hider.device_was_muted)          # the new one was already muted before
        hider.release()
        self.assertTrue(devices["{new}"].muted)          # so it stays muted

    def test_8_starting_with_the_setting_still_on_doesnt_move_the_game_back(self) -> None:
        marker = Path(tempfile.mkdtemp()) / "game_audio_moved.json"
        marker.write_text(json.dumps({"target_id": "{rec}", "device_was_muted": False}), encoding="utf-8")
        devices = {"{rec}": Device(muted=1)}             # GD Quiet muted it last time
        hider = self.hider(devices, marker)
        self.assertEqual(hider.marker_target(), "{rec}")
        self.assertTrue(hider.adopt_marker())
        hider.apply("{rec}")
        self.assertFalse(hider.device_was_muted)         # remembers it wasn't muted before GD Quiet
        hider.release()
        self.assertFalse(devices["{rec}"].muted)

    def test_8_the_app_adopts_instead_of_restoring(self) -> None:
        import config

        calls: list[str] = []
        cfg = dict(config.DEFAULT_CONFIG, hide_game_audio=True, recording_output_id="{rec}")
        with patch.object(window_audio.GameAudioHider, "marker_target", lambda self: "{rec}"), \
                patch.object(window_audio.GameAudioHider, "adopt_marker", lambda self: calls.append("adopt") or True), \
                patch.object(window_audio.GameAudioHider, "restore_from_marker", lambda self: calls.append("restore") or True):
            with web_app(cfg):
                pass
        self.assertEqual(calls[0], "adopt")
        self.assertNotIn("restore", calls)


class PauseMusicTests(unittest.TestCase):
    def test_sessions_are_matched_to_apps(self) -> None:
        apps = ["spotify.exe", "chrome.exe", "msedge.exe"]
        self.assertEqual(media_control.session_matches("Spotify.exe", apps), "spotify.exe")
        self.assertEqual(media_control.session_matches("Chrome", apps), "chrome.exe")
        self.assertEqual(media_control.session_matches("MSEdge", apps), "msedge.exe")
        self.assertIsNone(media_control.session_matches("308046B0AF4A39CB", apps))   # Firefox: muted instead
        self.assertIsNone(media_control.session_matches("", apps))

    def test_pauses_only_what_plays_and_resumes_only_that(self) -> None:
        spotify, chrome, vlc = FakeSession("Spotify.exe"), FakeSession("Chrome", playing=False), FakeSession("VLC")
        pauser = media_control.MediaPauser(manager_factory=manager_of([spotify, chrome, vlc]))
        self.assertEqual(pauser.pause(["spotify.exe", "chrome.exe"]), ["spotify.exe"])
        self.assertEqual((spotify.calls, chrome.calls, vlc.calls), (["pause"], [], []))
        self.assertEqual(pauser.resume(), ["spotify.exe"])
        self.assertEqual(spotify.calls, ["pause", "play"])
        self.assertEqual(chrome.calls, [])      # you'd paused it yourself: it stays paused
        self.assertEqual(pauser.resume(), [])

    def test_no_media_controls_is_harmless(self) -> None:
        async def broken():
            raise OSError("no media controls here")

        pauser = media_control.MediaPauser(manager_factory=broken)
        self.assertEqual(pauser.pause(["spotify.exe"]), [])
        self.assertFalse(pauser.available)

    def test_app_pauses_once_per_mute_and_plays_after(self) -> None:
        import web_ui
        from test_app import web_app, wait_until

        cfg = dict(config.DEFAULT_CONFIG, selected_apps=["spotify.exe", "chrome.exe"])
        with patch.object(web_ui.GDQuietWebApp, "_start_tray_icon"), web_app(cfg) as (app, api):
            calls: list[tuple] = []
            app.media = fake(type("M", (), {
                "pause": lambda _s, apps: calls.append(("pause", sorted(apps))) or [],
                "resume": lambda _s: calls.append(("resume",)) or [],
            })())
            app.audio_ctrl.apply_levels = fake(lambda levels: None)
            st = api.set_app_pause("Spotify.exe", True)
            self.assertEqual(st["cfg"]["pause_apps"], ["spotify.exe"])
            self.assertTrue(next(c for c in st["mixer"]["channels"] if c["process_name"] == "spotify.exe")["pause"])
            app._apply_mute_state(True)
            self.assertTrue(wait_until(lambda: calls == [("pause", ["spotify.exe"])]))
            app._apply_mute_state(True, force_reapply=True)     # re-enforce: no second pause
            time.sleep(0.2)
            self.assertEqual(calls, [("pause", ["spotify.exe"])])
            app._apply_mute_state(False)
            self.assertTrue(wait_until(lambda: calls[-1:] == [("resume",)]))


if __name__ == "__main__":
    unittest.main()
