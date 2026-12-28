"""scripts/release.py: the checks before the stable version or add-ons go out."""

from __future__ import annotations

import json
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "app"))
sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "scripts"))
sys.path.insert(0, str(Path(__file__).resolve().parent))

import _isolation  # noqa: E402,F401

import release as rel  # noqa: E402
import release_tools  # noqa: E402


class VersionTests(unittest.TestCase):
    def test_good_versions(self) -> None:
        for version in ("8.4.6", "8.9.9", "1.0.0", "9.0.0"):
            rel.check_version(version)

    def test_the_middle_number_never_reaches_10(self) -> None:
        with self.assertRaises(rel.ReleaseError) as err:
            rel.check_version("6.10.0")
        self.assertIn("middle number", str(err.exception))

    def test_the_last_number_never_reaches_10(self) -> None:
        with self.assertRaises(rel.ReleaseError) as err:
            rel.check_version("8.3.10")
        self.assertIn("last number", str(err.exception))
        with self.assertRaises(rel.ReleaseError):
            rel.check_version("1.0.10")                          # (the add-on's too)

    def test_no_dash_part(self) -> None:
        for bad in ("8.5.0-beta.1", "installer", "8.4"):
            with self.assertRaises(rel.ReleaseError):
                rel.parse(bad)


class NotesTests(unittest.TestCase):
    """8.7.3 went out with 8.7.2's patch notes: the version was bumped, the notes weren't."""

    @staticmethod
    def check(notes: dict[str, str], tags: str = "v8.7.2\nv8.7.3\nv1.4.4-savebackup\nv9.0.0-beta.1\ninstaller\n") -> None:
        def fake_run(*args, **_kw):
            if args[:2] == ("git", "tag"):
                return tags
            assert args[:2] == ("git", "show")
            return 'APP_VERSION = "1"\nPATCH_NOTES = """\n%s\n""".strip()\n' % notes[args[2].split(":")[0]]

        with patch.object(rel, "run", fake_run):
            rel.check_notes()

    def test_the_last_versions_notes_are_refused(self) -> None:
        with self.assertRaisesRegex(rel.ReleaseError, "still has v8.7.3's patch notes"):
            self.check({"HEAD": "- One thing\n- Another  ", "v8.7.3": "- One thing\n- Another"})
        with self.assertRaisesRegex(rel.ReleaseError, "no patch notes"):
            self.check({"HEAD": "", "v8.7.3": "- One thing"})
        self.check({"HEAD": "- Something new", "v8.7.3": "- One thing"})
        self.check({"HEAD": "- The first ever"}, tags="v1.0.0-lights\n")

    def test_the_last_versions_additional_information_too(self) -> None:
        def text(notes: str, more: str) -> str:
            return f'APP_VERSION = "1"\nPATCH_NOTES = """\n{notes}\n""".strip()\nMORE_INFO = """\n{more}\n""".strip()\n'

        def check(now: str, before: str) -> None:
            with patch.object(rel, "run", lambda *a, **_k: "v8.7.3\n" if a[:2] == ("git", "tag") else text("- New", now) if a[2].startswith("HEAD") else text("- Old", before)):
                rel.check_notes()

        with self.assertRaisesRegex(rel.ReleaseError, "still has v8.7.3's additional information"):
            check("- New terms", "- New terms")
        check("", "- New terms")
        check("", "")
        check("- New terms", "")

    def test_additional_information_goes_to_the_bottom_of_the_release(self) -> None:
        """The workflow writes it (what it says: test_addinfo.py); the bot (through index.js) and the app look for it by the same heading."""
        root = rel.ROOT
        self.assertRegex((root / "app" / "updater.py").read_text(encoding="utf-8"), r'(?m)^MORE_INFO = """')
        flow = (root / ".github" / "workflows" / "release.yml").read_text(encoding="utf-8")
        self.assertLess(flow.index("id: inst"), flow.index('more-info "${{ steps.inst.outputs.build }}" dist/more_info.txt dist/tag_message.txt'))
        heading = flow.index('echo "### Additional information"')
        self.assertLess(flow.index('echo "### Install GD Quiet"'), heading)
        self.assertLess(heading, flow.index("cat out/more_info.txt"))
        for reader in ("cloudflare/src/index.js", "app/updater.py"):
            self.assertIn("### Additional information", (root / reader).read_text(encoding="utf-8"), reader)
        self.assertIn("additionalInfo(", (root / "cloudflare" / "src" / "bot.js").read_text(encoding="utf-8"))

    def test_the_newest_version_by_its_numbers(self) -> None:
        with patch.object(rel, "run", return_value="v8.9.9\nv10.0.0\nv9.1.0\nv11.0.0-mic\n"):
            self.assertEqual(rel.last_stable(), "v10.0.0")

    def test_only_the_stable_versions_release_asks(self) -> None:
        asked = []
        with patch.object(rel, "run", side_effect=lambda *a, **k: ""), patch.object(rel, "app_version", return_value="9.0.0"), \
                patch.object(rel, "addon_version", return_value="1.0.1"), patch.object(rel, "check_notes", side_effect=lambda: asked.append(1)):
            rel.check_repo(None, [("lights", "1.0.1")])
            self.assertEqual(asked, [])
            rel.check_repo("9.0.0", [])
            self.assertEqual(asked, [1])


