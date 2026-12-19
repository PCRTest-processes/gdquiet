"""8.3.4: fixes from a code review of 8.3.3 (online backup, update and beta packs, the
game search, the crash alerts and the restore safety copy)."""

from __future__ import annotations

import hashlib
import json
import os
import shutil
import sys
import tempfile
import time
import unittest
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "app"))
sys.path.insert(0, str(Path(__file__).resolve().parent))

import _isolation  # noqa: E402,F401

import backup  # noqa: E402
import beta_overlay  # noqa: E402
import beta_packs  # noqa: E402
import config  # noqa: E402
import memory_reader  # noqa: E402
import settings_cloud as sc  # noqa: E402
from test_beta_packs import Fresh  # noqa: E402
from test_settings_cloud import FakeAuth, Server  # noqa: E402


class OnlineBackupTests(unittest.TestCase):
    def setUp(self) -> None:
        self.dir = Path(tempfile.mkdtemp())
        self.cfg = dict(config.DEFAULT_CONFIG, mute_at_percent=62)
        self.t = [1000.0]
        self.server = Server()
        self.auth = FakeAuth()
        for p in (patch.object(sc.level_sync, "_request", side_effect=self.request),
                  patch.object(sc, "supabase_settings", return_value=("https://x.supabase.co", "anon"))):
            p.start()
            self.addCleanup(p.stop)
        self.get_fails = False
        self.cloud = sc.SettingsCloud(self.auth, self.dir, lambda: dict(self.cfg), "8.3.4", clock=lambda: self.t[0])

    def request(self, method, *a, **k):
        if method == "GET" and self.get_fails:
            raise sc.level_sync.SyncError("Supabase returned HTTP 503")
        return self.server.request(method, *a, **k)

    def test_1_a_failed_look_at_the_online_copy_never_saves_over_it(self) -> None:
        self.server.row = {"settings": {"mute_at_percent": 33}, "app_version": "8.3.3", "saved_at": "x"}
        self.get_fails = True
        self.cloud.tick()
        self.t[0] += sc.SETTLE_S * 3
        self.cloud.tick()
        self.assertEqual(self.server.row["settings"], {"mute_at_percent": 33})   # the old PC's copy is still there
        self.get_fails = False
        self.t[0] += sc.CHECK_EVERY_S
        self.cloud.tick()                         # now it can look: a new PC, so it waits for you
        self.assertEqual(self.server.row["settings"], {"mute_at_percent": 33})
        self.assertEqual(self.cloud.status, "choose")

    def test_3_restoring_lets_this_pc_save_by_itself(self) -> None:
        self.server.row = {"settings": {"mute_at_percent": 33}, "app_version": "8.3.3", "saved_at": "x"}
        self.cloud.stage_restore()
        # After the restart, a newer GD Quiet has settings the online copy doesn't: not an exact match.
        cloud = sc.SettingsCloud(self.auth, self.dir, lambda: dict(self.cfg, mute_at_percent=33, new_setting=1),
                                 "8.3.4", clock=lambda: self.t[0])
        cloud.tick()
        self.assertNotEqual(cloud.status, "choose")
        self.assertEqual(self.server.row["settings"].get("new_setting"), 1)

    def test_4_another_account_starts_fresh(self) -> None:
        self.server.row = {"settings": {"mute_at_percent": 33}, "app_version": "8.3.3", "saved_at": "x"}
        self.cloud.tick()
        self.assertIsNotNone(self.cloud.online)
        self.auth.user_id = lambda: "user-2"
        self.server.row = None   # (account B has no copy)
        self.cloud.tick()
        self.assertEqual(self.server.row["settings"]["mute_at_percent"], 62)   # B's own first copy, saved
        self.assertEqual(self.cloud.to_state()["online"]["app_version"], "8.3.4")

    def test_4_signing_out_forgets_the_online_copy(self) -> None:
        self.server.row = {"settings": {"theme": "light"}, "app_version": "8.3.3", "saved_at": "x"}
        self.cloud.tick()
        self.auth.signed_in = False
        self.cloud.tick()
        self.assertIsNone(self.cloud.to_state()["online"])


