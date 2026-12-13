"""Report a bug (Settings): the app's side, and the Cloudflare helper's side run under Node."""

from __future__ import annotations

import base64
import os
import shutil
import subprocess
import sys
import unittest
import urllib.error
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "app"))
sys.path.insert(0, str(Path(__file__).resolve().parent))
import _isolation  # noqa: E402,F401  (temp APPDATA, no log file, no game access, no online calls)

import online_api  # noqa: E402
from test_bug_hunt import make_app  # noqa: E402

PNG = b"\x89PNG\r\n\x1a\n" + b"\x00" * 40
JPG = b"\xff\xd8\xff\xe0" + b"\x01" * 40
REF = "0123abcd-0000-4000-8000-00000000abcd"
TOKEN = "f" * 48


def data_url(data: bytes, kind: str = "image/png") -> str:
    return f"data:{kind};base64," + base64.b64encode(data).decode()


class HelperOn:
    def __enter__(self):
        self._old = os.environ.pop("GDQUIET_NO_ONLINE_API", None)

    def __exit__(self, *args):
        if self._old is not None:
            os.environ["GDQUIET_NO_ONLINE_API"] = self._old


class Server:
    """Stands in for the three calls (report, each screenshot, done)."""

    def __init__(self, fail_upload: int = -1) -> None:
        self.posts: list[tuple[str, dict]] = []
        self.files: list[tuple[str, bytes, str, str]] = []
        self.done: list[tuple[str, str]] = []
        self.fail_upload = fail_upload

    def post_json(self, url, body, ua, timeout_s=15.0):
        self.posts.append((url, body))
        return {"ok": True, "id": REF[:8], "ref": REF, "token": TOKEN, "files": body.get("files", 0)}

    def put_bytes(self, url, data, content_type, token, ua, timeout_s=60.0):
        if len(self.files) == self.fail_upload:
            self.fail_upload = -1
            raise urllib.error.URLError("dropped")
        self.files.append((url, data, content_type, token))
        return {"ok": True}

    def post_with_token(self, url, token, ua, timeout_s=15.0):
        self.done.append((url, token))
        return {"ok": True}

    def patches(self):
        return (patch.object(online_api, "post_json", side_effect=self.post_json),
                patch.object(online_api, "put_bytes", side_effect=self.put_bytes),
                patch.object(online_api, "post_with_token", side_effect=self.post_with_token))


