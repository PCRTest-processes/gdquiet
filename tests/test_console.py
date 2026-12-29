"""Settings > Console (app/app_console.py): the console every player can turn on. Off until then, it
only does what COMMANDS and SETTINGS list, shows nothing private, and speaks the player's language.
(The Staff console is another one: test_owner.py. Both on the page: test_page_smoke.py.)"""

from __future__ import annotations

import ast
import json
import os
import re
import sys
import unittest
from datetime import datetime
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

ROOT = Path(__file__).resolve().parent.parent
UI = ROOT / "app" / "ui"
sys.path[:0] = [str(ROOT / "app"), str(ROOT / "scripts")]
import _isolation  # noqa: E402,F401  (temp APPDATA, no log file, no game access, no online calls)
from _helpers import BASE_CONFIG, make_app, stop_worker  # noqa: E402

import app_console  # noqa: E402
import app_staff_console  # noqa: E402
import config  # noqa: E402
import i18n_strings  # noqa: E402
from app_console import ALIASES, BY_NAME, COMMANDS, NAMES, SETTINGS, close_to, read_line  # noqa: E402

LEVELS = {
    "id:10565740": {"name": "Bloodbath", "level_id": "10565740", "enabled": True, "mute_at_percent": 70.0, "gd_best": 63.0, "gd_attempts": 14210},
    "id:18": {"name": "Theory of Everything 2", "level_id": "18", "enabled": False, "gd_best": 87.0, "gd_attempts": 942},
}


def app_window(name: str, title: str) -> SimpleNamespace:
    return SimpleNamespace(process_name=name, display_name=title, pid=1, window_titles=[], icon="", has_audio=True, currently_muted=False)


class ConsoleCase(unittest.TestCase):
    settings: dict = {"console_on": True}

    def setUp(self) -> None:
        cfg = {**json.loads(json.dumps(BASE_CONFIG)), **json.loads(json.dumps(self.settings))}
        self.web_ui, self.app, done = make_app(cfg)
        self.addCleanup(done)
        stop_worker(self.app)
        self.api = self.web_ui.WebApi(self.app)
        self.app._refresh_windows = lambda *_a, **_k: None
        self.app._all_targets = [app_window("spotify.exe", "Spotify"), app_window("discord.exe", "Discord"), app_window("geometrydash.exe", "Geometry Dash")]

    def run_cmd(self, line: str) -> dict:
        res = self.api.console_run(line)
        json.dumps(res)   # (it's what goes to the page)
        return res

    def said(self, line: str) -> str:
        """What the answer says, its blanks filled in: only its texts."""
        return " ".join(fill(p) for p in self.run_cmd(line)["parts"] if p["kind"] in ("text", "try"))


def fill(part: dict) -> str:
    text = re.sub(r"\{(\d+)\}", lambda m: value(part["a"][int(m[1])]), part.get("t", "")) if part.get("a") else part.get("t", "")
    return " ".join([text, *part.get("cmds", [])]).strip()


def value(v) -> str:
    if isinstance(v, dict):
        return str(v.get("cmd") or v.get("page") or v.get("t") or "").strip()
    return str(v)


class OffTests(ConsoleCase):
    settings: dict = {}

    def test_its_off_until_its_turned_on_and_does_nothing_until_then(self) -> None:
        self.assertIs(config.DEFAULT_CONFIG["console_on"], False)
        self.assertEqual(self.api.get_console(), {"on": False})
        before = json.dumps(self.app.cfg, sort_keys=True, default=str)
        for line in ("help", "preload off", "mute", "apps add spotify", "restart", "theme light"):
            with patch.object(self.app, "restart_app") as restart, patch.object(self.app, "_apply_mute_state") as mute:
                res = self.run_cmd(line)
                self.assertFalse(res["ok"], line)
                self.assertEqual(set(res), {"ok", "on", "parts"}, "nothing of yours in the answer")
            restart.assert_not_called()
            mute.assert_not_called()
        self.assertEqual(json.dumps(self.app.cfg, sort_keys=True, default=str), before)

    def test_turning_it_on_in_settings_is_enough(self) -> None:
        self.api.set_setting("console_on", True)
        self.assertTrue(self.api.get_console()["on"])
        self.assertTrue(self.run_cmd("version")["ok"])


