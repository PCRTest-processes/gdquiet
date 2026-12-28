"""The page itself (app/ui), run in jsdom with a fake app behind it (tests/page/smoke.mjs):
every tab opened with a real state from the app, plain and with the newer features on, the two
consoles used with their real answers (tests/page/console.mjs), and the Tracker add-on in every state
(tests/page/tracker.mjs). Any script error fails.
Needs Node.js and `npm ci --prefix tests/page` (the workflows do it); on a PC without them it's
skipped, but never on GitHub (CI is set there)."""

from __future__ import annotations

import copy
import json
import os
import shutil
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from datetime import datetime
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parent.parent
APP_DIR = ROOT / "app"
PAGE_TESTS = ROOT / "tests" / "page"
sys.path.insert(0, str(APP_DIR))
import _isolation  # noqa: E402,F401  (temp APPDATA, no log file, no game access, no online calls)
from _helpers import make_app  # noqa: E402

READY = shutil.which("node") is not None and (PAGE_TESTS / "node_modules" / "jsdom").is_dir()


def states() -> list[dict]:
    web_ui, app, done = make_app()
    try:
        plain = json.loads(json.dumps(app.get_state(True, True), default=str))
        # A level on both demon lists (Levels tab > Show demon list positions).
        import demon_lists

        lists = demon_lists.DemonLists(Path(tempfile.mkdtemp()) / "lists.json")
        lists.data = {"pointercrate": {"10565740": [120, 54]}, "aredl": {"10565740": [887, False]}, "at": 1.0}
        lists._loaded, lists._tried_at = True, 1e18
        app._demon_lists_obj = lists
        app.cfg["demon_lists_enabled"] = True
        app.cfg["level_profiles"] = {"id:10565740": {"name": "Bloodbath", "level_id": "10565740", "enabled": True,
                                                     "mute_at_percent": 70.0}}
        with_levels = json.loads(json.dumps(app.get_state(True, True), default=str))
    finally:
        done()
    full = copy.deepcopy(plain)
    full["levels"], full["demon_lists"] = with_levels["levels"], with_levels["demon_lists"]
    full["cfg"]["demon_lists_enabled"] = True
    full["account"] = {"configured": True, "status": "signed_in", "message": "",
                       "user": {"id": "u", "discord_id": "1", "username": "player", "display_name": "Player One", "avatar_url": ""}}
    full["platformer"] = {"enabled": True, "mode": "time", "level_reading": True,
                          "playing": {"name": "Mountain", "elapsed": "1:23", "checkpoints": None, "muted": True}}
    full["owner"] = True
    full["cfg"].update({"first_guide_done": False, "setup_profiles_enabled": True, "level_stats_source": "save_file",
                        "auto_snapshots": True, "discord_presence": True, "remote_enabled": True,
                        "obs_clip_discord": True, "language": "en"})
    full["setups"] = {"enabled": True, "active": "ab12", "max": 20, "profiles": [
        {"id": "ab12", "name": "Streaming", "saved_at": 1, "matches": False},
        {"id": "cd34", "name": "Practice", "saved_at": 2, "matches": True}]}
    full["save_file"] = {"source": "save_file", "busy": False, "ok": True, "message": "", "levels": 394, "matched": 12,
                         "at": 1.0, "can_add": 3}
    full["snapshots"] = {"enabled": True, "count": 2, "newest": "2026-12-20", "keep": 14, "message": {"kind": "", "text": ""}}
    full["presence"] = {"available": True, "enabled": True, "status": "Showing on Discord."}
    full["remote"] = {"enabled": True, "running": True, "links": ["http://192.168.1.5:8766/r/key/"], "error": ""}
    full["sounds"] = {"best": "yay.wav", "mute": "", "unmute": ""}
    full["clip_post"] = {"enabled": True, "webhook_set": False, "ok": None, "message": "", "at": 0}
    return [plain, full]


# What's typed in the consoles, and what GD Quiet really answers to it.
CONSOLE_LINES = ("preload off", "help", "settings", "settings start", "preload", "mute-at", "mute-at 45", "mute-at 101", "theme purple", "reset preload",
                 "status", "why", "apps", "apps add discord", "apps remove spotify", "level", "levels", "levels zzz", "rules", "profiles", "addons",
                 "version", "perf", "errors", "prelod off", "make me a sandwich", "help mute", "open heart rate", "open levels", "pause", "resume")
