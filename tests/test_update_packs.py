"""8.3.3: stable update packs. A stable update carries only what changed since the stable
version you have installed (GDQuiet-Patch-<installed>.zip), laid over the app like a beta
pack (beta_overlay.py, the "patch" layer), with a beta pack on top of it when beta
updates are on."""

from __future__ import annotations

import hashlib
import importlib
import json
import os
import sys
import tempfile
import unittest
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
from test_beta_packs import Fresh  # noqa: E402


def make(folder: Path, files: dict[str, bytes], version: str, base: str, kind: str) -> None:
    folder.mkdir(parents=True, exist_ok=True)
    listed = {}
    for rel, data in files.items():
        path = folder / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(data)
        listed[rel] = {"sha256": hashlib.sha256(data).hexdigest(), "size": len(data)}
    (folder / "beta.json").write_text(json.dumps({"format": 1, "kind": kind, "version": version, "base": base,
                                                  "features": [], "files": listed, "removed_ui": []}), encoding="utf-8")


class LayerTests(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = Path(tempfile.mkdtemp())
        self.patch_dir, self.beta_dir = self.tmp / "patch", self.tmp / "beta"
        env = {beta_overlay.PATCH_DIR_ENV: str(self.patch_dir), "LOCALAPPDATA": str(self.tmp / "local")}
        self.env = patch.dict(os.environ, env)
        self.env.start()
        self.addCleanup(self.env.stop)
        os.environ.pop(beta_overlay.PACK_DIR_ENV, None)
        p = patch.object(beta_overlay, "BUILD_VERSION", "8.3.3")
        p.start()
        self.addCleanup(p.stop)

    def test_the_update_pack_brings_the_new_version(self) -> None:
        make(self.patch_dir, {"app/upk_mod.py": b"WHO = 'patch'\n"}, "8.3.4", "8.3.3", "patch")
        with Fresh():
            beta_overlay.activate()
            self.assertTrue(beta_overlay.state["patch"]["active"])
            self.assertEqual(beta_overlay.running_version(), "8.3.4")
            self.assertEqual(importlib.import_module("upk_mod").WHO, "patch")

    def test_a_beta_pack_goes_on_top_of_it(self) -> None:
        make(self.patch_dir, {"app/upk_a.py": b"WHO = 'patch'\n", "app/upk_b.py": b"WHO = 'patch'\n",
                              "ui/index.html": b"patch page", "ui/app-p.js": b"p"}, "8.3.4", "8.3.3", "patch")
        make(self.beta_dir, {"app/upk_b.py": b"WHO = 'beta'\n", "ui/index.html": b"beta page"},
             "8.4.0-beta.2", "8.3.4", "beta")
        bundled = self.tmp / "bundled"
        bundled.mkdir()
        (bundled / "index.html").write_text("stable page", encoding="utf-8")
        with patch.dict(os.environ, {beta_overlay.PACK_DIR_ENV: str(self.beta_dir)}), Fresh(), \
                patch.object(beta_overlay, "_bundled_ui", return_value=bundled):
            self.assertTrue(beta_overlay.activate())
            self.assertEqual(beta_overlay.state["base"], "8.3.4")
            self.assertEqual(importlib.import_module("upk_a").WHO, "patch")
            self.assertEqual(importlib.import_module("upk_b").WHO, "beta")     # the top layer wins
            ui = beta_overlay.ui_root()
            self.assertEqual((ui / "index.html").read_text(encoding="utf-8"), "beta page")
            self.assertTrue((ui / "app-p.js").is_file())                          # the update pack's page too

    def test_an_update_pack_for_another_installed_version_is_unused(self) -> None:
        # (The launcher installed a newer whole app since: its own version wins.)
        make(self.patch_dir, {"app/upk_c.py": b""}, "8.3.4", "8.3.2", "patch")
        with Fresh():
            beta_overlay.activate()
            self.assertFalse(beta_overlay.state["patch"]["active"])
            self.assertIn("8.3.2", beta_overlay.state["patch"]["reason"])
            self.assertEqual(beta_overlay.running_version(), "8.3.3")

    def test_a_beta_pack_is_never_used_as_an_update_pack(self) -> None:
        make(self.patch_dir, {"app/upk_d.py": b""}, "8.3.4", "8.3.3", "beta")
        with Fresh():
            beta_overlay.activate()
            self.assertFalse(beta_overlay.state["patch"]["active"])

    def test_a_damaged_update_pack_is_unused(self) -> None:
        make(self.patch_dir, {"app/upk_e.py": b"A = 1\n"}, "8.3.4", "8.3.3", "patch")
        (self.patch_dir / "app" / "upk_e.py").write_bytes(b"A = 2\n")
        with Fresh():
            beta_overlay.activate()
            self.assertFalse(beta_overlay.state["patch"]["active"])
            self.assertIn("update pack", beta_overlay.state["patch"]["reason"])


class VersionFileTests(unittest.TestCase):
    def test_version_txt_follows_the_version_in_use(self) -> None:
        tmp = Path(tempfile.mkdtemp())
        (tmp / "GDQuietApp.exe").write_bytes(b"MZ")
        (tmp / "version.txt").write_text("8.3.3", encoding="utf-8")
        with patch.object(sys, "frozen", True, create=True), patch.object(sys, "executable", str(tmp / "GDQuietApp.exe")):
            beta_overlay.sync_version_file("8.3.4")
            self.assertEqual((tmp / "version.txt").read_text(encoding="utf-8"), "8.3.4")
            beta_overlay.sync_version_file("8.3.3")   # (the update pack couldn't be used: back to the app's own)
            self.assertEqual((tmp / "version.txt").read_text(encoding="utf-8"), "8.3.3")

    def test_only_the_installed_app(self) -> None:
        tmp = Path(tempfile.mkdtemp())
        (tmp / "version.txt").write_text("8.3.3", encoding="utf-8")
        with patch.object(sys, "executable", str(tmp / "python.exe")):
            beta_overlay.sync_version_file("9.9.9")
        self.assertEqual((tmp / "version.txt").read_text(encoding="utf-8"), "8.3.3")


class BuildTests(unittest.TestCase):
    def setUp(self) -> None:
        import release_tools

        self.rt = release_tools

    def test_makes_an_update_pack(self) -> None:
        req = (ROOT / "app" / "requirements.txt").read_text(encoding="utf-8")

        def git(*args):
            return "M\tapp/rules.py\nM\tapp/ui/index.html\n" if args[0] == "diff" else req

        out = Path(tempfile.mkdtemp()) / "out"
        with patch.object(self.rt, "_git", side_effect=git):
            zip_path = self.rt.beta_pack("8.3.4", "v8.3.3", out, kind="patch")
        self.assertEqual(zip_path.name, "GDQuiet-Patch-8.3.3.zip")
        manifest = json.loads((out / "pack" / "beta.json").read_text(encoding="utf-8"))
        self.assertEqual((manifest["kind"], manifest["base"], manifest["version"]), ("patch", "8.3.3", "8.3.4"))

    def test_a_launcher_change_needs_the_whole_app(self) -> None:
        with patch.object(self.rt, "_git", return_value="M\tapp/launcher.py\n"):
            with self.assertRaises(self.rt.CantPack):
                self.rt.beta_pack("8.3.4", "v8.3.3", Path(tempfile.mkdtemp()) / "out", kind="patch")

    def test_the_workflow_makes_and_tests_them(self) -> None:
        wf = (ROOT / ".github" / "workflows" / "release.yml").read_text(encoding="utf-8")
        for bit in ("release_tools.py patch-pack", "GDQUIET_PATCH_DIR", "GDQUIET_CHECK_OUT", "GDQuiet-Patch-*.zip"):
            self.assertIn(bit, wf)


class AppTests(unittest.TestCase):
    def setUp(self) -> None:
        self.w, self.app, self.done = make_app(dict(config.DEFAULT_CONFIG))
        self.addCleanup(self.done)

    def info(self, version="8.3.4"):
        from updater import UpdateInfo

        return UpdateInfo(current_version="8.3.3", latest_version=version, tag_name="v" + version,
                          update_available=True, download_url="x", release_url="y", asset_name="GDQuiet-Setup.exe",
                          size_bytes=1, sha256="", release_notes="")

    def release(self, tag="v8.3.4", base="8.3.3", name="Patch"):
        return {"tag_name": tag, "assets": [
            {"name": f"GDQuiet-{name}-{base}.zip", "size": 9, "digest": "sha256:" + "a" * 64,
             "browser_download_url": beta_packs.DOWNLOAD_PREFIX + f"{tag}/GDQuiet-{name}-{base}.zip"}]}

    def test_a_stable_update_with_a_pack_for_this_app_is_downloaded(self) -> None:
        with patch.object(self.app, "_beta_release_list", return_value=[self.release()]), \
                patch.object(beta_overlay, "built_version", return_value="8.3.3"), \
                patch.object(self.app, "_stage_patch", return_value=True) as stage:
            self.app._stable_patch_for(self.info())
        self.assertEqual(self.app._pending_patch["base"], "8.3.3")
        stage.assert_called_once()

    def test_no_pack_for_this_app_means_the_whole_app(self) -> None:
        with patch.object(self.app, "_beta_release_list", return_value=[self.release(base="8.3.2")]), \
                patch.object(beta_overlay, "built_version", return_value="8.3.3"):
            self.app._stable_patch_for(self.info())
        self.assertIsNone(self.app._pending_patch)
        self.assertFalse(self.app._install_patch(self.info(), "x"))

    def test_install_just_restarts(self) -> None:
        import app_betas

        self.app._pending_patch = beta_packs.patch_asset(self.release(), "8.3.3") | {"version": "8.3.4"}
        with patch.object(self.app, "_stage_patch", return_value=True), \
                patch.object(app_betas, "launcher_path", return_value=Path("GDQuiet.exe")), \
                patch.object(app_betas, "restart_through_launcher") as restart, \
                patch.object(self.app, "_exit_for_update"):
            self.assertTrue(self.app._install_patch(self.info(), "x"))
        self.assertEqual(restart.call_args.kwargs.get("target_tag", ""), "")

    def test_staging_tells_the_launcher(self) -> None:
        pk = beta_packs.patch_asset(self.release(), "8.3.3") | {"version": "8.3.4"}
        with patch.object(beta_packs, "staged", return_value={"version": "8.3.4", "base": "8.3.3"}), \
                patch.object(beta_overlay, "sync_version_file") as sync:
            self.assertTrue(self.app._stage_patch(pk))
        sync.assert_called_once_with("8.3.4")

    def test_a_beta_on_a_newer_stable_comes_with_its_update_pack(self) -> None:
        releases = [self.release("v8.4.0-beta.2", "8.3.4", "Beta"), self.release("v8.3.4", "8.3.3", "Patch")]
        with patch.object(self.app, "_beta_release_list", return_value=releases), \
                patch.object(beta_overlay, "running_version", return_value="8.3.3"), \
                patch.object(beta_overlay, "built_version", return_value="8.3.3"), \
                patch.object(self.app, "_stage_patch", return_value=True) as sp, \
                patch.object(self.app, "_stage_pack", return_value=True) as sk:
            self.assertFalse(self.app._beta_pack_for(self.info("8.4.0-beta.2")))
        self.assertEqual(self.app._pending_pack["via_patch"]["version"], "8.3.4")
        sp.assert_called_once()
        sk.assert_called_once()

    def test_stage_checks_the_kind(self) -> None:
        tmp = Path(tempfile.mkdtemp())
        make(tmp / "src", {"app/upk_z.py": b""}, "8.3.4", "8.3.3", "beta")
        import zipfile

        z = tmp / "p.zip"
        with zipfile.ZipFile(z, "w") as zf:
            for path in (tmp / "src").rglob("*"):
                if path.is_file():
                    zf.write(path, path.relative_to(tmp / "src").as_posix())
        with self.assertRaises(beta_packs.PackError):
            beta_packs.stage(z, "8.3.4", "8.3.3", root=tmp, kind="patch")


class RestartNowTests(unittest.TestCase):
    def test_5_a_downloaded_update_pack_means_no_whole_app(self) -> None:
        from _helpers import make_app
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


if __name__ == "__main__":
    unittest.main()
