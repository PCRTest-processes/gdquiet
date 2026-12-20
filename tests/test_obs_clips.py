"""OBS auto-clips: the small obs-websocket 5 client, against a fake OBS on localhost."""

from __future__ import annotations

import base64
import hashlib
import json
import os
import socket
import struct
import sys
import tempfile
import threading
import time
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

APP_DIR = Path(__file__).resolve().parent.parent / "app"
sys.path.insert(0, str(APP_DIR))
import _isolation  # noqa: E402,F401  (temp APPDATA, no log file, no game access)

from _helpers import fake  # noqa: E402

import obs_clips  # noqa: E402
from test_app import web_app  # noqa: E402

GUID = "258EAFA5-E914-47DA-95CA-C5AB0DC85B11"


class FakeObs:
    """Just enough of OBS's WebSocket server: handshake, Hello/Identify (with a
    password if set), and the replay buffer requests."""

    def __init__(self, password: str = "", replay_on: bool = True) -> None:
        self.password = password
        self.replay_on = replay_on
        self.replay_len: float | None = None     # Maximum Replay Time (None: OBS won't say)
        self.replay_path = ""                    # what SaveReplayBuffer "writes"
        self.last_replay = ""
        self.record_on = False
        self.record_seconds = 0.0                # how far into the recording OBS is
        self.record_path = ""                    # what StopRecord says it wrote
        self.stop_lag = 0                        # status checks that still say "recording" after StopRecord
        self.record_paused = False
        self.starts = 0
        self.requests: list[str] = []
        self._lag = 0
        self.server = socket.socket()
        self.server.bind(("127.0.0.1", 0))
        self.server.listen(5)
        self.port = self.server.getsockname()[1]
        self._stop = False
        threading.Thread(target=self._serve, daemon=True).start()

    def close(self) -> None:
        self._stop = True
        self.server.close()

    @staticmethod
    def _send(conn: socket.socket, obj: dict | None = None, opcode: int = 1, raw: bytes = b"") -> None:
        payload = json.dumps(obj).encode() if obj is not None else raw
        head = bytes([0x80 | opcode])
        head += bytes([len(payload)]) if len(payload) < 126 else bytes([126]) + struct.pack(">H", len(payload))
        conn.sendall(head + payload)

    @staticmethod
    def _recv(conn: socket.socket) -> dict:
        def exact(n: int) -> bytes:
            data = b""
            while len(data) < n:
                chunk = conn.recv(n - len(data))
                if not chunk:
                    raise ConnectionError
                data += chunk
            return data

        b0, b1 = exact(2)
        assert b1 & 0x80, "clients must mask their frames"
        n = b1 & 0x7F
        if n == 126:
            n = struct.unpack(">H", exact(2))[0]
        mask = exact(4)
        payload = bytes(b ^ mask[i % 4] for i, b in enumerate(exact(n)))
        return json.loads(payload)

    def _serve(self) -> None:
        while not self._stop:
            try:
                conn, _ = self.server.accept()
            except OSError:
                return
            threading.Thread(target=self._handle, args=(conn,), daemon=True).start()

    def _handle(self, conn: socket.socket) -> None:
        try:
            data = b""
            while b"\r\n\r\n" not in data:
                data += conn.recv(4096)
            key = next(ln.split(":", 1)[1].strip() for ln in data.decode().split("\r\n") if ln.lower().startswith("sec-websocket-key"))
            accept = base64.b64encode(hashlib.sha1((key + GUID).encode()).digest()).decode()
            conn.sendall(
                f"HTTP/1.1 101 Switching Protocols\r\nUpgrade: websocket\r\nConnection: Upgrade\r\nSec-WebSocket-Accept: {accept}\r\n\r\n".encode()
            )
            hello: dict = {"obsWebSocketVersion": "5.5.0", "rpcVersion": 1}
            salt, challenge = "c2FsdA==", "Y2hhbGxlbmdl"
            if self.password:
                hello["authentication"] = {"salt": salt, "challenge": challenge}
            self._send(conn, {"op": 0, "d": hello})
            ident = self._recv(conn)
            if self.password and ident["d"].get("authentication") != obs_clips.auth_response(self.password, salt, challenge):
                self._send(conn, opcode=8, raw=struct.pack(">H", 4009) + b"Authentication failed.")
                return
            self._send(conn, {"op": 2, "d": {"negotiatedRpcVersion": 1}})
            while True:
                req = self._recv(conn)["d"]
                kind = req["requestType"]
                self.requests.append(kind)
                data_out: dict = {}
                ok, comment = True, ""
                if kind == "GetVersion":
                    data_out = {"obsVersion": "31.0.0"}
                elif kind == "GetReplayBufferStatus":
                    data_out = {"outputActive": self.replay_on}
                elif kind == "StartReplayBuffer":
                    self.replay_on = True
                elif kind == "SaveReplayBuffer":
                    ok, comment = self.replay_on, "" if self.replay_on else "Replay buffer is not active."
                    if ok and self.replay_path:
                        self.last_replay = self.replay_path
                elif kind == "GetLastReplayBufferReplay":
                    ok = bool(self.last_replay)
                    data_out = {"savedReplayPath": self.last_replay}
                elif kind == "GetProfileParameter":
                    name = req["requestData"]["parameterName"]
                    value = "Simple" if name == "Mode" else (str(int(self.replay_len)) if self.replay_len else None)
                    data_out = {"parameterValue": value, "defaultParameterValue": None}
                elif kind == "GetRecordStatus":
                    active = self.record_on or self._lag > 0
                    self._lag = max(0, self._lag - 1)
                    data_out = {"outputActive": active, "outputPaused": self.record_paused,
                                "outputDuration": int(self.record_seconds * 1000)}
                elif kind == "StartRecord":
                    if self._lag > 0:   # still finishing the last file
                        ok, comment = False, "Output is stopping."
                    else:
                        self.record_on, self.record_seconds = True, 0.0
                        self.starts += 1
                elif kind == "StopRecord":
                    self.record_on = False
                    self._lag = self.stop_lag
                    data_out = {"outputPath": self.record_path}
                self._send(conn, {"op": 7, "d": {
                    "requestType": kind, "requestId": req["requestId"],
                    "requestStatus": {"result": ok, "code": 100 if ok else 501, "comment": comment},
                    "responseData": data_out,
                }})
        except (ConnectionError, OSError, StopIteration, json.JSONDecodeError):
            pass
        finally:
            conn.close()


