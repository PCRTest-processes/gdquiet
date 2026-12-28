"""The ten add-ons added after the Beta lab ones (addons/<id>): Record check, Input display,
Breaks, Phone alerts, Dim other screens, Controller rumble, Daily levels, Milestones, Level notes
and Best screenshots. All beta (new and not yet tried on players' PCs). Screens, controllers,
the network and Windows' notifications are stand-ins here: nothing opens or is sent."""

from __future__ import annotations

import array
import json
import math
import os
import socket
import sys
import tempfile
import time
import unittest
import urllib.request
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parent.parent
IDS = ("recordcheck", "inputs", "breaks", "phone", "dimmer", "rumble", "daily", "milestones", "notes", "shots")
TRIED = ("breaks", "daily", "milestones", "notes", "shots")      # (tried in the real game: not beta any more)
FOLDERS = [ROOT / "addons" / i for i in IDS]
sys.path.insert(0, str(ROOT / "app"))
for folder in FOLDERS:
    sys.path.insert(0, str(folder / "app"))
sys.path.insert(0, str(Path(__file__).resolve().parent))

import _isolation  # noqa: E402,F401
from _helpers import make_app  # noqa: E402

import addons  # noqa: E402
import brk_remind  # noqa: E402
import dim_screens  # noqa: E402
import dly_levels  # noqa: E402
import inp_display  # noqa: E402
import mst_badges  # noqa: E402
import ph_alerts  # noqa: E402
import rc_check  # noqa: E402
import rmb_xinput  # noqa: E402
import sht_capture  # noqa: E402


class NewApp(unittest.TestCase):
    """A GD Quiet with the ten new add-ons in use (as from source), their workers running jobs
    straight away, and its own settings folder."""

    def setUp(self) -> None:
        env = patch.dict(os.environ, {"APPDATA": tempfile.mkdtemp()})
        env.start()
        self.addCleanup(env.stop)
        os.environ[addons.DEV_DIR_ENV] = os.pathsep.join(str(f) for f in FOLDERS)
        addons.reset()
        self.web_ui, self.app, done = make_app()

        def finish() -> None:
            done()
            os.environ.pop(addons.DEV_DIR_ENV, None)
            addons.reset()

        self.addCleanup(finish)
        self.parts = self.app._addon_parts
        for part in self.parts.values():
            if getattr(part, "worker", None) is not None:
                part.worker.put = lambda job: job()
        self.api = self.web_ui.WebApi(self.app)
        self.alerts: list[str] = []
        patcher = patch.object(self.app, "_raise_alert", side_effect=self.alerts.append)
        patcher.start()
        self.addCleanup(patcher.stop)

    def on(self, **settings) -> None:
        with self.app.cfg_lock:
            self.app.cfg.update(settings)


class AllTests(NewApp):
    def test_each_is_its_own_add_on_and_beta_until_tried(self) -> None:
        self.assertEqual(sorted(self.parts), sorted(IDS))
        parts = {p["id"]: p for p in self.api.get_addons()["addons"]}
        for addon_id in IDS:
            meta = json.loads((ROOT / "addons" / addon_id / "addon.json").read_text(encoding="utf-8"))
            self.assertIs(meta.get("beta") is True, addon_id not in TRIED, addon_id)
            self.assertIs(meta["progress"]["tested"], addon_id in TRIED, addon_id)
            self.assertRegex(meta["version"], r"^1\.\d\.\d$", addon_id)
            self.assertEqual(meta["hooks"], addons.HOOKS, addon_id)
            self.assertIs(bool(parts[addon_id]["beta"]), addon_id not in TRIED, addon_id)
            self.assertIn(f'id="view-{meta["tab"]["page"]}"', parts[addon_id]["view"])
            self.assertIsInstance(self.api.addon_call(addon_id, "state", []), dict, addon_id)
        for key in ("rc_auto", "inp_on", "brk_on", "ph_on", "dim_on", "rmb_on", "nts_remind", "sht_on"):
            self.assertIn(key, self.app.cfg)
        for key in ("inp_on", "brk_on", "ph_on", "dim_on", "rmb_on", "sht_on"):
            self.assertFalse(self.app.cfg[key], key)                                      # (off until turned on)

    def test_every_piece_of_their_pages_is_translated(self) -> None:
        sys.path.insert(0, str(ROOT / "scripts"))
        import i18n_strings as I

        for folder in FOLDERS:
            h = I.html_strings(folder / "ui" / "view.html")
            wanted = h["text"] | h["attr"] | h["rich"]
            for code in ("es", "pt"):
                table = {**I.load_table(code), **json.loads((folder / "ui" / "i18n" / f"{code}.json").read_text(encoding="utf-8"))}
                self.assertEqual(sorted(w for w in wanted if w not in table), [], f"{folder.name} {code}")


