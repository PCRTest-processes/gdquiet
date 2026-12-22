"""Packs laid over the installed app when it starts (beta_overlay.py): the beta add-on (kind
"addon", app/addons.py: made once from addons/<id>, used on every stable version), the
older beta packs (one stable version each), found and downloaded with the update check
(beta_packs.py, app_betas.py), and Settings > Beta updates."""

from __future__ import annotations

import hashlib
import importlib
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
import zipfile
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "app"))
sys.path.insert(0, str(Path(__file__).resolve().parent))
sys.path.insert(0, str(ROOT / "scripts"))

import _isolation  # noqa: E402,F401

from _helpers import make_app  # noqa: E402

import beta_overlay  # noqa: E402
import beta_packs  # noqa: E402
import config  # noqa: E402


def make_pack(folder: Path, files: dict[str, bytes], version: str = "9.0.0-beta.1", base: str = "8.9.0",
              **extra) -> dict:
    folder.mkdir(parents=True, exist_ok=True)
    listed = {}
    for rel, data in files.items():
        path = folder / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(data)
        listed[rel] = {"sha256": hashlib.sha256(data).hexdigest(), "size": len(data)}
    manifest = {"format": 1, "version": version, "base": base, "features": ["the Thing tab"], "files": listed,
                "removed_ui": [], "full_size": 70_000_000, **extra}
    (folder / "beta.json").write_text(json.dumps(manifest), encoding="utf-8")
    return manifest


class Fresh:
    """beta_overlay with clean state, and its finder taken off sys.meta_path afterwards."""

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
        for name in [n for n in sys.modules if n.startswith(("bpk_", "bpkpkg"))]:
            del sys.modules[name]


