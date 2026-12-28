"""GD Quiet's Cloudflare helper (release info, R2 downloads, reports) and the online level lookup."""

from __future__ import annotations

import hashlib
import io
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
import urllib.error
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

APP_DIR = Path(__file__).resolve().parent.parent / "app"
sys.path.insert(0, str(APP_DIR))
import _isolation  # noqa: E402,F401  (temp APPDATA, no log file, no game access, no online calls)

import config  # noqa: E402
import launcher  # noqa: E402
import level_lookup  # noqa: E402
import online_api  # noqa: E402
import updater  # noqa: E402

GITHUB_DL = f"https://github.com/{updater.GITHUB_REPO}/releases/download/"


class Resp(io.BytesIO):
    def __init__(self, data: bytes) -> None:
        super().__init__(data)
        self.headers = {"Content-Length": str(len(data))}

    def __enter__(self):
        return self

    def __exit__(self, *args):
        self.close()


def release(tag: str, data: bytes, name: str = "GDQuiet-Setup.exe", mirror: bool = True) -> dict:
    asset = {
        "name": name,
        "size": len(data),
        "digest": "sha256:" + hashlib.sha256(data).hexdigest(),
        "browser_download_url": f"{GITHUB_DL}{tag}/{name}",
    }
    if mirror:
        asset["mirror_url"] = f"{online_api.DOWNLOAD_PREFIX}{tag}/{name}"
    return {"tag_name": tag, "html_url": "https://example/r", "body": "notes", "assets": [asset]}


class HelperOn:
    """Turns the Cloudflare helper back on for one test (the tests keep it off)."""

    def __enter__(self):
        self._old = os.environ.pop("GDQUIET_NO_ONLINE_API", None)
        online_api.note_success()                                   # no skip left by another test
        (launcher.data_dir() / launcher.API_DOWN_FILE).unlink(missing_ok=True)

    def __exit__(self, *args):
        if self._old is not None:
            os.environ["GDQUIET_NO_ONLINE_API"] = self._old


class UpdaterTests(unittest.TestCase):
    def test_update_check_asks_the_helper_first(self) -> None:
        exe = b"MZ" + b"x" * 100
        latest = release("v99.0.0", exe)
        seen: list[str] = []

        def urlopen(req, timeout=None):
            url = req.full_url if hasattr(req, "full_url") else str(req)
            seen.append(url)
            return Resp(json.dumps([latest] if url == online_api.RELEASES_URL else latest).encode())

        with HelperOn(), patch("urllib.request.urlopen", side_effect=urlopen):
            info = updater.check_for_update(current_version="1.0.0")
        self.assertEqual(seen[0], online_api.LATEST_URL)
        self.assertFalse(any("api.github.com" in u for u in seen))
        self.assertTrue(info.update_available)
        self.assertEqual(info.mirror_url, latest["assets"][0]["mirror_url"])

    def test_update_check_falls_back_to_github(self) -> None:
        exe = b"MZ" + b"y" * 50
        latest = release("v99.0.0", exe, mirror=False)
        seen: list[str] = []

        def urlopen(req, timeout=None):
            url = req.full_url
            seen.append(url)
            if url.startswith(online_api.API_BASE):
                raise urllib.error.URLError("helper down")
            return Resp(json.dumps(latest).encode())

        with HelperOn(), patch("urllib.request.urlopen", side_effect=urlopen):
            info = updater.check_for_update(current_version="1.0.0")
        self.assertTrue(info.update_available)
        self.assertTrue(any("api.github.com" in u for u in seen))
        self.assertEqual(info.mirror_url, "")

    def test_mirror_urls_from_elsewhere_are_ignored(self) -> None:
        latest = release("v99.0.0", b"MZ1")
        latest["assets"][0]["mirror_url"] = "https://evil.example/dl/GDQuiet-Setup.exe"
        with patch("urllib.request.urlopen", return_value=Resp(json.dumps(latest).encode())):
            info = updater.check_for_update(current_version="1.0.0")
        self.assertEqual(info.mirror_url, "")

    def test_download_uses_the_mirror_and_still_checks_sha256(self) -> None:
        good = b"MZ" + b"z" * 200
        info = updater.UpdateInfo(
            current_version="1.0.0", latest_version="99.0.0", tag_name="v99.0.0", update_available=True,
            download_url=f"{GITHUB_DL}v99.0.0/GDQuiet-Setup.exe", release_url="", asset_name="GDQuiet-Setup.exe",
            size_bytes=len(good), sha256=hashlib.sha256(good).hexdigest(), release_notes="", is_installer=True,
            mirror_url=f"{online_api.DOWNLOAD_PREFIX}v99.0.0/GDQuiet-Setup.exe",
        )
        with tempfile.TemporaryDirectory() as tmp:
            target = Path(tmp) / "GDQuiet.exe"
            seen: list[str] = []

            def urlopen(req, timeout=None):
                seen.append(req.full_url)
                return Resp(good)

            with HelperOn(), patch("urllib.request.urlopen", side_effect=urlopen):
                staged = updater.download_update(info, target)
            self.assertEqual(seen, [info.mirror_url])
            self.assertEqual(staged.read_bytes(), good)

            # A tampered mirror copy fails the check, and GitHub's copy is used instead.
            seen.clear()

            def tampered(req, timeout=None):
                seen.append(req.full_url)
                return Resp(b"MZ" + b"!" * 200 if req.full_url.startswith(online_api.API_BASE) else good)

            with HelperOn(), patch("urllib.request.urlopen", side_effect=tampered):
                staged = updater.download_update(info, target)
            self.assertEqual(seen, [info.mirror_url, info.download_url])
            self.assertEqual(staged.read_bytes(), good)