class ArgTests(unittest.TestCase):
    def test_what_to_release(self) -> None:
        self.assertEqual(rel.parse_args(["stable", "8.4.6"]), ("8.4.6", [], False))
        self.assertEqual(rel.parse_args(["addon", "lights", "v1.0.1"]), (None, [("lights", "1.0.1")], False))
        self.assertEqual(rel.parse_args(["stable", "8.4.6", "addon", "lights", "1.0.0", "addon", "mic", "1.0.2", "--dry-run"]),
                         ("8.4.6", [("lights", "1.0.0"), ("mic", "1.0.2")], True))
        for bad in ([], ["stable"], ["beta", "8.5.0"], ["stable", "1", "stable", "2"], ["addon", "1.0.0"],
                    ["addon", "lights"], ["addon", "Lights", "1.0.0"], ["addon", "mic", "1.0.0", "addon", "mic", "1.0.1"]):
            with self.assertRaises(rel.ReleaseError, msg=bad):
                rel.parse_args(bad)

    def test_addon_all_is_every_add_on_not_released_yet(self) -> None:
        with patch.object(rel, "unreleased_addons", return_value=[("lights", "1.0.0"), ("mic", "1.0.0")]):
            self.assertEqual(rel.parse_args(["stable", "8.4.8", "addon", "all"]), ("8.4.8", [("lights", "1.0.0"), ("mic", "1.0.0")], False))
        with patch.object(rel, "unreleased_addons", return_value=[]):
            with self.assertRaisesRegex(rel.ReleaseError, "already released"):
                rel.parse_args(["addon", "all"])

    def test_each_add_on_is_its_own_folder_and_tag(self) -> None:
        ids = rel.addon_ids()
        for addon_id in ("headphones", "lights", "focus", "mic", "callouts", "twitch", "voice", "mini", "reel", "levelinfo"):
            self.assertIn(addon_id, ids)
        self.assertNotIn("beta", ids)
        self.assertEqual(rel.addon_tag("lights", "1.0.1"), "v1.0.1-lights")

    def test_add_on_tags_are_pushed_one_at_a_time(self) -> None:
        # GitHub starts no build for a push of more than three tags at once.
        pushed = []
        with patch.object(rel, "run", side_effect=lambda *a, **k: pushed.append(a) or ""), patch.object(rel, "say"):
            for addon_id in ("lights", "mic", "reel", "voice"):
                rel.push_tag(rel.addon_tag(addon_id, "1.0.0"))
        pushes = [a for a in pushed if a[:2] == ("git", "push")]
        self.assertEqual(len(pushes), 4)
        self.assertTrue(all(len([x for x in a if x.startswith("v")]) == 1 for a in pushes))