class OverlayTests(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = Path(tempfile.mkdtemp())
        self.pack = self.tmp / "beta"
        self.env = patch.dict(os.environ, {beta_overlay.PACK_DIR_ENV: str(self.pack),
                                           "LOCALAPPDATA": str(self.tmp / "local")})
        self.env.start()
        self.addCleanup(self.env.stop)
        self.ver = patch.object(beta_overlay, "BUILD_VERSION", "8.9.0")
        self.ver.start()
        self.addCleanup(self.ver.stop)

    def test_the_packs_modules_and_libraries_are_imported(self) -> None:
        make_pack(self.pack, {
            "app/bpk_mod.py": b"WHERE = 'pack'\n",
            "site/bpkpkg/__init__.py": b"NAME = 'lib'\n",
            "site/bpkpkg/sub.py": b"X = 1\n",
        })
        with Fresh():
            self.assertTrue(beta_overlay.activate())
            mod = importlib.import_module("bpk_mod")
            self.assertEqual(mod.WHERE, "pack")
            self.assertTrue(mod.__file__.startswith(str(self.pack)))
            self.assertEqual(importlib.import_module("bpkpkg").NAME, "lib")
            self.assertEqual(importlib.import_module("bpkpkg.sub").X, 1)
            st = beta_overlay.state
            self.assertTrue(st["active"])
            self.assertEqual(st["version"], "9.0.0-beta.1")
            self.assertEqual(st["features"], ["the Thing tab"])
            self.assertEqual(st["modules"], ["bpk_mod"])
            self.assertEqual(st["site_modules"], ["bpkpkg", "bpkpkg.sub"])
            self.assertEqual(st["bytes"], sum(f["size"] for f in st["files"]))

    def test_pack_modules_come_first(self) -> None:
        # A module the app already has: the pack's copy is the one imported.
        make_pack(self.pack, {"app/textwrap.py": b"PACKED = True\n"})
        with Fresh():
            saved = sys.modules.pop("textwrap", None)
            try:
                beta_overlay.activate()
                self.assertTrue(importlib.import_module("textwrap").PACKED)
            finally:
                sys.modules.pop("textwrap", None)
                if saved is not None:
                    sys.modules["textwrap"] = saved

    def test_the_page_is_the_stable_page_with_the_packs_files_over_it(self) -> None:
        make_pack(self.pack, {"app/bpk_a.py": b"", "ui/app-new.js": b"// new\n", "ui/index.html": b"<p>beta</p>"},
                  removed_ui=["ui/app-old.js"])
        bundled = self.tmp / "bundled"
        (bundled / "vendor").mkdir(parents=True)
        (bundled / "index.html").write_text("<p>stable</p>", encoding="utf-8")
        (bundled / "app.js").write_text("// stable", encoding="utf-8")
        (bundled / "app-old.js").write_text("// gone", encoding="utf-8")
        with Fresh(), patch.object(beta_overlay, "_bundled_ui", return_value=bundled):
            self.assertTrue(beta_overlay.activate())
            ui = beta_overlay.ui_root()
            self.assertEqual((ui / "index.html").read_text(encoding="utf-8"), "<p>beta</p>")
            self.assertEqual((ui / "app.js").read_text(encoding="utf-8"), "// stable")
            self.assertTrue((ui / "app-new.js").is_file())
            self.assertFalse((ui / "app-old.js").exists())
            import common

            self.assertEqual(common._resource_path("ui/index.html"), ui / "index.html")
            self.assertEqual(common._resource_path("assets/gdquiet.ico").name, "gdquiet.ico")   # (not the page)
            # Started again with the same pack: the page isn't copied again.
            stamp = (ui.parent / "built.json").stat().st_mtime_ns
            beta_overlay._build_ui(self.pack, beta_overlay.read_manifest(self.pack), "8.9.0")
            self.assertEqual((ui.parent / "built.json").stat().st_mtime_ns, stamp)

    def test_a_pack_without_page_files_keeps_the_stable_page(self) -> None:
        make_pack(self.pack, {"app/bpk_b.py": b""})
        with Fresh():
            beta_overlay.activate()
            self.assertIsNone(beta_overlay.ui_root())

    def test_only_on_the_stable_version_it_was_made_for(self) -> None:
        make_pack(self.pack, {"app/bpk_c.py": b""}, base="8.8.0")
        with Fresh():
            self.assertFalse(beta_overlay.activate())
            self.assertIn("8.8.0", beta_overlay.state["reason"])
            self.assertTrue(beta_overlay.state["present"])
            self.assertEqual(beta_overlay.state["version"], "9.0.0-beta.1")   # (shown on the tab)
            with self.assertRaises(ImportError):
                importlib.import_module("bpk_c")

    def test_a_changed_or_missing_file_stops_it(self) -> None:
        make_pack(self.pack, {"app/bpk_d.py": b"A = 1\n"})
        (self.pack / "app" / "bpk_d.py").write_bytes(b"A = 2\n")
        with Fresh():
            self.assertFalse(beta_overlay.activate())
            self.assertIn("doesn't match", beta_overlay.state["reason"])
        (self.pack / "app" / "bpk_d.py").unlink()
        with Fresh():
            self.assertFalse(beta_overlay.activate())
            self.assertIn("missing", beta_overlay.state["reason"])

    def test_unsafe_or_odd_paths_are_refused(self) -> None:
        for rel in ("../evil.py", "app/sub/x.py", "app/x.txt", "other/x.py", "C:/x.py", "ui//x"):
            with self.subTest(rel=rel):
                shutil.rmtree(self.pack, ignore_errors=True)
                self.pack.mkdir(parents=True)
                manifest = {"format": 1, "version": "9.0.0-beta.1", "base": "8.9.0",
                            "files": {rel: {"sha256": "0" * 64, "size": 0}}}
                (self.pack / "beta.json").write_text(json.dumps(manifest), encoding="utf-8")
                self.assertIsNone(beta_overlay.check_pack(self.pack, "8.9.0")[0])

    def test_damaged_list_or_other_format(self) -> None:
        self.pack.mkdir(parents=True)
        (self.pack / "beta.json").write_text("{nope", encoding="utf-8")
        self.assertIsNone(beta_overlay.check_pack(self.pack, "8.9.0")[0])
        make_pack(self.pack, {"app/bpk_e.py": b""}, format=2)
        self.assertIsNone(beta_overlay.check_pack(self.pack, "8.9.0")[0])

    def test_no_pack_is_nothing(self) -> None:
        with Fresh():
            self.assertFalse(beta_overlay.activate())
            self.assertFalse(beta_overlay.state["present"])
            self.assertEqual(beta_overlay.state["reason"], "")

    def test_never_raises(self) -> None:
        make_pack(self.pack, {"app/bpk_f.py": b""})
        with Fresh(), patch.object(beta_overlay, "check_pack", side_effect=RuntimeError("boom")):
            self.assertFalse(beta_overlay.activate())
            self.assertIn("boom", beta_overlay.state["reason"])

    def test_the_loader_itself_is_never_replaced(self) -> None:
        make_pack(self.pack, {"app/beta_overlay.py": b"X = 1\n", "app/bpk_g.py": b""})
        with Fresh():
            beta_overlay.activate()
            self.assertNotIn("beta_overlay", beta_overlay.state["modules"])


class InstalledAppTests(unittest.TestCase):
    """Without the test folder (the real app): the beta folder in LOCALAPPDATA, only
    with beta updates on, and a pack downloaded last time is moved in first."""

    def setUp(self) -> None:
        self.tmp = Path(tempfile.mkdtemp())
        env = dict(os.environ)
        env.pop(beta_overlay.PACK_DIR_ENV, None)
        env.update({"LOCALAPPDATA": str(self.tmp / "local"), "APPDATA": str(self.tmp / "roaming")})
        self.env = patch.dict(os.environ, env, clear=True)
        self.env.start()
        self.addCleanup(self.env.stop)
        for p in (patch.object(beta_overlay, "BUILD_VERSION", "8.9.0"), patch.object(sys, "frozen", True, create=True)):
            p.start()
            self.addCleanup(p.stop)
        self.root = self.tmp / "local" / "GDQuiet"

    def betas(self, on: bool) -> None:
        path = self.tmp / "roaming" / "GDQuiet" / "config.json"
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps({"beta_updates": on}), encoding="utf-8")

    def test_used_with_beta_updates_on(self) -> None:
        make_pack(self.root / "beta", {"app/bpk_h.py": b""})
        self.betas(True)
        with Fresh():
            self.assertTrue(beta_overlay.activate())

    def test_not_used_with_beta_updates_off(self) -> None:
        make_pack(self.root / "beta", {"app/bpk_i.py": b""})
        self.betas(False)
        with Fresh():
            self.assertFalse(beta_overlay.activate())
            self.assertIn("off", beta_overlay.state["reason"])

    def test_a_downloaded_pack_is_moved_in_at_start(self) -> None:
        make_pack(self.root / "beta", {"app/bpk_j.py": b""}, version="9.0.0-beta.1")
        make_pack(self.root / beta_overlay.NEXT_DIR, {"app/bpk_j.py": b"NEW = 1\n"}, version="9.0.0-beta.2")
        self.betas(True)
        with Fresh():
            self.assertTrue(beta_overlay.activate())
            self.assertEqual(beta_overlay.state["version"], "9.0.0-beta.2")
            self.assertFalse((self.root / beta_overlay.NEXT_DIR).exists())
            self.assertFalse((self.root / "beta.old").exists())


