"""Add-ons, each its own download (app/addons.py, app_addons.py, beta_overlay.py): the Add-ons
tab's list (made from the releases' notes), installing, updating and removing them, laying
several over the app at start, the move from beta updates, and the release build's side."""

from __future__ import annotations

import ast
import hashlib
import importlib
import json
import os
import re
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
sys.path.insert(0, str(ROOT / "scripts"))

import _isolation  # noqa: E402,F401

from _helpers import make_app  # noqa: E402

import addons  # noqa: E402
import app_addons  # noqa: E402
import beta_overlay  # noqa: E402
import beta_packs  # noqa: E402
import config  # noqa: E402

ICON = '<svg viewBox="0 0 16 16"><path d="M2 2h12"/></svg>'


def release(addon_id: str, version: str, hooks: int = addons.HOOKS, date: str = "2026-12-22", marker: bool = True, beta: bool = False) -> dict:
    name = f"GDQuiet-Addon-{addon_id}-{version}.zip"
    meta = {"id": addon_id, "name": addon_id.title(), "description": f"The {addon_id} add-on.", "icon": ICON, "hooks": hooks, "beta": beta}
    body = "### What's New\n\n- Better\n\n---\n\n" + (f"<!-- gdquiet-addon {json.dumps(meta)} -->\n" if marker else "")
    return {"tag_name": f"v{version}-{addon_id}", "prerelease": True, "published_at": f"{date}T00:00:00Z", "body": body,
            "assets": [{"name": name, "size": 20_000, "digest": "sha256:" + "a" * 64,
                        "browser_download_url": beta_packs.DOWNLOAD_PREFIX + f"v{version}-{addon_id}/{name}"}]}


def make_addon(folder: Path, addon_id: str, version: str = "1.0.0", hooks: int = addons.HOOKS, files: dict | None = None) -> None:
    """An add-on as GD Quiet keeps it (the release build's pack: beta.json, app/, ui/addons/<id>/)."""
    files = files if files is not None else {
        f"app/zz_{addon_id}_addon.py": f"DEFAULTS = {{'zz_{addon_id}_on': False}}\n\nclass Part:\n    PAGE_METHODS = ('state',)\n\n"
                                       f"    def __init__(self):\n        self.ticks = 0\n\n    def state(self):\n        return {{'id': '{addon_id}'}}\n\n"
                                       f"    def tick(self):\n        self.ticks += 1\n\n\ndef make(app):\n    return Part()\n".encode(),
        f"ui/addons/{addon_id}/view.html": f'<section class="view" id="view-{addon_id}" data-addon="{addon_id}"></section>'.encode(),
    }
    folder.mkdir(parents=True, exist_ok=True)
    listed = {}
    for rel, data in files.items():
        path = folder / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(data)
        listed[rel] = {"sha256": hashlib.sha256(data).hexdigest(), "size": len(data)}
    manifest = {"kind": "addon", "format": addons.FORMAT, "hooks": hooks, "id": addon_id, "name": addon_id.title(),
                "version": version, "entry": f"zz_{addon_id}_addon", "view": "view.html",
                "tab": {"page": addon_id, "label": addon_id.title(), "icon": ICON}, "files": listed}
    (folder / "beta.json").write_text(json.dumps(manifest), encoding="utf-8")


class Fresh:
    """beta_overlay with clean state, its finder taken off sys.meta_path afterwards."""

    def __enter__(self):
        self.saved_state = dict(beta_overlay.state)
        self.saved_ui = beta_overlay._ui_root
        self.meta = list(sys.meta_path)
        return self

    def __exit__(self, *exc):
        sys.meta_path[:] = self.meta
        beta_overlay.state.clear()
        beta_overlay.state.update(self.saved_state)
        beta_overlay._ui_root = self.saved_ui
        addons.reset()
        for name in [n for n in sys.modules if n.startswith("zz_")]:
            del sys.modules[name]


class CatalogTests(unittest.TestCase):
    def test_the_newest_of_each_made_for_these_hooks(self) -> None:
        found = app_addons.catalog([release("lights", "1.0.1"), release("lights", "1.0.0"), release("mic", "1.1.0", hooks=addons.HOOKS + 1),
                                    release("mic", "1.0.0"), {"tag_name": "v8.4.8", "assets": []}])
        self.assertEqual(sorted(found), ["lights", "mic"])
        self.assertEqual(found["lights"]["version"], "1.0.1")
        self.assertEqual(found["mic"]["version"], "1.0.0")                               # (1.1.0 is for newer hooks)
        self.assertEqual((found["lights"]["name"], found["lights"]["notes"], found["lights"]["icon"]), ("Lights", ["Better"], ICON))

    def test_old_beta_add_ons_and_odd_notes_arent_listed(self) -> None:
        old = release("beta", "1.1.0", marker=False)
        wrong_id = release("lights", "1.0.0")
        wrong_id["body"] = wrong_id["body"].replace('"id": "lights"', '"id": "mic"')
        broken = release("mic", "1.0.0")
        broken["body"] = "<!-- gdquiet-addon {not json} -->"
        self.assertEqual(app_addons.catalog([old, wrong_id, broken]), {})

    def test_only_plain_drawings_for_icons(self) -> None:
        self.assertEqual(addons.safe_svg(ICON), ICON)
        for bad in ('<svg onload="x()"></svg>', '<svg><script>x()</script></svg>', '<svg><a href="https://x"/></svg>',
                    '<svg><image href="x.png"/></svg>', '<svg style="background:url(x)"></svg>', "<img src=x>", "", None,
                    # (the review's: "/" in front of an event attribute, and animation that runs one)
                    "<svg/onload=alert(1)></svg>", "<svg><set/onbegin=alert(1) attributeName=x/></svg>",
                    '<svg><animate attributeName="x"/></svg>', '<svg></svg><img src=x onerror=x()>',
                    '<svg><path d="M0 0" fill="url(#a)"/></svg>', '<svg><path d="&#106;avascript:x"/></svg>',
                    '<svg><path d="M1 1"/>text</svg>', "<svg><svg></svg></svg>", '<svg xmlns="http://evil"></svg>'):
            self.assertEqual(addons.safe_svg(bad), "", bad)
        # Written out again from the parts it allows (not passed through as it came).
        self.assertEqual(addons.safe_svg('<svg viewbox="0 0 16 16"  ><path d="M2 2h12" /></svg>'),
                         '<svg viewBox="0 0 16 16"><path d="M2 2h12"/></svg>')


