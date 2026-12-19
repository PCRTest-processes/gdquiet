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

    def test_newer(self) -> None:
        self.assertTrue(rb.newer("8.4.0-beta.10", "8.4.0-beta.9"))
        self.assertTrue(rb.newer("8.4.0", "8.4.0-beta.9"))
        self.assertTrue(rb.newer("8.3.10", "8.3.9"))
        self.assertFalse(rb.newer("8.3.5", "8.3.5"))

    def test_not_a_version(self) -> None:
        with self.assertRaises(rb.ReleaseError):
            rb.parse("installer")


if __name__ == "__main__":
    unittest.main()
