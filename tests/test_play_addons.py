"""Stream text, Warm-up, Performance mode, What to play next and Friend race (addons/<id>).
Power plans and the online helper are stand-ins: no real plan is changed, nothing is sent."""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
import tempfile
import time
import unittest
import urllib.error
from io import BytesIO
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parent.parent
IDS = ("streamtext", "warmup", "performance", "nextlevel", "race")
TRIED = ("warmup", "performance", "nextlevel")                   # (tried in the real game: not beta any more)
FOLDERS = [ROOT / "addons" / i for i in IDS]
sys.path.insert(0, str(ROOT / "app"))
for folder in FOLDERS:
    sys.path.insert(0, str(folder / "app"))
sys.path.insert(0, str(Path(__file__).resolve().parent))

import _isolation  # noqa: E402,F401
from _helpers import make_app  # noqa: E402

import addons  # noqa: E402
import memory_reader  # noqa: E402
import nxt_pick  # noqa: E402
import prf_power  # noqa: E402
import rce_race  # noqa: E402
import stx_files  # noqa: E402
import wrm_routine  # noqa: E402

BB = "id:10565740"


class PlayApp(unittest.TestCase):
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
        self.parts["race"].worker.put = lambda job: job()
        self.api = self.web_ui.WebApi(self.app)
        self.alerts: list[str] = []
        patcher = patch.object(self.app, "_raise_alert", side_effect=self.alerts.append)
        patcher.start()
        self.addCleanup(patcher.stop)

    def on(self, **settings) -> None:
        with self.app.cfg_lock:
            self.app.cfg.update(settings)

    def levels(self, **profiles) -> None:
        self.on(level_profiles={k.replace("_", ":", 1): v for k, v in profiles.items()})

    def run_at(self, start: float, end: float, at: float, key: str = BB) -> None:
        with patch.object(self.app.run_stats, "_clock", return_value=at):
            self.app.run_stats.add(key, "Bloodbath", start, end, completed=end >= 100)


class AllTests(PlayApp):
    def test_each_is_an_add_on_with_a_translated_page_and_beta_until_tried(self) -> None:
        self.assertEqual(sorted(self.parts), sorted(IDS))
        sys.path.insert(0, str(ROOT / "scripts"))
        import i18n_strings as I

        for key in ("stx_on", "prf_on"):
            self.assertIs(self.app.cfg[key], False)
        for folder in FOLDERS:
            meta = json.loads((folder / "addon.json").read_text(encoding="utf-8"))
            self.assertIs(meta.get("beta") is True, folder.name not in TRIED, folder.name)
            self.assertIsInstance(self.api.addon_call(folder.name, "state", []), dict)
            h = I.html_strings(folder / "ui" / "view.html")
            for code in ("es", "pt"):
                table = {**I.load_table(code), **json.loads((folder / "ui" / "i18n" / f"{code}.json").read_text(encoding="utf-8"))}
                self.assertEqual(sorted(w for w in h["text"] | h["attr"] | h["rich"] if w not in table), [], f"{folder.name} {code}")


class StreamTextTests(PlayApp):
    def read(self, name: str) -> str:
        return (stx_files.folder() / f"{name}.txt").read_text(encoding="utf-8")

    def test_files_follow_the_run_and_empty_when_off(self) -> None:
        part = self.parts["streamtext"]
        part.tick()
        self.assertFalse(stx_files.folder().exists())                       # (never turned on: no files)
        values = {"level.name": "Bloodbath", "level.best": 54.37, "level.attempts": 4128}
        with patch.object(self.app, "_rule_values", return_value=values), patch.object(self.app, "get_live", return_value={"percent": 61.99}):
            self.on(stx_on=True)
            part.tick()
            deadline = time.monotonic() + 5
            while part.written.get("line") is None and time.monotonic() < deadline:
                time.sleep(0.02)
            self.assertEqual([self.read(n) for n in stx_files.NAMES],
                             ["Bloodbath", "54%", "4,128", "61%", "Bloodbath | Best 54% | 4,128 attempts"])
            self.on(stx_on=False)
            part._thread.join(5)
        self.assertEqual({self.read(n) for n in stx_files.NAMES}, {""})

    def test_the_line_only_fills_in_its_own_words(self) -> None:
        self.assertEqual(stx_files.fill("{level} {level.__class__} {x} {", {"level": "BB"}), "BB {level.__class__} {x} {")
        self.assertEqual((stx_files.show_percent(99.99, False), stx_files.show_percent(54.3, True), stx_files.show_percent(None, True)),
                         ("99%", "54.30%", ""))

    def test_a_file_in_use_is_tried_again(self) -> None:
        part = self.parts["streamtext"]
        with patch.object(Path, "replace", side_effect=PermissionError()):
            part.write({"level": "BB"})
        self.assertNotIn("level", part.written)
        part.write({"level": "BB"})
        self.assertEqual(self.read("level"), "BB")

    def test_old_numbers_from_a_crash_are_emptied(self) -> None:
        stx_files.folder().mkdir(parents=True)
        (stx_files.folder() / "level.txt").write_text("Bloodbath", encoding="utf-8")
        self.parts["streamtext"].tick()
        self.assertEqual(self.read("level"), "")