class StoreBase(unittest.TestCase):
    """A GD Quiet with some add-ons out and two on this PC (no tests of its own)."""

    def setUp(self) -> None:
        self.tmp = Path(tempfile.mkdtemp())
        # (its own settings folder too: the older releases are kept in a file there)
        env = patch.dict(os.environ, {"LOCALAPPDATA": str(self.tmp), "APPDATA": str(self.tmp / "roaming")})
        env.start()
        self.addCleanup(env.stop)
        self.w, self.app, done = make_app(dict(config.DEFAULT_CONFIG))
        self.addCleanup(done)
        self.app._beta_releases = [release("lights", "1.0.1"), release("mic", "1.0.0"), release("reel", "1.0.0")]
        self.app._beta_releases_at = 10 ** 9
        saved = beta_overlay.state.get("addons")
        beta_overlay.state["addons"] = [{"id": "lights", "version": "1.0.0", "active": True, "reason": ""},
                                        {"id": "reel", "version": "1.0.0", "active": True, "reason": ""}]
        self.addCleanup(beta_overlay.state.__setitem__, "addons", saved)

    def rows(self) -> dict:
        return {r["id"]: r for r in self.app.get_addon_store()["addons"]}


class StoreTests(StoreBase):
    def test_the_list(self) -> None:
        rows = self.rows()
        self.assertEqual(rows["lights"]["status"], "update")                         # 1.0.0 here, 1.0.1 out
        self.assertEqual((rows["lights"]["installed"], rows["lights"]["latest"]), ("1.0.0", "1.0.1"))
        self.assertEqual(rows["reel"]["status"], "installed")
        self.assertEqual(rows["mic"]["status"], "available")
        self.assertEqual(rows["mic"]["description"], "The mic add-on.")
        self.assertEqual(list(rows)[-1], "mic")                                        # (installed ones first)
        self.assertFalse(self.app.get_addon_store()["restart"])

    def test_install_downloads_it_for_the_next_start(self) -> None:
        with patch.object(self.app, "_start_addon_download") as start:
            self.app.addon_install("mic")
        self.assertEqual(start.call_args.args[0]["version"], "1.0.0")
        self.assertIn("mic", self.app.cfg["addons_wanted"])
        for bad in ("../x", 5, "", "nope"):
            with patch.object(self.app, "_start_addon_download") as start:
                self.app.addon_install(bad)
            start.assert_not_called()
        self.assertEqual(self.app._addon_message, "That add-on isn't available right now.")

    def test_remove_at_the_next_start_and_changing_your_mind(self) -> None:
        self.app.cfg["addons_wanted"] = ["reel", "lights"]
        self.app.addon_remove("reel")
        self.assertEqual(beta_overlay.removing(), {"reel"})
        self.assertEqual(self.app.cfg["addons_wanted"], ["lights"])
        self.assertEqual(self.rows()["reel"]["status"], "removing")
        self.assertTrue(self.app.get_addon_store()["restart"])
        with patch.object(self.app, "_start_addon_download"):
            self.app.addon_install("reel")                                              # (Keep it)
        self.assertEqual(beta_overlay.removing(), set())

    def test_a_downloaded_one_waits_for_a_restart(self) -> None:
        make_addon(beta_overlay.addons_next_dir() / "mic", "mic")
        self.assertEqual(self.rows()["mic"]["status"], "restart")
        self.app.addon_remove("mic")                                                    # (not installed yet: just dropped)
        self.assertFalse((beta_overlay.addons_next_dir() / "mic").exists())
        self.assertEqual(beta_overlay.removing(), set())

    def test_updates_and_wanted_ones_come_with_the_update_check(self) -> None:
        self.app.cfg["addons_wanted"] = ["mic"]                                         # (picked on another PC)
        staged = []
        with patch.object(self.app, "_stage_addon", side_effect=lambda a, quiet=False: staged.append(a["id"]) or True):
            self.app._addons_update()
        self.assertEqual(sorted(staged), ["lights", "mic"])                             # (reel is up to date)
        beta_overlay.set_removing(["lights"])
        staged.clear()
        with patch.object(self.app, "_stage_addon", side_effect=lambda a, quiet=False: staged.append(a["id"]) or True), \
                patch.object(beta_overlay, "failed_versions", return_value={f"1.0.0@{beta_overlay.running_version()}"}):
            self.app._addons_update()
        self.assertEqual(staged, [])                                                    # (going, and mic set aside here)

    def test_the_update_check_asks_for_add_ons(self) -> None:
        import app_updates
        from updater import UpdateInfo

        info = UpdateInfo(current_version="8.9.0", latest_version="8.9.0", tag_name="v8.9.0", update_available=False,
                          download_url="", release_url="", asset_name="", size_bytes=0, sha256="", release_notes="")
        with patch.object(app_updates, "check_for_update", return_value=info) as check, \
                patch.object(self.app, "_refresh_latest_stable_locked"), patch.object(self.app, "_stable_patch_for"), \
                patch.object(self.app, "_addons_update") as update:
            self.app._check_updates_sync(silent=True)
        update.assert_called_once()
        self.assertFalse(check.call_args.kwargs["include_prereleases"])

    def test_downloading_turned_down_and_offline(self) -> None:
        mic = app_addons.catalog([release("mic", "1.0.0")])["mic"]
        with patch.object(beta_packs, "download"), \
                patch.object(beta_packs, "stage", side_effect=beta_packs.PackError("update GD Quiet")) as stage:
            self.assertFalse(self.app._stage_addon(mic))
            self.assertFalse(self.app._stage_addon(mic))                                # (remembered: not downloaded again)
        stage.assert_called_once()
        self.assertEqual(self.app._addon_message, "update GD Quiet")
        reel = app_addons.catalog([release("reel", "1.0.1")])["reel"]
        with patch.object(beta_packs, "download", side_effect=beta_packs.PackError("offline")):
            self.assertIsNone(self.app._stage_addon(reel))                               # (later)
        self.assertNotIn("reel:1.0.1", self.app._addon_refused)
        self.assertEqual(self.app._addon_busy, "")

    def test_the_page_api(self) -> None:
        from web_api import WebApi

        api = WebApi(self.app)
        self.assertIn("addons", api.get_addon_store())
        self.assertIsInstance(api.addon_remove("reel"), dict)
        with patch.object(self.app, "_start_addon_download"):
            self.assertIsInstance(api.addon_install("reel"), dict)
        with patch.object(app_addons, "launcher_path", return_value=None):
            api.addon_restart()
        self.assertEqual(self.app._addon_message, "Close and open GD Quiet to finish.")


