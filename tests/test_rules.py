"""Rules tab: the rule format, its text form ("code"), conditions, and the engine."""

from __future__ import annotations

import json
import sys
import tempfile
import time
import unittest
from pathlib import Path
from typing import Any
from unittest.mock import MagicMock, patch
from urllib.error import HTTPError
from urllib.request import Request

APP_DIR = Path(__file__).resolve().parent.parent / "app"
sys.path.insert(0, str(APP_DIR))
import _isolation  # noqa: E402,F401

from _helpers import fake, make_app  # noqa: E402

import config  # noqa: E402
import rules as R  # noqa: E402
from screen_reader import ScreenReading  # noqa: E402

CODE = '''rule "Demon focus"   # a note
when percent_reaches 50
if level.difficulty contains demon and heart.bpm > 120
do
  deafen
  alert "Locked in on {level.name} \\"go\\""
  wait 2
otherwise
  alert "Not a demon"
end
'''


def reading(pct: float | None, mute: bool = False) -> ScreenReading:
    return ScreenReading(percent=pct, raw_text="", should_mute=mute, is_playing=pct is not None,
                         status_text="", preview_image=None)


def settle(app: Any, until: Any, timeout: float = 2.0) -> None:
    """Rule actions run on their own threads: wait until `until()` is true."""
    end = time.monotonic() + timeout
    while time.monotonic() < end and not until():
        time.sleep(0.01)


class RuleTextTests(unittest.TestCase):
    def test_code_reads_and_writes_back_the_same_rule(self) -> None:
        rule = R.parse_rule(CODE)
        self.assertEqual(rule["when"], {"event": "percent_reaches", "value": 50.0})
        self.assertEqual(rule["if"][1], {"var": "heart.bpm", "op": ">", "value": 120.0})
        self.assertEqual(rule["do"][1]["text"], 'Locked in on {level.name} "go"')
        again = R.parse_rule(R.rule_code(rule))
        again["id"] = rule["id"]
        self.assertEqual(again, rule)

    def test_mistakes_say_which_line(self) -> None:
        for text, line in (("when died\ndo\n  fly", 3), ('when died\ndo\n  alert "open', 3), ("do\n sound", 1),
                           ("when died\nif level.name\ndo\nsound", 2), ("when died\ndo\n watching", 3),
                           ("when died\nif percent > 1 and percent < 9 or in_level == yes\ndo\nsound", 2)):
            with self.assertRaises(R.RuleError) as ctx:
                R.parse_rule(text)
            self.assertEqual(ctx.exception.line, line, text)

    def test_pasted_curly_quotes_and_capitals_work(self) -> None:
        rule = R.parse_rule("rule “My rule”\nWHEN Died\nif Level.Name == “Bloodbath”\nDO\n Alert “Yo”")
        self.assertEqual((rule["name"], rule["if"][0]["var"], rule["do"][0]["text"]), ("My rule", "level.name", "Yo"))
        self.assertEqual(R.fill_in("{Level.Name}!", {"level.name": "Bloodbath"}), "Bloodbath!")

    def test_invisible_direction_marks_are_removed(self) -> None:
        rule = R.clean_rule({"name": "‮evil", "when": {"event": "died"}, "do": [{"do": "sound"}]})
        self.assertEqual(rule["name"], "evil")

    def test_damaged_rules_are_left_out_on_load(self) -> None:
        data = dict(config.DEFAULT_CONFIG, rules=[{"x": 1}, "y", None,
                                                  {"when": {"event": "died"}, "do": [{"do": "sound"}]}])
        config.fix_setting_types(data)
        self.assertEqual([r["when"]["event"] for r in data["rules"]], ["died"])


class ConditionTests(unittest.TestCase):
    def test_numbers_text_and_yes_no(self) -> None:
        values = {"percent": 55.5, "level.name": "Bloodbath", "in_level": True, "level.id": "10565740", "fps": None}
        check = lambda var, op, value=None: R.condition_true({"var": var, "op": op, "value": value}, values)  # noqa: E731
        self.assertTrue(check("percent", ">", 50))
        self.assertFalse(check("fps", "<", 30))            # nothing to compare: false, not a crash
        self.assertTrue(check("level.name", "==", "bloodbath"))
        self.assertTrue(check("level.name", "startswith", "Blood"))
        self.assertTrue(check("in_level", "==", "yes"))
        self.assertTrue(check("level.id", "==", 10565740))
        self.assertTrue(check("fps", "isempty"))
        self.assertEqual(R.fill_in("{level.name} at {percent}% {nope}", values), "Bloodbath at 55.5% {nope}")