class PackFileTests(unittest.TestCase):
    def release(self, name="GDQuiet-Beta-8.2.9.zip", digest="sha256:" + "a" * 64, url=None):
        url = url or beta_packs.DOWNLOAD_PREFIX + "v8.3.0-beta.7/" + name
        return {"tag_name": "v8.3.0-beta.7", "assets": [
            {"name": "GDQuiet-Setup.exe", "size": 5, "digest": "sha256:" + "b" * 64, "browser_download_url": "x"},
            {"name": name, "size": 1234, "digest": digest, "browser_download_url": url}]}

    def test_finds_the_pack_and_its_stable_version(self) -> None:
        pack = beta_packs.pack_asset(self.release())
        self.assertEqual(pack["base"], "8.2.9")
        self.assertEqual(pack["size"], 1234)
        self.assertEqual(pack["sha256"], "a" * 64)

    def test_no_checksum_or_other_site_means_no_pack(self) -> None:
        self.assertIsNone(beta_packs.pack_asset(self.release(digest="")))
        self.assertIsNone(beta_packs.pack_asset(self.release(url="https://example.com/GDQuiet-Beta-8.2.9.zip")))
        self.assertIsNone(beta_packs.pack_asset(self.release(name="GDQuiet-App.zip")))
        self.assertIsNone(beta_packs.pack_asset(None))

    def zipped(self, folder: Path, extra: dict[str, bytes] | None = None) -> Path:
        z = folder.parent / "pack.zip"
        with zipfile.ZipFile(z, "w") as zf:
            for path in folder.rglob("*"):
                if path.is_file():
                    zf.write(path, path.relative_to(folder).as_posix())
            for name, data in (extra or {}).items():
                zf.writestr(name, data)
        return z

    def test_staging_checks_everything(self) -> None:
        tmp = Path(tempfile.mkdtemp())
        make_pack(tmp / "src", {"app/bpk_k.py": b"A = 1\n"})
        z = self.zipped(tmp / "src")
        manifest = beta_packs.stage(z, "9.0.0-beta.1", "8.9.0", root=tmp)
        self.assertEqual(manifest["version"], "9.0.0-beta.1")
        self.assertEqual(beta_packs.staged(tmp)["version"], "9.0.0-beta.1")
        with self.assertRaises(beta_packs.PackError):
            beta_packs.stage(z, "9.0.0-beta.2", "8.9.0", root=tmp)   # not the release's version
        with self.assertRaises(beta_packs.PackError):
            beta_packs.stage(z, "9.0.0-beta.1", "8.8.0", root=tmp)   # for another stable version
        bad = self.zipped(tmp / "src", {"../evil.py": b""})
        with self.assertRaises(beta_packs.PackError):
            beta_packs.stage(bad, "9.0.0-beta.1", "8.9.0", root=tmp)
        self.assertFalse((tmp / "beta.next.tmp").exists())
        self.assertEqual(beta_packs.staged(tmp)["version"], "9.0.0-beta.1")   # the good one stays

    def test_download_checks_the_checksum(self) -> None:
        tmp = Path(tempfile.mkdtemp())
        data = b"pack bytes"

        class Resp:
            def __init__(self):
                self.chunks = [data, b""]

            def read(self, n):
                return self.chunks.pop(0)

            def __enter__(self):
                return self

            def __exit__(self, *a):
                return False

        pack = {"url": "https://github.com/x", "size": len(data), "sha256": hashlib.sha256(data).hexdigest()}
        with patch.object(beta_packs.urllib.request, "urlopen", return_value=Resp()):
            self.assertEqual(beta_packs.download(pack, tmp / "p.zip").read_bytes(), data)
        pack["sha256"] = "0" * 64
        with patch.object(beta_packs.urllib.request, "urlopen", return_value=Resp()):
            with self.assertRaises(beta_packs.PackError):
                beta_packs.download(pack, tmp / "q.zip")
        self.assertFalse((tmp / "q.zip").exists())
        self.assertFalse((tmp / "q.part").exists())

    def test_whats_new(self) -> None:
        body = "### What's New\n\n- One thing\r\n- Two things\n\n---\n\n### Install GD Quiet\n- not this"
        self.assertEqual(beta_packs.whats_new(body), ["One thing", "Two things"])