class OnlyWhatsListedTests(unittest.TestCase):
    """Nothing gets in here by accident: a new setting or command is added to these lists too."""

    def test_the_settings_it_can_change(self) -> None:
        self.assertEqual({s.key for s in BY_NAME.values()}, {
            "preload", "front_on_open", "start_with_windows", "open_minimized", "close_to_tray", "auto_check_updates",
            "theme", "text_size", "language", "long_texts", "snow", "snow_pile", "page_motion", "always_on_top", "side_card_extra",
            "mute_at_percent", "mute_until_percent", "audio_mode", "ducking_volume", "fade_in_mode", "missing_timeout_s",
            "unmute_on_death", "unmute_on_pause", "unmute_at_100", "mute_only_full_runs", "level_demons_only", "level_overall_mute",
            "auto_deafen", "sound_feedback", "alert_new_best_sound", "hype_song", "hype_volume",
            "watch_enabled", "scan_interval_playing_ms", "scan_interval_idle_ms", "level_auto_add",
            "notify_enabled", "notify_best", "notify_goal", "notify_update", "popup_on", "popup_sound", "dnd_while_muted",
        })

    def test_none_of_them_is_secret_has_terms_or_sends_anything(self) -> None:
        import web_ui

        for s in BY_NAME.values():
            with self.subTest(setting=s.name):
                self.assertIn(s.key, config.DEFAULT_CONFIG)
                self.assertNotIn(s.key, web_ui.GDQuietWebApp.PAGE_NEVER_SETS)
                self.assertNotRegex(s.key, r"_enc$|token|secret|password|webhook|terms|agreed|accepted")
                self.assertNotRegex(s.key, r"^(memory|heart|background|share|send|remote|deck|cloud|discord|leaderboard|addons|beta|dev|obs|online|challenge)_")

    def test_the_commands_there_are(self) -> None:
        self.assertEqual(set(NAMES), {"help", "settings", "reset", "open", "clear", "status", "mute", "unmute", "pause", "resume", "why", "apps",
                                      "level", "levels", "rules", "profiles", "version", "addons", "ask", "perf", "errors", "update", "reload", "restart"})
        for name in NAMES:
            self.assertTrue(callable(getattr(app_console.ConsoleMixin, f"_con_{name}", None)), name)

    def test_a_long_question_is_never_cut(self) -> None:
        question = " ".join(["why"] * 300)
        self.assertEqual(read_line(f"  ask   {question}"), ("ask", question))
        self.assertGreater(len(read_line("ask " + "x" * 3000)[1]), app_console.MAX_ASK)   # (so it can say that's too long)
        self.assertLessEqual(len(read_line("asked " + "x" * 3000)[1]), app_console.MAX_LINE)

    def test_no_name_means_two_things(self) -> None:
        self.assertEqual(set(NAMES) & set(BY_NAME), set())
        self.assertEqual(set(ALIASES) & (set(NAMES) | set(BY_NAME)), set(), "an alias would hide it")
        for alias, name in ALIASES.items():
            self.assertTrue(name in NAMES or name in BY_NAME, alias)
        self.assertEqual(len(BY_NAME), sum(len(some) for _group, some in SETTINGS))

    def test_it_never_runs_code(self) -> None:
        tree = ast.parse((ROOT / "app" / "app_console.py").read_text(encoding="utf-8"))
        calls = [n.func for n in ast.walk(tree) if isinstance(n, ast.Call)]
        self.assertEqual({f.id for f in calls if isinstance(f, ast.Name)} & {"eval", "exec", "compile", "open", "__import__"}, set())
        self.assertEqual({f.attr for f in calls if isinstance(f, ast.Attribute)}
                         & {"evaluate_js", "run_js", "system", "Popen", "run", "startfile", "urlopen", "unlink", "write_text", "write_bytes"}, set())
        imported = {n.module for n in ast.walk(tree) if isinstance(n, ast.ImportFrom)} | {a.name for n in ast.walk(tree) if isinstance(n, ast.Import) for a in n.names}
        self.assertEqual({m for m in imported if m and ("staff" in m or "owner" in m or "online" in m)}, set())


