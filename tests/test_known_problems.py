"""Known problems: the note at the top when something is broken for everyone."""

from __future__ import annotations

import os
import shutil
import subprocess
import sys
import unittest
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "app"))
sys.path.insert(0, str(Path(__file__).resolve().parent))
import _isolation  # noqa: E402,F401  (temp APPDATA, no log file, no game access, no online calls)

from _helpers import make_app  # noqa: E402

import online_api  # noqa: E402
from app_updates import known_problems_from  # noqa: E402

PAGE = "https://gd-quiet-status.instatus.com"
FLAGGED = {
    "flagged": [{"component": "screen-reading", "name": "Screen reading", "status": "problems",
                 "message": "Mutes a little early.  Update to 7.4.1."}],
    "incidents": [{"name": "Screen reading mutes early", "status": "IDENTIFIED", "url": PAGE + "/x"}],
    "page": PAGE,
}


class RowsTests(unittest.TestCase):
    def test_flagged_parts_are_the_rows_and_incidents_wait(self) -> None:
        kp = known_problems_from(FLAGGED)
        self.assertEqual(kp["page"], PAGE)
        self.assertEqual(kp["items"], [{"kind": "part", "title": "Screen reading", "status": "problems",
                                        "text": "Mutes a little early. Update to 7.4.1."}])
        self.assertTrue(kp["sig"])

    def test_incidents_show_when_nothing_is_flagged(self) -> None:
        kp = known_problems_from({**FLAGGED, "flagged": []})
        self.assertEqual([(i["kind"], i["title"], i["status"]) for i in kp["items"]],
                         [("incident", "Screen reading mutes early", "identified")])

    def test_nothing_wrong_or_nonsense_is_no_rows(self) -> None:
        for data in ({"flagged": [], "incidents": [], "page": PAGE}, None, "no", {"flagged": "x"},
                     {"flagged": [{"name": "X", "status": "working"}]},
                     {"incidents": [{"name": "Old", "status": "RESOLVED"}]}):
            self.assertEqual(known_problems_from(data)["items"], [], data)

    def test_only_the_status_page_is_linked(self) -> None:
        self.assertEqual(known_problems_from({**FLAGGED, "page": "https://evil.example"})["page"], "")


class AppTests(unittest.TestCase):
    def setUp(self) -> None:
        _web_ui, self.app, self.done = make_app()
        self.addCleanup(self.done)

    def check(self, data) -> None:
        old = os.environ.pop("GDQUIET_NO_ONLINE_API", None)
        try:
            with patch.object(online_api, "get_json", return_value=data) as got:
                self.app._check_known_problems()
            return got
        finally:
            if old is not None:
                os.environ["GDQUIET_NO_ONLINE_API"] = old

    def test_shown_then_hidden_until_the_problems_change(self) -> None:
        self.check(FLAGGED)
        kp = self.app.get_state(False, True)["known_problems"]
        self.assertTrue(kp["show"])
        self.assertEqual(kp["items"][0]["title"], "Screen reading")
        kp = self.app.dismiss_known_problems()["known_problems"]
        self.assertFalse(kp["show"])
        self.check(FLAGGED)   # the same problems: stays hidden
        self.assertFalse(self.app.get_state(False, True)["known_problems"]["show"])
        changed = {**FLAGGED, "flagged": [{**FLAGGED["flagged"][0], "status": "down", "message": "Not working."}]}
        self.check(changed)   # something new: shown again
        self.assertTrue(self.app.get_state(False, True)["known_problems"]["show"])

    def test_a_failed_check_keeps_what_was_known(self) -> None:
        self.check(FLAGGED)
        old = os.environ.pop("GDQUIET_NO_ONLINE_API", None)
        try:
            with patch.object(online_api, "get_json", side_effect=OSError("offline")):
                self.app._check_known_problems()
        finally:
            if old is not None:
                os.environ["GDQUIET_NO_ONLINE_API"] = old
        self.assertTrue(self.app.get_state(False, True)["known_problems"]["show"])

    def test_turned_off_asks_nothing_and_shows_nothing(self) -> None:
        self.check(FLAGGED)
        self.app.cfg["known_problems_banner"] = False
        got = self.check(FLAGGED)
        got.assert_not_called()
        self.assertFalse(self.app.get_state(False, True)["known_problems"]["show"])

    def test_the_status_page_opens_only_for_the_real_page(self) -> None:
        import app_updates

        with patch.object(app_updates.webbrowser, "open") as opened:
            self.app.open_status_page()   # nothing known yet
            self.check(FLAGGED)
            self.app.open_status_page()
        opened.assert_called_once_with(PAGE)