class BuildTests(unittest.TestCase):
    """scripts/release_tools.py beta-pack."""

    def setUp(self) -> None:
        import release_tools

        self.rt = release_tools

    def test_what_cant_be_a_pack(self) -> None:
        for path in ("app/gdquiet.py", "app/beta_overlay.py", "app/assets/gdquiet.ico", "app/sub/x.py"):
            with self.subTest(path=path):
                with patch.object(self.rt, "_git", return_value=f"M\t{path}\n"):
                    with self.assertRaises(self.rt.CantPack):
                        self.rt.beta_pack("9.0.0-beta.1", "v8.9.0", Path(tempfile.mkdtemp()) / "out")

    def test_makes_a_pack_from_what_changed(self) -> None:
        req = (ROOT / "app" / "requirements.txt").read_text(encoding="utf-8")

        def git(*args):
            if args[0] == "diff":
                return "M\tapp/rules.py\nA\tapp/ui/app-betas.js\nD\tapp/ui/old.js\nD\tapp/gone.py\nM\tapp/launcher.py\nM\tapp/requirements.txt\n"
            return req   # (the same requirements: no libraries)

        out = Path(tempfile.mkdtemp()) / "out"
        with patch.object(self.rt, "_git", side_effect=git):
            zip_path = self.rt.beta_pack("9.0.0-beta.1", "v8.9.0", out)
        self.assertEqual(zip_path.name, "GDQuiet-Beta-8.9.0.zip")
        manifest = json.loads((out / "pack" / "beta.json").read_text(encoding="utf-8"))
        self.assertEqual(sorted(manifest["files"]), ["app/rules.py", "app/updater.py", "ui/app-betas.js"])
        self.assertEqual(manifest["removed_ui"], ["ui/old.js"])
        self.assertEqual(manifest["base"], "8.9.0")
        # What the build makes, the app takes.
        self.assertIsNotNone(beta_overlay.check_pack(out / "pack", "8.9.0")[0])
        with zipfile.ZipFile(zip_path) as zf:
            self.assertIn("beta.json", zf.namelist())

    def test_new_libraries_are_sent(self) -> None:
        req = (ROOT / "app" / "requirements.txt").read_text(encoding="utf-8")
        old = "\n".join(line for line in req.splitlines() if not line.startswith("pystray"))

        def git(*args):
            return "M\tapp/requirements.txt\n" if args[0] == "diff" else old

        out = Path(tempfile.mkdtemp()) / "out"
        with patch.object(self.rt, "_git", side_effect=git):
            self.rt.beta_pack("9.0.0-beta.1", "v8.9.0", out)
        files = json.loads((out / "pack" / "beta.json").read_text(encoding="utf-8"))["files"]
        self.assertTrue(any(f.startswith("site/pystray/") for f in files))
        self.assertFalse(any(".dist-info/" in f or "__pycache__" in f for f in files))

    def test_bake_version_writes_both_versions(self) -> None:
        tmp = Path(tempfile.mkdtemp())
        (tmp / "app").mkdir()
        for name in ("updater.py", "beta_overlay.py"):
            shutil.copyfile(ROOT / "app" / name, tmp / "app" / name)
        with patch.object(self.rt, "ROOT", tmp):
            self.assertEqual(self.rt.bake_version("v9.1.0-beta.2"), "9.1.0-beta.2")
            with self.assertRaises(SystemExit):
                self.rt.bake_version("installer")
        self.assertIn('APP_VERSION = "9.1.0-beta.2"\n', (tmp / "app" / "updater.py").read_text(encoding="utf-8"))
        overlay = (tmp / "app" / "beta_overlay.py").read_text(encoding="utf-8")
        self.assertIn('BUILD_VERSION = "9.1.0-beta.2"  # ', overlay)
        compile(overlay, "beta_overlay.py", "exec")

    def test_beta_features_come_from_the_notes(self) -> None:
        text = 'PATCH_NOTES = """\n- Fixed a thing\n- Beta: the Thing tab\n"""'
        self.assertEqual(self.rt._features(text), ["the Thing tab"])

    @unittest.skipUnless(shutil.which("git"), "git isn't installed")
    def test_the_workflow_bakes_the_loaders_version(self) -> None:
        wf = (ROOT / ".github" / "workflows" / "release.yml").read_text(encoding="utf-8")
        self.assertIn("release_tools.py bake-version", wf)
        self.assertIn("GDQUIET_BETA_DIR", wf)
        # (Not that BUILD_VERSION is blank: the release build writes it in before the tests run.)

    def test_the_workflow_makes_the_beta_add_on_from_its_own_tag(self) -> None:
        wf = (ROOT / ".github" / "workflows" / "release.yml").read_text(encoding="utf-8")
        self.assertIn("if: ${{ !endsWith(github.ref_name, '-beta') }}", wf)         # the app: not for v1.0.0-beta
        self.assertIn("if: endsWith(github.ref_name, '-beta')", wf)                 # the add-on: only for it
        self.assertIn("release_tools.py addon-pack", wf)
        self.assertLess(wf.index("Test it on the newest stable app"), wf.index("addon-release:"))
        self.assertIn("Check the newest beta add-on still loads on this app", wf)   # every stable build
        self.assertNotIn("beta-pack", wf)                                            # (no per-stable beta packs)


