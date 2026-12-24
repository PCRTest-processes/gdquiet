"""Sign-in, updates, backups, clips, notifications, Tracker and the page: bugs found in the
8.5.7 bug hunt (fixed in 8.5.8). Nothing here goes online."""

from __future__ import annotations

import json
import os
import re
import shutil
import socket
import subprocess
import sys
import tempfile
import threading
import time
import unittest
import urllib.error
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "app"))
sys.path.insert(0, str(ROOT / "scripts"))
sys.path.insert(0, str(Path(__file__).resolve().parent))
import _isolation  # noqa: E402,F401
from _helpers import make_app  # noqa: E402

import app_community  # noqa: E402
import app_presence  # noqa: E402
import auth  # noqa: E402
import backup  # noqa: E402
import config  # noqa: E402
import diagnostics  # noqa: E402
import i18n_strings as I  # noqa: E402
import languages  # noqa: E402
import launcher  # noqa: E402
import obs_clips  # noqa: E402
import online_api  # noqa: E402
import sheets_sync  # noqa: E402

UI = ROOT / "app" / "ui"


def wait_for(check, timeout: float = 5.0) -> bool:
    end = time.monotonic() + timeout
    while time.monotonic() < end:
        if check():
            return True
        time.sleep(0.02)
    return bool(check())


class AppCase(unittest.TestCase):
    def app(self, **cfg):
        # Its own data folder: runs and deaths other tests left in the shared one would count.
        env = patch.dict(os.environ, {"APPDATA": tempfile.mkdtemp()})
        env.start()
        self.addCleanup(env.stop)
        _web_ui, app, done = make_app(json.loads(json.dumps({**config.DEFAULT_CONFIG, **cfg})))
        self.addCleanup(done)
        return app


class SignInTests(unittest.TestCase):
    def test_an_idle_connection_doesnt_hold_up_the_reply(self) -> None:
        for made in (auth._CallbackHandler, sheets_sync._Callback):
            self.assertTrue(made.timeout and made.timeout <= 60, made)
        folder = Path(tempfile.mkdtemp())
        with patch.object(auth, "supabase_settings", lambda: ("https://x.example", "k")):
            account = auth.DiscordAuth(folder / "s.json", open_browser=lambda url: None)
            account.start_sign_in()

            def connect():
                try:
                    return socket.create_connection((auth.CALLBACK_HOST, auth.CALLBACK_PORT), timeout=1)
                except OSError:
                    return None

            found: list = []
            self.assertTrue(wait_for(lambda: found or (lambda c: c and found.append(c))(connect()) or found))
            idle = found[0]   # (a browser's spare connection: never says anything)
            try:
                time.sleep(0.3)
                real = socket.create_connection((auth.CALLBACK_HOST, auth.CALLBACK_PORT), timeout=5)
                with real:
                    real.sendall(f"GET {auth.CALLBACK_PATH}?error=x HTTP/1.1\r\nHost: a\r\n\r\n".encode())
                    self.assertTrue(real.recv(100).startswith(b"HTTP/1."))
            finally:
                idle.close()
                account.cancel_sign_in()
            self.assertTrue(wait_for(lambda: account.to_state().get("status") != "signing_in"))

    def test_signing_out_is_for_this_pc_only(self) -> None:
        folder = Path(tempfile.mkdtemp())
        asked: list[str] = []
        with patch.object(auth, "supabase_settings", lambda: ("https://x.example", "k")), \
                patch.object(auth, "_post_json", side_effect=lambda url, *a, **k: asked.append(url) or {}):
            account = auth.DiscordAuth(folder / "s.json", open_browser=lambda url: None)
            account._session = {"access_token": "a", "refresh_token": "r", "user": {"id": "u"}}
            account.sign_out()
            self.assertTrue(wait_for(lambda: asked))
        self.assertEqual(asked, ["https://x.example/auth/v1/logout?scope=local"])