def make_video(path: Path, seconds: float = 1.0, sound: bool = True, loud: bool = True) -> None:
    import av

    with av.open(str(path), "w") as out:
        v = out.add_stream("mpeg4", rate=30)
        v.width, v.height, v.pix_fmt = 320, 240, "yuv420p"
        a = out.add_stream("aac", rate=48000) if sound else None
        if a is not None:
            a.layout = "stereo"
        for i in range(int(seconds * 30)):
            f = av.VideoFrame(320, 240, "yuv420p")
            for pl in f.planes:
                pl.update(bytes([i * 8 % 256]) * pl.buffer_size)
            f.pts = i
            for p in v.encode(f):
                out.mux(p)
        if a is not None:
            n = 1024
            for k in range(int(seconds * 48000 / n)):
                af = av.AudioFrame(format="fltp", layout="stereo", samples=n)
                vals = array.array("f", [(0.3 * math.sin(2 * math.pi * 440 * (j + k * n) / 48000) if loud else 0.0) for j in range(n)]).tobytes()
                for pl in af.planes:
                    pl.update(vals)
                af.sample_rate, af.pts = 48000, k * n
                for p in a.encode(af):
                    out.mux(p)
        for st in [x for x in (v, a) if x is not None]:
            for p in st.encode():
                out.mux(p)


class RecordCheckTests(NewApp):
    def test_what_it_finds(self) -> None:
        folder = Path(tempfile.mkdtemp())
        make_video(folder / "loud.mp4")
        make_video(folder / "quiet.mp4", loud=False)
        make_video(folder / "mute.mp4", sound=False)
        checks = lambda name: {c["id"]: c["ok"] for c in rc_check.check_file(folder / name)["checks"]}
        loud = checks("loud.mp4")
        self.assertEqual((loud["sound"], loud["size"], loud["fps"]), (True, False, False))   # (240p at 30 fps: flagged)
        self.assertIs(loud["clicks"], None)                                                  # (listen yourself)
        self.assertIs(checks("quiet.mp4")["sound"], False)                                   # (a silent track)
        self.assertIs(checks("mute.mp4")["sound"], False)                                    # (no track)
        bad = rc_check.check_file(folder / "missing.mp4")
        self.assertFalse(bad["ok"])

    def test_each_saved_clip_is_checked(self) -> None:
        folder = Path(tempfile.mkdtemp())
        make_video(folder / "clip.mp4")
        self.app._addons_event("clip_saved", {"path": str(folder / "clip.mp4"), "reason": "new best", "level": "Bloodbath"})
        d = self.api.addon_call("recordcheck", "state", [])
        self.assertEqual(d["results"][0]["name"], "clip.mp4")
        self.on(rc_auto=False)
        self.app._addons_event("clip_saved", {"path": str(folder / "other.mp4")})
        self.assertEqual(len(self.api.addon_call("recordcheck", "state", [])["results"]), 1)


class InputTests(NewApp):
    def test_presses_and_per_second(self) -> None:
        inp = self.parts["inputs"]
        t = 100.0
        for down in (True, True, False, True, False, True):
            inp.press(down, t)
            t += 0.1
        self.assertEqual(inp.snapshot()["presses"], 3)
        self.assertEqual(inp.snapshot()["cps"], 3)
        inp.press(False, t + 5)
        self.assertEqual(inp.snapshot()["cps"], 0)
        self.app._addons_event("level_starts", {})
        self.assertEqual(inp.snapshot()["presses"], 0)

    def test_the_overlay_is_served_on_this_pc_only(self) -> None:
        inp = self.parts["inputs"]
        with socket.socket() as s:
            s.bind(("127.0.0.1", 0))
            port = s.getsockname()[1]
        with patch.object(inp, "_read", return_value=False):
            inp._start(port)
            self.addCleanup(inp._halt)
            self.assertEqual(inp._server.server_address[0], "127.0.0.1")
            with urllib.request.urlopen(f"http://127.0.0.1:{port}/state", timeout=5) as r:
                self.assertEqual(set(json.loads(r.read())), {"down", "presses", "cps"})
            with urllib.request.urlopen(f"http://127.0.0.1:{port}/", timeout=5) as r:
                self.assertIn(b"JUMP", r.read())