class ReviewFixTests(StoreBase):
    def test_the_tick_thread_starting_before_closing_is_set(self) -> None:
        # (It starts from __init__, before web_ui sets _closing: it died at once.)
        del self.app._closing
        with patch.object(app_addons.time, "sleep", side_effect=lambda s: setattr(self.app, "_closing", True)):
            self.app._addons_tick()
        self.app._closing = False

    def test_add_ons_past_the_newest_releases_are_found_and_kept(self) -> None:
        # (GD Quiet's helper gives the newest 30: lights among them pushes levelinfo off it)
        newest = [release("lights", "1.0.1")] + [{"tag_name": f"v8.{i // 10}.{i % 10}", "assets": []} for i in range(29)]
        self.app._beta_releases = newest
        old = [release("levelinfo", "1.0.0", date="2026-06-01")]
        with patch.object(self.app, "_older_release_pages", return_value=(old, True)) as older:
            found = app_addons.catalog(self.app._addon_releases(wait=True))
            self.assertEqual(sorted(found), ["levelinfo", "lights"])                      # (lights alone used to hide it)
            again = app_addons.catalog(self.app._addon_releases())
        older.assert_called_once()                                                          # (kept: not asked for again)
        self.assertIn("levelinfo", again)
        # Kept in a file: a restart doesn't ask again for 12 hours.
        with patch.dict(beta_overlay.state, {"addons": []}):
            w2, app2, done2 = make_app(dict(config.DEFAULT_CONFIG))
        self.addCleanup(done2)
        app2._beta_releases, app2._beta_releases_at = newest, 10 ** 9
        with patch.object(app2, "_older_release_pages") as older2:
            self.assertIn("levelinfo", app_addons.catalog(app2._addon_releases(wait=True)))
        older2.assert_not_called()
        self.app._addon_older_at = 0.0
        with patch.object(self.app, "_older_release_pages", return_value=([], True)) as older, \
                patch.object(app_addons.threading, "Thread") as thread:
            self.app._addon_releases()                                                      # (from the page: never waits)
        older.assert_not_called()
        thread.assert_called_once()
        self.app._addon_older_busy = False
        self.app._beta_releases = newest[:5]
        with patch.object(self.app, "_older_release_pages") as older:
            self.app._addon_releases(wait=True)                                             # (not a full list: no more)
        older.assert_not_called()
        import re

        import online_api

        helper_page = int(re.search(r"per_page=(\d+)", online_api.RELEASES_URL).group(1))
        self.assertEqual(app_addons.FULL_PAGE, helper_page)                                 # (the helper's page size)

    def test_a_lookup_cut_short_keeps_what_was_found_before(self) -> None:
        newest = [{"tag_name": f"v8.{i // 10}.{i % 10}", "assets": []} for i in range(30)]
        self.app._beta_releases = newest
        old = [release("levelinfo", "1.0.0", date="2026-06-01")]
        with patch.object(self.app, "_older_release_pages", return_value=(old, True)):
            self.app._addon_releases(wait=True)
        self.app._addon_older_at = 0.0
        with patch.object(self.app, "_older_release_pages", return_value=(newest, False)):   # (page 2 failed)
            self.assertIn("levelinfo", app_addons.catalog(self.app._addon_releases(wait=True)))
        import time as _t

        self.assertLess(_t.time() - self.app._addon_older_at, app_addons.LOOK_BACK_S)       # (tried again within the hour)
        self.assertGreater(_t.time() - self.app._addon_older_at, app_addons.LOOK_BACK_S - 3700)

    def test_a_release_taken_down_isnt_offered_from_the_kept_list(self) -> None:
        fresh = [release("reel", "1.0.0", date="2026-12-20")] + [{"tag_name": f"v8.0.{i}", "published_at": "2026-12-21T00:00:00Z", "assets": []} for i in range(29)]
        kept = [release("lights", "1.0.2", date="2026-12-21"),       # newer than the oldest fresh one, and gone from it: taken down
                release("reel", "1.0.0", date="2026-12-20"),         # (also in the fresh list)
                release("levelinfo", "1.0.0", date="2026-06-01")]
        left = app_addons.older_than(kept, fresh)
        self.assertEqual([r["tag_name"] for r in left], ["v1.0.0-levelinfo"])

    def test_the_helper_first_github_only_past_it(self) -> None:
        import online_api

        env = patch.dict(os.environ)   # (the tests turn downloads off: this one fakes them)
        env.start()
        self.addCleanup(env.stop)
        os.environ.pop("GDQUIET_NO_DOWNLOADS", None)
        page = lambda n, off=0: [{"tag_name": f"v{off + i}", "assets": []} for i in range(n)]
        with patch.object(online_api, "enabled", return_value=True), \
                patch.object(online_api, "get_json", return_value=page(60)), \
                patch.object(app_addons.urllib.request, "urlopen", side_effect=AssertionError("no GitHub")):
            got, complete = self.app._older_release_pages()
        self.assertEqual((len(got), complete), (60, True))                                  # (all of them: no GitHub request)

        class Resp:
            def __init__(self, data): self.data = data
            def __enter__(self): return self
            def __exit__(self, *a): return False
            def read(self): return json.dumps(self.data).encode()

        asked = []
        def urlopen(req, timeout=10):
            asked.append(req.full_url)
            return Resp(page(20, 100))
        with patch.object(online_api, "enabled", return_value=True), \
                patch.object(online_api, "get_json", return_value=page(100)), \
                patch.object(app_addons.urllib.request, "urlopen", side_effect=urlopen):
            got, complete = self.app._older_release_pages()
        self.assertEqual((len(got), complete), (120, True))
        self.assertEqual(len(asked), 1)
        self.assertIn("page=2", asked[0])                                                   # (the helper's 100 are page 1)
        with patch.object(online_api, "enabled", return_value=True), \
                patch.object(online_api, "get_json", return_value=page(100)), \
                patch.object(app_addons.urllib.request, "urlopen", side_effect=OSError("rate limited")):
            got, complete = self.app._older_release_pages()
        self.assertEqual((len(got), complete), (100, False))

    def test_one_that_cant_start_says_why_on_the_tab(self) -> None:
        addons.problems["reel"] = "The Best-runs reel add-on couldn't start: boom"
        self.addCleanup(addons.problems.pop, "reel", None)
        self.assertIn("boom", self.rows()["reel"]["reason"])

    def test_the_beta_add_ons_saved_data_comes_along(self) -> None:
        import addon_kit
        from config import app_data_dir

        env = patch.dict(os.environ, {"APPDATA": tempfile.mkdtemp()})   # (its own folder: other tests keep their files)
        env.start()
        self.addCleanup(env.stop)
        (app_data_dir() / "beta_reel.json").write_text('{"clips": [1]}', encoding="utf-8")
        (app_data_dir() / "beta_levels.json").write_text('{"1": {}}', encoding="utf-8")
        self.addCleanup(lambda: [(app_data_dir() / n).unlink(missing_ok=True) for n in ("addon_reel.json", "addon_levelinfo.json")])
        self.assertEqual(addon_kit.load_json(addon_kit.data_file(None, "reel"), {}), {"clips": [1]})
        self.assertEqual(addon_kit.load_json(addon_kit.data_file(None, "levelinfo"), {}), {"1": {}})
        self.assertFalse((app_data_dir() / "beta_reel.json").exists())