class UpdateTests(unittest.TestCase):
    def test_a_round_of_add_on_releases_doesnt_hide_the_app(self) -> None:
        source = (ROOT / "app" / "launcher.py").read_text(encoding="utf-8")
        self.assertIn("per_page=100", source)
        self.assertNotIn("per_page=30", source)
        self.assertTrue(callable(launcher.pick_release))

    def test_every_version_tag_starts_one_build(self) -> None:
        text = (ROOT / ".github" / "workflows" / "release.yml").read_text(encoding="utf-8")

        def runs(job: str, tag: str) -> bool:
            line = re.search(rf"^  {job}:\n(?:.*\n)*?    if: (.+)$", text, re.M).group(1)
            expr = line.strip().removeprefix("${{").removesuffix("}}")
            expr = re.sub(r"contains\(github\.ref_name, '([^']+)'\)", lambda m: str(m.group(1) in tag), expr)
            expr = expr.replace("startsWith(github.ref, 'refs/tags/v')", str(tag.startswith("v")))
            return eval(expr.replace("!", " not ").replace("&&", " and ").replace("||", " or "))   # noqa: S307 (our own file)

        for tag in ("v8.5.8", "v8.6.0-beta.1", "v8.6.0-beta", "v8.6.0-rc.1", "v8.6.0-rc"):
            self.assertEqual((runs("app", tag), runs("release", tag), runs("addon", tag)), (True, True, False), tag)
        for tag in ("v1.0.3-lights", "v1.0.0-recordcheck", "v1.0.1-race"):
            self.assertEqual((runs("app", tag), runs("release", tag), runs("addon", tag)), (False, False, True), tag)


class BackupTests(unittest.TestCase):
    def test_a_damaged_runs_file_doesnt_spoil_the_backup(self) -> None:
        here = Path(tempfile.mkdtemp())
        (here / "runs.json").write_text("{broken", encoding="utf-8")
        (here / "deaths.json").write_text('{"levels": {}}', encoding="utf-8")
        out = here / "b.gdqbackup"
        cfg = {**json.loads(json.dumps(config.DEFAULT_CONFIG)), "mute_at_percent": 61.0}
        made = backup.export_backup(out, cfg, here, "8.5.8")
        self.assertIn("your runs", backup.damaged_note(made))
        info = backup.read_backup(out)
        self.assertFalse(info["has_runs"])
        self.assertIn("your runs", backup.damaged_note(info))
        # On another PC: everything else comes in, and that PC's own runs stay.
        there = Path(tempfile.mkdtemp())
        (there / "runs.json").write_text('{"levels": {"mine": {}}}', encoding="utf-8")
        (there / "config.json").write_text(json.dumps(config.DEFAULT_CONFIG), encoding="utf-8")
        backup.stage_restore(out, there)
        self.assertTrue(backup.apply_pending_restore(there))
        self.assertEqual(json.loads((there / "config.json").read_text(encoding="utf-8"))["mute_at_percent"], 61.0)
        self.assertEqual(json.loads((there / "runs.json").read_text(encoding="utf-8")), {"levels": {"mine": {}}})
        self.assertEqual(json.loads((there / "deaths.json").read_text(encoding="utf-8")), {"levels": {}})

    def test_a_backup_from_before_with_a_damaged_part_opens_too(self) -> None:
        import zipfile

        here = Path(tempfile.mkdtemp())
        good = here / "good.gdqbackup"
        (here / "runs.json").write_text('{"levels": {}}', encoding="utf-8")
        backup.export_backup(good, json.loads(json.dumps(config.DEFAULT_CONFIG)), here, "8.5.7")
        old = here / "old.gdqbackup"
        with zipfile.ZipFile(good) as a, zipfile.ZipFile(old, "w") as b:
            for name in a.namelist():
                b.writestr(name, b"{broken" if name == "runs.json" else a.read(name))
        self.assertIn("your runs", backup.damaged_note(backup.read_backup(old)))


class ClipTests(unittest.TestCase):
    def test_the_recording_a_clip_was_asked_for_in(self) -> None:
        folder = Path(tempfile.mkdtemp())
        first, second = folder / "first.mkv", folder / "second.mkv"
        for f in (first, second):
            f.write_bytes(b"x")
        os.utime(first, (2000.0, 2000.0))    # last written when it was stopped
        os.utime(second, (3000.0, 3000.0))
        made = {first: 1000.0, second: 2010.0}
        with patch.object(obs_clips, "_made_at", side_effect=lambda p: made.get(Path(p))):
            self.assertEqual(obs_clips.recording_with(str(second), 1500.0), str(first))
            self.assertEqual(obs_clips.recording_with(str(second), 2500.0), str(second))
            self.assertEqual(obs_clips.recording_with(str(second), 500.0), "")     # (deleted, or somewhere else)
        with patch.object(obs_clips, "_made_at", return_value=None):              # (not known here: as before)
            self.assertEqual(obs_clips.recording_with(str(second), 500.0), str(second))