class NotTheStaffConsoleTests(ConsoleCase):
    def test_the_staff_consoles_own_commands_arent_here(self) -> None:
        own = [n for n in app_staff_console.COMMANDS if n not in NAMES and n not in BY_NAME and n not in ALIASES]
        self.assertIn("py", own)
        for name in own:
            res = self.run_cmd(f"{name} 1 + 1")
            self.assertFalse(res["ok"], name)
            self.assertIn("There's no command or setting called", res["parts"][0]["t"], name)

    def test_what_the_code_is_called_isnt_a_command(self) -> None:
        inside = [n.removeprefix("_con_") for n in dir(self.app) if n.startswith("_con_")]
        for name in [n for n in inside if n not in NAMES and n not in BY_NAME]:
            for line in (name, f"{name} preload off", name.replace("_", "-")):
                res = self.run_cmd(line)
                self.assertTrue(not res["ok"] or read_line(line)[0] in BY_NAME or read_line(line)[0] in NAMES, line)

    def test_neither_runs_the_others(self) -> None:
        self.assertFalse(self.api.staff_console("version")["ok"], "having the Console on gives nobody the Staff console")
        self.assertEqual(self.api.get_staff_console(), {"on": False})


class PrivateTests(ConsoleCase):
    settings = {"console_on": True, "remote_token": "SECRET-remote", "deck_token": "SECRET-deck", "rules_webhook_enc": "SECRET-hook", "obs_ws_password_enc": "SECRET-obs",
                "pulsoid_token_enc": "SECRET-pulsoid", "google_refresh_enc": "SECRET-google", "stats_install_id": "SECRET-id", "tracker_sheet_id": "SECRET-sheet",
                "level_profiles": LEVELS, "rules": [{"id": "r1", "name": "Dim the lights", "enabled": True, "trigger": "muted", "conditions": [], "actions": []}],
                "selected_apps": ["spotify.exe"]}

    def test_no_answer_has_a_key_or_a_folder_of_yours(self) -> None:
        home = os.path.expanduser("~")
        path = config.app_data_dir() / "gdquiet.log"
        path.parent.mkdir(parents=True, exist_ok=True)
        before = path.read_bytes() if path.exists() else None
        path.write_text(f"2026-12-26 10:00:00 WARNING Couldn't read {home}\\AppData\\Local\\x.dat\n2026-12-26 10:00:01 INFO fine\n", encoding="utf-8")
        self.addCleanup(lambda: path.unlink() if before is None else path.write_bytes(before))
        lines = [use for _group, forms in COMMANDS for use, _what in forms if "<" not in use and use not in ("restart", "update", "update install")]
        lines += [*BY_NAME, "help preload", "apps remove spotify", "rules run dim the lights", "levels blood", "state", "cfg", "paths"]
        with patch.object(app_console, "PERF_LOOK_S", 0.0), patch.object(self.app, "_game_open", return_value=False):
            said = json.dumps([self.run_cmd(line) for line in lines] + [self.api.get_console()], ensure_ascii=False)
        self.assertNotIn("SECRET", said)
        self.assertNotIn(json.dumps(home)[1:-1], said)
        self.assertIn("Couldn't read", said, "(errors did show the line)")
        self.assertNotIn("fine", said, "only warnings and errors")
        at = self.run_cmd("errors")["parts"][0]["rows"][0][0]
        self.assertEqual(at, {"at": datetime(2026, 12, 26, 10, 0, 0).timestamp(), "day": True}, "(the page writes the time)")