def addon_release(version: str, date: str = "2026-12-22") -> dict:
    name = f"GDQuiet-Addon-beta-{version}.zip"
    return {"tag_name": f"v{version}-beta", "prerelease": True, "published_at": f"{date}T00:00:00Z",
            "body": "### What's New\n\n- Headphones: better\n\n---\n",
            "assets": [{"name": name, "size": 200_000, "digest": "sha256:" + "a" * 64,
                        "browser_download_url": beta_packs.DOWNLOAD_PREFIX + f"v{version}-beta/{name}"}]}


class AppTests(unittest.TestCase):
    def setUp(self) -> None:
        self.w, self.app, self.done = make_app(dict(config.DEFAULT_CONFIG))
        self.addCleanup(self.done)

    def test_the_tab_data(self) -> None:
        self.app._beta_releases = [addon_release("1.0.1"), addon_release("1.0.0", "2026-12-21"),
                                   {"tag_name": "v8.9.0", "prerelease": False, "assets": []},
                                   {"tag_name": "v8.5.0-beta.7", "prerelease": True, "assets": [
                                       {"name": "GDQuiet-Beta-8.4.4.zip", "size": 1, "digest": "sha256:" + "b" * 64,
                                        "browser_download_url": beta_packs.DOWNLOAD_PREFIX + "x"}]}]
        self.app._beta_releases_at = 10 ** 9
        with patch.object(beta_packs, "staged", return_value=None):
            d = self.app.get_beta_updates()
        self.assertEqual(d["mode"], "stable")
        self.assertEqual([r["version"] for r in d["releases"]], ["1.0.1", "1.0.0"])   # the add-on's only
        self.assertEqual((d["releases"][0]["pack_size"], d["releases"][0]["notes"]), (200_000, ["Headphones: better"]))
        for key in ("pack", "ready", "busy", "error", "loading", "running", "on"):
            self.assertIn(key, d)

    def test_the_newest_add_on_is_downloaded_for_the_next_start(self) -> None:
        with patch.object(self.app, "_beta_release_list", return_value=[addon_release("1.0.0"), addon_release("1.0.2"), addon_release("1.0.1")]), \
                patch.object(self.app, "_installed_addon", return_value="1.0.1"), \
                patch.object(self.app, "_stage_addon", return_value=True) as stage:
            self.app._addon_update()
        self.assertEqual(stage.call_args.args[0]["version"], "1.0.2")

    def test_not_again_when_it_has_that_one(self) -> None:
        for have in ("1.0.2", "1.0.3"):
            with patch.object(self.app, "_beta_release_list", return_value=[addon_release("1.0.2")]), \
                    patch.object(self.app, "_installed_addon", return_value=have), \
                    patch.object(self.app, "_stage_addon") as stage:
                self.app._addon_update()
            stage.assert_not_called()

    def test_with_betas_on_the_app_still_follows_stable_and_gets_the_add_on(self) -> None:
        import app_updates
        from updater import UpdateInfo

        self.app.cfg["beta_updates"] = True
        self.app._is_beta_build = False
        info = UpdateInfo(current_version="8.9.0", latest_version="8.9.0", tag_name="v8.9.0", update_available=False,
                          download_url="", release_url="", asset_name="", size_bytes=0, sha256="", release_notes="")
        with patch.object(app_updates, "check_for_update", return_value=info) as check, \
                patch.object(self.app, "_refresh_latest_stable_locked"), \
                patch.object(self.app, "_stable_patch_for") as patch_for, \
                patch.object(self.app, "_addon_update") as addon:
            self.app._check_updates_sync(silent=True)
        self.assertFalse(check.call_args.kwargs["include_prereleases"])
        patch_for.assert_called_once()
        addon.assert_called_once()
        self.app.cfg["beta_updates"] = False
        with patch.object(app_updates, "check_for_update", return_value=info), \
                patch.object(self.app, "_refresh_latest_stable_locked"), patch.object(self.app, "_stable_patch_for"), \
                patch.object(self.app, "_addon_update") as addon:
            self.app._check_updates_sync(silent=True)
        addon.assert_not_called()

    def test_past_the_newest_100_releases_it_looks_further_back(self) -> None:
        with patch.object(self.app, "_beta_release_list", return_value=[{"tag_name": f"v8.{i}.0", "assets": []} for i in range(5)]), \
                patch.object(self.app, "_installed_addon", return_value=""), \
                patch.object(self.app, "_older_release_pages", return_value=[addon_release("1.0.0")]) as older, \
                patch.object(self.app, "_stage_addon", return_value=True) as stage:
            self.app._addon_update()
        older.assert_called_once()
        self.assertEqual(stage.call_args.args[0]["version"], "1.0.0")

    def test_one_that_cant_be_used_here_falls_back_to_the_next(self) -> None:
        tried = []

        def stage(addon, quiet=False):
            tried.append(addon["version"])
            return addon["version"] != "1.1.0" and True or False   # 1.1.0: made for newer hooks

        with patch.object(self.app, "_beta_release_list", return_value=[addon_release("1.1.0"), addon_release("1.0.0")]), \
                patch.object(self.app, "_installed_addon", return_value=""), \
                patch.object(self.app, "_stage_addon", side_effect=stage):
            self.app._addon_update()
        self.assertEqual(tried, ["1.1.0", "1.0.0"])
        # Turned down after downloading: not downloaded again this run.
        with patch.object(beta_packs, "staged", return_value=None), \
                patch.object(beta_packs, "download"), \
                patch.object(beta_packs, "stage", side_effect=beta_packs.PackError("update GD Quiet")):
            self.assertFalse(self.app._stage_addon(beta_packs.addon_asset(addon_release("1.1.0"))))
        self.assertEqual([a["version"] for a in self.app._addon_candidates([addon_release("1.1.0"), addon_release("1.0.0")])], ["1.0.0"])
        with patch.object(beta_packs, "staged", return_value=None), \
                patch.object(beta_packs, "download", side_effect=beta_packs.PackError("offline")):
            self.assertIsNone(self.app._stage_addon(beta_packs.addon_asset(addon_release("1.0.0"))))   # (later)
        self.assertNotIn("1.0.0", self.app._addon_refused)

    def test_set_aside_on_one_stable_version_is_tried_again_on_the_next(self) -> None:
        with patch("app_betas._failed", return_value={"1.0.0@8.4.6"}), \
                patch.object(beta_overlay, "running_version", return_value="8.4.6"):
            self.assertEqual(self.app._addon_candidates([addon_release("1.0.0")]), [])
        with patch("app_betas._failed", return_value={"1.0.0@8.4.6"}), \
                patch.object(beta_overlay, "running_version", return_value="8.4.7"):
            self.assertEqual(len(self.app._addon_candidates([addon_release("1.0.0")])), 1)
        self.assertEqual(beta_overlay.guard_key({"kind": "addon", "version": "1.0.0"}, "8.4.6"), "1.0.0@8.4.6")
        self.assertEqual(beta_overlay.guard_key({"kind": "patch", "version": "8.4.6"}, "8.4.5"), "8.4.6")

    def test_a_failed_download_says_why(self) -> None:
        with patch.object(beta_packs, "staged", return_value=None), \
                patch.object(beta_packs, "download", side_effect=beta_packs.PackError("The beta pack didn't match GitHub's checksum, so it wasn't used.")):
            self.assertFalse(self.app._stage_addon(beta_packs.addon_asset(addon_release("1.0.0"))))
        self.assertIn("checksum", self.app._pack_error)

    def test_the_release_list_asks_for_todays_links(self) -> None:
        # The helper gives links in an older form unless asked (links=2): the pack's
        # address check turned those down, so no beta pack was ever found (8.2.9).
        import app_betas

        seen = []
        with patch.object(app_betas.online_api, "enabled", return_value=True), \
                patch.object(app_betas.online_api, "get_json", side_effect=lambda url, ua: seen.append(url) or [{"tag_name": "v1"}]):
            self.assertEqual(app_betas.fetch_release_list(), [{"tag_name": "v1"}])
        self.assertIn("links=2", seen[0])

    def test_page_api(self) -> None:
        from web_api import WebApi

        api = WebApi(self.app)
        self.assertIn("releases", api.get_beta_updates())
        self.assertIsInstance(api.restart_for_beta_pack(), dict)