class RestartNowTests(unittest.TestCase):
    def test_5_a_downloaded_update_pack_means_no_whole_app(self) -> None:
        from test_bug_hunt import make_app
        import app_betas

        w, app, done = make_app(dict(config.DEFAULT_CONFIG))
        self.addCleanup(done)

        def staged(root=None, kind="beta"):
            return {"version": "8.4.0-beta.3", "base": "8.3.5"} if kind == "beta" else {"version": "8.3.5", "base": "8.3.4"}

        with patch.object(beta_packs, "staged", side_effect=staged), \
                patch.object(beta_overlay, "running_version", return_value="8.3.4"), \
                patch.object(beta_overlay, "built_version", return_value="8.3.4"), \
                patch.object(app_betas, "launcher_path", return_value=Path("GDQuiet.exe")), \
                patch.object(app_betas, "restart_through_launcher") as restart, \
                patch.object(app, "_exit_for_update"):
            app.restart_for_beta_pack()
        self.assertEqual(restart.call_args.kwargs["target_tag"], "")


def make(folder: Path, files: dict[str, bytes], version: str, base: str, kind: str) -> None:
    folder.mkdir(parents=True, exist_ok=True)
    listed = {}
    for rel, data in files.items():
        path = folder / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(data)
        listed[rel] = {"sha256": hashlib.sha256(data).hexdigest(), "size": len(data)}
    (folder / "beta.json").write_text(json.dumps({"format": 1, "kind": kind, "version": version, "base": base,
                                                  "files": listed}), encoding="utf-8")


class StartGuardTests(unittest.TestCase):
    """6: a pack GD Quiet can't start with is set aside after two starts that never finished."""

    def setUp(self) -> None:
        self.tmp = Path(tempfile.mkdtemp())
        env = dict(os.environ)
        for k in (beta_overlay.PACK_DIR_ENV, beta_overlay.PATCH_DIR_ENV):
            env.pop(k, None)
        env.update({"LOCALAPPDATA": str(self.tmp / "local"), "APPDATA": str(self.tmp / "roaming")})
        self.env = patch.dict(os.environ, env, clear=True)
        self.env.start()
        self.addCleanup(self.env.stop)
        self.app_dir = self.tmp / "app"
        self.app_dir.mkdir()
        (self.app_dir / "version.txt").write_text("8.3.4", encoding="utf-8")
        for p in (patch.object(beta_overlay, "BUILD_VERSION", "8.3.4"), patch.object(sys, "frozen", True, create=True),
                  patch.object(sys, "executable", str(self.app_dir / "GDQuietApp.exe"))):
            p.start()
            self.addCleanup(p.stop)
        self.root = self.tmp / "local" / "GDQuiet"
        make(self.root / "patch", {"app/sg_mod.py": b""}, "8.3.5", "8.3.4", "patch")

    def start(self):
        with Fresh():
            beta_overlay.activate()
            return dict(beta_overlay.state["patch"])

    def test_a_start_that_finishes_is_fine(self) -> None:
        for _ in range(5):
            self.assertTrue(self.start()["active"])
            beta_overlay.started_ok()
        self.assertEqual((self.app_dir / "version.txt").read_text(encoding="utf-8"), "8.3.5")

    def test_two_unfinished_starts_set_it_aside(self) -> None:
        self.assertTrue(self.start()["active"])   # never got to started_ok()
        self.assertTrue(self.start()["active"])   # again
        third = self.start()
        self.assertFalse(third["active"])
        self.assertIn("set aside", third["reason"])
        self.assertTrue((self.root / "patch.failed").is_dir())
        self.assertEqual(beta_overlay.failed_versions("patch"), {"8.3.5"})
        # The launcher downloads the whole app again: version.txt says the app's own version.
        self.assertEqual((self.app_dir / "version.txt").read_text(encoding="utf-8"), "8.3.4")

    def test_a_new_pack_starts_counting_again(self) -> None:
        self.start()
        shutil.rmtree(self.root / "patch")
        make(self.root / "patch", {"app/sg_mod.py": b"X = 1\n"}, "8.3.6", "8.3.4", "patch")
        self.assertTrue(self.start()["active"])   # (a different version: only one unfinished start with it)
        self.assertTrue(self.start()["active"])

    def test_the_app_wont_download_a_set_aside_version(self) -> None:
        from test_bug_hunt import make_app

        (self.root / beta_overlay.FAILED_FILE).write_text(json.dumps({"patch": ["8.3.5"]}), encoding="utf-8")
        w, app, done = make_app(dict(config.DEFAULT_CONFIG))
        self.addCleanup(done)
        with patch.object(beta_packs, "download") as dl:
            self.assertFalse(app._stage_patch({"version": "8.3.5", "base": "8.3.4", "name": "x"}))
        dl.assert_not_called()

    def test_the_window_says_the_start_worked(self) -> None:
        text = (ROOT / "app" / "web_ui.py").read_text(encoding="utf-8")
        self.assertIn('getattr(beta_overlay, "started_ok", None)', text)