class TypingTests(unittest.TestCase):
    def test_the_ways_to_type_the_same(self) -> None:
        for line in ("preload off", " preload   off ", "/preload off", "preload = off", "preload=off", "set preload off", "Preload off", "turn off preload",
                     "turn preload off", "disable preload", "> preload off", "preloading off", "set preload = off"):
            self.assertEqual(read_line(line), ("preload", "off"), line)
        self.assertEqual(read_line("enable tray"), ("tray", "on"))
        self.assertEqual(read_line("toggle chime"), ("chime", "toggle"))
        self.assertEqual(read_line("always_on_top on"), ("on-top", "on"))   # (as config.json has it)
        self.assertEqual(read_line("apps add My App.exe"), ("apps", "add My App.exe"))
        self.assertEqual(read_line(""), ("", ""))
        self.assertEqual(read_line(None), ("", ""))
        self.assertLessEqual(len(" ".join(read_line("x" * 5000))), app_console.MAX_LINE + 1)

    def test_what_was_probably_meant(self) -> None:
        self.assertEqual(close_to("prelod", [*NAMES, *BY_NAME])[0], "preload")
        self.assertIn("restart", close_to("restrat", [*NAMES, *BY_NAME]))
        self.assertEqual(close_to("zzzz", [*NAMES, *BY_NAME]), [])