class RuleTests(StoreBase):
    def test_rules_can_check_for_add_on_updates(self) -> None:
        import rules as R

        rule = R.clean_rule({"name": "updates", "when": {"event": "addon_update"}, "if": [{"var": "addons.updates_waiting", "op": ">=", "value": 1}],
                             "do": [{"do": "check_addons"}, {"do": "alert", "text": "{addons.updates_waiting} add-on updates"}]})
        self.assertEqual(rule["do"][0], {"do": "check_addons"})
        self.assertIn("when addon_update", R.rule_code(rule))
        with patch.object(self.app, "_addons_update") as update, patch.object(self.app, "_beta_release_list"):
            self.assertEqual(self.app._rule_action({"do": "check_addons"}, {}), "checking for add-on updates")
            for _ in range(100):
                if not self.app._addon_checking:
                    break
                __import__("time").sleep(0.01)
        update.assert_called_once()

    def test_values_and_the_update_event(self) -> None:
        values = self.app._rule_values({})
        self.assertEqual((values["addons.installed"], values["addons.updates_waiting"]), (2, 0))
        make_addon(beta_overlay.addons_next_dir() / "lights", "lights", version="1.0.1")
        self.assertEqual(self.app._rule_values({})["addons.updates_waiting"], 1)
        lights = app_addons.catalog([release("lights", "1.0.2")])["lights"]
        with patch.object(beta_packs, "download"), patch.object(beta_packs, "stage"), \
                patch.object(self.app, "_rules_event") as event:
            self.assertTrue(self.app._stage_addon(lights))
        event.assert_called_once_with("addon_update", addon="lights", version="1.0.2")
        mic = app_addons.catalog([release("mic", "1.0.0")])["mic"]
        with patch.object(beta_packs, "download"), patch.object(beta_packs, "stage"), \
                patch.object(self.app, "_rules_event") as event:
            self.app._stage_addon(mic)                                                     # (a first install: not an update)
        event.assert_not_called()


class BetaAddonTests(StoreBase):
    """The Add-ons tab's "Beta add-ons" switch: beta add-ons only show once it's on, and it
    only goes on once its warning is agreed to."""

    def setUp(self) -> None:
        super().setUp()
        self.app._beta_releases = [release("lights", "1.0.1"), release("twitch", "1.0.1", beta=True),
                                   release("reel", "1.0.0", beta=True), release("mic", "1.0.0")]

    def test_hidden_until_turned_on(self) -> None:
        d = self.app.get_addon_store()
        rows = {r["id"]: r for r in d["addons"]}
        self.assertNotIn("twitch", rows)                                                   # (beta, not on this PC: hidden)
        self.assertIn("reel", rows)                                                        # (beta, but installed here: shown)
        self.assertTrue(rows["reel"]["beta"])
        self.assertFalse(rows["lights"]["beta"])
        self.assertEqual((d["beta_on"], d["beta_hidden"]), (False, 1))
        with patch.object(self.app, "_start_addon_download") as start:
            self.app.addon_install("twitch")                                               # (can't get round the switch)
        start.assert_not_called()
        self.assertIn("beta add-ons", self.app._addon_message)

    def test_only_on_after_agreeing(self) -> None:
        self.app.addon_beta(True)                                                          # (not agreed)
        self.assertFalse(self.app.cfg["addons_beta"])
        self.app.set_setting("addons_beta", True)                                          # (not as a plain setting either)
        self.assertFalse(self.app.cfg["addons_beta"])
        d = self.app.addon_beta(True, True)
        self.assertTrue(self.app.cfg["addons_beta"])
        self.assertIn("twitch", {r["id"] for r in d["addons"]})
        with patch.object(self.app, "_start_addon_download") as start:
            self.app.addon_install("twitch")
        start.assert_called_once()
        self.assertFalse(self.app.addon_beta(False)["beta_on"])                            # (off: straight away)

    def test_the_release_build_writes_the_flag(self) -> None:
        import release_tools

        for addon_id, beta in (("headphones", True), ("lights", True), ("twitch", True), ("voice", True), ("mini", False),
                               ("mic", False), ("focus", False), ("callouts", False), ("reel", False), ("levelinfo", False)):
            out = Path(tempfile.mkdtemp())
            release_tools.addon_notes(ROOT / "addons" / addon_id, out)
            marker = json.loads((out / "marker.txt").read_text(encoding="utf-8").split("gdquiet-addon ", 1)[1].rsplit(" -->", 1)[0])
            self.assertIs(marker["beta"], beta, addon_id)

    def test_the_switch_and_its_warning_on_the_page(self) -> None:
        html = (ROOT / "app" / "ui" / "index.html").read_text(encoding="utf-8")
        for part in ('id="ad-beta-toggle"', 'id="ad-beta-modal"', 'id="ad-beta-agree"', 'id="ad-beta-ok" disabled'):
            self.assertIn(part, html)
        self.assertNotIn('data-bool-key="addons_beta"', html)                             # (never a plain switch)
        js = (ROOT / "app" / "ui" / "app-addons.js").read_text(encoding="utf-8")
        self.assertIn("api().addon_beta(true, agreed)", js)
        self.assertIn('<span class="beta-tag">Beta</span>', js)

    def test_boxes_fit_what_is_in_them(self) -> None:
        """A list to pick from gets the wide box: a level's or a power plan's name was cut off in the small one."""
        seen = []
        for folder in sorted((ROOT / "addons").iterdir()):
            if not (folder / "ui" / "view.html").is_file():
                continue
            for row in (folder / "ui" / "view.html").read_text(encoding="utf-8").split('<div class="setrow')[1:]:
                pick = re.search(r'<select class="inp" id="([^"]+)"', row.split('<div class="togrow', 1)[0])
                if pick:
                    seen.append(pick.group(1))
                    self.assertRegex(row.split('"', 1)[0], "langrow|nts-pick", f"{folder.name}: {pick.group(1)}")   # (nts-pick: its own wide one)
                color = re.search(r'<input type="color" class="ad-color" id="([^"]+)"', row.split('<div class="togrow', 1)[0])
                if color:                                                    # (lines up with the edge too)
                    seen.append(color.group(1))
                    self.assertIn("langrow", row.split('"', 1)[0], f"{folder.name}: {color.group(1)}")
        for name in ("rce-level", "rce-hours", "wrm-level", "dim-when", "prf-plan", "lab-focus-sound", "lab-lights-mute", "lab-lights-best"):
            self.assertIn(name, seen)
        for addon, box in (("lights", "lab-lights-host"), ("race", "rce-code")):    # (words start at the left; only numbers at the right)
            self.assertIn(f'<input class="inp txt" id="{box}"', (ROOT / "addons" / addon / "ui" / "view.html").read_text(encoding="utf-8"))
        notes = (ROOT / "addons" / "notes" / "ui" / "notes.css").read_text(encoding="utf-8")
        self.assertIn("text-align:left", notes[notes.index(".nts-text{"):].split("}", 1)[0])

    def test_every_beta_add_on_says_beta_in_its_title(self) -> None:
        for folder in sorted((ROOT / "addons").iterdir()):
            if not (folder / "ui" / "view.html").is_file():
                continue
            meta = json.loads((folder / "addon.json").read_text(encoding="utf-8"))
            title = re.search(r"<h1>(.*?)</h1>", (folder / "ui" / "view.html").read_text(encoding="utf-8")).group(1)
            self.assertEqual(title.endswith(' <span class="beta-tag">Beta</span>'), bool(meta.get("beta")), folder.name)
            if meta.get("beta"):
                name = title.split(" <span", 1)[0]
                for lang in ("es", "pt"):
                    table = json.loads((folder / "ui" / "i18n" / f"{lang}.json").read_text(encoding="utf-8"))
                    self.assertTrue(table[f"{name} <0>Beta</0>"].endswith(" <0>Beta</0>"), f"{folder.name} {lang}")

    def test_the_small_print_on_an_add_ons_page_is_small_and_grey(self) -> None:
        """Outside a setting's row it was as big and white as the settings themselves."""
        css = (ROOT / "app" / "ui" / "styles.css").read_text(encoding="utf-8")
        self.assertIn(":where(section.view) .sub-desc{font-size:11.5px;color:var(--muted)}", css)            # (every page's: test_ui_look.py)
        for folder in sorted((ROOT / "addons").iterdir()):                   # (the page is marked as an add-on's)
            if (folder / "ui" / "view.html").is_file():
                self.assertRegex((folder / "ui" / "view.html").read_text(encoding="utf-8"), r'<section class="view[^>]* data-addon="', folder.name)