class AddonPackTests(unittest.TestCase):
    """A beta add-on (kind "addon"): used on any stable version; it may only add files."""

    def setUp(self) -> None:
        self.tmp = Path(tempfile.mkdtemp())
        self.pack = self.tmp / "beta"
        self.env = patch.dict(os.environ, {beta_overlay.PACK_DIR_ENV: str(self.pack),
                                           "LOCALAPPDATA": str(self.tmp / "local")})
        self.env.start()
        self.addCleanup(self.env.stop)

    def addon(self, files: dict[str, bytes], **extra) -> None:
        make_pack(self.pack, files, version="1.0.0", base="", **{
            "format": 2, "kind": "addon", "hooks": beta_overlay.ADDON_HOOKS, "id": "thing", "entry": "bpk_thing_addon", **extra})

    def test_used_on_any_stable_version(self) -> None:
        self.addon({"app/bpk_thing_addon.py": b"X = 1\n", "ui/addons/thing/thing.js": b"//"})
        for built in ("8.4.6", "9.3.1"):
            with Fresh(), patch.object(beta_overlay, "BUILD_VERSION", built):
                self.assertTrue(beta_overlay.activate())
                self.assertEqual((beta_overlay.state["kind"], beta_overlay.state["id"]), ("addon", "thing"))
                self.assertEqual(importlib.import_module("bpk_thing_addon").X, 1)

    def test_it_never_replaces_a_part_of_the_app(self) -> None:
        for files in ({"app/web_ui.py": b""}, {"ui/index.html": b""}, {"ui/addons/other/x.js": b""}, {"tests/x.py": b""}):
            shutil.rmtree(self.pack, ignore_errors=True)
            self.addon(files)
            with Fresh():
                self.assertFalse(beta_overlay.activate(), files)
                self.assertTrue(beta_overlay.state["reason"])

    def test_other_hooks_wait_for_an_update(self) -> None:
        self.addon({"app/bpk_thing_addon.py": b""}, hooks=beta_overlay.ADDON_HOOKS + 1)
        with Fresh():
            self.assertFalse(beta_overlay.activate())
            self.assertIn("update GD Quiet", beta_overlay.state["reason"])

    def test_the_hooks_version_is_the_same_on_both_sides(self) -> None:
        import addons

        self.assertEqual(addons.HOOKS, beta_overlay.ADDON_HOOKS)
        self.assertEqual(addons.FORMAT, beta_overlay.ADDON_FORMAT)

    def test_the_build_makes_one_from_addons_folder(self) -> None:
        import release_tools

        out = self.tmp / "out"
        zip_path = release_tools.addon_pack(ROOT / "addons" / "beta", json.loads(
            (ROOT / "addons" / "beta" / "addon.json").read_text(encoding="utf-8"))["version"], out)
        self.assertTrue(zip_path.name.startswith("GDQuiet-Addon-beta-"))
        real = beta_overlay._bundled_module
        # (Other tests here import the add-on from source: a stable app never has its modules.)
        with patch.object(beta_overlay, "_bundled_module", side_effect=lambda name: not name.startswith(("hp_", "lab_", "beta_addon")) and real(name)):
            manifest, why = beta_overlay.check_addon(out / "pack")
        self.assertEqual(why, "")
        self.assertTrue(all(rel.startswith(("app/hp_", "app/lab_", "app/beta_addon", "ui/addons/beta/")) for rel in manifest["files"]))
        source = json.loads((ROOT / "addons" / "beta" / "addon.json").read_text(encoding="utf-8"))
        self.assertEqual(manifest["tabs"], source["tabs"])                     # (its tabs: they used to be left out)
        self.assertEqual(manifest["js"], source["js"])
        found = beta_packs.addon_asset({"assets": [{"name": zip_path.name, "digest": "sha256:" + "c" * 64, "size": 5,
                                                    "browser_download_url": beta_packs.DOWNLOAD_PREFIX + "v1.0.0-beta/" + zip_path.name}]})
        self.assertEqual((found["id"], found["version"]), ("beta", manifest["version"]))


