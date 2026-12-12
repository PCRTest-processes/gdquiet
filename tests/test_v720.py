"""7.2.0: runs by % range (Levels tab), more for Rules (triggers, OBS and Discord
actions, Try it), and Stream Deck / chat-bot links (OBS tab)."""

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
from urllib.request import Request, urlopen

APP_DIR = Path(__file__).resolve().parent.parent / "app"
sys.path.insert(0, str(APP_DIR))
import _isolation  # noqa: E402,F401

import config  # noqa: E402
import rules as R  # noqa: E402
from _helpers import fake, some  # noqa: E402
from obs_overlay import OverlayServer  # noqa: E402
from run_stats import RunStats  # noqa: E402
from test_bug_hunt import make_app  # noqa: E402
from test_rules import reading, settle  # noqa: E402

HOOK = "https://discord.com/api/webhooks/123456789012/abcdefghijklmnopqrstuvwxyz_ABC-123"


class RunStatsTests(unittest.TestCase):
    def setUp(self) -> None:
        self.dir = tempfile.TemporaryDirectory()
        self.day = ["2026-12-10"]
        self.stats = RunStats(Path(self.dir.name) / "runs.json", today=lambda: self.day[0])

    def tearDown(self) -> None:
        self.dir.cleanup()

    def test_best_runs_drop_the_ones_an_earlier_start_beats(self) -> None:
        for start, end in ((0, 67), (32, 100), (40, 90), (55, 100), (0, 12), (70, 85)):
            self.stats.add("k", "Bloodbath", start, end, completed=end == 100)
        s = some(self.stats.summary("k"))
        self.assertEqual([(r["from"], r["to"]) for r in s["best_runs"]], [(0, 67), (32, 100)])
        self.assertEqual(s["to_end"], [{"from": 32, "count": 1}, {"from": 55, "count": 1}])
        self.assertEqual(s["best_from_0"], 67)
        self.assertEqual(s["completions"], 2)
        self.assertEqual(self.stats.completions("k"), 2)

    def test_how_often_each_part_is_passed(self) -> None:
        for _ in range(6):
            self.stats.add("k", "L", 0, 47)          # die at 47: get past 0-45, not 45-50
        for _ in range(2):
            self.stats.add("k", "L", 0, 60)
        s = some(self.stats.summary("k"))
        part = next(p for p in s["sections"] if p["from"] == 45)
        self.assertEqual((part["tries"], part["passed"]), (8, 2))
        self.assertEqual(part["rate"], 0.25)
        self.assertEqual(s["hardest"]["from"], 45)
        early = s["sections"][0]
        self.assertEqual((early["tries"], early["rate"]), (8, 1.0))
        self.assertIsNone(s["sections"][-1]["rate"])      # nobody got there: no rate

    def test_start_positions_only_count_from_their_part_on(self) -> None:
        for _ in range(3):
            self.stats.add("k", "L", 42.0, 52.0)          # starts inside 40-45: not a try at 40-45
        s = some(self.stats.summary("k"))
        self.assertEqual(s["sections"][8]["tries"], 0)    # 40-45
        self.assertEqual(s["sections"][9]["tries"], 3)    # 45-50
        self.assertEqual(s["from_start"], 0)

    def test_days_keep_the_best_from_zero_and_the_runs(self) -> None:
        self.stats.add("k", "L", 0, 30)
        self.stats.add("k", "L", 50, 100, completed=True)
        self.day[0] = "2026-12-11"
        self.stats.add("k", "L", 0, 44)
        days = some(self.stats.summary("k"))["days"]
        self.assertEqual(days, [{"day": "2026-12-10", "best": 30, "runs": 2, "completions": 1},
                                {"day": "2026-12-11", "best": 44, "runs": 1, "completions": 0}])

    def test_saved_and_loaded_and_a_damaged_file_is_survived(self) -> None:
        self.stats.add("k", "L", 0, 30)
        self.stats.save()
        again = RunStats(Path(self.dir.name) / "runs.json")
        self.assertEqual(some(again.summary("k"))["runs"], 1)
        path = Path(self.dir.name) / "runs.json"
        path.write_text('{"levels": {"k": {"runs": [["x", 3], [5, 2], [1, 9]], "ends": {"a": 1, "40": -2}, '
                        '"top": {"0": "nan"}, "days": {"bad": 1}}, "j": 7}}', encoding="utf-8")
        loaded = RunStats(path)
        s = some(loaded.summary("k"))
        self.assertEqual(s["runs"], 1)             # only [1, 9] was a real run
        self.assertEqual(s["to_end"], [])
        path.write_text("not json", encoding="utf-8")
        self.assertEqual(RunStats(path).levels(), [])

    def test_a_line_for_chat(self) -> None:
        self.assertIn("no runs", self.stats.text("k", "Bloodbath"))
        self.stats.add("k", "L", 0, 67)
        self.stats.add("k", "L", 32, 100, completed=True)
        self.assertEqual(self.stats.text("k", "Bloodbath"),
                         "Bloodbath: best 67% from 0; runs 32-100; to the end 32-100 x1")


