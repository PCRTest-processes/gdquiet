"""scripts/release.py: the checks before the stable version or the beta add-on goes out."""

from __future__ import annotations

import json
import sys
import unittest
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "scripts"))
sys.path.insert(0, str(Path(__file__).resolve().parent))

import _isolation  # noqa: E402,F401

import release as rel  # noqa: E402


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


class ArgTests(unittest.TestCase):
    def test_what_to_release(self) -> None:
        self.assertEqual(rel.parse_args(["stable", "8.4.6"]), ("8.4.6", None, False))
        self.assertEqual(rel.parse_args(["addon", "v1.0.0-beta"]), (None, "1.0.0", False))
        self.assertEqual(rel.parse_args(["stable", "8.4.6", "addon", "1.0.0", "--dry-run"]), ("8.4.6", "1.0.0", True))
        for bad in ([], ["stable"], ["beta", "8.5.0"], ["stable", "1", "stable", "2"]):
            with self.assertRaises(rel.ReleaseError):
                rel.parse_args(bad)

    def test_one_add_on_folder(self) -> None:
        self.assertEqual(rel.addon_dir().name, "headphones")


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