class PageTests(unittest.TestCase):
    def test_the_sub_tab(self) -> None:
        html = (ROOT / "app" / "ui" / "index.html").read_text(encoding="utf-8")
        self.assertIn('data-page="betas" id="nav-betas"', html)
        self.assertIn('id="view-betas"', html)
        nav = (ROOT / "app" / "ui" / "app-nav.js").read_text(encoding="utf-8")
        self.assertIn('"betas"', nav[nav.index("settings:"):].split("\n")[0])

    def test_the_app_starts_with_the_loader(self) -> None:
        text = (ROOT / "app" / "gdquiet.py").read_text(encoding="utf-8")
        first_app_import = text.index("import single_instance")
        self.assertLess(text.index("beta_overlay.activate()"), first_app_import)

    @unittest.skipUnless(shutil.which("git"), "git isn't installed")
    def test_the_loader_imports_nothing_from_the_app(self) -> None:
        import ast

        tree = ast.parse((ROOT / "app" / "beta_overlay.py").read_text(encoding="utf-8"))
        app_modules = {p.stem for p in (ROOT / "app").glob("*.py")}
        for node in ast.walk(tree):
            names = [a.name for a in node.names] if isinstance(node, ast.Import) else \
                [node.module or ""] if isinstance(node, ast.ImportFrom) else []
            for name in names:
                self.assertNotIn(name.split(".")[0], app_modules - {"beta_overlay"})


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