class GameSearchTests(unittest.TestCase):
    def setUp(self) -> None:
        memory_reader.forget_game_pid()
        self.addCleanup(memory_reader.forget_game_pid)

    def test_7_a_failed_search_isnt_not_running_for_the_rules(self) -> None:
        with patch.object(memory_reader.psutil, "process_iter", side_effect=OSError("access denied")):
            with self.assertRaises(OSError):
                memory_reader.find_game_pid("geometrydash.exe", strict=True)
            self.assertIsNone(memory_reader.find_game_pid("geometrydash.exe"))   # (the readers: just "not yet")

    def test_7_a_failed_search_isnt_remembered(self) -> None:
        class Proc:
            info, pid = {"name": "GeometryDash.exe"}, 9

        calls = iter([OSError("vanished"), [Proc()]])

        def procs(_a):
            nxt = next(calls)
            if isinstance(nxt, Exception):
                raise nxt
            return iter(nxt)

        with patch.object(memory_reader.psutil, "process_iter", side_effect=procs):
            self.assertIsNone(memory_reader.find_game_pid("geometrydash.exe"))
            self.assertEqual(memory_reader.find_game_pid("geometrydash.exe"), 9)

    def test_7_the_rules_keep_what_they_knew(self) -> None:
        from test_bug_hunt import make_app

        w, app, done = make_app(dict(config.DEFAULT_CONFIG))
        self.addCleanup(done)
        app._rule_edges["game"] = True
        app._rule_edges["game_checked"] = -1e9
        with patch.object(memory_reader, "find_game_pid", side_effect=OSError("access denied")), \
                patch.object(app, "_rules_event") as event:
            app._rules_tick(time.monotonic())
        self.assertTrue(app._rule_edges["game"])
        self.assertNotIn("game_closes", [c.args[0] for c in event.call_args_list])


class SafetyCopyTests(unittest.TestCase):
    def test_8_both_restores_at_one_start_keep_the_settings_from_before(self) -> None:
        tmp = Path(tempfile.mkdtemp())
        (tmp / "config.json").write_text(json.dumps({"mute_at_percent": 50}), encoding="utf-8")
        (tmp / backup.PENDING_SETTINGS).write_text(json.dumps({"settings": {"mute_at_percent": 33}}), encoding="utf-8")
        self.assertTrue(backup.apply_pending_settings(tmp))
        copies = [p for p in tmp.iterdir() if p.is_dir() and p.name.startswith("before-restore-")]
        self.assertEqual(len(copies), 1)
        self.assertTrue(copies[0].name.endswith("-online"))   # (not the folder a file import uses in the same second)
        self.assertEqual(json.loads((copies[0] / "config.json").read_text(encoding="utf-8")), {"mute_at_percent": 50})


class CrashSpikeTests(unittest.TestCase):
    def test_2_only_published_versions_count(self) -> None:
        src = (ROOT / "cloudflare" / "src" / "index.js").read_text(encoding="utf-8")
        body = src[src.index("async function crashSpike(env"):]
        body = body[:body.index("\n}\n")]
        self.assertIn('String(r.tag_name || "") === `v${version}`', body)
        self.assertIn("if (!published || !best) return { counted: false };", body)


if __name__ == "__main__":
    unittest.main()