class EngineTests(unittest.TestCase):
    def setUp(self) -> None:
        cfg = dict(config.DEFAULT_CONFIG, level_profiles={
            "id:1": {"name": "Bloodbath", "level_id": "1", "enabled": True, "mute_at_percent": 90.0,
                     "difficulty": "extreme_demon", "best_percent": 40.0}})
        _web_ui, self.app, self.done = make_app(cfg)
        self.app._active_level_key, self.app._active_level_name = "id:1", "Bloodbath (1)"

    def tearDown(self) -> None:
        self.done()

    def add(self, **rule: Any) -> None:
        out = self.app.save_rule(rule)
        self.assertNotIn("error", out)

    def play(self, values: list[float]) -> None:
        for p in values:
            self.app._on_screen_reading(reading(p))

    def logged(self) -> list[str]:
        return [entry["rule"] for entry in self.app._rule_log]

    def test_quick_deaths_run_every_death_and_attempt_rule(self) -> None:
        self.add(name="death", when={"event": "died"}, do=[{"do": "sound"}])
        self.add(name="attempt", when={"event": "attempt_starts"}, do=[{"do": "sound"}])
        with patch("app_rules.play_chime"):
            self.play([i * 0.5 for i in range(20)])    # 0-9.5%
            self.play([0.0, 0.0, 0.5, 1.0, 1.5])        # died, retried
            self.play([0.0, 0.0, 0.5])                  # died again within a second
            settle(self.app, lambda: self.logged().count("death") == 2)
        self.assertEqual(self.logged().count("death"), 2)
        self.assertEqual(self.app._rule_session["deaths"], 2)

    def test_reaching_a_percent_mutes_for_that_attempt_only(self) -> None:
        self.add(name="reach", when={"event": "percent_reaches", "value": 30},
                 **{"if": [{"var": "level.difficulty", "op": "contains", "value": "demon"}]}, do=[{"do": "mute"}])
        self.play([i * 0.5 for i in range(80)])          # to 39.5%
        settle(self.app, lambda: self.app._rule_audio_override is True)
        self.play([39.5])
        self.assertTrue(self.app.current_want_mute)
        self.play([0.0, 0.0])                            # died: this attempt's mute ends
        self.assertIsNone(self.app._rule_audio_override)

    def test_a_mute_after_a_wait_isnt_carried_into_the_next_attempt(self) -> None:
        self.add(name="late", when={"event": "attempt_starts"}, do=[{"do": "wait", "value": 0.3}, {"do": "mute"}])
        self.play([0.0, 0.5, 1.0, 1.5, 2.0])
        self.play([0.0, 0.0])                            # died before the wait ended
        time.sleep(0.5)
        settle(self.app, lambda: any("skipped" in e["text"] for e in self.app._rule_log))
        self.assertTrue(any("skipped" in e["text"] for e in self.app._rule_log))

    def test_opening_a_level_can_mute(self) -> None:
        self.add(name="open", when={"event": "level_starts"}, do=[{"do": "mute"}])
        self.app._tell_clipper_level(True)
        settle(self.app, lambda: self.app._rule_audio_override is True)
        self.play([0.0, 0.5, 1.0])                       # the first attempt starts: still muted
        self.assertTrue(self.app._rule_audio_override)

    def test_unmute_all_and_the_off_switch_end_a_rule_mute(self) -> None:
        self.app._rule_audio_override = True
        self.app.force_restore_all()
        self.assertIsNone(self.app._rule_audio_override)
        self.app._rule_audio_override = True
        self.app.set_setting("rules_enabled", False)
        self.assertIsNone(self.app._rule_audio_override)

    def test_mute_at_reaches_the_watcher_for_this_attempt(self) -> None:
        self.app._rule_threshold_override = 20.0
        self.assertEqual(self.app._watcher_settings()["mute_at_percent"], 20.0)

    def test_two_rules_cant_start_each_other_forever(self) -> None:
        self.add(name="a", when={"event": "muted"}, do=[{"do": "unmute"}])
        self.add(name="b", when={"event": "unmuted"}, do=[{"do": "mute"}])
        rule = self.app.cfg["rules"][0]
        values = self.app._rule_values()
        self.assertTrue(self.app._rule_fire(rule, values))
        self.assertFalse(self.app._rule_fire(rule, values))    # again within a second: no

    def test_pause_music_only_takes_back_what_it_paused(self) -> None:
        # Spotify was already paused by GD Quiet's own muting: only Chrome is the rule's.
        self.app.cfg["selected_apps"] = ["spotify.exe", "chrome.exe"]
        media = self.app.media
        media.paused_apps = ["spotify.exe"]
        with patch.object(media, "pause", return_value=["spotify.exe", "chrome.exe"]):
            self.app._rule_action({"do": "pause_music", "app": ""}, {})
        self.assertEqual(self.app._rule_paused_apps, {"chrome.exe"})

    def test_rules_stay_out_of_the_polled_state_and_the_log(self) -> None:
        self.add(name="secret", when={"event": "died"}, do=[{"do": "alert", "text": "Hi {account.name}"}])
        self.assertNotIn("rules", self.app.get_state(slim=True)["cfg"])   # what the page polls
        rule = self.app.cfg["rules"][0]
        with self.assertLogs("gdquiet", level="INFO") as logs:
            self.app._rule_run(rule, rule["do"], {"account.name": "Someone"}, "do", self.app._rule_attempt)
        self.assertFalse(any("Someone" in line for line in logs.output))

    def test_memory_counts_only_while_memory_is_read(self) -> None:
        self.app.cfg.update(memory_reading_accepted=True, memory_read_percent=True)
        fake(self.app.watcher).memory_status = ("error", "not found")   # (the watcher is a stand-in)
        self.assertFalse(self.app._rule_values()["memory.on"])
        fake(self.app.watcher).memory_status = ("ok", "")
        self.assertTrue(self.app._rule_values()["memory.on"])

    def test_ping_heart_and_status_variables(self) -> None:
        self.app.perf.pings.append((time.time(), 42.0))
        self.assertIsNone(self.app._rule_values()["ping"])        # ping measuring is off: no stale number
        self.app.cfg["perf_ping_enabled"] = True
        values = self.app._rule_values()
        self.assertEqual(values["ping"], 42.0)
        for name in ("heart.status", "heart.level_avg", "game.open", "sync.status", "tracker.connected",
                     "obs.connected", "obs.recording", "pulsoid.connected", "update.available", "app.version"):
            self.assertIn(name, values)
            self.assertIn(name, R.VARIABLES)
        self.assertFalse(values["update.available"])
        rule = R.parse_rule("when died\nif ping > 100 and sync.status == error\ndo\n  alert \"Lag {ping}ms\"")
        self.assertEqual(R.fill_in(rule["do"][0]["text"], values), "Lag 42ms")

    def test_the_page_calls(self) -> None:
        out = self.app.save_rule({"name": "x", "when": {"event": "died"}, "do": []})
        self.assertIn("error", out)
        out = self.app.parse_rule_code("when died\ndo\n  fly")
        self.assertEqual(out["line"], 3)
        self.add(name="x", when={"event": "died"}, do=[{"do": "sound"}])
        rid = self.app.cfg["rules"][0]["id"]
        self.assertFalse(self.app.set_rule_enabled(rid, False)["rules"][0]["enabled"])
        self.assertEqual(self.app.delete_rule(rid)["rules"], [])
        json.dumps(self.app.get_rules(), allow_nan=False)