class WarmupTests(PlayApp):
    def test_ticked_off_from_runs(self) -> None:
        w, now = self.parts["warmup"], time.time()
        self.app._active_level_key = BB
        self.api.addon_call("warmup", "warmup_add", [BB, "62", "78", "2"])
        self.api.addon_call("warmup", "warmup_add", [BB, "80", "100", "1"])
        self.run_at(62, 90, now - 9 * 3600)                                 # (another sitting)
        self.run_at(62.5, 78, now - 300)
        self.run_at(0, 77, now - 200)                                       # (not to its end)
        self.assertEqual([s["passed"] for s in w.progress(BB)], [1, 0])
        self.app._addons_event("level_starts", {})
        self.run_at(0, 79, now - 100)
        self.app._addons_event("died", {})
        self.assertEqual(self.alerts, ["Warm-up: 1 of 2 done. Next: 80-100%, 1 more"])
        self.app._addons_event("died", {})                                  # (nothing new: not said again)
        self.run_at(80, 100, now - 50)
        self.app._addons_event("level_complete", {})
        self.assertEqual(self.alerts[1:], ["Warm-up done: you're ready for real attempts!"])
        d = self.api.addon_call("warmup", "warmup_reset", [BB])
        self.assertEqual([s["passed"] for s in d["steps"]], [0, 0])
        self.assertEqual(wrm_routine.Warmup(self.app).steps, w.steps)       # (kept for next time)
        self.api.addon_call("warmup", "warmup_remove", [BB, 0])
        self.assertEqual([s["from"] for s in w.steps[BB]], [80.0])

    def test_bad_parts_are_refused(self) -> None:
        for a, b, n in (("x", 5, 1), (50, 50, 1), (60, 40, 1), (0, 101, 1), (0, 50, 0), ("nan", 50, 1), (0, 50, 999), (None, 1, 1)):
            self.assertTrue(self.api.addon_call("warmup", "warmup_add", [BB, a, b, n])["message"], (a, b, n))
        self.assertEqual(self.parts["warmup"].steps, {})

    def test_suggested_from_the_weak_parts(self) -> None:
        self.assertTrue(self.api.addon_call("warmup", "warmup_suggest", [BB])["message"])
        for i in range(6):
            self.run_at(0, 42 if i else 100, time.time() - 100 + i)
        steps = self.api.addon_call("warmup", "warmup_suggest", [BB])["steps"]
        self.assertEqual([(s["from"], s["to"], s["times"]) for s in steps], [(40.0, 45.0, 3)])


class FakePlans:
    def __init__(self) -> None:
        self.now, self.refuse, self.sets = prf_power.BALANCED, False, []
        self.ids = [prf_power.BALANCED, prf_power.HIGH]

    def active(self) -> str:
        return self.now

    def set(self, guid: str) -> bool:
        if self.refuse or guid not in self.ids:
            return False
        self.now = guid
        self.sets.append(guid)
        return True

    def list(self) -> list[dict[str, str]]:
        return [{"id": i, "name": i[:4]} for i in self.ids]