class LauncherTests(unittest.TestCase):
    def test_launcher_reads_the_helper_then_github(self) -> None:
        releases = [release("v99.0.0", b"PK", name=launcher.APP_ASSET)]
        seen: list[str] = []

        def urlopen(req, timeout=None):
            seen.append(req.full_url)
            return Resp(json.dumps(releases).encode())

        with HelperOn(), patch("urllib.request.urlopen", side_effect=urlopen):
            self.assertEqual(launcher.fetch_releases(), releases)
        self.assertEqual(seen, [launcher.API_RELEASES_URL])

        seen.clear()

        def helper_down(req, timeout=None):
            seen.append(req.full_url)
            if req.full_url.startswith(launcher.API_BASE):
                raise urllib.error.URLError("down")
            return Resp(json.dumps(releases).encode())

        with HelperOn(), patch("urllib.request.urlopen", side_effect=helper_down):
            self.assertEqual(launcher.fetch_releases(), releases)
        self.assertEqual(seen, [launcher.API_RELEASES_URL, launcher.RELEASES_URL])

    def test_launcher_downloads_from_the_mirror_with_the_checksum(self) -> None:
        data = b"PK" + b"a" * 300
        picked = launcher.pick_release([release("v99.0.0", data, name=launcher.APP_ASSET)], "1.0.0", False)
        assert picked is not None
        self.assertTrue(picked["mirror"].startswith(launcher.API_DOWNLOAD_PREFIX))
        with tempfile.TemporaryDirectory() as tmp:
            seen: list[str] = []

            def urlopen(req, timeout=None):
                seen.append(req.full_url)
                return Resp(b"PK" + b"b" * 300 if req.full_url == picked["mirror"] else data)

            with HelperOn(), patch("urllib.request.urlopen", side_effect=urlopen):
                out = launcher.download(picked, Path(tmp) / launcher.APP_ASSET)
            self.assertEqual(seen, [picked["mirror"], picked["url"]])   # bad mirror copy: GitHub's
            self.assertEqual(out.read_bytes(), data)

    def test_mirror_from_elsewhere_is_dropped(self) -> None:
        rel = release("v99.0.0", b"PK", name=launcher.APP_ASSET)
        rel["assets"][0]["mirror_url"] = "https://evil.example/x.zip"
        picked = launcher.pick_release([rel], "1.0.0", False)
        assert picked is not None
        self.assertEqual(picked["mirror"], "")