class BreakTests(NewApp):
    def test_a_reminder_between_attempts(self) -> None:
        brk = self.parts["breaks"]
        self.on(brk_on=True, brk_minutes=45, brk_attempts=0)
        with patch.object(self.app, "_game_in_front", return_value=True):
            brk.played_s = 45 * 60 - 1
            brk._last = time.monotonic() - 2
            brk.tick()
        self.assertTrue(brk.due)
        self.app._addons_event("attempt_starts", {})
        self.assertEqual(self.alerts, [])                                                   # (never mid-run)
        self.app._addons_event("died", {"percent": 40})
        self.assertEqual(len(self.alerts), 1)
        self.assertIn("break", self.alerts[0])
        self.assertEqual((brk.played_s, brk.due), (0.0, False))

    def test_by_attempts_and_off(self) -> None:
        brk = self.parts["breaks"]
        self.on(brk_on=True, brk_minutes=0, brk_attempts=3)
        for _ in range(3):
            self.app._addons_event("attempt_starts", {})
        brk.tick()
        self.app._addons_event("died", {})
        self.assertEqual(len(self.alerts), 1)
        self.on(brk_on=False)
        brk.due = True
        self.app._addons_event("died", {})
        self.assertEqual(len(self.alerts), 1)


class PhoneTests(NewApp):
    def test_alerts_go_to_the_topic(self) -> None:
        ph = self.parts["phone"]
        topic = ph.state()["topic"]
        self.assertTrue(ph_alerts.valid_topic(topic))
        self.assertTrue(topic.startswith("gdquiet-"))
        sent = []
        with patch.object(ph, "send", side_effect=lambda *a: sent.append(a) or True), \
                patch.object(self.app, "_rule_values", return_value={"level.name": "Bloodbath"}):
            self.app._addons_event("new_best", {"percent": 54.5})                           # (off)
            self.on(ph_on=True)
            self.app._addons_event("new_best", {"percent": 54.5})
            self.app._addons_event("level_complete", {"percent": 100.0})
            self.on(ph_complete=False)
            self.app._addons_event("level_complete", {"percent": 100.0})
        self.assertEqual([s[:2] for s in sent], [("New best", "54.5% on Bloodbath"), ("Level beaten", "You beat Bloodbath!")])
        self.app.set_setting("ph_topic", "sneaky")                                           # (only the add-on sets it)
        self.assertEqual(self.app.cfg["ph_topic"], topic)

    def test_what_is_sent(self) -> None:
        ph = self.parts["phone"]
        got = []

        class Resp:
            status = 200
            def __enter__(self): return self
            def __exit__(self, *a): return False

        env = patch.dict(os.environ)
        env.start()
        self.addCleanup(env.stop)
        os.environ.pop("GDQUIET_NO_DOWNLOADS", None)
        with patch.object(ph_alerts.urllib.request, "urlopen", side_effect=lambda req, timeout=10: got.append(req) or Resp()):
            self.assertTrue(ph.send("New best", "54% on Bloodbath", "tada"))
        req = got[0]
        self.assertEqual(req.full_url, "https://ntfy.sh/" + ph.state()["topic"])
        self.assertEqual((req.get_header("Title"), req.data), ("New best", b"54% on Bloodbath"))


class DimTests(NewApp):
    def test_when_it_dims(self) -> None:
        dim = self.parts["dimmer"]
        self.assertEqual(dim_screens.others([(1, (0, 0, 10, 10)), (2, (10, 0, 20, 10))], keep=1), [(10, 0, 20, 10)])
        calls = []

        def show(why="muted"):
            calls.append("show")
            dim._why = why

        def hide():
            calls.append("hide")
            dim._why = ""

        with patch.object(dim, "show", side_effect=show), patch.object(dim, "hide", side_effect=hide):
            dim.on_mute(True)                                                                # (off)
            self.on(dim_on=True)
            dim.on_mute(True)
            dim.on_mute(False)
            self.on(dim_when="level")
            dim.on_mute(True)                                                                # (only levels now)
            self.app._addons_event("level_starts", {})
            self.app._addons_event("level_ends", {})
        self.assertEqual(calls, ["show", "hide", "show", "hide"])
        self.app.set_setting("dim_when", "always")                                           # (not a choice)
        self.assertEqual(self.app.cfg["dim_when"], "level")