def wait_for(predicate, timeout: float = 5.0) -> bool:
    end = time.monotonic() + timeout
    while time.monotonic() < end:
        if predicate():
            return True
        time.sleep(0.02)
    return predicate()


class ObsClipTests(unittest.TestCase):
    def test_auth_matches_the_obs_websocket_5_formula(self) -> None:
        # Worked example: secret = b64(sha256("supersecretpassword" + salt)), then with the challenge.
        secret = base64.b64encode(hashlib.sha256(b"pwsalt").digest()).decode()
        expected = base64.b64encode(hashlib.sha256((secret + "chal").encode()).digest()).decode()
        self.assertEqual(obs_clips.auth_response("pw", "salt", "chal"), expected)

    def test_frames_are_masked_and_sized(self) -> None:
        frame = obs_clips.encode_frame("x" * 300)
        self.assertEqual(frame[0], 0x81)
        self.assertEqual(frame[1], 0x80 | 126)
        self.assertEqual(struct.unpack(">H", frame[2:4])[0], 300)

    def test_saves_a_clip_with_a_password(self) -> None:
        obs = FakeObs(password="hunter2")
        self.addCleanup(obs.close)
        clipper = obs_clips.ObsClipper(lambda: (obs.port, "hunter2"))
        self.assertTrue(clipper.save_clip("new best", delay_s=0))
        self.assertTrue(wait_for(lambda: "SaveReplayBuffer" in obs.requests))
        self.assertTrue(wait_for(lambda: clipper.status["ok"] is True))
        self.assertIn("Saved a clip", clipper.status["message"])

    def test_wrong_password_is_explained(self) -> None:
        obs = FakeObs(password="right")
        self.addCleanup(obs.close)
        status = obs_clips.ObsClipper(lambda: (obs.port, "wrong")).test()
        self.assertFalse(status["ok"])
        self.assertIn("password", status["message"])

    def test_missing_password_is_explained(self) -> None:
        obs = FakeObs(password="right")
        self.addCleanup(obs.close)
        status = obs_clips.ObsClipper(lambda: (obs.port, "")).test()
        self.assertFalse(status["ok"])
        self.assertIn("password", status["message"])

    def test_test_starts_a_replay_buffer_that_is_off(self) -> None:
        obs = FakeObs(replay_on=False)
        self.addCleanup(obs.close)
        status = obs_clips.ObsClipper(lambda: (obs.port, "")).test()
        self.assertTrue(status["ok"])
        self.assertIn("StartReplayBuffer", obs.requests)
        self.assertTrue(obs.replay_on)

    def test_clip_with_the_buffer_off_starts_it_for_next_time(self) -> None:
        obs = FakeObs(replay_on=False)
        self.addCleanup(obs.close)
        clipper = obs_clips.ObsClipper(lambda: (obs.port, ""))
        clipper.save_clip("complete", delay_s=0)
        self.assertTrue(wait_for(lambda: clipper.status["ok"] is False))
        self.assertIn("Replay Buffer was off", clipper.status["message"])
        self.assertNotIn("SaveReplayBuffer", obs.requests)
        self.assertTrue(obs.replay_on)

    def test_obs_not_running(self) -> None:
        sock = socket.socket()
        sock.bind(("127.0.0.1", 0))
        port = sock.getsockname()[1]
        sock.close()   # nothing listens there now
        status = obs_clips.ObsClipper(lambda: (port, "")).test()
        self.assertFalse(status["ok"])
        self.assertIn("Couldn't reach OBS", status["message"])