class TrackerTabTests(unittest.TestCase):
    def load(self, saved: dict[str, Any] | None) -> dict[str, Any]:
        path = Path(tempfile.mkdtemp()) / "config.json"
        if saved is not None:
            path.write_text(json.dumps(saved), encoding="utf-8")
        with patch.object(config, "config_path", return_value=path):
            return config.load_config()

    def test_hidden_until_turned_on_but_not_for_someone_using_it(self) -> None:
        self.assertIn("tracker", self.load(None)["hidden_tabs"])
        self.assertEqual(self.load({"hidden_tabs": ["heart"]})["hidden_tabs"], ["heart", "tracker"])
        self.assertEqual(self.load({"hidden_tabs": [], "tracker_sheet_id": "abc"})["hidden_tabs"], [])
        shown_again = self.load({"hidden_tabs": []})
        shown_again["hidden_tabs"] = []
        self.assertEqual(self.load(shown_again)["hidden_tabs"], [])   # only once

    def test_new_best_sound_starts_off_and_is_switched_off_once(self) -> None:
        self.assertFalse(self.load(None)["alert_new_best_sound"])
        self.assertFalse(self.load({"alert_new_best_sound": True})["alert_new_best_sound"])
        turned_on = self.load({"alert_new_best_sound": True})
        turned_on["alert_new_best_sound"] = True
        self.assertTrue(self.load(turned_on)["alert_new_best_sound"])   # only once