class CommunityTests(AppCase):
    def test_a_second_pc_doesnt_take_you_off_the_leaderboard(self) -> None:
        app = self.app()   # (a new PC: the switch was never touched)
        kept = {"gdquiet_leaderboard": True}
        with patch.object(online_api, "allowed", return_value=True), patch.object(app.auth, "user_id", return_value="u"), \
                patch.object(app.auth, "account_data", side_effect=kept.get), \
                patch.object(app.auth, "save_account_data", side_effect=lambda k, v: kept.update({k: v}) or True) as save:
            app._sync_leaderboard()
            save.assert_not_called()
            self.assertTrue(app.cfg["leaderboard_public"], "the switch shows what the account says")
            # Turned off here on purpose: the account follows.
            app.set_setting("leaderboard_public", False)
            self.assertTrue(wait_for(lambda: kept["gdquiet_leaderboard"] is False))
            self.assertTrue(wait_for(lambda: not app.cfg["leaderboard_to_save"]))

    def test_turned_off_while_signed_out_counts_too(self) -> None:
        app = self.app(leaderboard_public=True)
        with patch.object(app.auth, "user_id", return_value=None):
            app.set_setting("leaderboard_public", False)
        kept = {"gdquiet_leaderboard": True}
        with patch.object(online_api, "allowed", return_value=True), patch.object(app.auth, "user_id", return_value="u"), \
                patch.object(app.auth, "account_data", side_effect=kept.get), \
                patch.object(app.auth, "save_account_data", side_effect=lambda k, v: kept.update({k: v}) or True):
            app._sync_leaderboard()
        self.assertEqual(kept, {"gdquiet_leaderboard": False})

    def test_both_of_two_news_posts_are_told(self) -> None:
        app = self.app(news_seen="1")
        shown: list[str] = []
        app.tray_icon = type("Icon", (), {"notify": staticmethod(lambda text, head: shown.append(text))})()
        items = {"items": [{"id": "3", "text": "second"}, {"id": "2", "text": "first"}]}
        with patch.object(online_api, "enabled", return_value=True), patch.object(online_api, "get_json", return_value=items), \
                patch.object(app, "_window_out_of_sight", return_value=True), patch.object(app, "_game_in_front", return_value=False):
            app._check_news()
            self.assertEqual(shown, ["first", "second"])
            shown.clear()
            for n in (1, 2, 3):   # (a quick run of bests is still one)
                app._notify("best", "New best!", str(n))
            self.assertEqual(shown, ["1"])

    def test_your_own_add_on_vote_is_asked_for(self) -> None:
        app = self.app()
        asked: list = []

        def urlopen(req, timeout=0):
            asked.append(req)
            raise OSError("not in a test")

        import app_addons

        with patch.dict(os.environ), patch.object(online_api, "enabled", return_value=True), \
                patch.object(online_api, "allowed", return_value=True), \
                patch.object(app_addons.urllib.request, "urlopen", side_effect=urlopen), \
                patch.object(app.auth, "user_id", return_value="u") as user, patch.object(app.auth, "access_token", return_value="tok"):
            os.environ.pop("GDQUIET_NO_DOWNLOADS", None)
            for signed_in, header in ((True, "Bearer tok"), (False, None)):
                user.return_value = "u" if signed_in else None
                asked.clear()
                app._addon_confidence, app._addon_confidence_at, app._addon_confidence_busy = None, float("-inf"), False
                app._addons_confidence()
                self.assertTrue(wait_for(lambda: asked and not app._addon_confidence_busy))
                self.assertEqual(asked[0].get_header("Authorization"), header)