class PerformanceTests(PlayApp):
    def setUp(self) -> None:
        super().setUp()
        self.part = self.parts["performance"]
        self.plans = self.part.plans = FakePlans()
        self.pid: int | None = 1
        for p in (patch.object(memory_reader, "find_game_pid", side_effect=lambda *_a, **_k: self.pid),
                  patch.object(prf_power, "on_battery", side_effect=lambda: self.battery)):
            p.start()
            self.addCleanup(p.stop)
        self.battery = False

    def test_while_the_game_is_open(self) -> None:
        self.part.tick()
        self.assertEqual(self.plans.sets, [])                               # (off)
        self.on(prf_on=True)
        self.part.tick()
        self.part.tick()
        self.assertEqual(self.plans.sets, [prf_power.HIGH])
        self.battery = True
        self.part.tick()
        self.assertEqual(self.plans.now, prf_power.BALANCED)
        self.battery = False
        self.part.tick()
        self.pid = None
        self.part.tick()
        self.assertEqual(self.plans.now, prf_power.BALANCED)
        self.assertFalse(self.part.path.exists())

    def test_put_back_after_a_crash_and_on_close(self) -> None:
        self.on(prf_on=True)
        self.part.tick()                                                    # (and then GD Quiet is gone)
        again = prf_power.Performance(self.app, self.plans)
        self.pid = None
        self.on(prf_on=False)
        again.tick()
        self.assertEqual(self.plans.now, prf_power.BALANCED)
        self.pid = 1
        self.on(prf_on=True)
        again.tick()
        self.assertEqual(self.plans.now, prf_power.HIGH)
        again.close()
        again.tick()                                                        # (a late tick changes nothing)
        self.assertEqual(self.plans.now, prf_power.BALANCED)

    def test_your_own_change_wins(self) -> None:
        self.on(prf_on=True)
        self.part.tick()
        self.plans.now = "a1841308-3541-4fab-bc81-f71556f20b4a"
        self.part.tick()
        self.part.tick()
        self.part.close()
        self.assertEqual(self.plans.now, "a1841308-3541-4fab-bc81-f71556f20b4a")

    def test_never_without_a_way_back(self) -> None:
        self.on(prf_on=True)
        with patch.object(prf_power, "save_json"):                          # (the disk is full)
            self.part.tick()
        self.assertEqual(self.plans.sets, [])
        self.plans.ids = [prf_power.BALANCED]                               # (a laptop with one plan)
        self.part.tick()
        self.assertIn("isn't on this PC", self.part.message)
        self.assertFalse(self.part.path.exists())

    def test_a_restore_windows_refuses_is_tried_again(self) -> None:
        self.on(prf_on=True)
        self.part.tick()
        self.pid, self.plans.refuse = None, True
        self.part.tick()
        self.assertTrue(self.part.path.exists())
        self.plans.refuse = False
        self.part.tick()
        self.assertEqual(self.plans.now, prf_power.BALANCED)

    def test_reads_windows_real_plans(self) -> None:
        plans = prf_power.Plans()                                           # (only read, never set)
        ids = [p["id"] for p in plans.list()]
        self.assertTrue(ids)
        self.assertIn(plans.active(), ids)
        self.assertTrue(all(p["name"] for p in plans.list()))


def lv(key: str, best: float = 0, difficulty: str = "", days: float = 0, **more) -> dict:
    return {"key": key, "name": more.pop("name", key), "best": best, "difficulty": difficulty, "difficulty_name": difficulty,
            "last_played": time.time() - days * 86400 if days else 0, "level_id": "", **more}


class NextLevelTests(PlayApp):
    def test_the_three_groups(self) -> None:
        rows = [lv("done", 100, "insane"), lv("near", 91, "easy_demon", 20), lv("far", 12, "medium_demon", 40), lv("copy", 80, name="near startpos"),
                lv("easy", 5, "easy", 30), lv("fresh", 3, "easy", 1), lv("extreme", 0, "extreme_demon"), lv("hidden", 99)]
        got = nxt_pick.picks(rows, {"hidden"}, time.time())
        self.assertEqual({k: [r["key"] for r in v] for k, v in got.items()},
                         {"close": ["near"], "step": ["far", "extreme"], "ago": ["easy"]})
        self.assertEqual(nxt_pick.picks(rows, {"hidden"}, time.time(), current="near")["close"], [])
        self.assertEqual(nxt_pick.picks([lv("a", 0, "hard")], set(), time.time())["step"], [])   # (nothing beaten yet: no step to tell)

    def test_hiding_copying_and_surprise(self) -> None:
        self.levels(id_1={"name": "Stereo Madness", "level_id": "1", "gd_best": 80})
        self.assertEqual([r["key"] for r in self.api.addon_call("nextlevel", "state", [])["picks"]["close"]], ["id:1"])
        with patch.object(self.app, "copy_text", return_value=True) as copy:
            self.api.addon_call("nextlevel", "next_copy", ["id:1"])
        copy.assert_called_once_with("1")
        self.assertIn("Stereo Madness", self.api.addon_call("nextlevel", "next_random", [])["message"])
        d = self.api.addon_call("nextlevel", "next_hide", ["id:1"])
        self.assertEqual((d["picks"]["close"], d["hidden"]), ([], 1))
        self.assertEqual(self.api.addon_call("nextlevel", "next_random", [])["message"], "No unbeaten levels to pick from.")
        self.assertEqual(len(self.api.addon_call("nextlevel", "next_show_all", [])["picks"]["close"]), 1)