class SettingTests(ConsoleCase):
    def test_on_its_own_it_shows_what_its_set_to_and_changes_nothing(self) -> None:
        card = self.run_cmd("preload")["parts"][0]
        self.assertEqual((card["kind"], card["name"], card["value"], card["start"], card["choices"]), ("setting", "preload", "on", "on", ["full", "on", "tabs", "off"]))
        self.assertEqual(self.app.cfg["preload"], "all")

    def test_turning_off_what_loads_at_start(self) -> None:
        res = self.run_cmd("preload off")
        self.assertTrue(res["ok"])
        self.assertEqual(self.app.cfg["preload"], "off")
        self.assertEqual(fill(res["parts"][0]), "preload is now off. It was on.")
        self.assertEqual(res["parts"][0]["tone"], "good")
        self.assertIn("restart", fill(res["parts"][1]), "it counts from the next start")
        self.assertEqual(res["values"]["preload"], "off")
        for word in ("tabs", "full"):   # (full: "Every tab and sub-tab", as in Settings > Preloading)
            self.run_cmd(f"preload {word}")
            self.assertEqual(self.app.cfg["preload"], word)
        self.run_cmd("reset preload")
        self.assertEqual(self.app.cfg["preload"], "all")

    def test_every_one_of_them_changes_and_goes_back(self) -> None:
        with patch("app_screen.set_start_with_windows", create=True), patch.object(self.web_ui, "set_start_with_windows", create=True), \
                patch.object(self.app, "set_topmost", create=True):
            for s in BY_NAME.values():
                with self.subTest(setting=s.name):
                    if s.name == "start-with-windows":
                        continue   # (it's Windows' own list: test_updates.py)
                    start = self.app._con_value(s)
                    self.assertEqual(self.app._con_start(s), s.word(config.DEFAULT_CONFIG[s.key]) if s.key != "language" else "en")
                    if s.number:
                        low, high, _whole = config.NUMERIC_BOUNDS[s.key]
                        other = f"{low:g}" if start != f"{low:g}" else f"{high:g}"
                    else:
                        other = next(c for c in s.choices if c != start)
                    self.assertTrue(self.run_cmd(f"{s.name} {other}")["ok"], other)
                    self.assertEqual(self.app._con_value(s), other)
                    self.assertTrue(self.run_cmd(f"{s.name} {start}")["ok"], start)
                    self.assertEqual(self.app._con_value(s), start)

    def test_what_isnt_a_choice_changes_nothing_and_shows_the_choices(self) -> None:
        for line in ("theme purple", "preload maybe", "chime 5", "level-card none-of-them"):
            res = self.run_cmd(line)
            self.assertFalse(res["ok"], line)
            self.assertEqual(res["parts"][0]["tone"], "bad")
            self.assertGreaterEqual(len(res["parts"][1]["cmds"]), 2, line)
        self.assertEqual(self.app.cfg["theme"], "dark")

    def test_numbers(self) -> None:
        self.run_cmd("mute-at 45%")
        self.assertEqual(self.app.cfg["mute_at_percent"], 45.0)
        self.run_cmd("mute-at 62,5")   # (a comma, as Spanish and Portuguese write it)
        self.assertEqual(self.app.cfg["mute_at_percent"], 62.5)
        for line in ("mute-at 101", "mute-at -1", "mute-at lots", "mute-at nan", "scan-playing 1", "restore-delay inf"):
            self.assertFalse(self.run_cmd(line)["ok"], line)
        self.assertEqual(self.app.cfg["mute_at_percent"], 62.5)
        self.assertIn("from 0 to 100%", self.said("mute-at 101"))

    def test_the_same_again_says_so(self) -> None:
        self.assertEqual(self.said("theme dark"), "theme is dark already: nothing changed.")

    def test_on_and_off_by_other_names(self) -> None:
        for typed, now in (("false", False), ("1", True), ("no", False), ("toggle", True), ("toggle", False)):
            self.run_cmd(f"chime {typed}")
            self.assertIs(self.app.cfg["sound_feedback"], now, typed)

    def test_a_level_with_its_own_percent_changes_that_levels(self) -> None:
        with self.app.cfg_lock:
            self.app.cfg.update(level_label_enabled=True, level_overall_mute=False, level_profiles=json.loads(json.dumps(LEVELS)))
        res = self.run_cmd("mute-at 80")
        self.assertFalse(res["ok"])
        self.assertIn("Play a level", fill(res["parts"][0]), "no level to change yet: it says so")
        self.app._active_level_key = "id:10565740"
        self.assertTrue(self.run_cmd("mute-at 80")["ok"])
        self.assertEqual(self.app.cfg["level_profiles"]["id:10565740"]["mute_at_percent"], 80.0)
        self.assertNotIn("mute_at_percent", self.app.cfg["level_profiles"]["id:18"], "only that one")

    def test_mute_at_is_yours_while_a_rule_mutes_at_another(self) -> None:
        self.app._rule_threshold_override = 80.0
        self.app.set_setting("mute_at_percent", 50)
        parts = self.run_cmd("mute-at")["parts"]
        self.assertEqual(parts[0]["value"], "50")
        self.assertIn("A rule is muting at 80%", fill(parts[1]))
        self.assertIn("mute-at is 50% already", self.said("mute-at 50"))
        for typed in (60, 80):   # (the rule's own number too: it's saved, not "already")
            res = self.run_cmd(f"mute-at {typed}")
            self.assertTrue(res["ok"], typed)
            self.assertIn(f"mute-at is now {typed}%", fill(res["parts"][0]))
            self.assertIn("A rule is muting at 80%", fill(res["parts"][-1]))
            self.assertEqual(self.app.cfg["mute_at_percent"], float(typed))
        self.assertEqual(self.app._current_mute_pct(), 80.0, "the rule's still counts in this attempt")

    def test_reset_needs_one_setting_and_never_does_them_all(self) -> None:
        for line in ("reset", "reset all", "reset everything"):
            self.assertFalse(self.run_cmd(line)["ok"], line)


