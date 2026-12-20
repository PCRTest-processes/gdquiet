"""OBS tab > Auto-clips > Post clips in Discord: the clipper says when each clip's file is
finished, and GD Quiet posts it to the Rules tab's webhook (off until turned on)."""

from __future__ import annotations

import json
import sys
import tempfile
import time
import unittest
import urllib.error
from pathlib import Path
from unittest.mock import patch

APP_DIR = Path(__file__).resolve().parent.parent / "app"
sys.path.insert(0, str(APP_DIR))
import _isolation  # noqa: E402,F401  (temp APPDATA, no log file, no game access, no online calls)
from _helpers import make_app  # noqa: E402

import app_clip_post  # noqa: E402
import test_obs_clips as clips_tests  # noqa: E402  (its fake OBS; the module, so its tests don't run twice)
from test_obs_clips import wait_for  # noqa: E402

WEBHOOK = "https://discord.com/api/webhooks/123456789/" + "a" * 40


class ClipFinishedTests(unittest.TestCase):
    """The clipper tells GD Quiet about each finished clip (cut and named), never the raw one."""

    def setUp(self) -> None:
        clips_tests.ClipCuttingTests.setUp(self)   # (a fake OBS, and fake cutting, in self.dir)
        self.got: list[tuple[Path, str]] = []
        self.clipper._on_saved = lambda path, reason: self.got.append((path, reason))

    def test_a_cut_and_named_replay_clip(self) -> None:
        self.obs.replay_len = 300
        self.obs.replay_path = str(self.dir / "Replay 1.mkv")
        (self.dir / "Replay 1.mkv").write_bytes(b"x")
        self.clipper.save_clip("Bloodbath 87% new best", delay_s=0, rename_to="Bloodbath 87% new best",
                               run_started_at=time.monotonic() - 40.0)
        self.assertTrue(wait_for(lambda: bool(self.got)))
        path, reason = self.got[0]
        self.assertEqual(reason, "Bloodbath 87% new best")
        self.assertTrue(path.name.startswith("Bloodbath 87% new best"))
        self.assertNotIn("(raw)", path.name)               # the untouched replay is never the one posted
        self.assertEqual(path.read_bytes(), b"attempt")

    def test_a_clip_cut_from_the_recording(self) -> None:
        self.obs.replay_len = 300
        rec = self.dir / "2026-12-02 18-00-00.mkv"
        rec.write_bytes(b"recording")
        self.obs.record_path = str(rec)
        self.clipper.level_entered()
        self.assertTrue(wait_for(lambda: self.obs.record_on and not self.clipper._busy))
        self.obs.record_seconds = 7200.0
        self.clipper.save_clip("Tidal Wave complete", delay_s=0, rename_to="Tidal Wave complete",
                               run_started_at=time.monotonic() - 3600.0)
        self.assertTrue(wait_for(lambda: "when you leave the level" in self.clipper.status["message"]))
        self.clipper.level_left()
        self.assertTrue(wait_for(lambda: bool(self.got)))
        path, reason = self.got[0]
        self.assertEqual(reason, "Tidal Wave complete")
        self.assertTrue(path.name.startswith("Tidal Wave complete"))
        self.assertNotEqual(path, rec)

    def test_a_listener_that_fails_doesnt_stop_clips(self) -> None:
        def boom(path, reason):
            raise RuntimeError("listener broke")

        self.clipper._on_saved = boom
        self.obs.replay_path = str(self.dir / "Replay 2.mkv")
        (self.dir / "Replay 2.mkv").write_bytes(b"x")
        self.options["trim"] = False
        self.clipper.save_clip("x", delay_s=0, rename_to="x", run_started_at=time.monotonic() - 10.0)
        self.assertTrue(wait_for(lambda: self.clipper.status["ok"] is True and "Saved" in self.clipper.status["message"]))


class FakeResponse:
    def __enter__(self):
        return self

    def __exit__(self, *_a):
        return False

    def read(self, _n: int = -1) -> bytes:
        return b"{}"