class RaceTests(PlayApp):
    def setUp(self) -> None:
        super().setUp()
        self.race = self.parts["race"]
        self.levels(**{"id_10565740": {"name": "Bloodbath", "level_id": "10565740"}})
        self.sent: list[tuple[str, dict, dict]] = []
        self.skew = 5000.0                                                   # (this PC's clock is ahead of the helper's)
        self.joined = time.time() - self.skew - 1000
        self.me, self.bob = self.member("me", True), self.member("bob", False)
        for p in (patch.object(self.app.auth, "user_id", return_value="u1"), patch.object(self.app.auth, "access_token", return_value="tok"),
                  patch.object(rce_race.online_api, "allowed", return_value=True),
                  patch.object(rce_race.online_api, "post_json", side_effect=self.answer)):
            p.start()
            self.addCleanup(p.stop)

    def member(self, ref: str, you: bool) -> dict:
        return {"ref": ref, "name": ref.title(), "you": you, "joined_at": self.joined, "best": 0, "attempts": 0, "finished_at": None}

    def answer(self, url, body, _ua, _timeout, headers):
        self.sent.append((url.rsplit("/v1/races", 1)[1], body, headers))
        for p in body.get("progress") or []:
            self.me.update(best=p["best"], attempts=p["attempts"])
        return {"now": time.time() - self.skew, "races": [{"code": "ABCDEFGH", "level": "Bloodbath", "level_id": "10565740",
                                                           "ends_at": self.joined + 86400, "members": [dict(self.me), dict(self.bob)]}]}

    def test_start_play_and_be_passed(self) -> None:
        d = self.api.addon_call("race", "race_start", [BB, 24])
        self.assertEqual(self.sent[0], ("", {"level": "Bloodbath", "level_id": "10565740", "hours": 24}, {"Authorization": "Bearer tok"}))
        d = self.race._show()
        self.assertEqual((d["races"][0]["code"], d["races"][0]["saved"], d["busy"]), ("ABCDEFGH", True, False))
        now = time.time()
        self.run_at(0, 90, now - 2000)                                       # (before joining)
        self.run_at(0, 40, now - 500)
        self.run_at(30, 95, now - 400)                                       # (from a start position)
        self.run_at(0, 35, now - 300)
        self.app._addons_event("died", {})
        self.race._synced = float("-inf")
        with patch.object(self.app, "_in_level_now", return_value=True):
            self.race.tick()
            self.assertEqual(self.sent[-1][:2], ("/sync", {"progress": [{"code": "ABCDEFGH", "best": 40.0, "attempts": 2}]}))
            self.bob.update(best=55.5, attempts=9)
            self.race._synced = float("-inf")
            self.race.tick()
            self.assertEqual(self.alerts, [])                                # (never mid-attempt)
            n = len(self.sent)
            self.race.tick()
            self.assertEqual(len(self.sent), n)                              # (not on every tick)
        with patch.object(self.app, "_notify") as notify:
            self.app._addons_event("died", {})
        self.assertEqual(self.alerts, ["Bob passed you on Bloodbath: 55.5%"])
        notify.assert_called_once_with("race", "Friend race", "Bob passed you on Bloodbath: 55.5%")   # (a Windows one too, when GD Quiet isn't in front)
        self.assertEqual([m["name"] for m in self.race._show()["races"][0]["members"]], ["Bob", "Me"])

    def test_on_a_gd_quiet_before_8_5_4_too(self) -> None:
        # post_json took no headers before 8.5.4: the add-on sends the request itself, signed in.
        sent = []

        class Resp:
            def __enter__(self): return self
            def __exit__(self, *a): return False
            def read(self): return json.dumps({"now": time.time(), "races": []}).encode()

        def urlopen(req, timeout=10.0):
            sent.append(req)
            return Resp()

        with patch.object(rce_race, "_POST_HEADERS", False), patch.object(rce_race.urllib.request, "urlopen", side_effect=urlopen):
            self.race._do("/join", {"code": "ABCDEFGH"})
        self.assertEqual(len(sent), 1)
        self.assertTrue(sent[0].full_url.endswith("/v1/races/join"))
        self.assertEqual(sent[0].get_header("Authorization"), "Bearer tok")
        self.assertEqual(json.loads(sent[0].data), {"code": "ABCDEFGH"})
        self.assertEqual(self.race.message, "")

    def test_nothing_is_sent_without_a_race_or_a_sign_in(self) -> None:
        self.app._addons_event("died", {})
        self.race.tick()
        self.assertEqual(self.sent, [])
        self.race.race_join("ABCDEFGH")
        self.assertEqual(self.race._show()["races"][0]["level"], "Bloodbath")
        with patch.object(self.app.auth, "user_id", return_value=None):
            n = len(self.sent)
            self.race._synced = float("-inf")
            self.race.tick()
            self.assertEqual(self.race.state()["races"], [])
            self.race.race_join("ABCDEFGH")
            self.assertEqual(len(self.sent), n)
        self.assertIn("Sign in", self.race.message)
        with patch.object(self.app.auth, "user_id", return_value="someone-else"):
            self.assertEqual(self.race._show()["races"], [])                 # (another account on this PC)

    def test_problems_are_said_plainly(self) -> None:
        def fail(code: int, body: bytes = b"") -> Exception:
            return urllib.error.HTTPError("u", code, "x", {}, BytesIO(body))   # type: ignore[arg-type]

        for exc, want in ((fail(400, b'{"error": "That race is full (10 players)."}'), "That race is full (10 players)."),
                          (fail(404), "Races aren't available right now. Try again later."), (fail(500), "Races aren't available right now. Try again later."),
                          (OSError("no route"), "Couldn't reach GD Quiet's server. Check your connection.")):
            with patch.object(rce_race.online_api, "post_json", side_effect=exc):
                self.race.race_join("ABCDEFGH")
            self.assertEqual((self.race.message, self.race.busy), (want, False))

    def test_one_error_doesnt_stop_later_updates(self) -> None:
        self.race.race_join("ABCDEFGH")
        with patch.object(self.race, "_mine", side_effect=RuntimeError("x")):
            self.race._ask_sync()
        self.assertFalse(self.race.busy)
        self.race._ask_sync()
        self.assertEqual(self.sent[-1][0], "/sync")

    def test_news_of_a_race(self) -> None:
        now = 1000.0
        old = {"level": "BB", "ends_at": 900.0, "over": False, "members": [{**self.me, "best": 10}, {**self.bob, "best": 5}]}
        done = {**old, "members": [{**self.me, "best": 10}, {**self.bob, "best": 100, "finished_at": 890.0}, {**self.bob, "ref": "cy", "name": "Cy"}]}
        self.assertEqual(rce_race.news(old, done, now), ["Bob beat BB!", "Cy joined your race on BB", "The race on BB is over: Bob won with 100%"])
        self.assertEqual(rce_race.news({**done, "over": True}, done, now), [])
        idle = {**old, "members": [{**self.me}, {**self.bob}]}
        self.assertEqual(rce_race.news(idle, idle, now), ["The race on BB is over: nobody got anywhere this time"])
        self.assertEqual(rce_race.Race._clean([{"code": "x"}, None, {"code": "y", "level": "l", "ends_at": 1, "members": [{"ref": 1}]}]), [])

    @unittest.skipUnless(shutil.which("node"), "Node.js isn't installed")
    def test_the_helper(self) -> None:
        out = subprocess.run(["node", "--no-warnings", str(ROOT / "tests" / "worker_races.mjs")], capture_output=True, text=True, timeout=60)
        self.assertEqual(out.returncode, 0, out.stderr[-4000:])
        self.assertEqual(out.stdout.strip(), "ok")


if __name__ == "__main__":
    unittest.main()