class BetaProgressTests(StoreBase):
    """The "?" by the Beta tag (why, and what it needs), the steps to losing the tag, and the
    staff's confidence (on GD Quiet's helper; the owner counts as 3)."""

    def setUp(self) -> None:
        super().setUp()
        r = release("twitch", "1.0.2", beta=True)
        meta = {"id": "twitch", "name": "Twitch chat", "description": "x", "icon": ICON, "hooks": addons.HOOKS, "beta": True,
                "beta_reason": "Not tried with a real account yet.", "requires": ["A Twitch account"],
                "progress": {"reviewed": True, "tested": False}}
        r["body"] = "### What's New\n\n- x\n\n---\n\n<!-- gdquiet-addon " + json.dumps(meta) + " -->"
        self.app._beta_releases = [r, release("lights", "1.0.1"), release("mic", "1.0.0"), release("reel", "1.0.0")]
        self.app.addon_beta(True, True)

    def rows(self) -> dict:
        with patch.object(self.app, "_addons_confidence", return_value=self.votes):
            return {r["id"]: r for r in self.app.get_addon_store()["addons"]}

    votes = {"needed": 3, "addons": {}}

    def test_why_what_it_needs_and_the_step_its_on(self) -> None:
        row = self.rows()["twitch"]
        self.assertEqual((row["beta_reason"], row["requires"]), ("Not tried with a real account yet.", ["A Twitch account"]))
        self.assertEqual([s["id"] for s in row["steps"]], ["made", "published", "reviewed", "tested", "staff", "removed"])
        self.assertEqual([s["done"] for s in row["steps"]], [True, True, True, False, False, False])
        self.assertEqual(row["step"], 3)                                                      # (on "Tested")
        mic = self.rows()["mic"]
        self.assertTrue(all(s["done"] for s in mic["steps"]))                                 # (not beta: all done)
        self.assertEqual(mic["step"], 6)

    def test_staff_confidence_counts_toward_three(self) -> None:
        steps, step = app_addons.beta_steps(True, True, {"reviewed": True, "tested": True}, 2, 3)
        self.assertEqual(step, 4)                                                             # (2 of 3 staff: still on it)
        steps, step = app_addons.beta_steps(True, True, {"reviewed": True, "tested": True}, 3, 3)
        self.assertEqual(step, 5)                                                             # (on "Beta removed")
        self.votes = {"needed": 3, "addons": {"twitch": {"total": 3, "votes": [{"staff": "owner", "weight": 3}]}}}
        row = self.rows()["twitch"]
        self.assertEqual(row["confidence"], {"total": 3, "needed": 3, "owner": True, "mine": False})
        self.assertTrue(row["steps"][4]["done"])

    def test_only_the_owner_gives_confidence(self) -> None:
        sent = []

        class Resp:
            def __init__(self, data): self.data = data
            def __enter__(self): return self
            def __exit__(self, *a): return False
            def read(self): return json.dumps(self.data).encode()

        def urlopen(req, timeout=10):
            sent.append(req)
            return Resp({"needed": 3, "addons": {"twitch": {"total": 3, "votes": [{"staff": "owner", "weight": 3}]}}})

        import app_owner

        with patch.object(app_addons.urllib.request, "urlopen", side_effect=urlopen), \
                patch.object(app_owner, "read_admin_key", return_value="k" * 40):
            with patch.object(self.app, "_is_owner", return_value=False):
                self.app.addon_confidence("twitch", True)                                     # (not the owner)
            self.assertEqual(sent, [])
            self.assertIn("Only staff", self.app._addon_message)
            with patch.object(self.app, "_is_owner", return_value=True):
                d = self.app.addon_confidence("twitch", True)
                self.assertTrue(d["owner"])
        body = json.loads(sent[0].data)
        self.assertEqual((body["addon"], body["staff"], body["confident"], body["version"]), ("twitch", "owner", True, "1.0.2"))
        self.assertEqual(sent[0].get_header("Authorization"), "Bearer " + "k" * 40)
        self.assertTrue(sent[0].full_url.endswith("/v1/admin/addons/confidence"))
        self.assertEqual(self.app._addon_confidence["addons"]["twitch"]["total"], 3)

    def test_staff_in_the_discord_are_staff_here(self) -> None:
        # The helper says whether the signed-in account has Staff in the GD Quiet Discord (asked in
        # the background, kept a few minutes, per account).
        import online_api

        asked = []

        class Resp:
            def __enter__(self): return self
            def __exit__(self, *a): return False
            def read(self): return json.dumps({"staff": True, "discord_id": "910000000000000001"}).encode()

        def urlopen(req, timeout=8):
            asked.append(req)
            return Resp()

        env = dict(os.environ)
        env.pop("GDQUIET_NO_DOWNLOADS", None)
        with patch.dict(os.environ, env, clear=True), patch.object(online_api, "enabled", return_value=True), \
                patch.object(self.app.auth, "user_id", return_value="uuid-1"), \
                patch.object(self.app.auth, "access_token", return_value="tok"), \
                patch.object(app_addons.urllib.request, "urlopen", side_effect=urlopen):
            self.assertFalse(self.app._addons_staff())                                          # (asking...)
            for _ in range(100):
                if not self.app._addon_staff_busy:
                    break
                time.sleep(0.02)
            self.assertTrue(self.app._addons_staff())
            self.assertEqual(len(asked), 1, "kept, not asked again")
            self.assertTrue(asked[0].full_url.endswith("/v1/staff/me"))
            self.assertEqual(asked[0].get_header("Authorization"), "Bearer tok")
        with patch.object(self.app.auth, "user_id", return_value="uuid-2"):
            self.assertFalse(self.app._addons_staff(), "another account: not that answer")
        with patch.object(self.app.auth, "user_id", return_value=None):
            self.assertFalse(self.app._addons_staff(), "signed out: not staff")

    def test_the_staff_banner(self) -> None:
        # "You're staff" at the top of the app while the account is staff, until "Got it" (for
        # that account: another staff account sees it again).
        with patch.object(self.app, "_addons_staff", return_value=False), \
                patch.object(self.app.auth, "user_id", return_value="uuid-1"):
            self.assertFalse(self.app.get_state(False, True)["staff_banner"])
        with patch.object(self.app, "_addons_staff", return_value=True), \
                patch.object(self.app.auth, "user_id", return_value="uuid-1"):
            self.assertTrue(self.app.get_state(False, True)["staff_banner"])
            self.assertFalse(self.app.dismiss_staff_banner()["staff_banner"])
            self.assertEqual(self.app.cfg["staff_banner_hidden"], "uuid-1")
        with patch.object(self.app, "_addons_staff", return_value=True), \
                patch.object(self.app.auth, "user_id", return_value="uuid-2"):
            self.assertTrue(self.app.get_state(False, True)["staff_banner"])
        with patch.object(self.app.auth, "user_id", return_value=None):
            self.assertFalse(self.app.get_state(False, True)["staff_banner"], "signed out")

    def test_staff_give_confidence_counting_one(self) -> None:
        sent = []

        class Resp:
            def __init__(self, data): self.data = data
            def __enter__(self): return self
            def __exit__(self, *a): return False
            def read(self): return json.dumps(self.data).encode()

        mine = {"staff": "discord:910000000000000001", "weight": 1}

        def urlopen(req, timeout=10):
            sent.append(req)
            return Resp({"needed": 3, "addons": {"twitch": {"total": 1, "votes": [mine]}}})

        import app_owner

        with patch.object(app_addons.urllib.request, "urlopen", side_effect=urlopen), \
                patch.object(app_owner, "read_admin_key", return_value=""), \
                patch.object(self.app, "_is_owner", return_value=False), \
                patch.object(self.app, "_addons_staff", return_value=True), \
                patch.object(self.app, "_addons_discord_id", return_value="910000000000000001"), \
                patch.object(self.app.auth, "access_token", return_value="tok"):
            d = self.app.addon_confidence("twitch", True)
            self.assertTrue(d["staff"])
            body = json.loads(sent[0].data)
            self.assertEqual((body["addon"], body["confident"], body["version"]), ("twitch", True, "1.0.2"))
            self.assertNotIn("staff", body, "the helper decides who it is, from the sign-in")
            self.assertTrue(sent[0].full_url.endswith("/v1/addons/confidence/staff"))
            self.assertEqual(sent[0].get_header("Authorization"), "Bearer tok")
            self.votes = self.app._addon_confidence
            row = self.rows()["twitch"]
            self.assertEqual(row["confidence"], {"total": 1, "needed": 3, "owner": False, "mine": True})

    def test_the_release_build_writes_it_all(self) -> None:
        import release_tools

        out = Path(tempfile.mkdtemp())
        release_tools.addon_notes(ROOT / "addons" / "lights", out)
        marker = json.loads((out / "marker.txt").read_text(encoding="utf-8").split("gdquiet-addon ", 1)[1].rsplit(" -->", 1)[0])
        self.assertTrue(marker["beta_reason"])
        self.assertTrue(marker["requires"])
        self.assertEqual(marker["progress"], {"reviewed": True, "tested": False})
        for d in (ROOT / "addons").iterdir():
            meta = json.loads((d / "addon.json").read_text(encoding="utf-8"))
            self.assertTrue(meta.get("requires"), d.name)
            self.assertEqual(bool(meta.get("beta_reason")), meta.get("beta") is True, d.name)    # (every beta one says why)

    def test_an_older_release_falls_back_to_the_manifest_field_by_field(self) -> None:
        self.app._beta_releases = [release("twitch", "1.0.1", beta=True)]                    # (a marker without the new fields)
        man = {"name": "Twitch chat", "beta": True, "beta_reason": "From the manifest.", "requires": ["A Twitch account"],
               "progress": {"reviewed": True, "tested": False}}
        with patch.object(addons, "loaded", [{"id": "twitch", "version": "1.0.1", "manifest": man}]):
            row = self.rows()["twitch"]
        self.assertEqual((row["beta_reason"], row["requires"]), ("From the manifest.", ["A Twitch account"]))
        self.assertTrue(row["steps"][2]["done"])                                              # (reviewed, from the manifest)

    def test_a_failed_confidence_lookup_doesnt_turn_the_helper_off(self) -> None:
        import online_api

        self.app._addon_confidence, self.app._addon_confidence_at = None, 0.0
        env = patch.dict(os.environ)
        env.start()
        self.addCleanup(env.stop)
        os.environ.pop("GDQUIET_NO_DOWNLOADS", None)
        with patch.object(online_api, "enabled", return_value=True), \
                patch.object(online_api, "note_failure") as noted, patch.object(online_api, "get_json") as helper_get, \
                patch.object(app_addons.urllib.request, "urlopen", side_effect=OSError("500")), \
                patch.object(app_addons.threading, "Thread", side_effect=lambda target, **k: type("T", (), {"start": lambda self: target()})()):
            self.assertEqual(self.app._addons_confidence(), {"needed": 3, "addons": {}})
        noted.assert_not_called()
        helper_get.assert_not_called()

    def test_the_page_parts(self) -> None:
        html = (ROOT / "app" / "ui" / "index.html").read_text(encoding="utf-8")
        for part in ('id="ad-why-pop"', 'id="ad-info-modal"', 'id="ad-info-body"', 'id="ad-info-act"'):
            self.assertIn(part, html)
        js = (ROOT / "app" / "ui" / "app-addons.js").read_text(encoding="utf-8")
        for part in ("data-ad-why", "data-ad-steps", "data-ad-details", "function adSteps", "api().addon_confidence("):
            self.assertIn(part, js)

    def test_the_helper_keeps_the_confidence(self) -> None:
        import shutil
        import subprocess

        if not shutil.which("node"):
            self.skipTest("Node isn't installed")
        out = subprocess.run(["node", "--no-warnings", str(ROOT / "tests" / "worker_addons.mjs")], capture_output=True, text=True, timeout=60)
        self.assertEqual(out.returncode, 0, out.stderr[-2000:])
        self.assertIn("ok", out.stdout)