class MotionTests(unittest.TestCase):
    """`motion off` asks the page for less motion (web_ui.page_flags): nothing may then move on its own."""

    def test_every_endless_animation_stops(self) -> None:
        sheets = [UI / "styles.css", *sorted((ROOT / "addons").glob("*/ui/*.css"))]
        css = "\n".join(re.sub(r"/\*.*?\*/", "", sheet.read_text(encoding="utf-8"), flags=re.S) for sheet in sheets)
        stopped = "".join(re.findall(r"@media \(prefers-reduced-motion:reduce\)\{(?:[^{}]*\{[^{}]*\}\s*)+\}", css))
        endless = [one.strip() for some in re.findall(r"([^{}]+)\{[^{}]*animation:[^;{}]*\binfinite\b", css) for one in some.split(",")]
        self.assertGreater(len(endless), 30)
        # (GD Replay's: the last of the stylesheet stops everything on its stage and its slides at once.)
        self.assertIn(".rp-stage *,.rp-stage *::before,.rp-stage *::after,.rp-slide::before,.rp-slide::after{", stopped)
        on_its_stage = re.compile(r"\.rp-slide\.on |\.theme-\w+\.on::(?:before|after)$")
        self.assertEqual([one for one in endless if not on_its_stage.match(one) and one.split(":not(")[0] not in stopped
                          and one.split()[-1] not in stopped], [])

    def test_what_a_script_moves_looks_at_it_too(self) -> None:
        for script in ("app/ui/app-heart.js", "app/ui/app-replay.js", "app/ui/app-watcher.js", "addons/headphones/ui/app-hp3d.js", "addons/savebackup/ui/savebackup.js", "addons/tracker/ui/tracker.js"):
            self.assertIn("(prefers-reduced-motion: reduce)", (ROOT / script).read_text(encoding="utf-8"), script)


