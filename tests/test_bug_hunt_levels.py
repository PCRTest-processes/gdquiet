"""Muting, levels and rules: bugs found in the 8.5.7 bug hunt (fixed in 8.5.8)."""

from __future__ import annotations

import json
import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "app"))
from _helpers import BASE_CONFIG, make_app  # noqa: E402

import mute_controller  # noqa: E402
import rules  # noqa: E402
from run_stats import RunStats  # noqa: E402

KEY = "id:10565740"


def level(**extra):
    return {"name": "Bloodbath", "level_id": "10565740", "enabled": True, "mute_at_percent": 30.0,
            "selected_apps": ["spotify.exe"], **extra}


class AppCase(unittest.TestCase):
    def app(self, **cfg):
        # Its own data folder: runs and deaths other tests left in the shared one would count.
        env = patch.dict(os.environ, {"APPDATA": tempfile.mkdtemp()})
        env.start()
        self.addCleanup(env.stop)
        _web_ui, app, done = make_app(json.loads(json.dumps({**BASE_CONFIG, **cfg})))
        self.addCleanup(done)
        return app


class RuleTests(AppCase):
    RULE = {"id": "aaaaaaaaaaaa", "name": "Quiet", "enabled": True, "when": {"event": "died"}, "match": "all", "if": [],
            "do": [{"do": "missingaddon", "mode": "anc", "level": 5, "on": True}, {"do": "alert", "text": "hi"}], "else": []}

    def test_rules_tab_loads_with_a_removed_add_ons_action(self):
        app = self.app(rules=[self.RULE])
        got = app.get_rules()
        self.assertEqual([r["id"] for r in got["rules"]], ["aaaaaaaaaaaa"])
        self.assertIn("missingaddon", got["rules"][0]["code"])
        tried = app.test_rule(self.RULE)
        self.assertEqual(tried["branch"], "do")
        self.assertIn("needs an add-on", tried["steps"][0])

    def test_removed_add_ons_action_survives_the_code_view(self):
        back = rules.parse_rule(rules.rule_code(rules.clean_rule(self.RULE)))
        self.assertEqual(back["do"], self.RULE["do"])

    def test_unknown_action_typed_by_hand_is_still_an_error(self):
        with self.assertRaises(rules.RuleError):
            rules.parse_rule('rule "x"\nwhen died\ndo\n  alrt "hi"\nend')

    def test_curly_quotes_inside_a_text(self):
        for text in ("He said \u201cgo\u201d now", "\u201cgo\u201d", 'a "b" \u201ec\u201d', "ends \u201d"):
            rule = rules.clean_rule({**self.RULE, "do": [{"do": "alert", "text": text}]})
            self.assertEqual(rules.parse_rule(rules.rule_code(rule))["do"][0]["text"], text)

    def test_curly_quotes_around_a_text(self):
        for line in ("alert \u201cHi there\u201d", 'alert "Hi there\u201d', "alert \u201eHi there\u201c", 'alert \u201cHi there"'):
            self.assertEqual(rules.parse_rule(f"rule \u201cx\u201d\nwhen died\ndo\n  {line}\nend")["do"][0]["text"], "Hi there")

    def test_percent_reaches_0_runs_once_per_attempt_from_the_start(self):
        rule = {**self.RULE, "when": {"event": "percent_reaches", "value": 0}, "do": [{"do": "alert", "text": "go"}]}
        app = self.app(rules=[rule])
        fired = []
        app._rule_fire = lambda r, v, **k: fired.append(r["id"])
        for pct, now in ((0.0, 1.0), (5.0, 1.5), (9.0, 2.0)):
            app.runs.update("L", pct, now)
            app._rules_check_reached()
        self.assertEqual(len(fired), 1)
        app.runs.update("M", 40.0, 3.0, entered_level=True)   # a start position: 0% wasn't reached
        app._rules_check_reached()
        self.assertEqual(len(fired), 1)

    def test_attempts_rule_and_overlay_use_the_count_thats_shown(self):
        rule = {**self.RULE, "when": {"event": "attempts_reach", "value": 10}, "do": [{"do": "alert", "text": "go"}]}
        app = self.app(memory_read_stats=False, level_stats_source="screen", rules=[rule],
                       level_profiles={KEY: level(gd_attempts=5000, attempts=9, gd_best=40, best_percent=70.0)})
        app._activate_level_profile("Bloodbath (10565740)", KEY)
        events = []
        app._rules_event = lambda event, **k: events.append(event)
        app._rules_tick_attempts()
        app.cfg["level_profiles"] = {KEY: level(gd_attempts=5000, attempts=10, gd_best=40, best_percent=70.0)}
        app._rules_tick_attempts()
        self.assertEqual(events, ["attempts_reach"])
        self.assertEqual(app._overlay_attempts(), 10)
        self.assertEqual(app._overlay_best(), 70.0)

    def test_overlay_shows_a_rules_mute_percent(self):
        app = self.app()
        app._rule_threshold_override = 65.0
        self.assertEqual(app._get_obs_overlay_status()["threshold"], 65.0)