@unittest.skipUnless(shutil.which("node"), "Node.js isn't installed")
class WorkerTests(unittest.TestCase):
    def test_status_answer(self) -> None:
        out = subprocess.run(["node", "--no-warnings", str(ROOT / "tests" / "worker_status.mjs")],
                             capture_output=True, text=True, timeout=120)
        self.assertEqual(out.returncode, 0, out.stderr[-4000:])
        self.assertEqual(out.stdout.strip(), "ok")

    def test_app_and_discord_together(self) -> None:
        # Beta testing, news, shared completions, the bug inbox and /mystats (community.js).
        out = subprocess.run(["node", "--no-warnings", str(ROOT / "tests" / "worker_community.mjs")],
                             capture_output=True, text=True, timeout=120)
        self.assertEqual(out.returncode, 0, out.stderr[-4000:])
        self.assertEqual(out.stdout.strip(), "ok")

    def test_linked_further(self) -> None:
        # Roles from GD Quiet, DMs, #help and #suggestions, /profile, /race and the weekly challenge
        # (link.js, races.js, challenge.js).
        out = subprocess.run(["node", "--no-warnings", str(ROOT / "tests" / "worker_link.mjs")],
                             capture_output=True, text=True, timeout=120)
        self.assertEqual(out.returncode, 0, out.stderr[-4000:])
        self.assertEqual(out.stdout.strip(), "ok")

    def test_friends_and_messages(self) -> None:
        # /friend, /message, /goal, /remind and /compare, and what GD Quiet and its Watcher pick up (friends.js, pocket.js).
        out = subprocess.run(["node", "--no-warnings", str(ROOT / "tests" / "worker_friends.mjs")],
                             capture_output=True, text=True, timeout=120)
        self.assertEqual(out.returncode, 0, out.stderr[-4000:])
        self.assertEqual(out.stdout.strip(), "ok")

    def test_online_save_backups(self) -> None:
        # The Save backup add-on's online copies, a perk for boosting the GD Quiet Discord (saves.js).
        out = subprocess.run(["node", "--no-warnings", str(ROOT / "tests" / "worker_saves.mjs")],
                             capture_output=True, text=True, timeout=120)
        self.assertEqual(out.returncode, 0, out.stderr[-4000:])
        self.assertEqual(out.stdout.strip(), "ok")

    def test_staff_from_the_discord(self) -> None:
        # Staff in the app = the Staff (or Developer) role in the GD Quiet Discord (staff.js).
        out = subprocess.run(["node", "--no-warnings", str(ROOT / "tests" / "worker_staff.mjs")],
                             capture_output=True, text=True, timeout=120)
        self.assertEqual(out.returncode, 0, out.stderr[-4000:])
        self.assertEqual(out.stdout.strip(), "ok")

    def test_discord_applications(self) -> None:
        # Staff and Beta Tester applications: who can apply, the form, who decides (applications.js).
        out = subprocess.run(["node", "--no-warnings", str(ROOT / "tests" / "worker_applications.mjs")],
                             capture_output=True, text=True, timeout=120)
        self.assertEqual(out.returncode, 0, out.stderr[-4000:])
        self.assertEqual(out.stdout.strip(), "ok")

    def test_discord_update_roles(self) -> None:
        # Major, Medium and Small Updates: which kind a new version is, whom it pings, the menu to pick
        # them, and the one Updates role replaced by them (update_roles.js).
        out = subprocess.run(["node", "--no-warnings", str(ROOT / "tests" / "worker_update_roles.mjs")],
                             capture_output=True, text=True, timeout=120)
        self.assertEqual(out.returncode, 0, out.stderr[-4000:])
        self.assertEqual(out.stdout.strip(), "ok")

    def test_discord_bot(self) -> None:
        # Slash commands (signed requests only), /setup, the status message and incidents,
        # and each new release posted once (cloudflare/src/bot.js).
        out = subprocess.run(["node", "--no-warnings", str(ROOT / "tests" / "worker_bot.mjs")],
                             capture_output=True, text=True, timeout=120)
        self.assertEqual(out.returncode, 0, out.stderr[-4000:])
        self.assertEqual(out.stdout.strip(), "ok")

    def test_the_staff_consoles_server_commands(self) -> None:
        # The list of the developer's endpoints is complete, and its jobs need the admin key (cloudflare/src/console.js).
        out = subprocess.run(["node", "--no-warnings", str(ROOT / "tests" / "worker_console.mjs")],
                             capture_output=True, text=True, timeout=120)
        self.assertEqual(out.returncode, 0, out.stderr[-4000:])
        self.assertEqual(out.stdout.strip(), "ok")


if __name__ == "__main__":
    unittest.main()