class RumbleTests(NewApp):
    def test_buzzes_on_the_controllers_there(self) -> None:
        rmb = self.parts["rumble"]

        class Lib:
            def __init__(self): self.set = []
            def XInputGetState(self, i, _p): return 0 if i == 0 else 1167
            def XInputSetState(self, i, v): self.set.append((i, v._obj.wLeftMotorSpeed))

        rmb.lib = Lib()
        self.assertEqual(rmb_xinput.connected(rmb.lib), [0])
        with patch.object(rmb_xinput.time, "sleep"):
            self.app._addons_event("new_best", {"percent": 50})                             # (off)
            self.assertEqual(rmb.lib.set, [])
            self.on(rmb_on=True, rmb_strength=50)
            self.app._addons_event("new_best", {"percent": 50})
        self.assertEqual(rmb.lib.set[0][0], 0)
        self.assertAlmostEqual(rmb.lib.set[0][1], 65535 * 0.5, delta=2)
        self.assertEqual(rmb.lib.set[-1], (0, 0))                                            # (stopped after)


class DailyTests(NewApp):
    LEVELS = ("1:154279802:2:TooThPastE:5:1:6:111:8:10:9:50:10:1:12:0:13:21:14:1:17::43:3:25::18:8"
              "|1:152862257:2:Paradox Of Pangea:6:222:9:50:17:1:43:3:18:10"
              "#111:wdlucas:9001|222:Pangea123VZLA:9002#songs#1:0:10")

    def test_reading_the_server(self) -> None:
        got = dly_levels.parse_levels(self.LEVELS)
        self.assertEqual([(l["name"], l["creator"], l["difficulty"], l["stars"]) for l in got],
                         [("TooThPastE", "wdlucas", "Insane", 8), ("Paradox Of Pangea", "Pangea123VZLA", "Easy Demon", 10)])
        self.assertEqual(dly_levels.parse_levels("-1"), [])

    def test_looked_up_and_added(self) -> None:
        d = self.parts["daily"]
        answers = {"getGJDailyLevel.php": "3001|82063", "downloadGJLevel22.php": "1:154279802:2:TooThPastE:9:50:18:8#hash",
                   "getGJLevels21.php": self.LEVELS}
        env = patch.dict(os.environ)
        env.start()
        self.addCleanup(env.stop)
        os.environ.pop("GDQUIET_NO_DOWNLOADS", None)
        with patch.object(dly_levels, "_post", side_effect=lambda page, fields: answers[page]):
            d._fetch()
        self.assertEqual(d.levels["daily"]["creator"], "wdlucas")
        self.assertGreater(d.state()["levels"]["daily"]["left"], 80000)
        with patch.object(self.app, "add_level") as add:
            self.assertEqual(self.api.addon_call("daily", "daily_add", ["daily"])["added"], "TooThPastE")
        add.assert_called_once_with("TooThPastE", None, "154279802")


class MilestoneTests(NewApp):
    def test_badges_from_the_levels(self) -> None:
        levels = [{"name": "Bloodbath", "attempts": 1203, "best": 54.0}, {"name": "Stereo Madness", "attempts": 12, "best": 100.0}]
        got = {b["id"]: b for b in mst_badges.badges(levels, {})}
        self.assertTrue(got["dedicated"]["done"])
        self.assertFalse(got["grinder"]["done"])
        self.assertEqual(got["grinder"]["progress"], "1,203 / 10,000")
        self.assertTrue(got["halfway"]["done"] and got["beaten"]["done"])
        self.assertFalse(got["so_close"]["done"])

    def test_old_ones_quietly_new_ones_once(self) -> None:
        mst = self.parts["milestones"]
        levels = [{"name": "Bloodbath", "attempts": 150, "best": 20.0}]
        with patch.object(mst, "_levels", side_effect=lambda: levels):
            mst.check()
            self.assertEqual(self.alerts, [])                                                # (the first time: quietly)
            self.assertIn("first_steps", mst.earned)
            levels[0]["best"] = 55.0
            self.app._addons_event("new_best", {"percent": 55.0})
            mst.check()
        self.assertEqual(len(self.alerts), 1)
        self.assertIn("Halfway there", self.alerts[0])