class MoveFromBetaUpdatesTests(unittest.TestCase):
    def test_beta_updates_become_the_add_ons_you_had(self) -> None:
        w, app, done = make_app(dict(config.DEFAULT_CONFIG, beta_updates=True, lab_lights_on=True, lab_mic_on=True))
        self.addCleanup(done)
        self.assertEqual(app.cfg["addons_wanted"], ["headphones", "lights", "mic"])
        self.assertFalse(app.cfg["beta_updates"])
        self.assertTrue(app.cfg["addons_moved"])

    def test_only_once_and_not_without_beta_updates(self) -> None:
        for cfg in (dict(config.DEFAULT_CONFIG), dict(config.DEFAULT_CONFIG, beta_updates=True, addons_moved=True)):
            w, app, done = make_app(cfg)
            self.assertEqual(app.cfg["addons_wanted"], [])
            done()


class OverlayTests(unittest.TestCase):
    """Several add-ons laid over the app at start, each checked on its own."""

    def setUp(self) -> None:
        self.tmp = Path(tempfile.mkdtemp())
        self.dir = self.tmp / "addons"
        env = patch.dict(os.environ, {beta_overlay.ADDONS_ENV: str(self.dir), "LOCALAPPDATA": str(self.tmp / "local")})
        env.start()
        self.addCleanup(env.stop)

    def test_each_is_used_on_its_own(self) -> None:
        make_addon(self.dir / "lights", "lights")
        make_addon(self.dir / "mic", "mic", hooks=addons.HOOKS + 1)                      # made for newer hooks
        make_addon(self.dir / "reel", "other")                                           # (folder and name differ)
        (self.dir / "reel.old").mkdir()                                                  # (left from a swap)
        with Fresh():
            beta_overlay.activate()
            got = {e["id"]: e for e in beta_overlay.state["addons"]}
            self.assertEqual(sorted(got), ["lights", "mic", "reel"])
            self.assertTrue(got["lights"]["active"])
            self.assertFalse(got["mic"]["active"])
            self.assertIn("update GD Quiet", got["mic"]["reason"])
            self.assertIn("doesn't match", got["reel"]["reason"])
            self.assertEqual(importlib.import_module("zz_lights_addon").make(None).state(), {"id": "lights"})
            loaded = addons.prepare()
            self.assertEqual([e["id"] for e in loaded], ["lights"])
            parts = addons.page_parts(loaded[0])
            self.assertEqual(parts["tab"], {"page": "lights", "label": "Lights", "icon": ICON})
            self.assertIn('id="view-lights"', parts["view"])
            self.assertIn("zz_lights_on", config.DEFAULT_CONFIG)

    def test_removed_and_downloaded_ones_are_sorted_out_at_start(self) -> None:
        os.environ.pop(beta_overlay.ADDONS_ENV)
        live, nxt = beta_overlay.addons_dir(), beta_overlay.addons_next_dir()
        make_addon(live / "lights", "lights")
        make_addon(live / "reel", "reel")
        make_addon(nxt / "lights", "lights", version="1.0.1")
        make_addon(nxt / "mic", "mic")
        beta_overlay.set_removing(["reel"])
        with Fresh(), patch.object(sys, "frozen", True, create=True), patch.object(beta_overlay, "_build_ui", return_value=None):
            beta_overlay.activate()
            got = {e["id"]: e["version"] for e in beta_overlay.state["addons"]}
        self.assertEqual(got, {"lights": "1.0.1", "mic": "1.0.0"})
        self.assertFalse((live / "reel").exists())
        self.assertEqual(beta_overlay.removing(), set())
        self.assertFalse((nxt / "mic").exists())

    def test_the_one_beta_add_on_from_before_is_cleared_away(self) -> None:
        os.environ.pop(beta_overlay.ADDONS_ENV)
        old = beta_overlay.pack_dir()
        make_addon(old, "beta")
        with Fresh(), patch.object(sys, "frozen", True, create=True), patch.object(beta_overlay, "betas_on", return_value=True):
            beta_overlay.activate()
            self.assertIn("Add-ons tab", beta_overlay.state["reason"])
        self.assertFalse(old.exists())

    def test_a_tick_every_few_seconds(self) -> None:
        make_addon(self.dir / "lights", "lights")
        with Fresh():
            beta_overlay.activate()
            with patch.object(app_addons.AddonsMixin, "_start_addon_tick") as start:
                w, app, done = make_app(dict(config.DEFAULT_CONFIG))
            self.addCleanup(done)
            start.assert_called_once()
            app._closing = False
            naps = []
            with patch.object(app_addons.time, "sleep", side_effect=lambda s: naps.append(s) or setattr(app, "_closing", len(naps) > 1)):
                app._addons_tick()
            self.assertEqual(app._addon_parts["lights"].ticks, 1)                         # (then closing: no more)