ROOT = Path(__file__).resolve().parent.parent


UI = ROOT / "app" / "ui"


HOOK = "https://discord.com/api/webhooks/123456789012/abcdefghijklmnopqrstuvwxyz_ABC-123"


class RuleTryInListTests(unittest.TestCase):
    def test_each_rule_has_try_it(self) -> None:
        js = (UI / "app-rules.js").read_text(encoding="utf-8")
        self.assertIn('rlSmallBtn("Try it"', js)
        self.assertIn("function rlTryShow(box, res)", js)

    def test_a_saved_rule_can_be_tried_as_it_is(self) -> None:
        w, app, done = make_app(dict(config.DEFAULT_CONFIG))
        self.addCleanup(done)
        saved = app.save_rule({"name": "Hi", "when": {"event": "died"}, "if": [], "do": [{"do": "alert", "text": "x"}]})
        rule = saved["rules"][0]   # (as the list has it: with its summary and code)
        res = app.test_rule(rule)
        self.assertNotIn("error", res)
        self.assertEqual(res["branch"], "do")


class NewTriggerTests(unittest.TestCase):
    def setUp(self) -> None:
        cfg = dict(config.DEFAULT_CONFIG, level_profiles={
            "id:1": {"name": "Bloodbath", "level_id": "1", "enabled": True, "mute_at_percent": 90.0,
                     "difficulty": "extreme_demon", "best_percent": 40.0, "attempts": 998}})
        _web_ui, self.app, self.done = make_app(cfg)
        self.app._active_level_key, self.app._active_level_name = "id:1", "Bloodbath (1)"

    def tearDown(self) -> None:
        self.done()

    def add(self, **rule: Any) -> None:
        out = self.app.save_rule(rule)
        self.assertNotIn("error", out)

    def logged(self) -> list[str]:
        return [entry["rule"] for entry in self.app._rule_log]

    def test_numbers_are_kept_in_range_and_read_back(self) -> None:
        rule = R.clean_rule({"when": {"event": "every_minutes", "value": 0}, "do": [{"do": "sound"}]})
        self.assertEqual(rule["when"]["value"], 1.0)        # never every 0 minutes
        rule = R.clean_rule({"when": {"event": "attempts_reach", "value": 50000}, "do": [{"do": "sound"}]})
        self.assertEqual(rule["when"]["value"], 50000.0)
        for code in ('when manual\ndo\n  obs_scene "Starting soon"', 'when heart_below 80\ndo\n  obs_source "Cam" on',
                     'when ping_above 150\ndo\n  discord_post "lag {ping}"'):
            parsed = R.parse_rule(code)
            self.assertEqual(R.parse_rule(R.rule_code(parsed))["do"], parsed["do"])
        with self.assertRaises(R.RuleError):
            R.parse_rule('when died\ndo\n  obs_source "Cam"')    # needs on or off
        with self.assertRaises(R.RuleError):
            R.clean_rule({"when": {"event": "died"}, "do": [{"do": "discord_post", "text": ""}]})

    def test_deaths_without_a_best_fire_every_n_and_a_best_starts_over(self) -> None:
        self.add(name="break", when={"event": "deaths_without_best", "value": 2}, do=[{"do": "sound"}])
        with patch("app_rules.play_chime"):
            for _ in range(4):
                self.app._rules_on_runs([{"type": "run_end", "level": "id:1", "full": True, "peak": 20.0}], False)
            settle(self.app, lambda: self.logged().count("break") == 2)
            self.assertEqual(self.logged().count("break"), 2)
            self.app._rules_on_runs([{"type": "run_end", "level": "id:1", "full": True, "peak": 50.0,
                                      "new_best": True}], False)
            self.assertEqual(self.app._rule_values()["level.deaths_since_best"], 0)
            # Practice and start-position deaths don't count.
            self.app._rules_on_runs([{"type": "run_end", "level": "id:1", "full": False, "peak": 60.0}], False)
            self.assertEqual(self.app._rule_streak["id:1"], 0)

    def test_attempts_reaching_a_number(self) -> None:
        self.add(name="k", when={"event": "attempts_reach", "value": 1000}, do=[{"do": "sound"}])
        with patch("app_rules.play_chime"):
            self.app._rules_tick_attempts()                        # first look: 998
            self.app.cfg["level_profiles"]["id:1"]["attempts"] = 1001
            self.app._rules_tick_attempts()
            settle(self.app, lambda: "k" in self.logged())
            self.app._rules_tick_attempts()                        # no new attempts: not again
        self.assertEqual(self.logged().count("k"), 1)

    def test_every_few_minutes(self) -> None:
        self.add(name="tick", when={"event": "every_minutes", "value": 10}, do=[{"do": "sound"}])
        with patch("app_rules.play_chime"):
            self.app._rules_tick_every(1000.0)
            self.app._rules_tick_every(1000.0 + 9 * 60)
            self.assertNotIn("tick", self.logged())
            self.app._rules_tick_every(1000.0 + 10 * 60)
            settle(self.app, lambda: "tick" in self.logged())
        self.assertEqual(self.logged().count("tick"), 1)

    def test_heart_rate_dropping_and_ping_rising(self) -> None:
        self.add(name="calm", when={"event": "heart_below", "value": 90}, do=[{"do": "sound"}])
        self.add(name="lag", when={"event": "ping_above", "value": 100}, do=[{"do": "sound"}])
        self.app.cfg["perf_ping_enabled"] = True
        heart = MagicMock()
        with patch.object(self.app, "heart", heart), patch("app_rules.play_chime"):
            heart.live_bpm = None
            self.app._rules_tick(1.0)       # no reading
            heart.live_bpm = 80
            self.app._rules_tick(2.0)       # coming back low isn't "dropping"
            heart.live_bpm = 120
            self.app._rules_tick(3.0)
            heart.live_bpm = 85
            self.app._rules_tick(4.0)       # dropped below 90
            self.app.perf.pings.append((time.time(), 40.0))
            self.app._rules_tick(5.0)
            self.app.perf.pings.append((time.time() + 1, 180.0))
            self.app._rules_tick(6.0)
            settle(self.app, lambda: "calm" in self.logged() and "lag" in self.logged())
        self.assertEqual(self.logged().count("calm"), 1)
        self.assertEqual(self.logged().count("lag"), 1)

    def test_by_hand_rules_never_start_on_their_own(self) -> None:
        self.add(name="hand", when={"event": "manual"}, do=[{"do": "mute"}])
        for event in R.TRIGGERS:
            self.app._rules_event(event)
        self.assertIsNone(self.app._rule_audio_override)
        self.app.run_rule_now(self.app.cfg["rules"][0]["id"])
        settle(self.app, lambda: self.app._rule_audio_override is True)
        self.assertTrue(self.app._rule_audio_override)