class NotesTests(NewApp):
    def test_notes_kept_and_reminded(self) -> None:
        notes = self.parts["notes"]
        d = self.api.addon_call("notes", "notes_save", ["bloodbath (10565740)", "Practice from 62%\nwatch the wave"])
        self.assertIn("bloodbath (10565740)", d["notes"])
        self.app._active_level_key = "bloodbath (10565740)"
        with patch.object(self.app, "_popup_add") as shown:
            self.app._addons_event("level_starts", {})
            shown.assert_called_once_with("Your notes: Practice from 62%", "", True)        # (its first line)
            self.on(nts_remind=False)
            self.app._addons_event("level_starts", {})
            shown.assert_called_once()                                                      # (off: nothing more)
        self.assertEqual(self.alerts, [])                                                   # (yours: never on the OBS overlay)
        self.api.addon_call("notes", "notes_save", ["bloodbath (10565740)", "  "])            # (empty: removed)
        self.assertEqual(notes.state()["notes"], {})


class ShotTests(NewApp):
    def test_a_picture_of_the_game_window(self) -> None:
        shots = self.parts["shots"]
        self.assertEqual(sht_capture.file_name('Blood/bath: "x"', 54.5, 0).split(" 54.5% ")[0], "Bloodbath x")
        pics = Path(tempfile.mkdtemp())
        picture = (4, 2, bytes((10, 20, 30, 0)) * 8)                                          # (blue, green, red, nothing)
        with patch.object(sht_capture, "folder", return_value=pics), \
                patch.object(sht_capture, "game_window", return_value=77), \
                patch.object(sht_capture, "grab", return_value=picture) as grab, \
                patch.object(self.app, "_rule_values", return_value={"level.name": "Bloodbath"}):
            self.app._addons_event("new_best", {"percent": 54.5})                           # (off)
            self.on(sht_on=True)
            shots._held = ("run", 54.5, shots._grab())                                       # (held while you played: see watch_step)
            self.app._addons_event("new_best", {"percent": 54.5})
        grab.assert_called_once_with(77)                                                     # (that window, nothing else on the screen)
        saved = list(pics.iterdir())
        self.assertEqual([p.name for p in saved], shots.state()["saved"])
        self.assertTrue(saved[0].name.startswith("Bloodbath 54.5% "))
        from PIL import Image

        with Image.open(saved[0]) as im:
            self.assertEqual((im.size, im.getpixel((3, 1))), ((4, 2), (30, 20, 10)))

    def test_the_pictures_folder_is_the_one_windows_says(self) -> None:
        self.assertTrue(sht_capture.pictures().is_absolute())
        self.assertEqual(sht_capture.folder(), sht_capture.pictures() / "GD Quiet")
        with patch.object(sht_capture.ctypes, "WinDLL", side_effect=OSError), patch.dict(os.environ, {"USERPROFILE": r"C:\Users\Someone"}):
            self.assertEqual(sht_capture.folder(), Path(r"C:\Users\Someone\Pictures\GD Quiet"))

    def test_a_black_picture_is_no_picture(self) -> None:
        self.assertFalse(sht_capture.shows_something(bytes((0, 0, 0, 255)) * 40000))
        self.assertTrue(sht_capture.shows_something(bytes((0, 0, 9, 255)) * 40000))