class CrashTests(AppCase):
    def test_a_crash_while_offline_is_sent_later(self) -> None:
        app = self.app(send_crash_reports=True)
        diagnostics.take_pending_crashes()
        self.addCleanup(diagnostics.take_pending_crashes)
        diagnostics.put_back_pending_crashes(["Traceback one", "Traceback two"])
        with patch.object(online_api, "allowed", return_value=True):
            with patch.object(online_api, "post_json", side_effect=OSError("offline")) as post:
                self.assertEqual(app._send_crashes(), 0)
                self.assertEqual(post.call_count, 1)   # (offline: the second isn't tried either)
            sent: list[str] = []
            with patch.object(online_api, "post_json", side_effect=lambda url, body, *a, **k: sent.append(body["report"]) or {}):
                self.assertEqual(app._send_crashes(), 2)
            self.assertIn("Traceback one", sent[0])
            # Refused by the helper: not tried for ever.
            diagnostics.put_back_pending_crashes(["Traceback three"])
            refused = urllib.error.HTTPError("https://x", 413, "too big", {}, None)
            with patch.object(online_api, "post_json", side_effect=refused):
                app._send_crashes()
        self.assertEqual(diagnostics.take_pending_crashes(), [])


class TrackerTests(AppCase):
    def test_reconnecting_google_turns_it_on_again(self) -> None:
        app = self.app(tracker_enabled=True, tracker_sheet_id="S1")
        app.tracker_disconnect_google()
        self.assertFalse(app.cfg["tracker_enabled"])
        with patch.object(app, "_set_secret"), patch.object(sheets_sync, "sign_in", return_value="r"):
            app.tracker_connect_google()
            self.assertTrue(wait_for(lambda: app._tracker_signing_in is None))
        self.assertTrue(app.cfg["tracker_enabled"])
        self.assertIn("keeps your sheet updated again", app._tracker_status)
        other = self.app()
        with patch.object(other, "_set_secret"), patch.object(sheets_sync, "sign_in", return_value="r"):
            other.tracker_connect_google()
            self.assertTrue(wait_for(lambda: other._tracker_signing_in is None))
        self.assertFalse(other.cfg["tracker_enabled"])
        self.assertIn("make a sheet", other._tracker_status)

    def test_names_google_would_change_are_written_as_text(self) -> None:
        for name in ("007", "1e5", "May 5", "TRUE", "false", "=1+1", "+1", "-", "3/4", "#N/A", "'quoted"):
            self.assertEqual(sheets_sync._as_text(name), "'" + name)
        for name in ("Bloodbath", "Sonic Wave", "Ночь"):
            self.assertEqual(sheets_sync._as_text(name), name)
        rows: list[list] = []
        lv = {"key": "k", "name": "007", "level_id": "1", "best": 40.0, "sp_start": None, "attempts": 3,
              "gd_attempts": None, "difficulty": None, "beaten": False}
        opts = {"add": "played", "best": True, "startpos": False, "attempts": False, "difficulty": False}
        plan = sheets_sync.plan_sync(["Level", "Best"], rows, [lv], opts, {}, "Sheet1")
        self.assertEqual(plan["data"][0]["values"], [["'007"]])
        # Read back (Google doesn't show the apostrophe): found, not added again.
        self.assertEqual(sheets_sync.plan_sync(["Level", "Best"], [["007", "40"]], [lv], opts, plan["memory"], "Sheet1")["added"], 0)


class PresenceTests(AppCase):
    def test_it_comes_back_after_discord_restarts(self) -> None:
        app = self.app(discord_presence=True)
        sent: list[float] = []
        broken = [False]

        class Discord:
            def __init__(self, _id): pass

            def set(self, _w):
                if broken[0]:
                    broken[0] = False
                    raise OSError("the pipe is gone")
                sent.append(now[0])

            def close(self): pass

        now = [100000.0]
        app._presence = None
        app._presence_shown, app._presence_sent_at, app._presence_failed_at = None, 0.0, 0.0
        with patch.object(app, "_presence_wanted", return_value={"details": "In the menus"}), \
                patch.object(app_presence.presence, "Presence", Discord):
            for step in range(0, 300, 3):
                now[0] = 100000.0 + step
                if step == 90:
                    broken[0] = True    # (Discord was closed and opened again)
                app._presence_tick(now[0])
        self.assertTrue(any(100090.0 < t <= 100200.0 for t in sent), sent)
        self.assertLess(len(sent), 10)