class StartGuardTests(unittest.TestCase):
    """GD Quiet didn't finish starting, twice, with add-ons in use: only the one at fault is
    turned off (found over the next starts), and the Add-ons tab says so."""

    def setUp(self) -> None:
        self.tmp = Path(tempfile.mkdtemp())
        env = patch.dict(os.environ, {"LOCALAPPDATA": str(self.tmp)})
        env.start()
        self.addCleanup(env.stop)
        os.environ.pop(beta_overlay.ADDONS_ENV, None)
        self.ids = ["a", "b", "c", "d"]
        for i in self.ids:
            make_addon(beta_overlay.addons_dir() / i, i)
        self.bad = "c"

    def start(self) -> bool:
        """One start of GD Quiet: True if it finished (the bad add-on wasn't in use)."""
        with Fresh(), patch.object(sys, "frozen", True, create=True), patch.object(beta_overlay, "_build_ui", return_value=None):
            beta_overlay.activate()
            used = {e["id"] for e in beta_overlay.state["addons"] if e.get("active")}
            self.entries = {e["id"]: e for e in beta_overlay.state["addons"]}
            if self.bad in used:
                return False
            beta_overlay.started_ok()
            return True

    def test_only_the_one_at_fault_is_turned_off(self) -> None:
        results = [self.start() for _ in range(12)]
        self.assertTrue(results[-1])
        self.assertLessEqual(results.count(False), 8)                                 # (2 per step at most)
        failed = json.loads((beta_overlay.data_dir() / beta_overlay.FAILED_FILE).read_text(encoding="utf-8"))
        self.assertEqual(sorted(failed), ["addon:c"])
        self.assertEqual(sorted(p.name for p in beta_overlay.addons_dir().iterdir()), ["a", "b", "d"])
        self.assertFalse(beta_overlay.addons_check())
        self.assertTrue(all(self.entries[i]["active"] for i in ("a", "b", "d")))
        self.assertEqual(self.entries["c"]["reason"], beta_overlay.SET_ASIDE_REASON)   # (still listed, saying why)

    def test_while_checking_some_are_left_out_and_say_so(self) -> None:
        self.start(), self.start()
        self.assertTrue(self.start())                                                   # (all left out: it starts)
        self.assertTrue(all(e["reason"] == beta_overlay.SKIPPED_REASON for e in self.entries.values()))

    def test_one_alone_is_turned_off_straight_away(self) -> None:
        for i in ("a", "b", "d"):
            shutil.rmtree(beta_overlay.addons_dir() / i)
        self.start(), self.start()
        self.assertTrue(self.start())
        self.assertEqual(self.entries["c"]["reason"], beta_overlay.SET_ASIDE_REASON)

    def test_a_newer_version_replaces_the_one_set_aside(self) -> None:
        for i in ("a", "b", "d"):
            shutil.rmtree(beta_overlay.addons_dir() / i)
        self.start(), self.start(), self.start()
        make_addon(beta_overlay.addons_next_dir() / "c", "c", version="1.0.1")
        self.bad = ""
        self.assertTrue(self.start())
        self.assertTrue(self.entries["c"]["active"])
        self.assertFalse((beta_overlay.data_dir() / beta_overlay.ADDONS_FAILED / "c").exists())