class PostTests(unittest.TestCase):
    def setUp(self) -> None:
        self.web_ui, self.app, done = make_app()
        self.addCleanup(done)
        self.dir = Path(tempfile.mkdtemp())
        self.clip = self.dir / "Bloodbath 87% new best 2026-12-20 16-00.mp4"
        self.clip.write_bytes(b"\x00video\x00" * 100)
        self.sent: list = []

    def fake_open(self, request, timeout=None):
        self.sent.append(request)
        return FakeResponse()

    def test_off_until_turned_on(self) -> None:
        self.assertFalse(self.app.cfg["obs_clip_discord"])
        self.app.cfg["obs_clip_enabled"] = True
        with patch.object(self.app, "_post_clip") as post:
            self.app._clip_saved(self.clip, "Bloodbath 87% new best")
            time.sleep(0.05)
        post.assert_not_called()
        self.app.cfg["obs_clip_discord"] = True
        with patch.object(self.app, "_post_clip") as post:
            self.app._clip_saved(self.clip, "Bloodbath 87% new best")
            self.assertTrue(wait_for(lambda: post.called))

    def test_needs_the_webhook_link(self) -> None:
        with patch.object(self.app, "_secret", return_value=""):
            result = self.app._post_clip(self.clip, "Bloodbath 87% new best")
        self.assertIn("Rules tab", result)
        self.assertFalse(self.app._clip_post_state(self.app.cfg)["webhook_set"])

    def test_the_clip_is_posted_with_no_pings(self) -> None:
        with patch.object(self.app, "_secret", return_value=WEBHOOK), \
                patch.object(app_clip_post.urllib.request, "urlopen", self.fake_open):
            result = self.app._post_clip(self.clip, "Bloodbath 87% new best")
        self.assertTrue(result.startswith("Posted"), result)
        request = self.sent[0]
        self.assertEqual(request.full_url, WEBHOOK)
        self.assertTrue(request.get_header("Content-type").startswith("multipart/form-data; boundary="))
        body = request.data
        self.assertIn(self.clip.read_bytes(), body)                      # the video itself
        payload = json.loads(body.split(b"\r\n\r\n", 1)[1].split(b"\r\n--", 1)[0])
        self.assertEqual(payload["allowed_mentions"], {"parse": []})      # can't ping anyone
        self.assertEqual(payload["content"], "Bloodbath 87% new best")
        self.assertIn(b'filename="Bloodbath 87% new best 2026-12-20 16-00.mp4"', body)
        self.assertIn(b"Content-Type: video/mp4", body)
        state = self.app._clip_post_state(self.app.cfg)
        self.assertTrue(state["ok"])

    def test_a_clip_too_big_for_discord_is_a_note(self) -> None:
        with patch.object(self.app, "_secret", return_value=WEBHOOK), \
                patch.object(app_clip_post, "CLIP_POST_MAX_BYTES", 100), \
                patch.object(app_clip_post.urllib.request, "urlopen", self.fake_open):
            result = self.app._post_clip(self.clip, "Bloodbath 87% new best")
        self.assertIn("too big", result)
        request = self.sent[0]
        self.assertEqual(request.get_header("Content-type"), "application/json")
        message = json.loads(request.data)
        self.assertIn("more than Discord takes", message["content"])
        self.assertEqual(message["allowed_mentions"], {"parse": []})
        self.assertNotIn(b"video", request.data)

    def test_a_deleted_webhook_says_so(self) -> None:
        def gone(request, timeout=None):
            raise urllib.error.HTTPError(request.full_url, 404, "Not Found", {}, None)

        with patch.object(self.app, "_secret", return_value=WEBHOOK), \
                patch.object(app_clip_post.urllib.request, "urlopen", gone):
            result = self.app._post_clip(self.clip, "Bloodbath 87% new best")
        self.assertIn("doesn't work any more", result)
        self.assertFalse(self.app._clip_post_state(self.app.cfg)["ok"])

    def test_the_clipper_is_hooked_up(self) -> None:
        self.assertEqual(self.app.obs_clipper._on_saved, self.app._clip_saved)


if __name__ == "__main__":
    unittest.main()