class SmallTests(AppCase):
    def test_saving_heart_rate_twice_says_to_wait(self) -> None:
        app = self.app()
        busy = urllib.error.HTTPError("https://x", 429, "busy", {}, None)
        with patch.object(online_api, "allowed", return_value=True), patch.object(online_api, "post_json", side_effect=busy):
            app.heart_save_online()
        self.assertIn("Wait a minute", app._footer_message)
        self.assertNotIn("429", app._footer_message)

    def test_a_second_language_pick_is_downloaded_after_the_first(self) -> None:
        app = self.app()
        first, second = list(languages.DOWNLOADED)[:2]
        got: list[str] = []
        go = threading.Event()

        def download(code, version):
            got.append(code)
            go.wait(5)
            return {"strings": {}, "version": version}

        with patch.object(languages, "load_pack", return_value=None), patch.object(languages, "download_pack", side_effect=download):
            app.set_setting("language", first)
            self.assertTrue(wait_for(lambda: got == [first]))
            app.set_setting("language", second)
            go.set()
            self.assertTrue(wait_for(lambda: got == [first, second] and not app._lang_busy), got)
            time.sleep(0.1)
        self.assertEqual(got, [first, second])

    def test_a_refused_change_is_counted(self) -> None:
        app = self.app()
        n = app.get_state()["refusals"]
        self.assertGreater(app.add_level("Test", None, "12a")["refusals"], n)
        n = app.get_state()["refusals"]
        st = app.add_level("Test", "40", "12")
        self.assertEqual(st["refusals"], n)
        key = next(iter(app.cfg["level_profiles"]))
        self.assertGreater(app.set_level_threshold(key, "abc")["refusals"], n)
        self.assertEqual(app.cfg["level_profiles"][key]["mute_at_percent"], 40.0)


class LanguageTests(unittest.TestCase):
    def test_what_add_ons_say_about_themselves_is_translated(self) -> None:
        for code in I.LANGS:
            table = I.load_table(code)
            for manifest in sorted((ROOT / "addons").glob("*/addon.json")):
                man = json.loads(manifest.read_text(encoding="utf-8"))
                for text in (man["name"], man["description"], man.get("beta_reason"), *(man.get("requires") or [])):
                    if text:
                        self.assertIn(text, table, f"{code}: {manifest.parent.name}")

    def test_messages_players_see_are_translated(self) -> None:
        for code in I.LANGS:
            table = I.load_table(code)
            for text in ("Not in a level.", "Loading the level...", "Couldn't open Geometry Dash for reading.",
                         "Waiting for the % to show up...", "No open windows detected. Open an app and click Refresh windows.",
                         "Your recording output isn't connected.", "Google signed GD Quiet out. Connect Google again."):
                self.assertIn(text, table, code)

    def test_every_add_on_entry_keeps_its_blanks(self) -> None:
        def parts(text):
            return sorted(re.findall(r"\{\d+\}", text)), sorted(re.findall(r"</?\d+/?>", text))

        for path in sorted((ROOT / "addons").glob("*/ui/i18n/*.json")):
            for key, value in json.loads(path.read_text(encoding="utf-8")).items():
                self.assertEqual(parts(key), parts(value), f"{path}: {key!r}")


