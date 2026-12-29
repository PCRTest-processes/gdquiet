"""A release with the PC off (scripts/ship.py, "Release" on GitHub): the order it goes in, and what stops it.
Nothing is pushed or asked here: git, gh and the server are made up."""

from __future__ import annotations

import json
import sys
import tempfile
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
        for name, new in {"run": self.run_, "say": lambda _t: None, "follows": lambda _b, _c: True,
                          "check_all": self.checked, "website_ahead": lambda: self.site}.items():
            patcher = patch.object(ship, name, new)
            patcher.start()
            self.addCleanup(patcher.stop)
        sleeping = patch.object(ship.time, "sleep", lambda _s: None)
        sleeping.start()
        self.addCleanup(sleeping.stop)

    @staticmethod
    def checked(argv: list[str], info: bool = True):
        if argv[1] == "9.0.4":
            raise ReleaseError("app/updater.py says '9.0.3', not '9.0.4'")
        return "9.0.3", [("mic", "1.0.2")] if "all" in argv else []

    def run_(self, *args: str, cwd=None, check: bool = True) -> str:
        self.ran.append(args)
        return next((out for start, out in self.said.items() if " ".join(args).startswith(start)), "")

    def pushed(self) -> list[tuple]:
        return [a for a in self.ran if a[:2] == ("git", "push") or a[:3] == ("gh", "workflow", "run")]

    def test_the_pc_hands_it_over_and_pushes_nothing_to_main(self) -> None:
        self.said, self.site = {"git rev-parse": COMMIT + "\n"}, "b" * 40
        self.assertEqual(ship.start(["stable", "9.0.3"]), 0)
        self.assertEqual([a[-1] for a in self.pushed()[:2]], [f"{COMMIT}:refs/heads/next", "b" * 40 + ":refs/heads/next"])
        self.assertIn("what=stable 9.0.3", self.pushed()[2])
        self.assertIn("release.yml", self.pushed()[2])

    def test_what_the_pc_doesnt_hand_over(self) -> None:
        for said, version in (({}, "9.0.4"), ({"git diff": ".github/workflows/tests.yml\n"}, "9.0.3")):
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
                        ship.server()

    def test_an_answer_from_the_version_before_starts_the_count_again(self) -> None:
        answers = iter([""] * 14 + ["/v1/inbox/live answered 404"] + [""] * 15)
        with patch.object(ship, "healthy", lambda: next(answers)):
            self.assertEqual(ship.server(), 0)
        self.assertEqual(list(answers), [])

    def test_the_plan_says_what_there_is_to_do(self) -> None:
        def planned(files: str, argv: list[str]) -> dict[str, str]:
            self.said = {"git diff": files}
            with tempfile.TemporaryDirectory() as tmp, patch.dict("os.environ", {"GITHUB_OUTPUT": str(Path(tmp) / "out")}):
                self.assertEqual(ship.plan(COMMIT, argv), 0)
                return dict(line.split("=", 1) for line in (Path(tmp) / "out").read_text(encoding="utf-8").splitlines())

        got = planned("app/x.py\ncloudflare/README.md\n", ["stable", "9.0.3"])
        self.assertEqual((got["tag"], got["what"], got["addons"], got["server"], got["commands"]), ("v9.0.3", "stable 9.0.3", "[]", "false", "false"))
        got = planned("cloudflare/src/bot.js\ncloudflare/scripts/commands_schema.json\n", ["stable", "9.0.3", "addon", "all"])
        self.assertEqual((got["what"], got["server"], got["commands"]), ("stable 9.0.3 addon mic 1.0.2", "true", "true"))   # ("all" is nothing any more once they're tagged)
        self.assertEqual(json.loads(got["addons"]), [{"id": "mic", "version": "1.0.2", "tag": "v1.0.2-mic"}])
        self.assertEqual(self.pushed(), [])
        with self.assertRaises(ReleaseError):
            ship.plan(COMMIT, ["stable", "9.0.4"])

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

    def test_the_files_that_update_the_server_and_the_commands(self) -> None:
        for name, files in (("deploy_server.yml", ship.SERVER_FILES), ("register_commands.yml", ship.COMMAND_FILES)):
            flow = (ROOT / ".github" / "workflows" / name).read_text(encoding="utf-8").split("paths:")[1].splitlines()[1:]
            self.assertEqual(tuple(files), tuple(line.strip(" -'*") for line in flow[:len(files)]), name)
            self.assertNotIn("- '", flow[len(files)], name)


if __name__ == "__main__":
    unittest.main()