class AppRunsTests(unittest.TestCase):
    def setUp(self) -> None:
        cfg = dict(config.DEFAULT_CONFIG, level_profiles={
            "id:9": {"name": "Runs Test", "level_id": "9", "enabled": True, "mute_at_percent": 90.0,
                     "best_percent": 10.0}})
        _web_ui, self.app, self.done = make_app(cfg)
        self.app._active_level_key, self.app._active_level_name = "id:9", "Runs Test (9)"
        self.app.run_stats.reset("id:9")

    def tearDown(self) -> None:
        self.done()

    def play(self, values: list[float]) -> None:
        for p in values:
            self.app._on_screen_reading(reading(p))

    def test_playing_records_runs_from_zero_and_from_a_start_position(self) -> None:
        self.play([i * 0.5 for i in range(41)])    # 0-20%
        self.play([0.0, 0.0])                      # died at 20
        self.play([0.5, 1.0, 1.5])
        out = self.app.get_deaths("id:9")
        self.assertEqual(out["runs"]["runs"], 1)
        self.assertEqual(out["runs"]["best_runs"], [{"from": 0, "to": 20.0}])
        self.assertIn("id:9", [lv["key"] for lv in out["levels"]])
        json.dumps(out, allow_nan=False)
        self.assertIsNone(self.app.reset_runs("id:9")["runs"])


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