@unittest.skipUnless(shutil.which("node"), "Node.js isn't installed")
class PageTests(unittest.TestCase):
    def node(self, script: str, *args: str):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "t.js"
            path.write_text(script, encoding="utf-8")
            out = subprocess.run(["node", str(path), *args], capture_output=True, text=True, encoding="utf-8", timeout=60)
        self.assertEqual(out.returncode, 0, out.stderr)
        return json.loads(out.stdout)

    def test_no_half_translated_sentences(self) -> None:
        got = self.node(r"""
const fs = require("fs"), vm = require("vm");
const none = { observe() {}, disconnect() {} };
const ctx = { console, document: { documentElement: {}, body: null, addEventListener() {} }, window: {},
  localStorage: { getItem: () => null, setItem() {} }, NodeFilter: {}, MutationObserver: function () { return none; },
  api: () => null, $: () => null };
vm.createContext(ctx);
vm.runInContext(fs.readFileSync(process.argv[2], "utf8") + `
i18nTable = i18nBuild({ "Copied {0}": "Copiado {0}", "Couldn't send it: {0}": "No se pudo enviar: {0}", "Best on {0}": "Récord en {0}" });
out = [i18nLookup("Copied 7"), i18nLookup("Copied 7: send it to your friends."), i18nLookup("Couldn't send it: no. Try later, please."),
       i18nLookup("Best on What A Level")];`, ctx);
console.log(JSON.stringify(ctx.out));
""", str(UI / "app-i18n.js"))
        self.assertEqual(got, ["Copiado 7", None, "No se pudo enviar: no. Try later, please.", "Récord en What A Level"])

    def test_percentages_keep_their_decimals(self) -> None:
        source = (UI / "app.js").read_text(encoding="utf-8")
        func = re.search(r"function shortPct\(value\) \{.*?\n\}", source, re.S).group(0)
        self.assertEqual(self.node(func + "\nconsole.log(JSON.stringify([62.5, 63, '33.3333333', 0].map(shortPct)));"), [62.5, 63, 33.333, 0])
        state = (UI / "app-state.js").read_text(encoding="utf-8")
        self.assertIn("const threshold = shortPct(", state)
        self.assertNotIn("Math.round(lvl.level_pct)", state)

    def test_only_an_active_hotkey_is_green(self) -> None:
        state = (UI / "app-state.js").read_text(encoding="utf-8")
        tests = re.findall(r'classList\.toggle\("ok", (/[^/]+/i)\.test\(state\.(?:watch|mute_here)_hotkey_status', state)
        self.assertEqual(len(tests), 2)
        for rx in tests:
            self.assertEqual(self.node(f"const r = {rx}; console.log(JSON.stringify(['Active (Global)', 'Inactive', 'Active', ''].map((s) => r.test(s))));"),
                             [True, False, True, False])

    def test_saved_only_shows_when_it_was(self) -> None:
        source = (UI / "app.js").read_text(encoding="utf-8")
        start = source.index("let mutateRefused")
        pieces = [re.search(r"let mutateRefused.*?\n\}\n", source[start:], re.S).group(0),
                  re.search(r"async function mutate\(fn\) \{.*?\n\}\n", source, re.S).group(0)]
        got = self.node("""
let shown = 0, savedHideTimer = null, mutationEpoch = 0, activeMutations = 0, latestState = { refusals: 2 };
const document = { querySelectorAll: () => { shown += 1; return []; } };
const api = () => ({});
const applyState = (s) => { latestState = s; };
""" + "\n".join(pieces) + """
(async () => {
  const seen = [];
  for (const n of [3, 3, 4, 4]) {
    shown = 0;
    await mutate(async () => ({ refusals: n }));
    flashSaved();
    seen.push(shown > 0);
  }
  await mutate(async () => ({ refusals: 5 }));
  await new Promise((r) => setTimeout(r, 5));
  shown = 0; flashSaved(); seen.push(shown > 0);   // (something else, later)
  console.log(JSON.stringify(seen));
  process.exit(0);
})();
""")
        self.assertEqual(got, [False, True, False, True, True])

    def test_a_testers_note_and_the_switches(self) -> None:
        addons = (UI / "app-addons.js").read_text(encoding="utf-8")
        body = addons[addons.index("function adInfo("):addons.index("function adInfoClose(")]
        self.assertLess(body.index("[data-ad-test-note]"), body.index("body.replaceChildren("), "what's typed is read before it's drawn again")
        self.assertIn("field.value = note.text", body)
        app = (UI / "app.js").read_text(encoding="utf-8")
        self.assertIn('setAttribute("aria-checked", on)', app)
        self.assertIn("switchesWatch();", (UI / "app-start.js").read_text(encoding="utf-8"))

    def test_a_failed_online_restore_can_be_tried_again(self) -> None:
        source = (UI / "app-backup.js").read_text(encoding="utf-8")
        self.assertGreaterEqual(source.count("cbRestoreDisarm("), 2)


if __name__ == "__main__":
    unittest.main()