STAFF_LINES = ("help", "version", "cfg preload", "state cfg", "nonsense")
NOT_HTML = "<img src=x onerror=alert(1)>"


def console_data() -> dict:
    """Both consoles as the app has them. A level is called like a tab, and one like a piece of a page:
    a name is never translated, and never becomes a part of the page."""
    from types import SimpleNamespace

    import app_console
    import app_staff_console
    import app_mute_log
    from _helpers import stop_worker
    from config import app_data_dir

    web_ui, app, done = make_app()
    log_file = app_data_dir() / "gdquiet.log"
    try:
        stop_worker(app)
        levels = {f"id:{n}": {"name": name, "level_id": str(n), "enabled": True, "mute_at_percent": 70.0, "gd_best": 63.0, "gd_attempts": 14210}
                  for n, name in enumerate(("Levels", NOT_HTML, "Bloodbath"), 1000)}
        app.cfg.update(console_on=True, selected_apps=["spotify.exe"], level_profiles=levels,
                       rules=[{"id": "r1", "name": "Settings", "enabled": True, "trigger": "muted", "conditions": [], "actions": []}])
        app._refresh_windows = lambda *_a, **_k: None
        app._all_targets = [SimpleNamespace(process_name=f"{name.lower()}.exe", display_name=name, pid=1, window_titles=[], icon="", has_audio=True,
                                            currently_muted=False) for name in ("Spotify", "Discord")]
        with patch.object(app_mute_log.time, "time", return_value=datetime(2026, 12, 26, 15, 4, 5).timestamp()):
            app._note_mute(True, "From the console", 71.0, "the screen")
        log_file.parent.mkdir(parents=True, exist_ok=True)
        log_file.write_text("2026-12-26 15:06:07 WARNING Couldn't read a level\n", encoding="utf-8")
        with patch.object(app_console, "PERF_LOOK_S", 0.0), patch.object(app, "_game_open", return_value=False):
            data = {"state": app.get_state(True, True), "console": app.get_console(), "answers": {line: app.console_run(line) for line in CONSOLE_LINES}}
            with patch.object(app, "_staff_access", return_value={"staff": True, "developer": True, "owner": False, "status": False}), \
                    patch.object(app, "_console_full_access", return_value=False):   # (whatever PC this is)
                app_staff_console.FIRST_WAIT_S = 30.0   # (each answered whole)
                data["staff"] = app.get_staff_console()
                data["staff_answers"] = {line: app.staff_console(line) for line in STAFF_LINES}
    finally:
        done()
        log_file.unlink(missing_ok=True)
    data["state"]["cfg"].update(console_on=False, language="en")
    data["spanish"] = json.loads((ROOT / "languages" / "es.json").read_text(encoding="utf-8"))
    return json.loads(json.dumps(data, default=str))