class DeckTests(unittest.TestCase):
    def setUp(self) -> None:
        cfg = dict(config.DEFAULT_CONFIG, level_profiles={
            "id:1": {"name": "Bloodbath", "level_id": "1", "enabled": True, "best_percent": 87.5, "attempts": 1204,
                     "difficulty": "extreme_demon"}})
        self.web_ui, self.app, self.done = make_app(cfg)
        self.app._active_level_key, self.app._active_level_name = "id:1", "Bloodbath (1)"
        self.app.obs_overlay_server.port = 0     # never the real 8765 (GD Quiet may be open)

    def tearDown(self) -> None:
        self.done()

    def call(self, key: str, *parts: str) -> tuple[int, Any]:
        status, body, kind = self.app._deck_request(key, list(parts))
        return status, (json.loads(body) if "json" in kind else body.decode("utf-8").strip())

    def token(self) -> str:
        return str(self.app.cfg["deck_token"])

    def test_off_until_turned_on_and_only_with_the_key(self) -> None:
        self.assertFalse(config.DEFAULT_CONFIG["deck_enabled"])
        self.assertEqual(self.call("", "pause")[0], 403)
        self.app.set_setting("deck_enabled", True)             # makes the key and starts the server
        self.assertTrue(self.app.obs_overlay_server.running)
        self.assertGreaterEqual(len(self.token()), 20)
        self.assertEqual(self.call("wrong", "pause")[0], 403)
        self.assertTrue(self.app.get_state()["deck"]["url"].endswith(f"/deck/{self.token()}/"))
        self.assertNotIn("deck_token", self.app.get_state(slim=True)["cfg"])
        self.app.set_deck_enabled(False)
        self.assertFalse(self.app.obs_overlay_server.running)

    def test_buttons(self) -> None:
        self.app.set_deck_enabled(True)
        key = self.token()
        self.assertEqual(self.call(key, "pause"), (200, {"ok": True, "message": "Watching paused"}))
        self.assertFalse(self.app.cfg["watch_enabled"])
        self.assertEqual(self.call(key, "mute")[0], 409)         # paused: nothing to mute
        self.assertEqual(self.call(key, "toggle")[1]["message"], "Watching resumed")
        self.assertEqual(self.call(key, "mute")[0], 200)
        self.assertTrue(self.app._rule_audio_override)
        self.app.cfg["mute_at_percent"] = 50.0
        self.assertEqual(self.call(key, "threshold", "up")[1]["message"], "Mute at 55%")
        self.assertEqual(self.call(key, "threshold", "500")[0], 409)
        self.assertEqual(self.call(key, "clip")[0], 409)          # clips are off
        self.assertEqual(self.call(key, "fly")[0], 404)
        self.app.save_rule({"name": "Hello", "when": {"event": "manual"}, "do": [{"do": "sound"}]})
        rid = self.app.cfg["rules"][0]["id"]
        with patch("app_rules.play_chime"):
            self.assertEqual(self.call(key, "rule", rid), (200, {"ok": True, "message": "Ran Hello"}))
        self.assertEqual(self.call(key, "rule", "000000000000")[0], 409)

    def test_text_for_chat_and_status(self) -> None:
        self.app.set_deck_enabled(True)
        key = self.token()
        self.assertEqual(self.call(key, "text", "best"), (200, "Best on Bloodbath: 87.5%"))
        self.assertEqual(self.call(key, "text", "attempts"), (200, "Bloodbath: 1,204 attempts"))
        self.assertEqual(self.call(key, "text", "level"), (200, "Playing Bloodbath (ID 1, Extreme Demon)"))
        self.assertTrue(self.call(key, "text", "session")[1].startswith("This session: 0 attempts, 0 deaths"))
        status = self.call(key, "status")[1]
        self.assertEqual(status["level.name"], "Bloodbath")
        self.assertNotIn("account.name", status)

    def test_over_http_with_the_overlay_off(self) -> None:
        self.app.set_deck_enabled(True)
        base = self.app._deck_base_url()
        with urlopen(base + "text/best", timeout=2) as response:
            self.assertEqual(response.read().decode("utf-8").strip(), "Best on Bloodbath: 87.5%")
            self.assertTrue(response.headers["Content-Type"].startswith("text/plain"))
        with self.assertRaises(HTTPError) as err:
            urlopen(self.app.obs_overlay_server.url, timeout=2)   # the overlay itself is off
        self.assertEqual(err.exception.code, 404)
        # A web page on another site can't press the buttons, even with the key.
        request = Request(base + "pause", headers={"Origin": "https://evil.example"})
        with self.assertRaises(HTTPError) as err:
            urlopen(request, timeout=2)
        self.assertEqual(err.exception.code, 403)
        self.assertTrue(self.app.cfg["watch_enabled"])
        # Turning the overlay on and off again leaves the links running.
        self.app.toggle_obs_overlay()
        self.assertTrue(self.app.get_state()["obs"]["running"])
        self.app.toggle_obs_overlay()
        self.assertFalse(self.app.get_state()["obs"]["running"])
        self.assertTrue(self.app.obs_overlay_server.running)

    def test_new_links_stop_the_old_ones(self) -> None:
        self.app.set_deck_enabled(True)
        old = self.token()
        self.app.new_deck_token()
        self.assertNotEqual(old, self.token())
        self.assertEqual(self.call(old, "pause")[0], 403)

    def test_the_server_on_its_own(self) -> None:
        answers: list[tuple[str, list[str]]] = []
        server = OverlayServer(get_status=lambda: {}, on_control=lambda _p: True, port=0, serve_overlay=lambda: False,
                               on_deck=lambda k, parts: answers.append((k, parts)) or (200, b"{}", "application/json"))
        url = server.start()
        try:
            with urlopen(Request(url + "deck/abc/threshold/up", method="POST", data=b""), timeout=2) as response:
                self.assertEqual(response.status, 200)
            with self.assertRaises(HTTPError):
                urlopen(Request(url + "api/control", method="POST", data=b'{"action":"watch","enabled":false}',
                                headers={"Content-Type": "application/json"}), timeout=2)
        finally:
            server.stop()
        self.assertEqual(answers, [("abc", ["threshold", "up"])])


if __name__ == "__main__":
    unittest.main()
