"""scripts/release_both.py: the checks before a stable version and its beta go out."""

from __future__ import annotations

import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "scripts"))
sys.path.insert(0, str(Path(__file__).resolve().parent))

import _isolation  # noqa: E402,F401

import release_both as rb  # noqa: E402


class VersionTests(unittest.TestCase):
    def test_a_good_pair(self) -> None:
        rb.check_versions("8.3.5", "8.4.0-beta.4")

    def test_the_beta_has_to_be_newer(self) -> None:
        # (Launchers would move beta users onto the stable version.)
        for stable, beta in (("8.4.0", "8.4.0-beta.4"), ("8.4.1", "8.4.0-beta.9"), ("9.0.0", "8.4.0-beta.1")):
            with self.subTest(stable=stable, beta=beta):
                with self.assertRaises(rb.ReleaseError):
                    rb.check_versions(stable, beta)

    def test_which_is_which(self) -> None:
        with self.assertRaises(rb.ReleaseError):
            rb.check_versions("8.3.5-beta.1", "8.4.0-beta.4")
        with self.assertRaises(rb.ReleaseError):
            rb.check_versions("8.3.5", "8.4.0")

    def test_the_middle_number_never_reaches_10(self) -> None:
        with self.assertRaises(rb.ReleaseError):
            rb.check_versions("8.10.0", "8.11.0-beta.1")
        with self.assertRaises(rb.ReleaseError):
            rb.check_versions("8.9.3", "8.10.0-beta.1")
        rb.check_versions("8.9.3", "9.0.0-beta.1")

    def test_the_last_number_never_reaches_10(self) -> None:
        with self.assertRaises(rb.ReleaseError) as err:
            rb.check_versions("8.3.10", "8.4.0-beta.1")        # after 8.3.9 comes 8.4.0
        self.assertIn("last number", str(err.exception))
        with self.assertRaises(rb.ReleaseError):
            rb.check_versions("8.3.9", "8.3.10-beta.1")
        rb.check_versions("8.3.9", "8.4.0-beta.1")
        rb.check_versions("8.4.0", "8.5.0-beta.1")

    def test_a_betas_count_rolls_over_too(self) -> None:
        with self.assertRaises(rb.ReleaseError) as err:
            rb.check_versions("8.3.8", "8.4.0-beta.10")
        self.assertIn("8.5.0-beta.1", str(err.exception))
        rb.check_versions("8.3.8", "8.4.0-beta.9")
        rb.check_versions("8.3.8", "8.5.0-beta.1")

    def test_newer(self) -> None:
        self.assertTrue(rb.newer("8.4.0-beta.10", "8.4.0-beta.9"))
        self.assertTrue(rb.newer("8.4.0", "8.4.0-beta.9"))
        self.assertTrue(rb.newer("8.3.10", "8.3.9"))
        self.assertFalse(rb.newer("8.3.5", "8.3.5"))

    def test_not_a_version(self) -> None:
        with self.assertRaises(rb.ReleaseError):
            rb.parse("installer")


class WaitBuildTests(unittest.TestCase):
    def test_only_the_run_of_the_tagged_commit_counts(self) -> None:
        # A tag pushed again after a failed build: GitHub lists the old failed run under the
        # same name first. It stopped the release before the new build had even started.
        import json
        from unittest.mock import patch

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

        with patch.object(rb, "run", fake_run), patch.object(rb.time, "sleep"), patch.object(rb, "say") as said:
            rb.wait_build("v9.0.1")
        said.assert_called_with("  v9.0.1 built (run 3)")


if __name__ == "__main__":
    unittest.main()