class LevelLookupTests(unittest.TestCase):
    BLOODBATH = (
        "1:10565740:2:Bloodbath:5:3:6:503085:8:10:9:50:10:200520894:12:0:13:21:14:5708955:17:1:43:6:25::18:10"
        ":19:3206:42:0:45:24746#503085:Riot:37415#1~|~467339"
    )

    def test_parses_gd_answers(self) -> None:
        self.assertEqual(
            level_lookup.parse_level(self.BLOODBATH),
            {"id": 10565740, "name": "Bloodbath", "stars": 10, "difficulty": "extreme_demon"},
        )
        def difficulty(text: str) -> str:
            parsed = level_lookup.parse_level(text)
            assert parsed is not None
            return parsed["difficulty"]

        self.assertEqual(difficulty("1:5:2:Lvl:9:40:17::25::18:7"), "harder")
        self.assertEqual(difficulty("1:5:2:Lvl:9:0:18:0"), "unrated")
        self.assertEqual(difficulty("1:5:2:Lvl:25:1"), "auto")
        self.assertIsNone(level_lookup.parse_level("-1"))

    def test_each_level_is_asked_once_and_cached(self) -> None:
        calls: list[int] = []

        def fetch(level_id: int):
            calls.append(level_id)
            return {"id": level_id, "name": "X", "stars": 10, "difficulty": "extreme_demon"}

        with tempfile.TemporaryDirectory() as tmp:
            lookup = level_lookup.LevelLookup(Path(tmp), fetch=fetch)
            got: list[dict] = []
            self.assertTrue(lookup.request("10565740", got.append))
            for t in __import__("threading").enumerate():
                if t is not __import__("threading").current_thread() and t.daemon:
                    t.join(timeout=2)
            self.assertEqual(got[0]["difficulty"], "extreme_demon")
            # A fresh LevelLookup reads the saved file: no second request.
            again = level_lookup.LevelLookup(Path(tmp), fetch=fetch)
            got2: list[dict] = []
            again.request(10565740, got2.append)
            self.assertEqual(calls, [10565740])
            self.assertEqual(got2[0]["stars"], 10)
            # GD's own levels aren't on the server.
            self.assertFalse(lookup.request(5, got.append))

    def test_no_real_requests_in_the_tests(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            self.assertFalse(level_lookup.LevelLookup(Path(tmp)).request(10565740, lambda _i: None))


class AppTests(unittest.TestCase):
    def _app(self):
        import web_ui

        stack = [
            patch.object(web_ui, "load_config", return_value=dict(config.DEFAULT_CONFIG)),
            patch.object(web_ui, "save_config"),
            patch.object(web_ui, "list_mute_targets", return_value=[]),
            patch.object(web_ui, "list_open_window_processes", return_value=[]),
            patch.object(web_ui, "ScreenPercentWatcher"),
            patch.object(web_ui.DiscordAuth, "load"),
        ]
        for p in stack:
            p.start()
            self.addCleanup(p.stop)
        app = web_ui.GDQuietWebApp()
        self.addCleanup(app._cleanup_sync)
        return web_ui, app

    def test_send_report_posts_diagnostics_without_the_discord_name(self) -> None:
        web_ui, app = self._app()
        sent: list[dict] = []

        def post(url, body, ua, timeout_s=15.0):
            sent.append({"url": url, **body})
            return {"ok": True, "id": "abcd1234"}

        with HelperOn(), patch.object(app, "get_diagnostics", return_value="x\nDiscord sign-in: Signed in as Cool Name.\ny"), \
                patch.object(online_api, "post_json", side_effect=post):
            res = web_ui.WebApi(app).send_report("lag", "  it lags  ")
        self.assertTrue(res["ok"])
        self.assertIn("abcd1234", res["message"])
        self.assertEqual(sent[0]["url"], online_api.REPORT_URL)
        self.assertEqual((sent[0]["kind"], sent[0]["note"]), ("lag", "it lags"))
        self.assertNotIn("Cool Name", sent[0]["report"])

        err = urllib.error.HTTPError(online_api.REPORT_URL, 429, "slow down", None, None)  # type: ignore[arg-type]
        with HelperOn(), patch.object(online_api, "post_json", side_effect=err):
            res = app.send_report("weird kind", "")
        self.assertFalse(res["ok"])
        self.assertIn("hour", res["message"])

    def test_looked_up_difficulty_fills_the_level_and_its_starting_percent(self) -> None:
        _web_ui, app = self._app()
        key = "id:10565740"
        with app.cfg_lock:
            app.cfg["level_difficulty_start"] = True
            app.cfg["level_difficulty_start_pct"] = {"extreme_demon": 30.0}
            app.cfg["level_profiles"] = {
                key: {"name": "Bloodbath", "level_id": "10565740", "enabled": False,
                      "mute_at_percent": None, "auto_added": True},
            }
        app._active_level_key = key
        app._active_level_difficulty = None
        app._on_level_looked_up(key, {"found": True, "difficulty": "extreme_demon", "stars": 10})
        profile = app.cfg["level_profiles"][key]
        self.assertEqual((profile["difficulty"], profile["stars"]), ("extreme_demon", 10))
        self.assertEqual((profile["mute_at_percent"], profile["enabled"]), (30.0, True))
        self.assertEqual(app._active_level_difficulty, "extreme_demon")

        # A difficulty already known (from game memory) is never replaced.
        app._on_level_looked_up(key, {"found": True, "difficulty": "easy", "stars": 1})
        self.assertEqual(app.cfg["level_profiles"][key]["difficulty"], "extreme_demon")

    def test_lookup_only_without_a_difficulty_and_when_switched_on(self) -> None:
        _web_ui, app = self._app()
        with patch.object(app.level_lookup, "request") as req:
            app._look_up_level_online("id:1", "10565740", "insane", None)       # memory knew it
            app._look_up_level_online("id:1", None, None, None)                 # no level ID
            app._look_up_level_online("id:1", "10565740", None, {"difficulty": "hard", "stars": 4})   # rated
            self.assertEqual(req.call_count, 0)
            app._look_up_level_online("id:1", "10565740", None, {"name": "x"})
            self.assertEqual(req.call_count, 1)
            # A face without stars is unrated (the players' vote): it can still get rated.
            app._look_up_level_online("id:1", "10565740", None, {"difficulty": "hard"})
            self.assertEqual(req.call_count, 2)
            with app.cfg_lock:
                app.cfg["online_level_lookup"] = False
            app._look_up_level_online("id:1", "10565740", None, None)
            self.assertEqual(req.call_count, 2)



@unittest.skipUnless(shutil.which("node"), "Node.js isn't installed")
class RenamedAccountTests(unittest.TestCase):
    def test_each_launcher_gets_links_it_installs(self) -> None:
        script = Path(__file__).resolve().parent / "worker_links.mjs"
        out = subprocess.run(["node", "--no-warnings", str(script)], capture_output=True, text=True, timeout=120)
        self.assertEqual(out.returncode, 0, out.stderr[-4000:])
        self.assertEqual(out.stdout.strip(), "ok")

    def test_a_broken_version_is_held_back_while_going_back_is_on(self) -> None:
        script = Path(__file__).resolve().parent / "worker_go_back.mjs"
        out = subprocess.run(["node", "--no-warnings", str(script)], capture_output=True, text=True, timeout=120)
        self.assertEqual(out.returncode, 0, out.stderr[-4000:])
        self.assertEqual(out.stdout.strip(), "ok")

    def test_patch_notes_are_kept_on_the_helper(self) -> None:
        script = Path(__file__).resolve().parent / "worker_notes.mjs"
        out = subprocess.run(["node", "--no-warnings", str(script)], capture_output=True, text=True, timeout=120)
        self.assertEqual(out.returncode, 0, out.stderr[-4000:])
        self.assertEqual(out.stdout.strip(), "ok")

    def test_launcher_asks_for_new_links(self) -> None:
        self.assertIn("links=2", launcher.API_RELEASES_URL)
        self.assertTrue(launcher.DOWNLOAD_PREFIX.startswith("https://github.com/PCRTest-processes/"))



class HelperNotesTests(unittest.TestCase):
    def ask(self, current: str, latest: str, answer) -> str | None:
        get = {"side_effect": answer} if isinstance(answer, Exception) else {"return_value": answer}
        with patch.object(online_api, "enabled", return_value=True), patch.object(online_api, "get_json", **get):
            return updater.notes_from_helper(current, latest, False)

    def test_skipped_versions_notes_come_from_the_helper(self) -> None:
        seen = []
        notes = [{"version": "7.7.0", "notes": "- Seven"}, {"version": "7.6.0", "notes": ""},
                 {"version": "7.5.0", "notes": "- Five (the one you have)"}]

        def fake(url, *_a, **_k):
            seen.append(url)
            return notes

        with patch.object(online_api, "enabled", return_value=True), patch.object(online_api, "get_json", side_effect=fake):
            text = updater.notes_from_helper("7.5.0", "7.7.0", False)
        self.assertEqual(text, "### v7.7.0\n- Seven\n\n### v7.6.0\n- No notes for this version.")
        for part in ("since=7.5.0", "until=7.7.0", "betas=0", "with_since=1"):
            self.assertIn(part, seen[0])

    def test_one_version_or_nothing_kept(self) -> None:
        both = [{"version": "7.7.0", "notes": "- Seven"}, {"version": "7.6.0", "notes": "- Six"}]
        self.assertEqual(self.ask("7.6.0", "7.7.0", both), "")
        self.assertIsNone(self.ask("7.6.0", "7.7.0", []))
        self.assertIsNone(self.ask("7.6.0", "7.7.0", OSError("down")))

    def test_only_a_list_with_no_version_missing(self) -> None:
        seven = {"version": "7.7.0", "notes": "- Seven"}
        # The newest version's notes not kept there yet: the release list has them all.
        self.assertIsNone(self.ask("7.6.0", "7.8.0", [seven, {"version": "7.6.0", "notes": ""}]))
        # Doesn't reach back to the version you have (older notes not kept there).
        self.assertIsNone(self.ask("5.2.0", "7.7.0", [seven, {"version": "7.6.0", "notes": "- Six"}]))
        # Junk, or as long as the helper ever sends (maybe cut short).
        self.assertIsNone(self.ask("7.6.0", "7.7.0", [seven, "junk", {"version": "7.6.0", "notes": ""}]))
        many = [{"version": f"7.{i}.0", "notes": ""} for i in range(updater.NOTES_MAX, 0, -1)]
        self.assertIsNone(self.ask("7.1.0", f"7.{updater.NOTES_MAX}.0", many))


ROOT = APP_DIR.parent


HAVE_NODE = shutil.which("node") is not None


def node(script: str) -> str:
    out = subprocess.run(["node", "--input-type=module", "-e", script], cwd=ROOT / "cloudflare",
                         capture_output=True, text=True, timeout=60)
    if out.returncode:
        raise AssertionError(out.stderr)
    return out.stdout.strip()


class HelperTests(unittest.TestCase):
    def setUp(self) -> None:
        self._env = os.environ.pop("GDQUIET_NO_ONLINE_API", None)
        online_api.note_success()
        (launcher.data_dir() / launcher.API_DOWN_FILE).unlink(missing_ok=True)

    def tearDown(self) -> None:
        if self._env is not None:
            os.environ["GDQUIET_NO_ONLINE_API"] = self._env
        online_api.note_success()
        (launcher.data_dir() / launcher.API_DOWN_FILE).unlink(missing_ok=True)

    def test_app_skips_an_unreachable_helper_for_a_while(self) -> None:
        with patch("urllib.request.urlopen", side_effect=urllib.error.URLError("blocked")):
            with self.assertRaises(urllib.error.URLError):
                online_api.get_json(online_api.LATEST_URL, "t")
        self.assertFalse(online_api.enabled())
        self.assertTrue(online_api.allowed())     # reports are still sent when asked

    def test_launcher_skips_an_unreachable_helper_for_hours(self) -> None:
        seen: list[str] = []

        class Resp:
            def __init__(self, data: bytes) -> None:
                self.data = data

            def read(self) -> bytes:
                return self.data

            def __enter__(self):
                return self

            def __exit__(self, *a):
                return False

        def urlopen(req, timeout=None):
            seen.append(req.full_url)
            if req.full_url.startswith(launcher.API_BASE):
                self.assertLessEqual(float(timeout or 0), launcher.API_TIMEOUT_S)
                raise urllib.error.URLError("blocked")
            return Resp(b"[]")

        with patch("urllib.request.urlopen", side_effect=urlopen):
            launcher.fetch_releases()
            launcher.fetch_releases()   # the next start: straight to GitHub
        self.assertEqual(sum(u.startswith(launcher.API_BASE) for u in seen), 1)
        self.assertEqual(sum(u == launcher.RELEASES_URL for u in seen), 2)


class WorkerTagOrderTests(unittest.TestCase):
    @unittest.skipUnless(shutil.which("node"), "Node.js isn't installed")
    def test_7_beta_10_is_after_beta_2(self) -> None:
        script = ("import('./src/index.js').then(m => { const c = m.compareTags;"
                  " console.log([c('v6.8.0-beta.10','v6.8.0-beta.2') > 0, c('v6.8.0','v6.8.0-beta.9') > 0,"
                  " c('v6.8.0-rc-2','v6.8.0-rc-1') > 0, c('v6.7.10','v6.7.9') > 0].join(',')); })")
        out = subprocess.run(["node", "-e", script], cwd=APP_DIR.parent / "cloudflare", capture_output=True, text=True,
                             timeout=60)
        self.assertEqual(out.stdout.strip(), "true,true,true,true", out.stderr)


@unittest.skipUnless(HAVE_NODE, "Node.js isn't installed")
class WorkerSourceTests(unittest.TestCase):
    def test_1_and_2_missing_values_stay_missing(self) -> None:
        # cleanHeart and num aren't exported: check the source does what the fix says,
        # and run the same expressions.
        src = (ROOT / "cloudflare" / "src" / "index.js").read_text(encoding="utf-8")
        self.assertEqual(src.count('if (v === null || v === undefined || v === "" || typeof v === "boolean") return null;'), 2)
        got = node('const num=(v,lo,hi)=>{if (v === null || v === undefined || v === "" || typeof v === "boolean") return null;'
                   ' const n=Number(v); return Number.isFinite(n)&&n>=lo&&n<=hi?n:null;};'
                   ' console.log(JSON.stringify([num(null,0,9),num(undefined,0,9),num(0,0,9),num("5",0,9)]))')
        self.assertEqual(got, "[null,null,0,5]")

    def test_12_download_link_checks_the_installer(self) -> None:
        got = node("import('./src/index.js').then(m => console.log(JSON.stringify(m.COMPONENTS.find(c => c[0] === 'download-link'))))")
        self.assertEqual(json.loads(got)[2], ["installer"])

    def test_13_and_15_and_8_in_the_source(self) -> None:
        src = (ROOT / "cloudflare" / "src" / "index.js").read_text(encoding="utf-8")
        self.assertIn("row.updated_at > now - HEART_UPDATE_GAP_S", src)                     # 13
        self.assertIn("status=INVESTIGATING,IDENTIFIED,MONITORING", src)                    # 15
        self.assertIn("releases/tags/installer", src)                                       # 8 (Worker)


@unittest.skipUnless(HAVE_NODE, "Node.js isn't installed")
class WorkerErrorTests(unittest.TestCase):
    def test_an_unexpected_error_says_internal_and_nothing_more(self) -> None:
        # What went wrong goes to the Worker's log, never to whoever asked: the message can
        # name tables, bindings and other inner workings.
        got = node(
            "globalThis.caches = { get default() { throw new Error('D1_ERROR: no such table: secret_things'); } };"
            "const m = await import('./src/index.js');"
            "console.error = () => {};"
            "const r = await m.default.fetch(new Request('https://x/v1/releases'), {}, { waitUntil() {} });"
            "console.log(JSON.stringify([r.status, await r.text()]));")
        status, body = json.loads(got)
        self.assertEqual(status, 500)
        self.assertEqual(json.loads(body), {"error": "internal"})
        self.assertNotIn("secret_things", body)


if __name__ == "__main__":
    unittest.main()