class CommandTests(ConsoleCase):
    settings = {"console_on": True, "selected_apps": ["spotify.exe"], "level_profiles": LEVELS,
                "rules": [{"id": "r1", "name": "Dim the lights", "enabled": True, "trigger": "muted", "conditions": [], "actions": []}]}

    def test_muting_by_hand_stays_until_unmute(self) -> None:
        with patch.object(self.app, "_apply_mute_state") as apply:
            self.assertTrue(self.run_cmd("mute")["ok"])
        self.assertTrue(self.app._tray_audio_override)
        self.assertEqual(apply.call_args.args, (True,))
        self.assertEqual(apply.call_args.kwargs["why"], "From the console")
        with patch.object(self.app, "force_restore_all") as restore:
            self.assertTrue(self.run_cmd("unmute")["ok"])
        restore.assert_called_once()

    def test_mute_with_a_percent_is_the_other_one(self) -> None:
        with patch.object(self.app, "_apply_mute_state") as apply:
            res = self.run_cmd("mute 60")
        self.assertFalse(res["ok"])
        self.assertIn("mute-at 60", fill(res["parts"][0]))
        apply.assert_not_called()

    def test_status_names_a_mute_percent_only_where_there_is_one(self) -> None:
        def mutes_at() -> object:
            return dict(self.run_cmd("status")["parts"][0]["rows"]).get("Mutes at", "no such row")

        with patch.object(self.app, "_mute_zone_state", return_value=None):
            with patch.object(self.app, "_in_level_now", return_value=False):
                self.assertEqual(mutes_at(), "no such row")   # (there's no level to say "This level doesn't mute" about)
            with patch.object(self.app, "_in_level_now", return_value=True):
                self.assertEqual(value(mutes_at()), "This level doesn't mute")
        with patch.object(self.app, "_mute_zone_state", return_value={"from": 60.0, "to": None}):
            self.assertEqual(mutes_at(), "60%")

    def test_pause_and_resume(self) -> None:
        self.run_cmd("pause")
        self.assertFalse(self.app.cfg["watch_enabled"])
        self.run_cmd("resume")
        self.assertTrue(self.app.cfg["watch_enabled"])

    def test_apps(self) -> None:
        listed = self.run_cmd("apps")["parts"][0]["rows"]
        self.assertEqual([(row[0]["on"], row[1]) for row in listed], [(True, "spotify.exe"), (False, "discord.exe")], "never the game itself")
        self.assertTrue(self.run_cmd("apps add Discord")["ok"])
        self.assertEqual(sorted(self.app.cfg["selected_apps"]), ["discord.exe", "spotify.exe"])
        self.assertIn("already", self.said("apps add discord.exe"))
        self.assertTrue(self.run_cmd("apps remove spotify")["ok"])
        self.assertEqual(self.app.cfg["selected_apps"], ["discord.exe"])
        for line in ("apps add geometrydash.exe", "apps add nothing like it", "apps remove spotify", "apps add", "apps sing"):
            self.assertFalse(self.run_cmd(line)["ok"], line)
        self.assertEqual(self.app.cfg["selected_apps"], ["discord.exe"])

    def test_levels(self) -> None:
        self.assertEqual(sorted(row[1] for row in self.run_cmd("levels")["parts"][0]["rows"]), ["Bloodbath", "Theory of Everything 2"])
        only = self.run_cmd("levels blood")["parts"][0]["rows"]
        self.assertEqual([(row[1], row[2], row[4]) for row in only], [("Bloodbath", "70%", 14210)])
        self.assertFalse(self.run_cmd("levels zzz")["ok"])

    def test_rules(self) -> None:
        self.run_cmd("rules off")
        self.assertFalse(self.app.cfg["rules_enabled"])
        self.assertIn("rules on", self.said("rules"))
        self.run_cmd("rules on")
        self.assertTrue(self.app.cfg["rules_enabled"])
        with patch.object(self.app, "_rule_fire", return_value=True) as fire:
            self.assertTrue(self.run_cmd("rules run DIM the lights")["ok"])
        self.assertTrue(fire.call_args.kwargs["by_hand"])
        self.assertFalse(self.run_cmd("rules run not there")["ok"])

    def test_restart_goes_through_the_launcher_or_says_why_not(self) -> None:
        self.assertFalse(self.run_cmd("restart")["ok"], "this copy has no launcher")
        self.assertIn("no launcher", self.said("restart"))
        with patch.object(self.app, "restart_app", return_value="") as restart:
            self.assertTrue(self.run_cmd("restart")["ok"])
        restart.assert_called_once()

    def test_the_pages_own(self) -> None:
        self.assertEqual({k: self.run_cmd("open heart rate")[k] for k in ("do", "arg")}, {"do": "open", "arg": "heart rate"})
        self.assertEqual(self.run_cmd("clear")["do"], "clear")
        self.assertEqual(self.run_cmd("reload")["do"], "reload")

    def test_a_command_that_breaks_says_so_and_goes_on(self) -> None:
        with patch.object(self.app, "_con_status", side_effect=RuntimeError("secret detail")):
            res = self.run_cmd("status")
        self.assertFalse(res["ok"])
        self.assertNotIn("secret detail", json.dumps(res))
        self.assertTrue(self.run_cmd("version")["ok"])

    def test_help_has_them_all(self) -> None:
        shown = {use for group in self.run_cmd("help")["parts"][0]["groups"] for use, _what in group["forms"]}
        self.assertEqual(shown, {use for _group, forms in COMMANDS for use, _what in forms})
        self.assertEqual(self.run_cmd("help preload")["parts"][0]["name"], "preload")
        self.assertEqual({use for use, _what in self.run_cmd("help apps")["parts"][0]["groups"][0]["forms"]}, {"apps", "apps add <app>", "apps remove <app>"})
        self.assertFalse(self.run_cmd("help nonsense")["ok"])

    def test_what_it_finishes_for_you(self) -> None:
        names = self.api.get_console()["names"]
        self.assertEqual(names["apps remove"], ["spotify.exe"])
        self.assertIn("discord.exe", names["apps add"])
        self.assertEqual(names["rules run"], ["Dim the lights"])
        self.assertEqual(set(names["reset"]), set(BY_NAME))