class ClipCuttingTests(unittest.TestCase):
    """Clips are cut to the attempt: from the Replay Buffer, or (long attempts) from the recording."""

    def setUp(self) -> None:
        import tempfile

        self.obs = FakeObs()
        self.addCleanup(self.obs.close)
        self.dir = Path(tempfile.mkdtemp())
        self.cuts: list[tuple] = []
        self.trims: list[tuple] = []
        real_cut, real_trim = obs_clips.cut_video, obs_clips.cut_attempt

        def fake_cut(src, dst, start, end=None, cancel=None):
            self.cuts.append((Path(src).name, Path(dst).name, round(start, 1), None if end is None else round(end, 1)))
            Path(dst).write_bytes(b"clip")

        def fake_trim(path, keep, drop_end=0.0):
            self.trims.append((Path(path).name, round(keep, 1)))
            clip = Path(path).with_name(Path(path).stem + " (attempt)" + Path(path).suffix)
            clip.write_bytes(b"attempt")
            return "cut", str(clip)

        obs_clips.cut_video = fake_cut
        obs_clips.cut_attempt = fake_trim
        self.addCleanup(setattr, obs_clips, "cut_video", real_cut)
        self.addCleanup(setattr, obs_clips, "cut_attempt", real_trim)
        self.options = {"trim": True, "long_record": True}
        self.clipper = obs_clips.ObsClipper(lambda: (self.obs.port, ""), get_options=lambda: self.options)

    def saved(self) -> bool:
        return self.clipper.status["ok"] is True and "Saved" in self.clipper.status["message"]

    def test_a_replay_clip_is_cut_to_the_attempt(self) -> None:
        self.obs.replay_len = 300
        self.obs.replay_path = str(self.dir / "Replay 1.mkv")
        (self.dir / "Replay 1.mkv").write_bytes(b"x")
        self.clipper.save_clip("Bloodbath 87% new best", delay_s=0, rename_to="Bloodbath 87% new best",
                               run_started_at=time.monotonic() - 40.0)
        self.assertTrue(wait_for(self.saved))
        self.assertEqual(len(self.trims), 1)
        self.assertEqual(self.trims[0][0], "Replay 1.mkv")
        self.assertAlmostEqual(self.trims[0][1], 42.0, delta=1.0)   # 40 s attempt + 2 s before it
        names = sorted(p.name for p in self.dir.iterdir())
        clip = [n for n in names if n.startswith("Bloodbath 87% new best") and not n.endswith("(raw).mkv")]
        raw = [n for n in names if n.startswith("Bloodbath 87% new best") and n.endswith("(raw).mkv")]
        self.assertEqual(len(clip), 1)
        self.assertEqual((self.dir / clip[0]).read_bytes(), b"attempt")
        self.assertEqual(len(raw), 1)                      # OBS's replay, untouched: raw footage for lists
        self.assertEqual((self.dir / raw[0]).read_bytes(), b"x")
        self.assertIn("raw footage", self.clipper.status["message"])

    def test_without_cutting_the_whole_replay_is_kept(self) -> None:
        self.options["trim"] = False
        self.obs.replay_path = str(self.dir / "Replay 2.mkv")
        (self.dir / "Replay 2.mkv").write_bytes(b"x")
        self.clipper.save_clip("x", delay_s=0, rename_to="x", run_started_at=time.monotonic() - 40.0)
        self.assertTrue(wait_for(self.saved))
        self.assertEqual(self.trims, [])

    def test_a_long_attempt_is_cut_from_the_recording_gd_quiet_made(self) -> None:
        self.obs.replay_len = 300                       # 5 minutes of Replay Buffer
        rec = self.dir / "2026-12-02 18-00-00.mkv"
        rec.write_bytes(b"recording")
        self.obs.record_path = str(rec)
        self.clipper.level_entered()
        self.assertTrue(wait_for(lambda: self.obs.record_on and not self.clipper._busy))
        self.obs.record_seconds = 7200.0                # two hours in, after a 1-hour attempt
        self.clipper.save_clip("Tidal Wave complete", delay_s=0, rename_to="Tidal Wave complete",
                               folder="Tidal Wave", run_started_at=time.monotonic() - 3600.0)
        self.assertTrue(wait_for(lambda: "when you leave the level" in self.clipper.status["message"]))
        self.assertNotIn("SaveReplayBuffer", self.obs.requests)
        self.clipper.level_left()
        self.assertTrue(wait_for(lambda: bool(self.cuts) and not self.clipper._busy))
        src, dst, start, end = self.cuts[0]
        self.assertEqual(src, rec.name)
        self.assertTrue(dst.startswith("Tidal Wave complete"))
        self.assertAlmostEqual(start, 3598.0, delta=1.0)   # 7200 - (3600 + 2)
        self.assertAlmostEqual(end, 7200.0, delta=0.5)
        self.assertTrue((self.dir / "Tidal Wave").is_dir())
        self.assertFalse(self.obs.record_on)
        self.assertTrue(rec.exists())                      # it has a completion in it: kept as raw footage
        self.assertEqual(rec.read_bytes(), b"recording")  # and never changed

    def test_your_own_recording_is_kept_and_restarted(self) -> None:
        self.obs.record_on, self.obs.record_seconds = True, 1000.0
        self.obs.replay_on = False                      # no Replay Buffer at all: always from the recording
        rec = self.dir / "mine.mkv"
        rec.write_bytes(b"recording")
        self.obs.record_path = str(rec)
        self.clipper.level_entered()
        self.clipper.save_clip("x complete", delay_s=0, run_started_at=time.monotonic() - 60.0)
        self.assertTrue(wait_for(lambda: bool(self.clipper._pending)))
        self.clipper.level_left()
        self.assertTrue(wait_for(lambda: bool(self.cuts) and not self.clipper._busy))
        self.assertTrue(rec.exists())
        self.assertTrue(self.obs.record_on)            # started again after the cut
        self.assertEqual(self.obs.requests.count("StartRecord"), 1)

    def test_leaving_without_a_clip_just_stops_gd_quiets_recording(self) -> None:
        rec = self.dir / "unused.mkv"
        rec.write_bytes(b"recording")
        self.obs.record_path = str(rec)
        self.clipper.level_entered()
        self.assertTrue(wait_for(lambda: self.obs.record_on and not self.clipper._busy))
        self.clipper.level_left()
        self.assertTrue(wait_for(lambda: not self.obs.record_on and not self.clipper._busy))
        self.assertEqual(self.cuts, [])
        self.assertFalse(rec.exists())

    def test_with_recording_clips_on_a_short_attempt_is_cut_from_the_recording_too(self) -> None:
        self.obs.replay_len = 300                       # the Replay Buffer could hold it...
        rec = self.dir / "short.mkv"
        rec.write_bytes(b"recording")
        self.obs.record_path = str(rec)
        self.clipper.level_entered()
        self.assertTrue(wait_for(lambda: self.obs.record_on and not self.clipper._busy))
        self.obs.record_seconds = 600.0
        self.clipper.save_clip("Bloodbath 40% new best", delay_s=0, run_started_at=time.monotonic() - 30.0)
        self.assertTrue(wait_for(lambda: bool(self.clipper._pending)))
        self.assertNotIn("SaveReplayBuffer", self.obs.requests)   # ...but it comes from the recording
        self.clipper.level_left()
        self.assertTrue(wait_for(lambda: bool(self.cuts) and not self.clipper._busy))
        _src, _dst, start, end = self.cuts[0]
        self.assertAlmostEqual(start, 568.0, delta=1.0)           # 600 - (30 + 2)
        self.assertAlmostEqual(end, 600.0, delta=0.5)

    def test_without_obs_recording_it_falls_back_to_the_replay_buffer(self) -> None:
        self.obs.replay_path = str(self.dir / "Replay 4.mkv")
        (self.dir / "Replay 4.mkv").write_bytes(b"x")
        self.clipper.save_clip("x", delay_s=0, run_started_at=time.monotonic() - 30.0)   # never entered a level
        self.assertTrue(wait_for(lambda: "SaveReplayBuffer" in self.obs.requests and not self.clipper._busy))
        self.assertEqual(self.clipper._pending, [])

    def test_going_straight_back_into_a_level_still_records(self) -> None:
        # OBS says it's still recording for a moment after StopRecord (finishing the file).
        self.obs.stop_lag = 4
        rec = self.dir / "first.mkv"
        rec.write_bytes(b"recording")
        self.obs.record_path = str(rec)
        self.clipper.level_entered()
        self.assertTrue(wait_for(lambda: self.obs.record_on and not self.clipper._busy))
        self.clipper.level_left()
        self.clipper.level_entered()                    # straight back in
        self.assertTrue(wait_for(lambda: not self.clipper._busy))
        self.assertTrue(self.obs.record_on)             # a new recording started
        self.assertEqual(self.obs.starts, 2)
        self.assertFalse(rec.exists())                  # and the finished one was deleted

    def test_your_own_recording_restarts_after_obs_finishes_the_file(self) -> None:
        self.obs.stop_lag = 4
        self.obs.record_on, self.obs.record_seconds = True, 500.0
        self.obs.replay_on = False
        rec = self.dir / "mine2.mkv"
        rec.write_bytes(b"recording")
        self.obs.record_path = str(rec)
        self.clipper.save_clip("x complete", delay_s=0, run_started_at=time.monotonic() - 20.0)
        self.assertTrue(wait_for(lambda: bool(self.clipper._pending)))
        self.clipper.level_left()
        self.assertTrue(wait_for(lambda: bool(self.cuts) and not self.clipper._busy))
        self.assertTrue(self.obs.record_on)             # your recording carries on
        self.assertTrue(rec.exists())

    def test_a_recording_obs_still_has_open_is_deleted_later(self) -> None:
        rec = self.dir / "locked.mkv"
        rec.write_bytes(b"recording")
        self.obs.record_path = str(rec)
        real_remove = obs_clips.os.remove
        fails = {"left": 9}   # more than one round of retries

        def flaky_remove(path):
            if fails["left"] > 0:
                fails["left"] -= 1
                raise PermissionError("in use")
            real_remove(path)

        obs_clips.os.remove = flaky_remove
        self.addCleanup(setattr, obs_clips.os, "remove", real_remove)
        self.clipper.level_entered()
        self.assertTrue(wait_for(lambda: self.obs.record_on and not self.clipper._busy))
        self.clipper.level_left()
        self.assertTrue(wait_for(lambda: not self.clipper._busy, timeout=10))
        self.assertTrue(rec.exists())                       # OBS still had it: kept for later
        self.assertEqual(self.clipper._to_delete, [str(rec)])
        self.clipper.level_left()                           # next time round it goes
        self.assertTrue(wait_for(lambda: not self.clipper._busy and not rec.exists(), timeout=10))
        self.assertEqual(self.clipper._to_delete, [])

    def test_long_attempts_off_never_records(self) -> None:
        self.options["long_record"] = False
        self.obs.replay_path = str(self.dir / "Replay 3.mkv")
        (self.dir / "Replay 3.mkv").write_bytes(b"x")
        self.clipper.level_entered()
        self.clipper.save_clip("x", delay_s=0, run_started_at=time.monotonic() - 9000.0)
        self.assertTrue(wait_for(lambda: "SaveReplayBuffer" in self.obs.requests and not self.clipper._busy))
        self.assertNotIn("StartRecord", self.obs.requests)