class TogetherTests(unittest.TestCase):
    """Several add-ons in one release: one Discord post and one ping (worker_bot.mjs has the bot's half)."""

    def test_the_helper_may_say_the_version_before_for_a_minute(self) -> None:
        setup = {"GDQuiet-Setup.exe": {"digest": "a"}, "GDQuiet-App.zip": {}}
        with patch.object(rel, "assets", return_value=setup), patch.object(rel.time, "sleep") as slept:
            with patch.object(rel, "helper_latest", side_effect=["v9.0.0", "v9.0.0", "v9.0.1"]):
                self.assertIn("helper: latest is v9.0.1", rel.check_stable("9.0.1"))
            self.assertEqual(slept.call_count, 2)
            with patch.object(rel, "helper_latest", return_value="v9.0.0"), self.assertRaises(rel.ReleaseError):   # (still, after 2 minutes)
                rel.check_stable("9.0.1")

    @staticmethod
    def released(argv: list[str]) -> dict[str, str]:
        """{tag: its message} for what release.py tags."""
        made: dict[str, str] = {}

        def fake_run(*args, **_kw):
            if args[:3] == ("git", "tag", "-a"):
                made[args[3]] = "\n\n".join(args[i + 1] for i, a in enumerate(args) if a == "-m")
            return ""

        with patch.object(rel, "run", fake_run), patch.object(rel, "say"), patch.object(rel, "check_repo"), \
                patch.object(rel, "run_tests"), patch.object(rel, "wait_build"), \
                patch.object(rel, "check_stable", return_value=[]), patch.object(rel, "check_addon", return_value=[]):
            assert rel.main(argv) == 0
        return made

    def test_each_tag_names_every_add_on_of_the_release(self) -> None:
        made = self.released(["stable", "9.0.0", "addon", "lights", "1.0.1", "addon", "mic", "1.0.2"])
        self.assertEqual(release_tools.released_together(made["v9.0.0"]), [])
        for tag in ("v1.0.1-lights", "v1.0.2-mic"):
            self.assertEqual(release_tools.released_together(made[tag]), ["v1.0.1-lights", "v1.0.2-mic"])

    def test_one_add_on_is_tagged_as_always(self) -> None:
        self.assertEqual(self.released(["addon", "lights", "1.0.1"]), {"v1.0.1-lights": "GD Quiet add-on lights 1.0.1"})

    def test_the_release_notes_carry_it(self) -> None:
        root = Path(__file__).resolve().parent.parent
        message = self.released(["addon", "lights", "1.0.1", "addon", "mic", "1.0.2"])["v1.0.1-lights"]
        with tempfile.TemporaryDirectory() as tmp:
            release_tools.addon_notes(root / "addons" / "lights", Path(tmp), message)
            both = (Path(tmp) / "marker.txt").read_text(encoding="utf-8")
            release_tools.addon_notes(root / "addons" / "lights", Path(tmp), "GD Quiet add-on lights 1.0.1")
            alone = (Path(tmp) / "marker.txt").read_text(encoding="utf-8")
        self.assertEqual(both, alone + '<!-- gdquiet-together ["v1.0.1-lights", "v1.0.2-mic"] -->\n')
        self.assertNotIn("gdquiet-together", alone)
        import app_addons
        self.assertEqual(json.loads(app_addons.MARKER.search(both).group(1))["id"], "lights")   # (the Add-ons tab still reads it)
        with self.assertRaises(release_tools.CantPack):
            release_tools.released_together("Released together: v1.0.1-lights --> v1")


class WaitBuildTests(unittest.TestCase):
    def test_only_the_run_of_the_tagged_commit_counts(self) -> None:
        # A tag pushed again after a failed build: GitHub lists the old failed run under the
        # same name first. It stopped the release before the new build had even started.
        runs = [
            [{"databaseId": 2, "headBranch": "v9.0.1", "headSha": "old", "status": "completed", "conclusion": "failure"}],
            [{"databaseId": 3, "headBranch": "v9.0.1", "headSha": "new", "status": "in_progress", "conclusion": ""},
             {"databaseId": 2, "headBranch": "v9.0.1", "headSha": "old", "status": "completed", "conclusion": "failure"}],
            [{"databaseId": 3, "headBranch": "v9.0.1", "headSha": "new", "status": "completed", "conclusion": "success"}],
        ]

        def fake_run(*args, **_kw):
            if args[:2] == ("git", "rev-list"):
                return "new\n"
            return json.dumps(runs.pop(0) if len(runs) > 1 else runs[0])

        with patch.object(rel, "run", fake_run), patch.object(rel.time, "sleep"), patch.object(rel, "say") as said:
            rel.wait_build("v9.0.1")
        said.assert_called_with("  v9.0.1 built (run 3)")


if __name__ == "__main__":
    unittest.main()