class LanguageTests(unittest.TestCase):
    """Every text it can say is in both tables (the page looks them up: app-console.js)."""

    tables = {code: i18n_strings.load_table(code) for code in i18n_strings.LANGS}

    def check(self, texts: set[str]) -> None:
        self.assertGreater(len(texts), 5)
        for code, table in self.tables.items():
            self.assertEqual(sorted(t for t in texts if t not in table), [], code)
            for text in texts:
                self.assertEqual(sorted(re.findall(r"\{\d\}", text)), sorted(re.findall(r"\{\d\}", table[text])), (code, text))

    def test_the_apps_side(self) -> None:
        tree = ast.parse((ROOT / "app" / "app_console.py").read_text(encoding="utf-8"))
        calls = [n for n in ast.walk(tree) if isinstance(n, ast.Call) and isinstance(n.func, ast.Name)]
        self.check({ast.literal_eval(n.args[0]) for n in calls if n.func.id == "T"})
        # (A text that isn't marked, or one put together from pieces, would stay in English.)
        for n in calls:
            if n.func.id in ("say", "tr"):
                self.assertFalse(isinstance(n.args[0], (ast.Constant, ast.JoinedStr)), f"line {n.lineno}: mark it with T()")

    def test_its_groups_and_blanks(self) -> None:
        self.check({group for group, _some in SETTINGS} | {group for group, _forms in COMMANDS if group != "GD Quiet"}
                   | {blank for _group, forms in COMMANDS for use, _what in forms for blank in re.findall(r"<[^>]*>", use)})

    def test_the_pages_side(self) -> None:
        js = (UI / "app-console.js").read_text(encoding="utf-8")
        js = "\n".join(re.sub(r"(^|\s)//.*$", "", line) for line in js.splitlines())
        texts = {json.loads(m) for m in re.findall(r'"(?:[^"\\\n]|\\.)*"', js)}
        ours = {t for t in texts if " " in t and re.search(r"[A-Za-z]{2}", t) and not re.search(r"^con-|\bcon-|[#>=\[]|^ ", t)}
        staff_only = {"another line", "stops what's running", "One of the page's methods", "Type to what's running, or Ctrl+C to stop it",
                      "GD Quiet's commands, and everything Windows' Command Prompt runs. They go together: log 500 | findstr ERROR",
                      "GD Quiet's commands, and a look at its own folders. It asks before it changes something."}
        self.assertLess(staff_only, ours)
        self.check((ours - staff_only) | {"Copy", "Copied", "Run", "Working…", "Answers", "Suggestions", "On", "Off"})


class PageTests(unittest.TestCase):
    html = (UI / "index.html").read_text(encoding="utf-8")

    def test_its_switch_its_tab_and_its_scripts(self) -> None:
        self.assertIn('data-bool-key="console_on"', self.html)
        self.assertRegex(self.html, r'<button[^>]*data-page="console"[^>]*data-parent="settings"[^>]*\bhidden\b', "no tab until it's on")
        for view in ("console", "staffconsole"):
            start = self.html.index(f'id="view-{view}"')
            self.assertIn('<div class="con">', self.html[start:self.html.index("</section>", start)])
        self.assertLess(self.html.index('src="app-console.js"'), self.html.index('src="app-start.js"'))
        self.assertIn("consoleBind();", (UI / "app-start.js").read_text(encoding="utf-8"))

    def test_answers_are_never_put_in_as_html(self) -> None:
        js = (UI / "app-console.js").read_text(encoding="utf-8")
        for way in ("innerHTML", "outerHTML", "insertAdjacentHTML", "document.write", "eval(", "new Function"):
            self.assertNotIn(way, js)

    def test_answers_are_kept_out_of_the_pages_own_translating(self) -> None:
        template = self.html[self.html.index('<template id="con-parts">'):]
        template = template[:template.index("</template>")]
        for cls in ("con-out", "con-hints", "con-ghost", "con-list"):
            self.assertRegex(template, rf'<\w+ class="{cls}"[^>]*data-no-i18n', cls)


if __name__ == "__main__":
    unittest.main()