class BackToStableTests(unittest.TestCase):
    def setUp(self) -> None:
        self.w, self.app, self.done = make_app(dict(config.DEFAULT_CONFIG, beta_updates=True))
        self.addCleanup(self.done)

    def test_on_a_pack_it_restarts_with_beta_updates_off(self) -> None:
        import app_betas
        import beta_overlay

        with patch.dict(beta_overlay.state, {"active": True}), \
                patch.object(app_betas, "launcher_path", return_value=Path("GDQuiet.exe")), \
                patch.object(app_betas, "restart_through_launcher") as restart, \
                patch.object(self.app, "_exit_for_update"):
            self.app.beta_back_to_stable()
        self.assertFalse(self.app.cfg["beta_updates"])
        restart.assert_called_once()
        self.assertEqual(restart.call_args.kwargs.get("target_tag", ""), "")

    def test_on_a_whole_beta_it_installs_stable(self) -> None:
        import beta_overlay

        self.app._is_beta_build = True
        with patch.dict(beta_overlay.state, {"active": False}), \
                patch.object(self.app, "downgrade_to_stable", return_value={}) as down:
            self.app.beta_back_to_stable()
        down.assert_called_once()
        self.assertFalse(self.app.cfg["beta_updates"])

    def test_on_stable_it_just_turns_betas_off(self) -> None:
        import beta_overlay

        self.app._is_beta_build = False
        with patch.dict(beta_overlay.state, {"active": False}):
            self.app.beta_back_to_stable()
        self.assertFalse(self.app.cfg["beta_updates"])
        self.assertEqual(self.app._footer_message, "Beta updates are off.")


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
        from _helpers import make_app

        (self.root / beta_overlay.FAILED_FILE).write_text(json.dumps({"patch": ["8.3.5"]}), encoding="utf-8")
        w, app, done = make_app(dict(config.DEFAULT_CONFIG))
        self.addCleanup(done)
        with patch.object(beta_packs, "download") as dl:
            self.assertFalse(app._stage_patch({"version": "8.3.5", "base": "8.3.4", "name": "x"}))
        dl.assert_not_called()

    def test_the_window_says_the_start_worked(self) -> None:
        text = (ROOT / "app" / "web_ui.py").read_text(encoding="utf-8")
        self.assertIn('getattr(beta_overlay, "started_ok", None)', text)


if __name__ == "__main__":
    unittest.main()