class BuildTests(unittest.TestCase):
    def test_every_add_on_folder_makes_a_pack_the_app_takes(self) -> None:
        import release_tools

        ids = sorted(d.name for d in (ROOT / "addons").iterdir() if (d / "addon.json").is_file())
        self.assertEqual(ids, sorted(["callouts", "focus", "headphones", "levelinfo", "lights", "mic", "mini", "reel", "twitch", "voice",
                                      "recordcheck", "inputs", "breaks", "phone", "dimmer", "rumble", "daily", "milestones", "notes", "shots",
                                      "streamtext", "warmup", "performance", "nextlevel", "race", "savebackup", "tracker"]))
        real = beta_overlay._bundled_module
        for addon_id in ids:
            with self.subTest(addon=addon_id):
                source = ROOT / "addons" / addon_id
                meta = json.loads((source / "addon.json").read_text(encoding="utf-8"))
                self.assertEqual((meta["id"], meta["hooks"], meta["kind"]), (addon_id, addons.HOOKS, "addon"))
                self.assertTrue(addons.safe_svg(meta["tab"]["icon"]), addon_id)
                self.assertTrue(meta["description"])
                out = Path(tempfile.mkdtemp()) / "out"
                zip_path = release_tools.addon_pack(source, meta["version"], out)
                self.assertEqual(zip_path.name, f"GDQuiet-Addon-{addon_id}-{meta['version']}.zip")
                # (Other tests import add-ons from source: a stable app never has their modules.)
                own = {p.stem for p in (source / "app").glob("*.py")}
                with patch.object(beta_overlay, "_bundled_module", side_effect=lambda name: name not in own and real(name)):
                    manifest, why = beta_overlay.check_addon(out / "pack")
                self.assertEqual(why, "")
                self.assertTrue(all(rel.startswith(("app/", f"ui/addons/{addon_id}/")) for rel in manifest["files"]))
                self.assertEqual(manifest["tab"], meta["tab"])
                release_tools.addon_notes(source, out)
                marker = (out / "marker.txt").read_text(encoding="utf-8")
                rel = {"body": "### What's New\n\n" + (out / "notes.txt").read_text(encoding="utf-8") + "\n---\n\n" + marker,
                       "assets": [{"name": zip_path.name, "digest": "sha256:" + "c" * 64, "size": 5,
                                   "browser_download_url": beta_packs.DOWNLOAD_PREFIX + f"v{meta['version']}-{addon_id}/" + zip_path.name}]}
                found = app_addons.catalog([rel])[addon_id]
                self.assertEqual((found["name"], found["version"], found["icon"]), (meta["name"], meta["version"], meta["tab"]["icon"]))

    def test_no_add_on_reuses_another_ones_module_names(self) -> None:
        seen: dict[str, str] = {}
        for folder in (ROOT / "addons").iterdir():
            for path in (folder / "app").glob("*.py"):
                self.assertNotIn(path.stem, seen, f"{folder.name} and {seen.get(path.stem)}")
                seen[path.stem] = folder.name
                self.assertFalse((ROOT / "app" / path.name).exists(), path.name)

    def test_add_ons_only_import_what_the_app_has(self) -> None:
        """An add-on is only its own files: what else it imports has to be in GD Quiet's .exe, which holds what its own
        code imports. Anything more works here (Python on this PC has it all) and loads on nobody's PC."""
        def imports(path: Path) -> set[str]:
            found: set[str] = set()
            for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
                if isinstance(node, ast.Import):
                    found.update(a.name for a in node.names)
                elif isinstance(node, ast.ImportFrom) and node.module and not node.level:
                    found.add(node.module)
            return found

        has: set[str] = {"gdquiet", "web_ui"}
        todo = sorted(has)
        while todo:   # (from the program's own start: not every file in app/ is part of it)
            for name in imports(ROOT / "app" / f"{todo.pop()}.py") - has:
                has.add(name)
                if (ROOT / "app" / f"{name}.py").is_file():
                    todo.append(name)
        self.assertIn("sheets_sync", has)
        self.assertNotIn("launcher", has)
        # In it all the same: Python's own that others there use, and what scripts/app.spec packs whole.
        has |= {"calendar", "inspect", "random"}
        whole = ("winrt.", "bleak.", "av.")
        for folder in sorted((ROOT / "addons").iterdir()):
            own = {p.stem for p in (folder / "app").glob("*.py")}
            for path in sorted((folder / "app").glob("*.py")):
                missing = {n for n in imports(path) - has - own if not n.startswith(whole)}
                self.assertEqual(missing, set(), f"{path.name}: GD Quiet's .exe hasn't got this")

    def test_the_check_says_which_add_ons_loaded(self) -> None:
        text = (ROOT / "app" / "gdquiet.py").read_text(encoding="utf-8")
        self.assertIn("os.environ.get(beta_overlay.ADDONS_ENV)", text)
        self.assertIn('"addons": found', text)


class PageTests(unittest.TestCase):
    def test_the_add_ons_tab(self) -> None:
        html = (ROOT / "app" / "ui" / "index.html").read_text(encoding="utf-8")
        self.assertIn('<div class="nav-group" data-group="addons">', html)
        self.assertIn('id="view-addons"', html)
        self.assertIn('id="ad-list-body"', html)
        self.assertIn('id="nav-addon-tabs"', html)
        for gone in ('id="nav-betas"', 'id="view-betas"', 'data-bool-key="beta_updates"', "app-betas.js"):
            self.assertNotIn(gone, html)
        js = (ROOT / "app" / "ui" / "app-addons.js").read_text(encoding="utf-8")
        for part in ("function addonNavButton", "NAV_GROUPS.addons.push", "function adRender", "addon_install", "addon_remove",
                     "addon_restart", "function addonRow", "function addonLoop"):
            self.assertIn(part, js)


if __name__ == "__main__":
    unittest.main()