try:
    import av  # noqa: F401  # pyright: ignore[reportMissingImports]  (PyAV: installed with the app's requirements; the release build runs these)
    HAVE_AV = True
except ImportError:
    HAVE_AV = False


@unittest.skipUnless(HAVE_AV, "PyAV isn't installed")
class RealVideoCutTests(unittest.TestCase):
    """Cut real H.264 + AAC videos, like OBS writes, in the formats OBS can record."""

    FPS, SECONDS, GOP = 30, 20, 60   # a keyframe every 2 s, like OBS

    def make(self, path: Path, options: dict | None = None) -> None:
        from fractions import Fraction

        import av  # pyright: ignore[reportMissingImports]
        from PIL import Image

        with av.open(str(path), "w", options=options or {}) as out:
            v = out.add_stream("libx264", rate=self.FPS, options={"g": str(self.GOP), "bf": "2", "preset": "ultrafast"})
            v.width, v.height, v.pix_fmt = 160, 120, "yuv420p"
            a = out.add_stream("aac", rate=48000)
            a.layout = "stereo"
            for i in range(self.FPS * self.SECONDS):
                # Brightness = which second it is (x10), to check where a cut starts.
                level = (i // self.FPS) * 10
                frame = av.VideoFrame.from_image(Image.new("RGB", (160, 120), (level, level, level)))
                frame.pts, frame.time_base = i, Fraction(1, self.FPS)
                for p in v.encode(frame):
                    out.mux(p)
            for p in v.encode():
                out.mux(p)
            for k in range(48000 * self.SECONDS // 1024):
                af = av.AudioFrame(format="fltp", layout="stereo", samples=1024)
                for plane in af.planes:
                    plane.update(bytes(plane.buffer_size))   # silence
                af.sample_rate, af.pts = 48000, k * 1024
                for p in a.encode(af):
                    out.mux(p)
            for p in a.encode():
                out.mux(p)

    @staticmethod
    def first_second(path: Path) -> float:
        import av  # pyright: ignore[reportMissingImports]
        from PIL import ImageStat

        with av.open(str(path)) as inp:
            image = next(inp.decode(video=0)).to_image().convert("L")
            return ImageStat.Stat(image).mean[0] / 10

    def check(self, ext: str, options: dict | None = None) -> None:
        import tempfile

        d = Path(tempfile.mkdtemp())
        src, cut = d / f"rec{ext}", d / f"cut{ext}"
        self.make(src, options)
        obs_clips.cut_video(src, cut, 11.0, 16.0)
        # Starts on the keyframe at 10 s (never after 11 s), ends at 16 s.
        self.assertAlmostEqual(self.first_second(cut), 10.0, delta=0.6)
        self.assertAlmostEqual(obs_clips.media_duration(cut) or 0.0, 6.0, delta=0.6)
        replay = d / f"replay{ext}"
        self.make(replay, options)
        before = replay.read_bytes()
        result, clip = obs_clips.cut_attempt(replay, 7.0)
        self.assertEqual(result, "cut")
        self.assertAlmostEqual(obs_clips.media_duration(clip) or 0.0, 8.0, delta=1.2)
        self.assertEqual(replay.read_bytes(), before)                     # the replay itself is never changed
        self.assertEqual(obs_clips.cut_attempt(replay, 60.0), ("short", ""))   # shorter than the attempt: no copy

    def test_mkv(self) -> None:
        self.check(".mkv")

    def test_a_late_clip_has_its_extra_end_cut_off(self) -> None:
        import tempfile

        replay = Path(tempfile.mkdtemp()) / "late.mkv"
        self.make(replay)                                  # 20 s
        # Saved 4 s late: keep the 5 s before the last 4 s (from 11 s to 16 s).
        result, clip = obs_clips.cut_attempt(replay, 5.0, drop_end_s=4.0)
        self.assertEqual(result, "cut")
        self.assertAlmostEqual(self.first_second(Path(clip)), 10.0, delta=0.6)   # keyframe at or before 11 s
        self.assertAlmostEqual(obs_clips.media_duration(clip) or 0.0, 6.0, delta=0.6)
        self.assertAlmostEqual(obs_clips.media_duration(replay) or 0.0, 20.0, delta=0.6)   # untouched

    def test_mp4(self) -> None:
        self.check(".mp4")

    def test_hybrid_mp4(self) -> None:
        # OBS 30.2+ records "Hybrid MP4" by default: a fragmented MP4.
        self.check(".mp4", {"movflags": "frag_keyframe+empty_moov+default_base_moof"})

    def test_mov_and_flv(self) -> None:
        self.check(".mov")
        self.check(".flv")


class ObsCrashTests(unittest.TestCase):
    class FakeObs:
        def __init__(self, active: bool, duration_s: float) -> None:
            self.active, self.duration_s, self.requests = active, duration_s, []

        def __enter__(self):
            return self

        def __exit__(self, *a):
            return False

        def request(self, kind: str, data=None):
            self.requests.append(kind)
            if kind == "GetRecordStatus":
                return {"outputActive": self.active, "outputDuration": self.duration_s * 1000}
            if kind == "StopRecord":
                self.active = False
                return {"outputPath": "C:/rec/2026-12-05 10-00-00.mkv"}
            return {}

    def _clipper(self, marker: Path) -> obs_clips.ObsClipper:
        return obs_clips.ObsClipper(lambda: (4455, ""), marker_path=marker)

    def test_own_recording_is_marked_while_it_runs(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            marker = Path(tmp) / "obs-recording.json"
            c = self._clipper(marker)
            c._started_own()
            self.assertTrue(marker.exists())
            c._own_recording = False
            c._sync_marker()
            self.assertFalse(marker.exists())

    def test_after_a_crash_gd_quiets_recording_is_stopped(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            marker = Path(tmp) / "obs-recording.json"
            marker.write_text(json.dumps({"started": time.time() - 600}), encoding="utf-8")
            obs = self.FakeObs(active=True, duration_s=600)   # running since GD Quiet started it
            c = self._clipper(marker)
            with patch.object(c, "_open", return_value=obs):
                self.assertEqual(c.recover_after_crash(), "stopped")
            self.assertIn("StopRecord", obs.requests)
            self.assertFalse(marker.exists())

    def test_a_recording_you_started_later_is_left_alone(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            marker = Path(tmp) / "obs-recording.json"
            marker.write_text(json.dumps({"started": time.time() - 3600}), encoding="utf-8")
            obs = self.FakeObs(active=True, duration_s=120)   # started 2 minutes ago: yours
            c = self._clipper(marker)
            with patch.object(c, "_open", return_value=obs):
                self.assertEqual(c.recover_after_crash(), "not ours")
            self.assertNotIn("StopRecord", obs.requests)
            self.assertFalse(marker.exists())

    def test_obs_not_answering_tries_again_next_start(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            marker = Path(tmp) / "obs-recording.json"
            marker.write_text(json.dumps({"started": time.time() - 60}), encoding="utf-8")
            c = self._clipper(marker)
            with patch.object(c, "_open", side_effect=obs_clips.ObsError("OBS isn't open")):
                self.assertEqual(c.recover_after_crash(), "later")
            self.assertTrue(marker.exists())


class ObsClosedTests(unittest.TestCase):
    def test_entering_levels_with_obs_closed_is_quiet(self) -> None:
        notes: list[str] = []
        c = obs_clips.ObsClipper(lambda: (4455, ""), log=lambda fmt, *a: notes.append(fmt % a))
        with patch.dict(os.environ, {"GDQUIET_ASSUME_OBS_RUNNING": ""}), patch.object(
            obs_clips, "obs_running", return_value=False
        ), patch.object(c, "_open", side_effect=AssertionError("tried OBS")) as opened:
            for _ in range(5):
                c._enter_level({})
        opened.assert_not_called()
        self.assertEqual(len(notes), 1)                  # said once, not on every level
        self.assertNotEqual(c.status.get("ok"), False)   # no error shown in the app


class ClipKeepTests(unittest.TestCase):
    def test_8_a_new_recording_starts_with_nothing_worth_keeping(self) -> None:
        clipper = obs_clips.ObsClipper(lambda: (1, ""))
        clipper.note_run_worth_keeping()       # a new best long before (Replay Buffer mode)
        clipper._started_own()                  # later, GD Quiet starts its own recording
        self.assertFalse(clipper._keep_recording)


class ClipBugTests(unittest.TestCase):
    def setUp(self) -> None:
        self.obs = FakeObs()
        self.addCleanup(self.obs.close)
        self.dir = Path(tempfile.mkdtemp())
        self.options = {"trim": True, "long_record": False}
        self.clipper = obs_clips.ObsClipper(lambda: (self.obs.port, ""), get_options=lambda: self.options)
        self.trims: list[tuple] = []
        real_trim = obs_clips.cut_attempt
        self.trim_result = "cut"

        def fake_trim(path, keep, drop_end=0.0):
            self.trims.append((round(keep, 1), round(drop_end, 1)))
            return self.trim_result, ""

        obs_clips.cut_attempt = fake_trim
        self.addCleanup(setattr, obs_clips, "cut_attempt", real_trim)
        self.obs.replay_path = str(self.dir / "Replay.mkv")
        (self.dir / "Replay.mkv").write_bytes(b"x")

    def job(self, late_s: float, attempt_s: float) -> dict:
        now = time.monotonic()
        return {"kind": "clip", "due": now - late_s, "reason": "x", "rename_to": None, "folder": None,
                "started_at": now - late_s - attempt_s}

    def test_5_a_replay_shorter_than_the_attempt_says_so(self) -> None:
        self.trim_result = "short"
        self.clipper._save_one(self.job(0.0, 400.0))
        self.assertIn("shorter than this attempt", self.clipper.status["message"])

    def test_9_recording_clips_work_with_cut_clips_off(self) -> None:
        self.options.update(trim=False, long_record=True)
        self.obs.record_on, self.obs.record_seconds = True, 300.0
        self.clipper._save_one(self.job(0.0, 30.0))
        self.assertEqual(len(self.clipper._pending), 1)   # from the recording, not the Replay Buffer
        self.assertNotIn("SaveReplayBuffer", self.obs.requests)

    def test_14_test_connection_leaves_the_replay_buffer_off_in_recording_mode(self) -> None:
        self.options["long_record"] = True
        self.obs.replay_on = False
        status = self.clipper.test()
        self.assertTrue(status["ok"])
        self.assertIn("Clips come from your recording", status["message"])
        self.assertNotIn("StartReplayBuffer", self.obs.requests)
        self.assertFalse(self.obs.replay_on)

    def test_14_without_recording_mode_test_still_starts_it(self) -> None:
        self.obs.replay_on = False
        self.clipper.test()
        self.assertTrue(self.obs.replay_on)

    def test_15_a_late_clip_from_the_recording_still_ends_at_the_moment(self) -> None:
        self.options["long_record"] = True
        self.obs.record_on, self.obs.record_seconds = True, 600.0
        self.clipper._save_one(self.job(10.0, 30.0))   # waited 10 s in the queue
        clip = self.clipper._pending[0]
        self.assertAlmostEqual(clip["end"], 590.0, delta=0.5)
        self.assertAlmostEqual(clip["start"], 558.0, delta=0.5)   # 590 - (30 + 2)

    def test_15_a_late_replay_clip_has_the_extra_end_cut_off(self) -> None:
        self.clipper._save_one(self.job(10.0, 30.0))
        keep, drop_end = self.trims[0]
        self.assertAlmostEqual(keep, 32.0, delta=0.5)
        self.assertAlmostEqual(drop_end, 10.0, delta=0.5)


class ClipRecordingTests(unittest.TestCase):
    def test_a_failed_stop_keeps_gd_quiets_recording_and_tries_again(self) -> None:
        self.obs = FakeObs()
        clipper = obs_clips.ObsClipper(lambda: (self.obs.port, ""), get_options=lambda: {"long_record": True})
        clipper.level_entered()
        self.assertTrue(wait_for(lambda: self.obs.record_on and not clipper._busy))
        self.assertTrue(clipper._own_recording)
        first = self.obs
        first.close()                                  # OBS doesn't answer as you leave
        clipper.level_left()
        self.assertTrue(wait_for(lambda: not clipper._busy and clipper.status["ok"] is False))
        self.assertTrue(clipper._own_recording)        # not forgotten: OBS would record forever
        self.assertIn("Couldn't stop GD Quiet's recording yet", clipper.status["message"])
        self.obs = FakeObs()                           # OBS answers again (same recording)
        self.addCleanup(self.obs.close)
        self.obs.record_on = True
        clipper.level_left()
        self.assertTrue(wait_for(lambda: not self.obs.record_on and not clipper._busy))
        self.assertFalse(clipper._own_recording)

    def test_a_failed_stop_keeps_the_clips_waiting(self) -> None:
        self.obs = FakeObs()
        clipper = obs_clips.ObsClipper(lambda: (self.obs.port, ""), get_options=lambda: {"long_record": True})
        clipper._pending = [{"reason": "x", "rename_to": None, "folder": None, "start": 0.0, "end": 5.0, "at": time.time()}]
        clipper._own_recording = True
        self.obs.close()
        clipper.level_left()
        self.assertTrue(wait_for(lambda: not clipper._busy and clipper.status["ok"] is False))
        self.assertEqual(len(clipper._pending), 1)
        self.assertIn("tries again when you leave the next level", clipper.status["message"])


class YourRecordingTests(unittest.TestCase):
    """GD Quiet only knew "I started a recording". Stopped in OBS and started
    again by you mid-level, your recording was then stopped and deleted."""

    def setUp(self) -> None:
        self.obs = FakeObs()
        self.addCleanup(self.obs.close)
        self.dir = Path(tempfile.mkdtemp())
        self.clipper = obs_clips.ObsClipper(lambda: (self.obs.port, ""), get_options=lambda: {"long_record": True})
        self.clipper.level_entered()
        self.assertTrue(wait_for(lambda: self.obs.record_on and not self.clipper._busy))
        self.assertTrue(self.clipper._own_recording)
        # Ten minutes later, the recording OBS has running is only 30 s long: it's yours.
        self.clipper._own_started_at = time.monotonic() - 600.0
        self.obs.record_seconds = 30.0
        self.rec = self.dir / "your recording.mkv"
        self.rec.write_bytes(b"yours")
        self.obs.record_path = str(self.rec)

    def test_leaving_the_level_leaves_your_recording_alone(self) -> None:
        self.clipper.level_left()
        self.assertTrue(wait_for(lambda: not self.clipper._busy and "GetRecordStatus" in self.obs.requests[-2:]))
        time.sleep(0.1)
        self.assertTrue(self.obs.record_on)
        self.assertNotIn("StopRecord", self.obs.requests)
        self.assertFalse(self.clipper._own_recording)
        self.assertEqual(self.clipper._to_delete, [])
        self.assertTrue(self.rec.exists())

    def test_closing_gd_quiet_leaves_your_recording_running(self) -> None:
        self.clipper._busy = False
        self.clipper.shutdown(timeout=2.0)
        self.assertTrue(self.obs.record_on)
        self.assertNotIn("StopRecord", self.obs.requests)

    def test_gd_quiets_recording_of_a_completion_is_kept_even_without_a_clip(self) -> None:
        self.clipper._own_started_at = time.monotonic() - 600.0
        self.obs.record_seconds = 599.0
        self.clipper.note_run_worth_keeping()   # a completion, with completion clips switched off
        self.clipper.level_left()
        self.assertTrue(wait_for(lambda: not self.obs.record_on and not self.clipper._busy))
        time.sleep(0.2)
        self.assertEqual(self.clipper._to_delete, [])
        self.assertTrue(self.rec.exists())       # raw footage for list submissions
        self.assertFalse(self.clipper._keep_recording)

    def test_gd_quiets_own_recording_is_still_stopped(self) -> None:
        self.clipper._own_started_at = time.monotonic() - 600.0
        self.obs.record_seconds = 599.0        # about as long as it's been: still GD Quiet's
        self.clipper.level_left()
        self.assertTrue(wait_for(lambda: not self.obs.record_on and not self.clipper._busy))
        self.assertEqual(self.clipper._to_delete, [])   # deleted (it had no clips waiting)
        self.assertFalse(self.rec.exists())


class PongTests(unittest.TestCase):
    def test_a_pong_carries_back_the_pings_exact_bytes(self) -> None:
        payload = b"\xff\x00\xfe ping"       # not text: decoding it changed the bytes sent back
        message = json.dumps({"op": 2, "d": {}}).encode()
        incoming = bytes([0x89, len(payload)]) + payload + bytes([0x81, len(message)]) + message

        class Sock:
            def __init__(self) -> None:
                self.data, self.sent = incoming, b""

            def recv(self, n: int) -> bytes:
                chunk, self.data = self.data[:n], self.data[n:]
                return chunk

            def sendall(self, data: bytes) -> None:
                self.sent += data

        sock = obs_clips.ObsSocket(4455)
        fake_sock = Sock()
        sock._sock = fake_sock  # type: ignore[assignment]
        self.assertEqual(sock._recv_message(), {"op": 2, "d": {}})
        frame = fake_sock.sent
        self.assertEqual(frame[0], 0x8A)                     # a pong
        n = frame[1] & 0x7F
        mask = frame[2:6]
        echoed = bytes(b ^ mask[i % 4] for i, b in enumerate(frame[6:6 + n]))
        self.assertEqual(echoed, payload)


class ClipperBugTests(unittest.TestCase):
    def setUp(self) -> None:
        self.obs = FakeObs()
        self.addCleanup(self.obs.close)
        self.dir = Path(tempfile.mkdtemp())
        self.options = {"trim": True, "long_record": True}
        self.clipper = obs_clips.ObsClipper(lambda: (self.obs.port, ""), get_options=lambda: self.options)

    def test_1_closing_mid_cut_still_stops_gd_quiets_recording(self) -> None:
        self.clipper.level_entered()
        self.assertTrue(wait_for(lambda: self.obs.record_on and not self.clipper._busy))
        # A long cut is running (the queue is busy) when GD Quiet closes.
        self.clipper._save_one = fake(lambda job: time.sleep(3.0))
        self.clipper.save_clip("slow", delay_s=0, run_started_at=time.monotonic() - 5)
        self.assertTrue(wait_for(lambda: self.clipper._busy))
        self.clipper.shutdown(timeout=0.3)
        self.assertFalse(self.obs.record_on)            # OBS isn't left recording
        self.assertFalse(self.clipper._own_recording)

    def test_2_a_paused_recording_uses_the_replay_buffer(self) -> None:
        self.obs.record_on, self.obs.record_paused, self.obs.record_seconds = True, True, 300.0
        self.obs.replay_path = str(self.dir / "Replay.mkv")
        (self.dir / "Replay.mkv").write_bytes(b"x")
        real_trim = obs_clips.cut_attempt
        obs_clips.cut_attempt = lambda path, keep, drop_end=0.0: ("cut", str(Path(path).with_name("attempt.mkv")))
        self.addCleanup(setattr, obs_clips, "cut_attempt", real_trim)
        self.clipper.save_clip("x", delay_s=0, run_started_at=time.monotonic() - 20)
        self.assertTrue(wait_for(lambda: "SaveReplayBuffer" in self.obs.requests and not self.clipper._busy))
        self.assertEqual(self.clipper._pending, [])

    def test_5_a_miss_in_recording_mode_starts_recording_not_the_replay_buffer(self) -> None:
        self.obs.replay_on = False
        self.clipper.save_clip("Bloodbath complete", delay_s=0, run_started_at=time.monotonic() - 20)
        self.assertTrue(wait_for(lambda: self.clipper.status["ok"] is False and not self.clipper._busy))
        self.assertIn("OBS wasn't recording", self.clipper.status["message"])
        self.assertTrue(self.obs.record_on)
        self.assertTrue(self.clipper._own_recording)    # so GD Quiet stops it when you leave
        self.assertNotIn("StartReplayBuffer", self.obs.requests)

    def test_5_without_recording_mode_the_replay_buffer_is_still_started(self) -> None:
        self.options["long_record"] = False
        self.obs.replay_on = False
        self.clipper.save_clip("x", delay_s=0, run_started_at=time.monotonic() - 20)
        self.assertTrue(wait_for(lambda: "Replay Buffer was off" in self.clipper.status["message"]))
        self.assertTrue(self.obs.replay_on)

    def test_9_note_skipped_says_so(self) -> None:
        self.clipper.note_skipped("Bloodbath 87% new best")
        self.assertFalse(self.clipper.status["ok"])
        self.assertIn("Skipped the Bloodbath 87% new best clip", self.clipper.status["message"])


class AppBugTests(unittest.TestCase):
    def test_3_turning_recording_clips_on_mid_level_starts_recording(self) -> None:
        with web_app() as (app, api):
            told: list[str] = []
            app.obs_clipper.level_entered = fake(lambda: told.append("enter"))
            app.obs_clipper.level_left = fake(lambda: told.append("leave"))
            api.set_setting("obs_clip_enabled", True)
            app._clip_in_level = True                    # already in a level
            api.set_setting("obs_clip_long_attempts", True)
            self.assertEqual(told[-1], "enter")
            api.set_setting("obs_clip_long_attempts", False)
            self.assertEqual(told[-1], "leave")          # stops GD Quiet's recording now
            app._clip_in_level = False
            count = len(told)
            api.set_setting("obs_clip_long_attempts", True)
            self.assertEqual(len(told), count)           # not in a level: nothing to do yet

    def test_7_without_game_memory_the_percent_says_when_youre_in_a_level(self) -> None:
        with web_app() as (app, api):
            told: list[str] = []
            app.obs_clipper.level_entered = fake(lambda: told.append("enter"))
            app.obs_clipper.level_left = fake(lambda: told.append("leave"))
            app.watcher = fake(SimpleNamespace(in_level=None))
            app._follow_runs(fake(SimpleNamespace(percent=3.0)))
            self.assertEqual(told, ["enter"])
            app._follow_runs(fake(SimpleNamespace(percent=None)))
            app._clip_out_since = time.monotonic() - 3.0  # 3 s: not enough without memory
            app._follow_runs(fake(SimpleNamespace(percent=None)))
            self.assertEqual(told, ["enter"])
            app._clip_out_since = time.monotonic() - 7.0
            app._follow_runs(fake(SimpleNamespace(percent=None)))
            self.assertEqual(told, ["enter", "leave"])

    def test_9_a_clip_that_doesnt_fit_in_the_queue_says_so(self) -> None:
        with web_app() as (app, api):
            api.set_setting("obs_clip_enabled", True)
            app.obs_clipper.save_clip = fake(lambda reason, **kw: False)
            app._active_level_name = "Bloodbath (10565740)"
            app._auto_clip("best", 87.0)
            self.assertIn("Skipped the Bloodbath 87% new best clip", app.obs_clipper.status["message"])

    def test_10_diagnostics_show_the_clip_settings_and_what_the_clipper_is_doing(self) -> None:
        with web_app() as (app, api):
            text = app.get_diagnostics()
        self.assertIn("obs_clip_on_best:", text)
        self.assertIn("obs_clip_on_complete:", text)
        self.assertIn("OBS clips: last:", text)
        self.assertIn("clips waiting: 0", text)


class ClipNameTests(unittest.TestCase):
    def test_names_are_safe(self) -> None:
        self.assertEqual(obs_clips.safe_file_name('Blood:bath? <87%>'), "Blood bath 87%")
        self.assertEqual(obs_clips.safe_file_name("con"), "clip")
        self.assertEqual(obs_clips.safe_file_name("..."), "clip")

    def test_rename_keeps_the_extension_and_never_overwrites(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            first = Path(tmp) / "Replay 2026-12-01 16-22-01.mkv"
            first.write_bytes(b"a")
            out = obs_clips.rename_clip(str(first), "Bloodbath 87% new best", folder="Bloodbath")
            self.assertEqual(out, Path(tmp) / "Bloodbath" / "Bloodbath 87% new best.mkv")
            second = Path(tmp) / "Replay 2.mkv"
            second.write_bytes(b"b")
            out2 = obs_clips.rename_clip(str(second), "Bloodbath 87% new best", folder="Bloodbath")
            self.assertEqual(out2.name, "Bloodbath 87% new best (2).mkv")
            self.assertEqual(out.read_bytes(), b"a")


if __name__ == "__main__":
    unittest.main()