class SendBugReportTests(unittest.TestCase):
    def setUp(self) -> None:
        self.web_ui, self.app, done = make_app()
        self.addCleanup(done)

    def send(self, form, server: Server | None = None, diagnostics: str = "diag\nSigned in as Cool Name.\nend"):
        server = server or Server()
        a, b, c = server.patches()
        with HelperOn(), a, b, c, patch.object(self.app, "get_diagnostics", return_value=diagnostics):
            res = self.web_ui.WebApi(self.app).send_bug_report(form)
        return res, server

    def test_sends_the_form_screenshots_and_diagnostics(self) -> None:
        res, server = self.send({
            "summary": "  Spotify   doesn't mute  ", "kind": "lag", "often": "every time", "details": " loud ",
            "steps": "1. play", "contact": "me#1", "images": [data_url(PNG), data_url(JPG, "image/jpeg")],
        })
        self.assertTrue(res["ok"], res)
        self.assertIn(REF[:8], res["message"])
        url, body = server.posts[0]
        self.assertEqual(url, online_api.BUG_URL)
        self.assertEqual(body["summary"], "Spotify doesn't mute")
        self.assertEqual((body["kind"], body["often"], body["details"], body["steps"], body["contact"]),
                         ("lag", "every time", "loud", "1. play", "me#1"))
        self.assertEqual(body["files"], 2)
        self.assertIn("diag", body["report"])
        self.assertNotIn("Cool Name", body["report"])         # same scrubbing as Send report
        self.assertNotIn("images", body)                       # screenshots go separately, as bytes
        self.assertEqual([(f[0], f[1], f[2], f[3]) for f in server.files], [
            (f"{online_api.BUG_URL}/{REF}/file/0", PNG, "image/png", TOKEN),
            (f"{online_api.BUG_URL}/{REF}/file/1", JPG, "image/jpeg", TOKEN),
        ])
        self.assertEqual(server.done, [(f"{online_api.BUG_URL}/{REF}/done", TOKEN)])

    def test_diagnostics_can_be_turned_off(self) -> None:
        res, server = self.send({"summary": "It crashed", "diagnostics": False})
        self.assertTrue(res["ok"])
        self.assertEqual(server.posts[0][1]["report"], "")
        self.assertEqual(server.posts[0][1]["files"], 0)
        self.assertEqual(server.done, [(f"{online_api.BUG_URL}/{REF}/done", TOKEN)])

    def test_diagnostics_are_on_unless_turned_off(self) -> None:
        for value in (True, None, "no", 0):
            _res, server = self.send({"summary": "It crashed", "diagnostics": value})
            self.assertIn("diag", server.posts[0][1]["report"], value)

    def test_a_summary_is_needed(self) -> None:
        res, server = self.send({"summary": "  a "})
        self.assertFalse(res["ok"])
        self.assertEqual(server.posts, [])
        res, server = self.send("not a form")
        self.assertFalse(res["ok"])
        self.assertEqual(server.posts, [])

    def test_only_real_images_and_at_most_four(self) -> None:
        images = [data_url(b"<html>hi</html>"), "javascript:alert(1)", 5, data_url(PNG), data_url(PNG),
                  data_url(PNG), data_url(PNG)]
        res, server = self.send({"summary": "Bad screenshots", "images": images})
        self.assertTrue(res["ok"])
        # The first four are looked at: two aren't images, one isn't text, one PNG goes.
        self.assertEqual(server.posts[0][1]["files"], 1)
        self.assertEqual(len(server.files), 1)
        self.assertIn("3 screenshots couldn't be sent", res["message"])

    def test_too_big_a_screenshot_is_left_out(self) -> None:
        big = PNG + b"\x00" * (4 * 1024 * 1024)
        res, server = self.send({"summary": "Huge screenshot", "images": [data_url(big)]})
        self.assertTrue(res["ok"])
        self.assertEqual(server.files, [])
        self.assertIn("1 screenshot couldn't be sent", res["message"])

    def test_a_failed_upload_still_finishes_the_report(self) -> None:
        res, server = self.send({"summary": "Upload drops", "images": [data_url(PNG), data_url(JPG, "image/jpeg")]},
                                Server(fail_upload=0))
        self.assertTrue(res["ok"])
        self.assertEqual(len(server.files), 1)
        self.assertEqual(len(server.done), 1)
        self.assertIn("1 screenshot couldn't be sent", res["message"])

    def test_errors_say_what_to_do(self) -> None:
        err = urllib.error.HTTPError(online_api.BUG_URL, 429, "slow down", None, None)  # type: ignore[arg-type]
        with HelperOn(), patch.object(online_api, "post_json", side_effect=err), \
                patch.object(self.app, "get_diagnostics", return_value="d"):
            res = self.app.send_bug_report({"summary": "Too many"})
        self.assertFalse(res["ok"])
        self.assertIn("hour", res["message"])
        with HelperOn(), patch.object(online_api, "post_json", side_effect=OSError("offline")), \
                patch.object(self.app, "get_diagnostics", return_value="d"):
            res = self.app.send_bug_report({"summary": "Offline"})
        self.assertFalse(res["ok"])
        self.assertIn("internet", res["message"])

    def test_preview_is_what_would_be_sent(self) -> None:
        with patch.object(self.app, "get_diagnostics", return_value="x\nSigned in as Cool Name.\nmail me@example.com"):
            text = self.web_ui.WebApi(self.app).bug_report_diagnostics()
        self.assertNotIn("Cool Name", text)
        self.assertNotIn("me@example.com", text)

    def test_nothing_sent_in_the_tests_by_default(self) -> None:
        with patch.object(online_api, "post_json") as post:
            res = self.app.send_bug_report({"summary": "Offline by default"})
        self.assertFalse(res["ok"])
        post.assert_not_called()


class PageTests(unittest.TestCase):
    def test_settings_opens_the_dialog_with_diagnostics_on(self) -> None:
        html = (ROOT / "app" / "ui" / "index.html").read_text(encoding="utf-8")
        self.assertIn('id="bug-open-btn"', html)
        self.assertIn('class="toggle on" id="bug-diag" role="switch" aria-checked="true"', html)
        self.assertNotIn('id="send-report-btn"', html)   # the old one-line form is gone
        script = (ROOT / "app" / "ui" / "app-bug.js").read_text(encoding="utf-8")
        self.assertIn("bugSetDiag(true);   // every new report starts with diagnostics on", script)
        self.assertIn("bugBind();", (ROOT / "app" / "ui" / "app-start.js").read_text(encoding="utf-8"))


@unittest.skipUnless(shutil.which("node"), "Node.js isn't installed")
class WorkerTests(unittest.TestCase):
    def test_report_screenshots_done_and_dashboard(self) -> None:
        out = subprocess.run(["node", "--no-warnings", str(ROOT / "tests" / "worker_bug_report.mjs")],
                             capture_output=True, text=True, timeout=120)
        self.assertEqual(out.returncode, 0, out.stderr[-4000:])
        self.assertEqual(out.stdout.strip(), "ok")


if __name__ == "__main__":
    unittest.main()
