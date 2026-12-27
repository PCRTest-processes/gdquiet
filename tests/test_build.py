"""The build recipes: scripts/app.spec (GD Quiet's folder, two programs), scripts/launcher.spec, and what
release.yml does with them. The programs themselves are checked where they're built (release.yml)."""

from __future__ import annotations

import ast
import re
import subprocess
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
for folder in ("app", "scripts", "tests"):
    sys.path.insert(0, str(ROOT / folder))

import _isolation  # noqa: E402,F401

import release_tools  # noqa: E402
import version_info  # noqa: E402


def read(path: str) -> str:
    return (ROOT / path).read_text(encoding="utf-8")


class RecipeTests(unittest.TestCase):
    def test_the_recipes_are_in_the_repo(self) -> None:
        # release.py runs the tests on the committed files: ".gitignore" leaves out *.spec, and a
        # recipe that was never committed would only have shown up as a failed release build.
        for name in ("app.spec", "launcher.spec", "version_info.py"):
            self.assertTrue((ROOT / "scripts" / name).is_file(), name)
        if (ROOT / ".git").exists():
            ignored = subprocess.run(["git", "check-ignore", "-q", "--no-index", "scripts/app.spec"], cwd=ROOT).returncode == 0
            listed = subprocess.run(["git", "ls-files", "-co", "--exclude-standard", "scripts"], cwd=ROOT, capture_output=True, text=True).stdout
            self.assertIn("scripts/app.spec", listed.split(), f"ignored by .gitignore ({ignored})")
            self.assertIn("scripts/launcher.spec", listed.split())

    def test_the_recipes_are_python(self) -> None:
        for name in ("app.spec", "launcher.spec"):
            ast.parse(read(f"scripts/{name}"), name)

    def test_the_folder_has_both_programs(self) -> None:
        spec = read("scripts/app.spec")
        made = re.findall(r'name="(GDQuiet\w+)", console=False', spec)
        self.assertEqual([f"{name}.exe" for name in made], list(release_tools.APP_EXES))
        for name in made:   # the name Task Manager shows
            self.assertIn(f'"{name}.exe", VERSION)', spec)
        self.assertIn('about("GD Quiet Watcher", "GDQuietWatcher.exe"', spec)

    def test_the_background_program_cant_go_online_or_press_keys(self) -> None:
        left_out = re.search(r"excludes=\[(.*?)\]", read("scripts/app.spec"), re.S).group(1)
        for module in ("_socket", "_ssl", "http", "urllib.request", "pycaw", "comtypes", "webview", "mss", "PIL"):
            self.assertIn(f'"{module}"', left_out)

    def test_the_versions_come_from_the_code(self) -> None:
        import launcher
        import updater

        app = re.search(r'^APP_VERSION = "([^"]*)"', read("app/updater.py"), re.M).group(1)
        self.assertEqual(app, updater.APP_VERSION)
        self.assertEqual(int(re.search(r"^LAUNCHER_VERSION = (\d+)", read("app/launcher.py"), re.M).group(1)), launcher.LAUNCHER_VERSION)
        self.assertEqual(version_info.numbers("8.8.0"), (8, 8, 0, 0))
        self.assertEqual(version_info.numbers("8.9.1-beta.2"), (8, 9, 1, 0))
        self.assertEqual(version_info.numbers("11"), (11, 0, 0, 0))

    def test_the_release_builds_from_them_and_checks_both(self) -> None:
        build = read(".github/workflows/release.yml")
        self.assertIn("pyinstaller --noconfirm scripts/app.spec", build)
        self.assertIn("pyinstaller --noconfirm --distpath dist/launcher scripts/launcher.spec", build)
        self.assertIn("dist/GDQuietApp/GDQuietApp.exe -ArgumentList '--check-imports'", build)
        self.assertIn("dist/GDQuietApp/GDQuietWatcher.exe -ArgumentList '--check'", build)
        self.assertNotIn("--onefile", build)
        self.assertNotIn("dist/GDQuietApp.exe", build)


if __name__ == "__main__":
    unittest.main()
