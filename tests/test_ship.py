"""A release with the PC off (scripts/ship.py, "Ship from GitHub"): the order it goes in, and what stops it.
Nothing is pushed or asked here: git, gh and the server are made up."""

from __future__ import annotations

import sys
import unittest
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "scripts"))
import _isolation  # noqa: E402,F401
import ship  # noqa: E402
from release import ReleaseError  # noqa: E402

COMMIT = "a" * 40


class ShipTests(unittest.TestCase):
    def setUp(self) -> None:
        self.ran: list[tuple] = []
        self.said: dict[str, str] = {}
        self.site = ""
        for name, new in {"run": self.run_, "say": lambda _t: None, "follows": lambda _b, _c: True, "app_version": lambda: "9.0.3",
                          "check_notes": lambda: None, "website_ahead": lambda: self.site}.items():
            patcher = patch.object(ship, name, new)
            patcher.start()
            self.addCleanup(patcher.stop)
        sleeping = patch.object(ship.time, "sleep", lambda _s: None)
        sleeping.start()
        self.addCleanup(sleeping.stop)

    def run_(self, *args: str, cwd=None, check: bool = True) -> str:
        self.ran.append(args)
        return next((out for start, out in self.said.items() if " ".join(args).startswith(start)), "")

    def pushed(self) -> list[tuple]:
        return [a for a in self.ran if a[:2] == ("git", "push") or a[:3] == ("gh", "workflow", "run")]

    def test_the_pc_hands_it_over_and_pushes_nothing_to_main(self) -> None:
        self.said, self.site = {"git rev-parse": COMMIT + "\n"}, "b" * 40
        self.assertEqual(ship.start(["stable", "9.0.3"]), 0)
        self.assertEqual([a[-1] for a in self.pushed()[:2]], [f"{COMMIT}:refs/heads/tests", "b" * 40 + ":refs/heads/next"])
        self.assertIn("what=stable 9.0.3", self.pushed()[2])

    def test_what_the_pc_doesnt_hand_over(self) -> None:
        for said, version in (({"git status": " M app/x.py\n"}, "9.0.3"), ({}, "9.0.4"), ({"git diff": ".github/workflows/tests.yml\n"}, "9.0.3")):
            self.said, self.ran = said, []
            with self.assertRaises(ReleaseError):
                ship.start(["stable", version])
            self.assertEqual(self.pushed(), [], said)
        with patch.object(ship, "follows", lambda _b, _c: False), self.assertRaisesRegex(ReleaseError, "main has something"):
            ship.check(COMMIT)

    def test_the_server_is_asked_before_anything_is_released(self) -> None:
        good = {"/health": (200, '{"ok": true}'), "/v1/inbox/live": (401, "")}
        for answers, wrong in ((good, ""), ({**good, "/health": (500, "")}, "/health"), ({**good, "/health": (200, '{"ok": false}')}, "/health"),
                               ({**good, "/health": (200, "<html>")}, "/health"), ({**good, "/v1/inbox/live": (404, "")}, "inbox/live")):
            with patch.object(ship, "ask", lambda path, a=answers: a[path]):
                self.assertIn(wrong, ship.healthy())
                self.assertEqual(not ship.healthy(), not wrong)
                if wrong:
                    with self.assertRaisesRegex(ReleaseError, "nothing was released"):
                        ship.server("b" * 40, COMMIT)

    def test_an_answer_from_the_version_before_starts_the_count_again(self) -> None:
        answers = iter([""] * 14 + ["/v1/inbox/live answered 404"] + [""] * 15)
        with patch.object(ship, "healthy", lambda: next(answers)):
            self.assertEqual(ship.server("b" * 40, COMMIT), 0)
        self.assertEqual(list(answers), [])

    def test_it_waits_for_the_server_update_only_when_there_is_one(self) -> None:
        with patch.object(ship, "healthy", lambda: ""):
            self.said = {"git diff": "app/x.py\ncloudflare/README.md\n"}
            self.assertEqual(ship.server("b" * 40, COMMIT), 0)
            self.assertFalse([a for a in self.ran if a[0] == "gh"])
            self.said["git diff"] = "cloudflare/src/bot.js\n"
            answers = iter(["", "", "success"])
            with patch.object(ship, "deployed", lambda _c: next(answers)):
                self.assertEqual(ship.server("b" * 40, COMMIT), 0)
            with patch.object(ship, "deployed", lambda _c: "failure"), self.assertRaisesRegex(ReleaseError, "server update"):
                ship.server("b" * 40, COMMIT)
        self.said = {"gh run list": '[{"status": "in_progress", "conclusion": ""}]'}
        self.assertEqual(ship.deployed(COMMIT), "")

    def test_failed_tests_and_a_main_that_moved_on_stop_it(self) -> None:
        import test_on_github
        for state in ("failed", ""):
            with patch.object(test_on_github, "wait", lambda _c, s=state: s), self.assertRaisesRegex(ReleaseError, "nothing was pushed"):
                ship.tests(COMMIT)
        self.said = {"git ls-remote origin": "c" * 40 + "\trefs/heads/main\n"}
        with self.assertRaisesRegex(ReleaseError, "moved on"):
            ship.release(COMMIT, ["stable", "9.0.3"])
        self.assertEqual(self.pushed(), [])

    def test_the_website_token_is_never_in_a_command_or_an_error(self) -> None:
        import subprocess
        seen: list[list[str]] = []

        def refused(args, **more):
            seen.append(args)
            return subprocess.CompletedProcess(args, 1, "", "denied")

        with patch.dict("os.environ", {"WEBSITE_TOKEN": "made-up-token"}), patch.object(ship.subprocess, "run", refused):
            with self.assertRaisesRegex(ReleaseError, "website wasn't updated") as said:
                ship.website("b" * 40)
        self.assertNotIn("made-up-token", str(seen) + str(said.exception))

    def test_the_order_on_github(self) -> None:
        flow = (ROOT / ".github" / "workflows" / "ship.yml").read_text(encoding="utf-8")
        order = ["ship.py check", "ship.py tests", "refs/heads/main\"\n", "ship.py server", "ship.py website", "ship.py release"]
        at = [flow.index(step) for step in order]
        self.assertEqual(at, sorted(at))
        steps = flow[flow.index("steps:"):]
        self.assertNotIn("${{ inputs", "".join(line for line in steps.splitlines(True) if "if:" not in line), "through env only")
        self.assertEqual(tuple(ship.SERVER_FILES), tuple(line.strip(" -'*") for line in
                         (ROOT / ".github" / "workflows" / "deploy_server.yml").read_text(encoding="utf-8").split("paths:")[1].splitlines()[1:5]))


if __name__ == "__main__":
    unittest.main()