def tracker_data(folder: Path) -> dict:
    """The Tracker add-on (from source) in each state it can be in. The sheet, its tab and a level are
    called like something GD Quiet translates, and a level like a piece of a page."""
    import addons

    add_on = ROOT / "addons" / "tracker"
    shutil.copytree(APP_DIR / "ui", folder / "ui")
    shutil.copytree(add_on / "ui", folder / "ui" / "addons" / "tracker")
    with patch.dict(os.environ, {addons.DEV_DIR_ENV: str(add_on)}):
        addons.reset()
        _web_ui, app, done = make_app()
        try:
            import trk_sheets

            part = app._addon_parts["tracker"]
            data = {"state": app.get_state(True, True), "addons": app.get_addons(), "trackers": {}}

            def take(name: str) -> None:
                data["trackers"][name] = json.loads(json.dumps(part.state()))

            with patch.object(trk_sheets, "client_settings", return_value=("", "")):
                take("not_set_up")
            with patch.object(trk_sheets, "client_settings", return_value=("client", "secret")):
                take("not_connected")
                part._signing_in = threading.Event()
                take("signing_in")
                part._signing_in = None
                app._set_secret("google_refresh_enc", "tok")
                app.cfg["level_profiles"] = {
                    "id:1": {"name": "Levels", "level_id": "1", "gd_best": 100.0, "gd_attempts": 4000},
                    "id:2": {"name": NOT_HTML, "level_id": "2", "best_percent": 61.5},
                    "id:3": {"name": "Never played", "level_id": "3"}}
                take("no_sheet")
                part.busy = "Making your sheet"
                take("making")
                part.busy, part.status, part.tabs = "", 'Made "Levels" in your Google Drive. Synced: added 2 levels.', ["Settings", "Notes"]
                app.cfg.update(tracker_sheet_id="s" * 44, tracker_sheet_title="Levels", tracker_tab="Settings")
                take("off")
                app.cfg["tracker_enabled"] = True
                part.status = ""
                take("first")
                part.busy = "Syncing"
                take("syncing")
                app.cfg["tracker_last_sync"] = time.time() - 700
                part.busy, part.status = "", "Synced: added 1 level and updated 2."
                part.changes = [{"level": NOT_HTML, "row": 2, "what": ["added"]}, {"level": "Levels", "row": 3, "what": ["best 100%", "attempts 4000", "start pos 30-100"]}]
                take("ok")
        finally:
            done()
            addons.reset()
    data["state"]["cfg"].update(language="en", tracker_note=False)
    data["spanish"] = {**json.loads((ROOT / "languages" / "es.json").read_text(encoding="utf-8")),
                       **json.loads((add_on / "ui" / "i18n" / "es.json").read_text(encoding="utf-8"))}
    return json.loads(json.dumps(data, default=str))


def add_ons_page(folder: Path) -> dict:
    """Every add-on (addons/<id>) on the page, as app-addons.js puts them there: `folder`/ui is the page
    with each add-on's files in ui/addons/<id>/, like beta_overlay makes. And what they and the Add-ons
    tab's list get from the app."""
    import addons
    import beta_overlay

    sys.path.insert(0, str(Path(__file__).resolve().parent))
    from test_addons_tab import release

    folders = sorted(d for d in (ROOT / "addons").iterdir() if (d / "addon.json").is_file())
    shutil.copytree(APP_DIR / "ui", folder / "ui")
    for d in folders:
        shutil.copytree(d / "ui", folder / "ui" / "addons" / d.name)
    os.environ[addons.DEV_DIR_ENV] = os.pathsep.join(str(d) for d in folders)
    addons.reset()
    try:
        web_ui, app, done = make_app()
        try:
            state = json.loads(json.dumps(app.get_state(True, True), default=str))
            parts = app.get_addons()
            hp = app._addon_parts["headphones"]
            hp.headphones_demo("sony-classic")
            answers = {"headphones.get_headphones": hp.get_headphones(), "headphones.headphones_demo": hp.get_headphones(),
                       "levelinfo.level_details": {"on": True, "details": {}}}
            for addon_id, part in app._addon_parts.items():
                if "state" in getattr(part, "PAGE_METHODS", ()):
                    answers[f"{addon_id}.state"] = part.state()
            app._beta_releases = [release("lights", "1.0.1"), release("weather", "1.0.0")]
            app._beta_releases_at = 10 ** 9
            with patch.dict(beta_overlay.state, {"addons": [{"id": "lights", "version": "1.0.0", "active": True}]}):
                store = app.get_addon_store()
        finally:
            done()
    finally:
        os.environ.pop(addons.DEV_DIR_ENV, None)
        addons.reset()
    return {"folders": folders, "state": state, "addons": parts, "store": store, "calls": json.loads(json.dumps(answers, default=str))}


