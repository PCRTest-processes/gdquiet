"""8.3.3: settings backed up online through the Discord sign-in (settings_cloud.py), and
put back on another PC at the next start (backup.apply_pending_settings)."""

from __future__ import annotations

import json
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "app"))
sys.path.insert(0, str(Path(__file__).resolve().parent))

import _isolation  # noqa: E402,F401

import backup  # noqa: E402
import config  # noqa: E402
import settings_cloud as sc  # noqa: E402


class FakeAuth:
    def __init__(self, signed_in=True):
        self.signed_in = signed_in

    def access_token(self):
        return "token"

    def user_id(self):
        return "user-1"


class Server:
    """Stands in for Supabase's REST API (one row per user)."""

    def __init__(self):
        self.row = None
        self.calls = []

    def request(self, method, url, key, token, body=None, prefer=""):
        self.calls.append(method)
        if method == "GET":
            return [self.row] if self.row else []
        self.row = {"settings": body["settings"], "app_version": body["app_version"], "saved_at": body["saved_at"]}
        return None


class CloudTests(unittest.TestCase):
    def setUp(self) -> None:
        self.dir = Path(tempfile.mkdtemp())
        self.cfg = dict(config.DEFAULT_CONFIG, mute_at_percent=62, obs_ws_password_enc="SECRET",
                        level_profiles={"id:1": {"name": "Bloodbath"}})
        self.t = [1000.0]
        self.server = Server()
        for p in (patch.object(sc.level_sync, "_request", side_effect=self.server.request),
                  patch.object(sc, "supabase_settings", return_value=("https://x.supabase.co", "anon"))):
            p.start()
            self.addCleanup(p.stop)
        self.cloud = sc.SettingsCloud(FakeAuth(), self.dir, lambda: dict(self.cfg), "8.3.3", clock=lambda: self.t[0])

    def test_saved_without_this_pcs_own_or_the_levels(self) -> None:
        self.cloud.tick()                  # at start: saved straight away
        saved = self.server.row["settings"]
        self.assertEqual(saved["mute_at_percent"], 62)
        self.assertNotIn("obs_ws_password_enc", saved)
        self.assertNotIn("level_profiles", saved)
        self.assertEqual(self.server.row["app_version"], "8.3.3")
        self.assertEqual(self.cloud.status, "saved")

    def test_a_change_waits_until_it_settles(self) -> None:
        self.cloud.tick()
        self.cfg["mute_at_percent"] = 70
        self.t[0] += 5
        self.cloud.tick()
        self.assertEqual(self.server.row["settings"]["mute_at_percent"], 62)   # still being changed
        self.t[0] += sc.SETTLE_S
        self.cloud.tick()
        self.assertEqual(self.server.row["settings"]["mute_at_percent"], 70)

    def test_nothing_changed_nothing_sent(self) -> None:
        self.t[0] += sc.SETTLE_S + 1
        self.cloud.tick()
        posts = self.server.calls.count("POST")
        for _ in range(5):
            self.t[0] += sc.CHECK_EVERY_S
            self.cloud.tick()
        self.assertEqual(self.server.calls.count("POST"), posts)

    def test_back_up_now_doesnt_wait(self) -> None:
        self.cloud.tick()
        self.cfg["mute_at_percent"] = 80
        self.cloud.request_save()
        self.cloud.tick()
        self.assertEqual(self.server.row["settings"]["mute_at_percent"], 80)

    def test_signed_out_or_switched_off_does_nothing(self) -> None:
        self.cloud._auth = FakeAuth(signed_in=False)
        self.t[0] += sc.SETTLE_S + 1
        self.cloud.tick()
        self.assertEqual(self.cloud.status, "signed_out")
        self.cloud._auth = FakeAuth()
        self.cfg["cloud_settings_backup"] = False
        self.cloud.tick()
        self.assertEqual(self.cloud.status, "off")
        self.assertEqual(self.server.calls, [])

    def test_already_online_isnt_sent_again(self) -> None:
        self.server.row = {"settings": backup.cloud_settings(self.cfg), "app_version": "8.3.2", "saved_at": "x"}
        self.t[0] += sc.SETTLE_S + 1
        self.cloud.tick()
        self.assertNotIn("POST", self.server.calls)

    def test_a_new_pc_never_replaces_an_online_copy_by_itself(self) -> None:
        # Signed in on a new PC (default settings): the online copy waits to be restored.
        self.server.row = {"settings": {"mute_at_percent": 33}, "app_version": "8.3.2", "saved_at": "x"}
        self.cloud.tick()
        self.t[0] += sc.SETTLE_S * 3
        self.cloud.tick()
        self.assertEqual(self.server.row["settings"], {"mute_at_percent": 33})
        self.assertEqual(self.cloud.status, "choose")
        self.cloud.request_save()          # Back up now: this PC's settings, on purpose
        self.cloud.tick()
        self.assertEqual(self.server.row["settings"]["mute_at_percent"], 62)
        self.cfg["mute_at_percent"] = 64   # from now on this PC saves by itself
        self.t[0] += sc.SETTLE_S + 1
        self.cloud.tick()
        self.t[0] += sc.SETTLE_S + 1
        self.cloud.tick()
        self.assertEqual(self.server.row["settings"]["mute_at_percent"], 64)

    def test_after_restoring_this_pc_saves_by_itself(self) -> None:
        self.server.row = {"settings": backup.cloud_settings(self.cfg), "app_version": "8.3.2", "saved_at": "x"}
        self.cloud.tick()                  # the same as online (just restored): this PC is known now
        self.cfg["mute_at_percent"] = 71
        self.t[0] += sc.SETTLE_S + 1
        self.cloud.tick()
        self.t[0] += sc.SETTLE_S + 1
        self.cloud.tick()
        self.assertEqual(self.server.row["settings"]["mute_at_percent"], 71)

    def test_an_error_waits_before_trying_again(self) -> None:
        def broken(method, *a, **k):
            if method == "POST":
                raise sc.level_sync.SyncError("Can't reach Supabase")
            return []

        with patch.object(sc.level_sync, "_request", side_effect=broken) as req:
            self.t[0] += sc.SETTLE_S + 1
            self.cloud.tick()
            self.assertEqual(self.cloud.status, "error")
            n = req.call_count
            self.t[0] += sc.CHECK_EVERY_S
            self.cloud.tick()
            self.assertEqual(req.call_count, n)   # (backing off)

    def test_restore_is_put_aside_and_applied_at_the_next_start(self) -> None:
        self.server.row = {"settings": {"mute_at_percent": 33, "theme": "light", "obs_ws_password_enc": "OTHER PC",
                                        "level_profiles": {"x": {}}}, "app_version": "8.3.3", "saved_at": "2026-12-19T00:00:00Z"}
        self.assertEqual(self.cloud.stage_restore(), 4)
        self.assertTrue(self.cloud.to_state()["pending"])
        path = self.dir / "config.json"
        path.write_text(json.dumps({"mute_at_percent": 50, "obs_ws_password_enc": "THIS PC",
                                    "level_profiles": {"id:1": {"name": "Bloodbath"}}}), encoding="utf-8")
        self.assertTrue(backup.apply_pending_settings(self.dir))
        cfg = json.loads(path.read_text(encoding="utf-8"))
        self.assertEqual(cfg["mute_at_percent"], 33)
        self.assertEqual(cfg["theme"], "light")
        self.assertEqual(cfg["obs_ws_password_enc"], "THIS PC")             # this PC's own stays
        self.assertEqual(cfg["level_profiles"], {"id:1": {"name": "Bloodbath"}})   # levels sync on their own
        self.assertFalse((self.dir / backup.PENDING_SETTINGS).exists())
        self.assertTrue(any(p.name.startswith("before-restore-") for p in self.dir.iterdir()))

    def test_no_online_copy_says_so(self) -> None:
        with self.assertRaises(sc.level_sync.SyncError):
            self.cloud.stage_restore()

    def test_cancel(self) -> None:
        self.server.row = {"settings": {"theme": "light"}, "app_version": "", "saved_at": ""}
        self.cloud.stage_restore()
        self.assertTrue(self.cloud.cancel_restore())
        self.assertFalse(backup.apply_pending_settings(self.dir))

    def test_a_damaged_restore_changes_nothing(self) -> None:
        (self.dir / backup.PENDING_SETTINGS).write_text("{nope", encoding="utf-8")
        (self.dir / "config.json").write_text(json.dumps({"mute_at_percent": 50}), encoding="utf-8")
        self.assertFalse(backup.apply_pending_settings(self.dir))
        self.assertEqual(json.loads((self.dir / "config.json").read_text(encoding="utf-8")), {"mute_at_percent": 50})
        self.assertTrue((self.dir / (backup.PENDING_SETTINGS + ".failed")).exists())

    def test_the_start_up_applies_it(self) -> None:
        # (gdquiet.py calls backup.apply_pending_restore before anything is loaded.)
        (self.dir / backup.PENDING_SETTINGS).write_text(json.dumps({"settings": {"theme": "light"}}), encoding="utf-8")
        (self.dir / "config.json").write_text("{}", encoding="utf-8")
        backup.apply_pending_restore(self.dir)
        self.assertEqual(json.loads((self.dir / "config.json").read_text(encoding="utf-8"))["theme"], "light")


class AppTests(unittest.TestCase):
    def test_wired_in(self) -> None:
        from _helpers import make_app

        w, app, done = make_app(dict(config.DEFAULT_CONFIG))
        self.addCleanup(done)
        self.assertIn("cloud", app.get_state()["backup"])
        res = app.cloud_restore()   # (not signed in)
        self.assertFalse(res["ok"])
        html = (Path(__file__).resolve().parent.parent / "app" / "ui" / "index.html").read_text(encoding="utf-8")
        self.assertIn('data-bool-key="cloud_settings_backup"', html)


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


if __name__ == "__main__":
    unittest.main()