class ReviewFixTests(NewApp):
    def test_the_dim_windows_class_callback_is_made_once(self) -> None:
        self.assertIs(dim_screens._WNDPROC, dim_screens._WNDPROC)
        dim_screens._register_class()
        dim_screens._register_class()                                                        # (a second dim)
        self.assertEqual(len(dim_screens._registered), 1)

    def test_a_dim_ended_before_its_thread_starts_stays_ended(self) -> None:
        early = dim_screens._Session()
        early.end()                                                                          # (no thread yet: nothing to wake)
        self.assertTrue(early.cancelled)
        with patch.object(dim_screens.ctypes.windll.user32, "CreateWindowExW") as create:
            self.parts["dimmer"]._run(early, [(0, 0, 10, 10)], 100)                          # (its thread, late: makes no window)
        create.assert_not_called()
        running = dim_screens._Session()
        running.thread_id = 1234
        with patch.object(dim_screens.ctypes.windll.user32, "PostThreadMessageW") as post:
            running.end()
        post.assert_called_once_with(1234, dim_screens.WM_QUIT, 0, 0)
        dim = self.parts["dimmer"]
        with patch.object(dim_screens, "monitors", return_value=[(1, (0, 0, 10, 10)), (2, (10, 0, 20, 10))]), \
                patch.object(dim_screens.threading, "Thread") as thread:
            dim.show()
            first = dim._session
            dim.hide()
            dim.show()                                                                       # (a quick mute, unmute, mute)
        self.assertTrue(first.cancelled)
        self.assertIsNot(dim._session, first)
        self.assertEqual(thread.call_count, 2)
        dim.hide()

    def test_beating_a_level_from_a_start_position_isnt_celebrated(self) -> None:
        got = []
        with patch.object(self.app, "_addons_event", side_effect=lambda e, p: got.append((e, p))):
            self.app._rules_on_runs([{"type": "complete", "full": False, "level": "bb"}], False)
            self.app._rules_on_runs([{"type": "complete", "full": True, "level": "bb"}], False)
        fulls = [p.get("full") for e, p in got if e == "level_complete"]
        self.assertEqual(fulls, [False, True])
        self.on(ph_on=True, rmb_on=True, sht_on=True)
        with patch.object(self.parts["phone"], "send") as send, patch.object(self.parts["rumble"], "play") as play, \
                patch.object(self.parts["shots"], "capture") as cap:
            self.app._addons_event("level_complete", {"percent": 100.0, "full": False})
            send.assert_not_called(), play.assert_not_called(), cap.assert_not_called()
            self.app._addons_event("level_complete", {"percent": 100.0, "full": True})
        send.assert_called_once(), play.assert_called_once(), cap.assert_called_once()

    def test_a_failed_daily_lookup_waits(self) -> None:
        d = self.parts["daily"]
        env = patch.dict(os.environ)
        env.start()
        self.addCleanup(env.stop)
        os.environ.pop("GDQUIET_NO_DOWNLOADS", None)
        with patch.object(dly_levels, "_post", side_effect=OSError("offline")):
            d._fetch()
        self.assertIn("Couldn't reach", d.message)
        with patch.object(dly_levels.threading, "Thread") as thread:
            d.state()                                                                        # (the tab looking again: no new lookup)
        thread.assert_not_called()

    def test_input_display_only_counts_geometry_dashs_jumps(self) -> None:
        inp = self.parts["inputs"]
        for front, want in ((False, 0), (True, 1)):
            inp.inputs_reset()
            inp._stop.clear()
            with patch.object(inp, "_read", return_value=True), patch.object(self.app, "_game_in_front", return_value=front):
                t = __import__("threading").Thread(target=inp._poll_loop)
                t.start()
                time.sleep(0.15)
                inp._stop.set()
                t.join(2)
            self.assertEqual(inp.snapshot()["presses"], want, front)

    def test_input_display_has_its_own_port_and_wont_share_one(self) -> None:
        self.assertEqual(inp_display.DEFAULT_PORT, 8780)
        self.assertEqual(self.app.cfg["inp_port"], 8780)
        import remote

        self.assertNotIn(inp_display.DEFAULT_PORT, range(remote.DEFAULT_PORT, remote.DEFAULT_PORT + 5))
        inp = self.parts["inputs"]
        with socket.socket() as taken:
            taken.bind(("127.0.0.1", 0))
            taken.listen()
            port = taken.getsockname()[1]
            inp._start(port)
            self.addCleanup(inp._halt)
            self.assertIsNone(inp._server)
            self.assertIn("in use", inp.error)

    def test_screenshots_are_packed_and_read_in_real_pixels(self) -> None:
        kit = (ROOT / "app" / "addon_kit.py").read_text(encoding="utf-8")
        self.assertIn("import PIL.ImageGrab", kit)
        get = sht_capture.ctypes.WinDLL("user32").GetThreadDpiAwarenessContext
        get.restype = sht_capture.ctypes.c_void_p
        same = sht_capture.ctypes.WinDLL("user32").AreDpiAwarenessContextsEqual
        same.argtypes = [sht_capture.ctypes.c_void_p] * 2
        before = get()
        with sht_capture.real_pixels():
            self.assertTrue(same(get(), -4))
        self.assertTrue(same(get(), before))


if __name__ == "__main__":
    unittest.main()