class TryItTests(unittest.TestCase):
    def setUp(self) -> None:
        cfg = dict(config.DEFAULT_CONFIG, level_profiles={
            "id:1": {"name": "Bloodbath", "level_id": "1", "enabled": True, "difficulty": "extreme_demon"}})
        _web_ui, self.app, self.done = make_app(cfg)
        self.app._active_level_key, self.app._active_level_name = "id:1", "Bloodbath (1)"

    def tearDown(self) -> None:
        self.done()

    def test_try_it_shows_the_plan_and_does_nothing(self) -> None:
        rule = {"name": "x", "when": {"event": "percent_reaches", "value": 50},
                "if": [{"var": "level.difficulty", "op": "contains", "value": "demon"}],
                "do": [{"do": "mute"}, {"do": "discord_post", "text": "{level.name} at {event.percent}%"},
                       {"do": "obs_source", "source": "Cam", "on": False}],
                "else": [{"do": "alert", "text": "no"}]}
        with patch.object(self.app.obs_clipper, "command") as obs, patch("urllib.request.urlopen") as net:
            out = self.app.test_rule(rule)
        obs.assert_not_called()
        net.assert_not_called()
        self.assertIsNone(self.app._rule_audio_override)
        self.assertEqual(out["branch"], "do")
        self.assertTrue(out["conditions"][0]["true"])
        self.assertEqual(out["conditions"][0]["now"], "extreme_demon")
        self.assertIn('"Bloodbath at 50%"', out["steps"][1])
        self.assertIn("Cam", out["steps"][2])
        self.assertIn("off", out["steps"][2])
        self.assertIn("error", self.app.test_rule({"when": {"event": "died"}, "do": []}))