@unittest.skipUnless(READY or os.environ.get("CI"), "Node.js and tests/page's jsdom aren't installed (npm ci --prefix tests/page)")
class PageSmokeTests(unittest.TestCase):
    def test_every_tab_opens_without_a_script_error(self) -> None:
        self.assertTrue(READY, "On GitHub the page tests must run: the workflow installs Node's jsdom (npm ci --prefix tests/page)")
        folder = Path(tempfile.mkdtemp())
        paths = []
        for i, state in enumerate(states()):
            path = folder / f"state{i}.json"
            path.write_text(json.dumps(state), encoding="utf-8")
            paths.append(str(path))
        out = subprocess.run(["node", str(PAGE_TESTS / "smoke.mjs"), str(APP_DIR / "ui" / "index.html"), *paths],
                             cwd=PAGE_TESTS, capture_output=True, text=True, encoding="utf-8", timeout=180,
                             env={**os.environ, "GDQ_LANGUAGE_FILE": str(ROOT / "languages" / "es.json")})
        self.assertEqual(out.returncode, 0, out.stderr[-3000:])
        result = json.loads(out.stdout)
        self.assertEqual(result["errors"], [], "\n".join(result["errors"]))
        self.assertGreater(result["pages"], 20)                       # every tab and sub-tab was opened
        self.assertIn("get_state", result["calls"])
        self.assertIn("ui_ready", result["calls"])                    # the page started all the way
        self.assertIn("get_mute_log", result["calls"])                # Troubleshooting > Why it muted opened
        self.assertEqual(result["mute_rows"], 2)
        # A refresh with nothing new; Heart rate: its session, its bars by %, its attempts.
        self.assertEqual(result["refresh"]["set_again"], [])
        self.assertEqual(result["refresh"]["heart"], [[True, True, True], [True, False, True], [True, True, False]])
        # The Levels list: level b changed; then c was clicked in and a changed; then a was gone (b is as it was).
        self.assertEqual(result["refresh"]["levels"], [[True, False, True], [False, True, False], ["id:b", "id:c"], True])
        self.assertEqual(result["refresh"]["views"], ["replay", "levels"])
        # The Overview's "Time in Geometry Dash" (the days before sessions were noted are grey: from the runs).
        played = result["play_time"]
        self.assertEqual((played["shown"], played["tiles"]), (True, ["7 min", "0 min", "3 h 14 min", "18 h 42 min", "2 h 5 min"]))
        self.assertEqual((played["bars"], played["grey"], played["notes"], played["empty"]), (18, 10, [True, True], False))
        self.assertEqual(played["axis"], ["0 h", "1 h", "2 h", "3 h", "Nov 28", "Dec 13", "Dec 27"])
        self.assertIn("Pointercrate (extended)", result["levels_text"])  # (#120: the extended list)
        self.assertTrue(result["features_shown"])                     # Make GD Quiet yours, until answered
        self.assertIn("save_feature_choices", result["calls"])
        self.assertIn("1:23 in the level", result["plat_now"])
        self.assertEqual(result["side_acct"], "Player One@player")      # (the sidebar: name and picture while signed in)
        # Settings > Language > Long texts: English, Spanish, its full texts, the shorter ones, English again.
        english, short, full, again, back = result["long_texts"]
        self.assertEqual((english["button"], english["tab"], english["offered"]), ("Unmute & undeafen all", "Apps to mute", False))
        self.assertEqual((short["button"], short["tab"]), ("Restaurar todo el audio", "Silenciar apps"))
        self.assertEqual((full["button"], full["tab"]), ("Quitar el silencio y dejar de ensordecer todo", "Apps para silenciar"))
        self.assertEqual([(r["offered"], r["picked"], r["two_lines"]) for r in (short, full, again)],
                         [(True, "short", False), (True, "full", True), (True, "short", False)])
        self.assertEqual((again["button"], again["tab"]), (short["button"], short["tab"]))
        self.assertEqual(back, english)

    def test_add_ons_put_their_tabs_on_the_page(self) -> None:
        """Every add-on on the page, and the Add-ons tab's list."""
        self.assertTrue(READY, "On GitHub the page tests must run: the workflow installs Node's jsdom (npm ci --prefix tests/page)")
        folder = Path(tempfile.mkdtemp())
        page = add_ons_page(folder)
        folders, parts, store = page["folders"], page["addons"], page["store"]
        (folder / "state.json").write_text(json.dumps(page["state"]), encoding="utf-8")
        (folder / "addon.json").write_text(json.dumps({k: page[k] for k in ("addons", "store", "calls")}), encoding="utf-8")
        out = subprocess.run(["node", str(PAGE_TESTS / "smoke.mjs"), str(folder / "ui" / "index.html"), str(folder / "state.json")],
                             cwd=PAGE_TESTS, capture_output=True, text=True, encoding="utf-8", timeout=240,
                             env={**os.environ, "GDQ_ADDON_FILE": str(folder / "addon.json")})
        self.assertEqual(out.returncode, 0, out.stderr[-3000:])
        result = json.loads(out.stdout)
        self.assertEqual(result["errors"], [], "\n".join(result["errors"]))
        names = result["page_names"]
        for d in folders:
            tab = json.loads((d / "addon.json").read_text(encoding="utf-8"))["tab"]["page"]
            self.assertIn(tab, names)                                         # its tab, under Add-ons
            self.assertTrue(names.index("addons") < names.index(tab) < names.index("settings"), tab)
        for part in parts["addons"]:                                          # its name, and its Beta tag beside it
            self.assertEqual(result["addon_tabs"][part["id"]], [part["tab"]["label"], ["Beta"] if part["beta"] else []])
        self.assertIn("addon_call:headphones.get_headphones", result["calls"])   # its scripts talk to its part
        self.assertIn("addon_call:headphones.headphones_scan", result["calls"])  # its buttons work (bind ran)
        self.assertIn("addon_call:focus.focus_test", result["calls"])
        self.assertIn("addon_call:mic.mic_test", result["calls"])
        self.assertIn("addon_call:lights.state", result["calls"])               # (its tab asks while it's open)
        self.assertIn("get_addon_store", result["calls"])
        self.assertIn("addon_install", result["calls"])                          # Install on the Add-ons tab
        self.assertEqual(result["store_rows"], len(store["addons"]))            # (the ones here, and weather from the releases)
        self.assertEqual(len(store["addons"]), len(folders) + 1)

    def test_every_tab_and_sub_tab_preloaded(self) -> None:
        """Settings > Preloading > Every tab and sub-tab: each one there is, and each add-on's,
        is opened once behind the loading window, and then nothing is asked for only when it's opened. (As
        GD Quiet comes, with "all", 15 of them still ask for something then.)"""
        self.assertTrue(READY, "On GitHub the page tests must run: the workflow installs Node's jsdom (npm ci --prefix tests/page)")
        folder = Path(tempfile.mkdtemp())
        page = add_ons_page(folder)
        state = states()[1]
        state["cfg"].update(preload="full", console_on=True, memory_reading_accepted=True)
        state["heart"] = page["state"].get("heart")
        state["staff"] = {"staff": True, "developer": True, "owner": True, "status": True, "open_bugs": 0}
        state["replay_year"] = 2026
        (folder / "state.json").write_text(json.dumps(state), encoding="utf-8")
        (folder / "addon.json").write_text(json.dumps({k: page[k] for k in ("addons", "store", "calls")}), encoding="utf-8")
        out = subprocess.run(["node", str(PAGE_TESTS / "preload.mjs"), str(folder / "ui" / "index.html"), str(folder / "state.json"), str(folder / "addon.json")],
                             cwd=PAGE_TESTS, capture_output=True, text=True, encoding="utf-8", timeout=180)
        self.assertEqual(out.returncode, 0, out.stderr[-3000:])
        result = json.loads(out.stdout)
        self.assertEqual(result["errors"], [], "\n".join(result["errors"]))
        self.assertTrue(result["ready"])
        self.assertEqual(result["replay_until"], "Until Jan 7")
        add_on_tabs = {part["tab"]["page"] for part in page["addons"]["addons"]}
        for tab in ("capture", "heart", "obs", "report", "backup", "console", "staffbugs", "owner", "platformer", *add_on_tabs):
            self.assertIn(tab, result["there"])
        self.assertEqual(set(result["there"]) - set(result["opened"]), {"replay"})   # (that one is only put up: see `watched`)
        self.assertEqual(result["late"], {})
        self.assertEqual((result["at"], result["opened"][-1], result["watched"]), ("overview", "overview", False))
        # The loading window's bar: GD Quiet's own tabs, then the add-ons, each by its name and never back.
        said = [tuple(s) for s in result["said"]]
        self.assertEqual([s[0] for s in said], sorted((s[0] for s in said), key=["tabs", "addons"].index))
        self.assertIn("Report a bug", {s[3] for s in said})
        done = [d / n for step, d, n, _label in said if step == "tabs"]
        self.assertEqual(done, sorted(done))
        self.assertLess(done[-1], 1.0001)
        # (The quick part before the tabs are opened counts as three of them, so the bar goes on evenly.)
        own = [tab for tab in result["there"] if tab not in add_on_tabs]
        self.assertEqual({n for step, _d, n, _label in said if step == "tabs"}, {3 + len(own)})
        self.assertEqual(len({s[3] for s in said if s[0] == "addons"}), len(add_on_tabs))
        self.assertEqual(result["picked"], ["full", ["full", "all", "tabs", "off"]], "Settings > Preloading shows what it's set to")
        self.assertEqual(result["saved"], [["preload", "off"]], "and picking another saves that")

    def test_the_consoles(self) -> None:
        """Settings > Console and the Staff console, used the way a player does (console.mjs)."""
        self.assertTrue(READY, "On GitHub the page tests must run: the workflow installs Node's jsdom (npm ci --prefix tests/page)")
        path = Path(tempfile.mkdtemp()) / "console.json"
        path.write_text(json.dumps(console_data()), encoding="utf-8")
        out = subprocess.run(["node", str(PAGE_TESTS / "console.mjs"), str(APP_DIR / "ui" / "index.html"), str(path)],
                             cwd=PAGE_TESTS, capture_output=True, text=True, encoding="utf-8", timeout=180)
        self.assertEqual(out.returncode, 0, out.stderr[-3000:])
        result = json.loads(out.stdout)
        self.assertEqual(result["errors"], [], "\n".join(result["errors"]))
        saw = result["saw"]
        # What's made ready while GD Quiet opens: the window shows either way, and the difficulty faces
        # are always there.
        for much, tabs, addons in (("all", True, ["Phone"]), ("tabs", True, []), ("off", False, [])):
            seen = saw["preload"][much]
            self.assertTrue(seen["ready"], much)
            self.assertIn("get_difficulty_icons", seen["before"], much)
            self.assertEqual([call in seen["before"] for call in ("get_rules", "get_goals")], [tabs] * 2, much)
            self.assertEqual(seen["addons"], addons, much)
        # Off until it's turned on in Settings; then a tab, and off again it's gone.
        self.assertEqual(saw["off"], {"tab": False, "open": False, "row": False})
        self.assertEqual((saw["on"], saw["opened"]), ({"tab": True, "row": True}, True))
        self.assertEqual(saw["off_again"], [True, False])
        # It finishes what's typed, and a picked one isn't run until Enter is pressed on it.
        self.assertIn("Type what you want and press Enter.", saw["hello"])
        self.assertEqual((len(saw["hints"]), saw["ghost"], saw["finished"]), (1, "preload", "preload "))
        self.assertEqual(saw["choices"], ["preload full", "preload onWhat it is now", "preload tabs", "preload off"])
        self.assertEqual(saw["picked"], ["preload off", 0])
        self.assertEqual(saw["preload_off"], {"asked": "preload off", "good": True,
                                              "said": "preload is now off. It was on.It counts from the next time GD Quiet opens: restart"})
        self.assertTrue(saw["listed"].startswith("preloadoff"), "the list beside it follows")
        # Every kind of answer.
        said = {line: a["said"] for line, a in saw["answers"].items()}
        self.assertEqual(sorted(said), sorted(CONSOLE_LINES))
        self.assertEqual([line for line, text in said.items() if not text or "undefined" in text or "[object" in text or "{0}" in text], [])
        rows = {line: a["rows"] for line, a in saw["answers"].items()}
        self.assertEqual((rows["levels"], rows["apps"], rows["rules"], rows["settings"], rows["why"], rows["errors"]), (3, 2, 1, 38, 1, 1))
        self.assertIn("70%63%14,210", said["levels"])
        self.assertEqual(said["apps add discord"], "GD Quiet now mutes discord.exe too.")
        buttons = {line: a["buttons"] for line, a in saw["answers"].items()}
        self.assertEqual(buttons["preload"], ["full", "on", "tabs", "off"])
        self.assertEqual(buttons["apps"], ["Remove", "Add"])
        self.assertEqual(buttons["prelod off"], ["preload off", "reload"])
        self.assertEqual(said["open heart rate"], "Opened Heart rate.")
        self.assertEqual(saw["pictures"], 0, "a level's name never becomes a part of the page")
        self.assertIn("didn't answer", saw["no_answer"])
        # A command named in an answer goes in the box; only a button that says what it does runs it.
        self.assertEqual((saw["clicked"], saw["did"]), (["restart", 0], "apps add discord.exe"))
        self.assertEqual((saw["back"], saw["escaped"], saw["emptied"]), ("apps", "", [0, True]))
        self.assertEqual((saw["went"], saw["key_there"], saw["key_back"]), (True, True, True))
        # In Spanish: what's there already and what comes next, but never a name.
        names = sorted(("Levels", NOT_HTML, "Bloodbath"))
        self.assertIn("Nivel", saw["es_redrawn"])
        self.assertEqual((sorted(saw["es_names"]), sorted(saw["es_new_names"])), (names, names))
        self.assertTrue(saw["es_said"].startswith("preload ahora está en off."), saw["es_said"])
        self.assertEqual(saw["es_box"], "Escribe un comando")
        self.assertIn("open niveles", saw["es_tabs"])
        self.assertIs(saw["es_went"], True, "a tab's English name works too")
        # Times the way the language writes them.
        self.assertEqual(saw["es_times"], {"why": ["15:04:05"], "errors": ["26 dic, 15:06"]})
        # The Staff console: only for its role, by its own name, with its own answers.
        self.assertIs(saw["staff_hidden"], True)
        self.assertEqual(saw["staff_tab"], [False, "Staff console"])
        staff = saw["staff_answers"]
        self.assertEqual(saw["staff_lines"], list(STAFF_LINES))
        self.assertIn("the short version", staff["help"]["said"])
        self.assertEqual((staff["cfg preload"]["said"], staff["cfg preload"]["painted"]), ('"all"', 1))
        self.assertIn("Unknown command: nonsense", staff["nonsense"]["said"])
        self.assertEqual(saw["live"], ["one\n", "Stop", "", [7, 4]])
        self.assertEqual(saw["live_more"], ["one\ntwo\n50%", [7, 8]])
        self.assertEqual(saw["live_sent"], [["staff_console_type", 7, "hello"], ["staff_console_stop", 7]])
        self.assertEqual(saw["live_over"], ["one\ntwo\n^C", "Run", "C:\\…\\GitHub\\there>", True, "C:\\Users\\someone\\OneDrive\\Documents\\GitHub\\there>"],
                         "a long folder is shown from its end, all of it in the tooltip")
        self.assertEqual(saw["files"], ['type "a b.txt"', "type c.txt", 'type "a b.txt"', "type c.txt"])

    def test_the_tracker_add_on(self) -> None:
        """Its page in every state, its buttons, Spanish, and the note that the tab is an add-on now (tracker.mjs)."""
        self.assertTrue(READY, "On GitHub the page tests must run: the workflow installs Node's jsdom (npm ci --prefix tests/page)")
        folder = Path(tempfile.mkdtemp())
        data = tracker_data(folder)
        (folder / "data.json").write_text(json.dumps(data), encoding="utf-8")
        out = subprocess.run(["node", str(PAGE_TESTS / "tracker.mjs"), str(folder / "ui" / "index.html"), str(folder / "data.json")],
                             cwd=PAGE_TESTS, capture_output=True, text=True, encoding="utf-8", timeout=180)
        self.assertEqual(out.returncode, 0, out.stderr[-3000:])
        result = json.loads(out.stdout)
        self.assertEqual(result["errors"], [], "\n".join(result["errors"]))
        saw = result["saw"]
        # The note: shown while tracker_note is on, until "Got it"; its button opens the Add-ons tab.
        self.assertEqual((saw["note"], saw["opened"], saw["got_it"]), ([False, True, False], True, [["tracker_note", False]]))
        self.assertEqual(saw["tab"], [True, "Tracker"])
        looks = saw["looks"]
        self.assertEqual({name: (seen["hero"], seen["look"], seen["done"], seen["sync"]) for name, seen in looks.items()}, {
            "not_set_up": ("Google sign-in isn't set up in this version yet", "none", 0, [False, False]),
            "not_connected": ("Connect Google to start your sheet", "none", 0, [False, False]),
            "signing_in": ("Connect Google to start your sheet", "none", 0, [False, False]),
            "no_sheet": ("Pick a sheet for your levels", "none", 1, [False, False]),
            "making": ("Pick a sheet for your levels", "busy", 1, [False, False]),
            "off": ("Your sheet is ready: turn on Keep my sheet updated", "ready", 2, [True, True]),
            "first": ("Ready for its first sync", "ok", 2, [True, True]),
            "syncing": ("Syncing...", "busy", 2, [False, False]),
            "ok": ("Your sheet is up to date", "ok", 3, [True, True])})
        self.assertEqual([step[1] for step in looks["not_connected"]["steps"]], [False, True, True], "one step after the other")
        self.assertEqual((looks["not_connected"]["ghosts"], looks["ok"]["bars"], looks["ok"]["ghosts"]), (8, 2, 0))
        ok = looks["ok"]
        self.assertEqual((ok["over"], ok["stats"], ok["status"]), ("Google Sheets · Levels", ["3", "2", "1", "11m ago"], "Synced: added 1 level and updated 2."))
        self.assertIn("2 of your 3 saved levels would get a row. Last synced 11m ago.", ok["steps"][2][0])
        self.assertEqual(ok["changes"], f"Row 3Levelsbest 100%, attempts 4000, start pos 30-100Row 2{NOT_HTML}added", "the newest first")
        self.assertEqual(saw["pressed"], {
            "connect": [["connect"]], "cancel": [["cancel_sign_in"]], "make": [["create_sheet", "GD Quiet levels"]],
            "make_named": [["create_sheet", "My 2027 levels"]], "use": [["use_sheet", "https://docs.google.com/spreadsheets/d/abc/edit"]],
            "Open": [["open_sheet"]], "Use a different sheet": [["forget_sheet"]], "Sync now": [["sync_now"]],
            "Check what would change": [["preview"]], "Disconnect": [["disconnect"]], "tab": [["pick_tab", "Notes"]]})
        self.assertEqual(saw["tabs"], [["Settings", True], ["Notes", False]])
        self.assertEqual(saw["set"], [["tracker_fill_best", False], ["tracker_add", "demons"], ["tracker_when", "every_10"]])
        self.assertEqual(saw["points"], ["Levels: beaten, 4,000 attempts", f"{NOT_HTML}: best 61.5%", "Your best levels, as bars: point at one to see it."])
        self.assertEqual(saw["pictures"], 0, "a level's name never becomes a part of the page")
        # In Spanish: nothing left in English, and the names as they are.
        spanish = data["spanish"]
        said = set(spanish.values())
        for name, seen in saw["es"].items():
            self.assertEqual([w for w in seen["words"] if spanish.get(w, w) != w and w not in said], [], name)
        ok = saw["es"]["ok"]["look"]
        self.assertEqual((ok["hero"], ok["over"], ok["stats"][3]), ("Tu hoja está al día", "Google Sheets · Levels", "hace 11 min"))
        self.assertIn("Levels › Settings", ok["steps"][1][0])
        self.assertIn("Última sincronización hace 11 min.", ok["steps"][2][0])
        self.assertEqual(ok["changes"], f"Fila 3Levelsmejor 100%, intentos 4000, startpos 30-100Fila 2{NOT_HTML}añadido")
        self.assertEqual(saw["es_made"], ["create_sheet", "Niveles de GD Quiet"], "named as the box shows it")
        self.assertEqual(saw["es_points"], ["Levels: superado, 4,000 intentos", f"{NOT_HTML}: mejor 61.5%"])
        self.assertTrue(saw["es_note"].startswith("El Tracker ahora es un complemento Tu hoja,"), saw["es_note"])