class LevelTests(AppCase):
    def test_adding_the_id_keeps_the_history(self):
        app = self.app(
            level_profiles={"bloodbath": {**level(level_id=None)}, "copy": {"name": "Copy", "startpos_parent": "bloodbath"}},
            goals=[{"id": "aaaaaaaaaaaa", "kind": "best", "level": "bloodbath", "target": 50, "name": "Bloodbath"}],
            practice_sections=[{"id": "b", "level": "bloodbath", "from": 10, "to": 20}],
            startpos_done={"bloodbath": [100.0]}, tracker_memory={"bloodbath": {"attempts": 7}})
        app.run_stats.add("bloodbath", "Bloodbath", 0, 45)
        app.run_stats.add(KEY, "Bloodbath", 0, 30)       # read with its ID already
        app.deaths.add("bloodbath", "Bloodbath", 45)
        app.deaths.add(KEY, "Bloodbath", 30)
        app.heart_store.add_sample(1.0, 90, "bloodbath", 10.0, True)
        told = []
        app._addons_event = lambda event, params: told.append((event, params))
        app.add_level("Bloodbath", "", "10565740")
        self.assertNotIn("bloodbath", app.cfg["level_profiles"])
        summary = app.run_stats.summary(KEY)
        self.assertEqual((summary["runs"], summary["best_from_0"]), (2, 45.0))
        self.assertEqual(app.deaths.summary(KEY)["total"], 2)
        self.assertEqual([lv["key"] for lv in app.run_stats.levels()], [KEY])
        self.assertEqual(app.cfg["goals"][0]["level"], KEY)
        self.assertEqual(app.cfg["practice_sections"][0]["level"], KEY)
        self.assertEqual(app.cfg["startpos_done"], {KEY: [100.0]})
        self.assertEqual(app.cfg["tracker_memory"], {KEY: {"attempts": 7}})
        self.assertEqual(app.cfg["level_profiles"]["copy"]["startpos_parent"], KEY)
        self.assertEqual(app.heart_store._conn().execute("SELECT level FROM samples").fetchall(), [(KEY,)])
        self.assertEqual(told, [("level_moved", {"from": "bloodbath", "to": KEY})])

    def test_run_stats_move_merges_and_is_saved(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "runs.json"
            clock = iter(range(1000, 2000))
            stats = RunStats(path, clock=lambda: next(clock))
            stats.add("a", "A", 0, 20)
            stats.add("b", "B", 0, 60)
            stats.add("a", "A", 40, 100, completed=True)
            stats.move("a", "b")
            stats.save()
            again = RunStats(path)
            self.assertEqual([r[:2] for r in again.runs_of("b")], [[0.0, 20.0], [0.0, 60.0], [40.0, 100.0]])
            self.assertEqual((again.completions("b"), again.best_from_0("b"), again.runs_of("a")), (1, 60.0, []))

    def test_deleting_the_level_being_played_can_be_undone(self):
        app = self.app(level_auto_add=True, level_profiles={KEY: level(attempts=12)})
        app._activate_level_profile("Bloodbath (10565740)", KEY)
        state = app.delete_level(KEY)
        app._activate_level_profile("Bloodbath (10565740)", KEY)   # still in it: read again
        self.assertNotIn(KEY, app.cfg["level_profiles"])
        app.undo_last(state["undo"]["id"])
        self.assertEqual(app.cfg["level_profiles"][KEY]["mute_at_percent"], 30.0)
        self.assertEqual(app.cfg["level_profiles"][KEY]["attempts"], 12)
        self.assertEqual(app.cfg["mute_at_percent"], 30.0)

    def test_undo_replaces_a_blank_copy_added_since(self):
        app = self.app(level_auto_add=True, level_profiles={KEY: level(attempts=12, gd_best=50)})
        app._activate_level_profile("Bloodbath (10565740)", KEY)
        state = app.delete_level(KEY)
        app._activate_level_profile("Other (2)", "id:2")
        app._activate_level_profile("Bloodbath (10565740)", KEY)   # played again: added again
        self.assertTrue(app.cfg["level_profiles"][KEY]["auto_added"])
        app.cfg["level_profiles"] = {**app.cfg["level_profiles"], KEY: {**app.cfg["level_profiles"][KEY], "attempts": 3, "gd_best": 61}}
        app.undo_last(state["undo"]["id"])
        back = app.cfg["level_profiles"][KEY]
        self.assertEqual((back["mute_at_percent"], back["attempts"], back["gd_best"]), (30.0, 15, 61))

    def test_clearing_a_levels_own_settings_while_playing_it(self):
        app = self.app(mute_at_percent=50.0, selected_apps=["discord.exe"], level_profiles={KEY: level()})
        app._activate_level_profile("Bloodbath (10565740)", KEY)
        self.assertEqual(app.cfg["mute_at_percent"], 30.0)
        app.set_level_threshold(KEY, "")
        self.assertEqual(app.cfg["mute_at_percent"], 50.0)
        app.set_level_apps(KEY, None)
        self.assertEqual(app.cfg["selected_apps"], ["discord.exe"])

    def test_add_level_drops_an_unmute_point_below_the_mute_percent(self):
        app = self.app(level_profiles={KEY: level(mute_until_percent=60.0)})
        state = app.add_level("Bloodbath", 80, "10565740")
        self.assertNotIn("mute_until_percent", app.cfg["level_profiles"][KEY])
        self.assertIn("unmute at 60%", state["message"] if "message" in state else app._footer_message)

    def test_setup_profile_used_during_a_level_stays_after_it(self):
        app = self.app(setup_profiles_enabled=True, mute_at_percent=50.0, selected_apps=["discord.exe"],
                       level_profiles={KEY: level()})
        app.save_setup_profile("Normal")
        app.cfg.update(mute_at_percent=70.0, selected_apps=["chrome.exe"])
        app.save_setup_profile("Loud")
        loud = app.cfg["setup_profile_active"]
        normal = next(p["id"] for p in app.cfg["setup_profiles"] if p["id"] != loud)
        app.use_setup_profile(normal)
        app._activate_level_profile("Bloodbath (10565740)", KEY)
        app.use_setup_profile(loud)
        self.assertEqual((app.cfg["mute_at_percent"], app.cfg["selected_apps"]), (30.0, ["spotify.exe"]))   # the level's own
        self.assertTrue(next(p for p in app.get_state()["setups"]["profiles"] if p["id"] == loud)["matches"])
        app._activate_level_profile("Other (2)", "id:2")
        self.assertEqual((app.cfg["mute_at_percent"], app.cfg["selected_apps"]), (70.0, ["chrome.exe"]))

    def test_goals_use_the_best_thats_shown(self):
        app = self.app(level_profiles={KEY: level(gd_best=60, best_percent=100.0)})
        got = app.add_goal({"kind": "best", "level": KEY, "target": 80})
        self.assertEqual([(g["value"], g["done"]) for g in got["goals"]], [(60.0, False)])

    def test_new_best_follows_the_games_best_while_its_read(self):
        app = self.app(level_profiles={KEY: level(gd_best=60, best_percent=100.0)})
        app.watcher.memory_status = ("ok", "")
        self.assertEqual(app._best_to_beat(KEY), 60.0)
        app.watcher.memory_status = ("off", "")   # the game's best is an old one now
        self.assertEqual(app._best_to_beat(KEY), 100.0)


class SettingTests(AppCase):
    F8 = {"vk": 119, "modifiers": [], "label": "F8"}

    def test_one_key_cant_be_two_hotkeys(self):
        app = self.app()
        app.set_watch_hotkey(dict(self.F8))
        app.set_deafen_hotkey(dict(self.F8))
        self.assertIsNone(app.cfg["deafen_hotkey"])
        app.set_mute_here_hotkey(dict(self.F8))
        self.assertIsNone(app.cfg["mute_here_hotkey"])
        app.clear_watch_hotkey()
        app.set_deafen_hotkey(dict(self.F8))
        self.assertEqual(app.cfg["deafen_hotkey"]["vk"], 119)
        app.set_watch_hotkey(dict(self.F8))
        self.assertIsNone(app.cfg["watch_toggle_hotkey"])

    def test_warnings_go_once_fixed(self):
        app = self.app(mute_at_percent=50.0)
        app.set_setting("mute_until_percent", 40)
        self.assertIn("Unmute again at", app._footer_message)
        app.set_setting("mute_until_percent", 80)
        self.assertNotIn("Unmute again at", app._footer_message)
        app.set_threshold(100)
        self.assertIn("Muting at 100%", app._footer_message)
        app.set_threshold(60)
        self.assertNotIn("Muting at 100%", app._footer_message)

    def test_turn_down_step_below_a_levels_own_percent_is_fine(self):
        app = self.app(level_overall_mute=False, level_label_enabled=True, mute_at_percent=50.0,
                       level_profiles={KEY: level(mute_at_percent=90.0)})
        app.set_mute_stages([{"at": 60, "volume": 40}])
        self.assertNotIn("won't do anything", app._footer_message)
        app.set_mute_stages([{"at": 95, "volume": 40}])
        self.assertIn("(90%)", app._footer_message)
        app.set_mute_stages([{"at": 60, "volume": 40}])
        self.assertNotIn("won't do anything", app._footer_message)


class Volume:
    def __init__(self, volume=1.0, muted=0):
        self.volume, self.muted = volume, muted

    def GetMute(self):
        return self.muted

    def SetMute(self, value, _ctx):
        self.muted = value

    def GetMasterVolume(self):
        return self.volume

    def SetMasterVolume(self, value, _ctx):
        self.volume = value


class FakeSession:
    def __init__(self, name, instance, volume):
        self.InstanceIdentifier = instance
        self.SimpleAudioVolume = volume
        self.Process = type("P", (), {"name": lambda _s: name, "pid": 1})()


class TurnedDownTests(unittest.TestCase):
    """An app turned down (not muted) whose sound session ends: Windows gives its next
    session the turned-down volume (Chrome's next video)."""

    def setUp(self):
        self.now = [FakeSession("chrome.exe", "video1", Volume(0.9))]
        p = patch.object(mute_controller.AudioUtilities, "GetAllSessions", lambda: list(self.now), create=True)
        q = patch.object(mute_controller.psutil, "pid_exists", lambda _pid: True)
        for x in (p, q):
            x.start()
            self.addCleanup(x.stop)
        self.ctl = mute_controller.AudioMuteController()

    def next_video(self):
        volume = Volume(self.now[0].SimpleAudioVolume.volume)
        self.now[:] = [FakeSession("chrome.exe", f"video{id(volume)}", volume)]
        return volume

    def test_new_session_during_the_run(self):
        self.ctl.apply(["chrome.exe"], True, 20)
        video = self.next_video()
        self.ctl.apply(["chrome.exe"], True, 20)
        self.assertEqual(video.volume, 0.2)
        self.ctl.apply([], False)
        self.assertEqual(video.volume, 0.9)

    def test_new_session_while_fading(self):
        for pct in (80, 60, 40):
            self.ctl.apply(["chrome.exe"], True, pct)
        video = self.next_video()
        self.ctl.apply(["chrome.exe"], True, 30)
        self.assertEqual(video.volume, 0.3)
        self.ctl.apply([], False)
        self.assertEqual(video.volume, 0.9)

    def test_new_session_after_the_run(self):
        self.ctl.apply(["chrome.exe"], True, 20)
        old = self.now[0].SimpleAudioVolume.volume
        self.now[:] = []
        self.ctl.apply([], False)
        self.now[:] = [FakeSession("chrome.exe", "later", Volume(old))]
        self.assertEqual(self.ctl.retry_pending_unmute(), ["chrome.exe"])
        self.assertEqual(self.now[0].SimpleAudioVolume.volume, 0.9)
        self.now[0].SimpleAudioVolume.volume = 0.2   # turned down by you now
        self.ctl.retry_pending_unmute()
        self.assertEqual(self.now[0].SimpleAudioVolume.volume, 0.2)

    def test_a_volume_you_picked_yourself_is_left_alone(self):
        self.ctl.apply(["chrome.exe"], True, 20)
        self.now.append(FakeSession("chrome.exe", "other", Volume(0.1)))
        self.ctl.apply(["chrome.exe"], True, 20)
        self.ctl.apply([], False)
        self.assertEqual([s.SimpleAudioVolume.volume for s in self.now], [0.9, 0.1])


if __name__ == "__main__":
    unittest.main()