class DiscordPostTests(unittest.TestCase):
    def setUp(self) -> None:
        _web_ui, self.app, self.done = make_app(dict(config.DEFAULT_CONFIG))

    def tearDown(self) -> None:
        self.done()

    def test_the_webhook_link_is_checked_and_kept_encrypted(self) -> None:
        self.assertIn("error", self.app.set_rules_webhook("https://example.com/api/webhooks/1/abc"))
        self.assertIn("No Discord webhook", self.app._post_discord("hi").replace("no Discord", "No Discord"))
        with patch("auth._dpapi", side_effect=lambda data, protect: data[::-1]):
            out = self.app.set_rules_webhook(HOOK)
            self.assertTrue(out["webhook_set"])
            self.assertNotIn(HOOK, json.dumps(self.app.cfg))
            self.assertNotIn("rules_webhook_enc", self.app.get_state(slim=True)["cfg"])
            self.app.set_setting("rules_webhook_enc", "x")          # the page can't set it directly
            self.assertTrue(self.app.get_rules()["webhook_set"])

            sent: list[Request] = []
            response = MagicMock()
            response.__enter__.return_value.read.return_value = b""
            with patch("app_rules.urllib.request.urlopen", side_effect=lambda req, timeout: sent.append(req) or response):
                self.assertEqual(self.app._post_discord("@everyone new best"), "posted in Discord")
                self.assertIn("skipped", self.app._post_discord("again"))    # one every few seconds
            body = json.loads(fake(sent[0].data))
            self.assertEqual(body["allowed_mentions"], {"parse": []})
            self.assertEqual(sent[0].full_url, HOOK)
            self.app._rule_post_at = -1e9
            with patch("app_rules.urllib.request.urlopen",
                       side_effect=HTTPError(HOOK, 404, "gone", {}, None)):   # type: ignore[arg-type]
                self.assertIn("doesn't work", self.app._post_discord("x"))
            self.assertEqual(self.app.set_rules_webhook("")["webhook_set"], False)


class ObsCommandTests(unittest.TestCase):
    def test_scene_and_source(self) -> None:
        from obs_clips import ObsClipper, ObsError

        calls: list[tuple[str, Any]] = []

        class FakeObs:
            def __enter__(self) -> "FakeObs":
                return self

            def __exit__(self, *_a: Any) -> None:
                pass

            def request(self, kind: str, data: Any = None) -> dict[str, Any]:
                calls.append((kind, data))
                if kind == "GetCurrentProgramScene":
                    return {"currentProgramSceneName": "Gameplay"}
                if kind == "GetSceneItemId":
                    if data["sourceName"] != "Cam":
                        raise ObsError("No source")
                    return {"sceneItemId": 7}
                return {}

        clipper = ObsClipper(lambda: (4455, ""))
        with patch.object(clipper, "_open", return_value=FakeObs()):
            self.assertEqual(clipper.command("scene", "BRB"), "OBS scene: BRB")
            self.assertEqual(clipper.command("source", "Cam", False), "OBS: hid Cam")
            self.assertIn("no source named Nope", clipper.command("source", "Nope", True))
        self.assertIn(("SetSceneItemEnabled", {"sceneName": "Gameplay", "sceneItemId": 7, "sceneItemEnabled": False}), calls)
        with patch.object(clipper, "_open", side_effect=ObsError("OBS isn't open.")):
            self.assertEqual(clipper.command("scene", "BRB"), "OBS: OBS isn't open.")


if __name__ == "__main__":
    unittest.main()
