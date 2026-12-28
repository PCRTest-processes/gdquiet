"""The Staff console as a command prompt (app_staff_console.py, staff_shell.py, staff_commands.py): the
owner's runs anything Windows does, in real cmd.exe here, in a temporary folder; everyone else's only
looks. Its own commands one by one: test_owner.py."""

from __future__ import annotations

import http.server
import importlib.util
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parent))
sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "app"))
import _isolation  # noqa: E402,F401  (temp APPDATA, no log file, no game access, no online calls)
from _helpers import make_app  # noqa: E402

import app_staff_console  # noqa: E402,F401  (its own commands: help, test, clear, exit)
import staff_checks  # noqa: E402
import staff_commands  # noqa: E402
import staff_shell  # noqa: E402
import web_api  # noqa: E402

ROOT = Path(__file__).resolve().parent.parent
KEY = "k" * 40
REAL_FIND_REPO = staff_checks.find_repo


class PromptCase(unittest.TestCase):
    owner = True

    def setUp(self) -> None:
        self.web_ui, self.app, done = make_app()
        self.addCleanup(done)
        self.api = self.web_ui.WebApi(self.app)
        self.home = Path(tempfile.mkdtemp()).resolve()
        self.local = Path(tempfile.mkdtemp()).resolve()
        for p in (patch.dict(os.environ, {"USERPROFILE": str(self.home), "LOCALAPPDATA": str(self.local)}),
                  patch.object(self.app, "_staff_access", return_value={"staff": True, "developer": True, "owner": self.owner, "status": False})):
            p.start()
            self.addCleanup(p.stop)
        if self.owner:
            (self.home / ".gdquiet-admin-key").write_text(KEY, encoding="utf-8")
        self.addCleanup(self.app._console_close)

    def finish(self, got: dict) -> dict:
        out, end = got["out"], time.monotonic() + 30
        while got.get("run") and not got["done"]:
            self.assertLess(time.monotonic(), end, f"still going: {out!r} {got}")
            got = self.api.staff_console_more(got["run"], got["at"])
            out += got["out"]
        return {**got, "out": out.removesuffix("\n")}

    def run_cmd(self, line: str) -> dict:
        return self.finish(self.api.staff_console(line))

    def out(self, line: str) -> str:
        return self.run_cmd(line)["out"]

    def until(self, got: dict, text: str) -> dict:
        """What's running, once it has said `text`."""
        out, end = got["out"], time.monotonic() + 30
        while text not in out + got.get("tail", ""):
            self.assertFalse(got["done"], out)
            self.assertLess(time.monotonic(), end, out)
            got = self.api.staff_console_more(got["run"], got["at"])
            out += got["out"]
        return got


class PartsTests(unittest.TestCase):
    def test_a_lines_parts(self) -> None:
        split = staff_shell.split_line
        self.assertEqual(split("a"), [("a", "")])
        self.assertEqual(split("a | b && c || d & e"), [("a", "|"), ("b", "&&"), ("c", "||"), ("d", "&"), ("e", "")])
        self.assertEqual(split('echo "a|b" ^| c'), [('echo "a|b" ^| c', "")])
        self.assertEqual(split("a 2>&1 | b"), [("a 2>&1", "|"), ("b", "")])
        self.assertEqual(staff_shell.split_redirect('log 5 >> "my file.txt"'), ("log 5", "my file.txt", True))
        self.assertEqual(staff_shell.split_redirect("log>a.txt"), ("log", "a.txt", False))
        self.assertEqual(staff_shell.split_redirect('cfg a = "x > y"'), ('cfg a = "x > y"', "", False))

    def test_what_a_program_writes(self) -> None:
        self.assertEqual(staff_shell._decode(b"10%\r50%\rdone\r"), "done")
        self.assertEqual(staff_shell._decode(b"\x1b[31mred\x1b[0m"), "red")
        self.assertEqual(staff_shell._decode("né".encode()), "né")

    def test_every_command_is_whole(self) -> None:
        for c in staff_commands.COMMANDS.values():
            self.assertIn(c.group, staff_commands.GROUPS, c.name)
            self.assertTrue(c.what and all(f.split(" ")[0] == c.name for f in c.forms), c.name)
        # None of them hides a command of Windows' own, but for these, which do the same or give way to it.
        builtin = """assoc break call cd chdir color copy date del dir echo endlocal erase for ftype goto if md mkdir mklink move path
            pause popd prompt pushd rd rem ren rename rmdir set setlocal shift start time title type ver verify vol find findstr sort more clip
            cls tree where curl git powershell notepad""".split()
        self.assertFalse(set(staff_commands.COMMANDS) & set(builtin))
        self.assertFalse({n for n in vars(web_api.WebApi)} & set(builtin))


@unittest.skipUnless(sys.platform == "win32", "Windows' own Command Prompt")
class OwnerTests(PromptCase):
    def test_it_has_a_folder_and_variables(self) -> None:
        self.assertEqual(self.api.get_staff_console()["prompt"], f"{self.home}>")
        self.assertTrue(self.run_cmd("mkdir one\\two & cd one")["ok"])
        got = self.run_cmd("cd")
        self.assertEqual((got["out"], got["prompt"]), (str(self.home / "one"), f"{self.home / 'one'}>"))
        self.run_cmd("set GREETING=hello there")
        self.assertEqual(self.out("echo %GREETING%"), "hello there")
        self.assertEqual(self.run_cmd("cd two && cd")["out"], str(self.home / "one" / "two"))
        self.assertFalse(self.run_cmd("cd nowhere")["ok"])
        self.assertNotEqual(self.out("echo %errorlevel%"), "0")
        self.assertEqual(self.out("cd"), str(self.home / "one" / "two"), "still there")
        got = self.run_cmd("exit")
        self.assertEqual((got["do"], got["prompt"]), ("clear", f"{self.home}>"))
        self.assertEqual(self.out("echo %GREETING%"), "%GREETING%", "another session")

    def test_anything_runs_and_says_how_it_ended(self) -> None:
        (self.home / "a b.txt").write_text("three\none\ntwo\n", encoding="utf-8")
        self.assertEqual(self.out('type "a b.txt" | sort | findstr /v two'), "one\nthree")
        self.assertEqual(self.out("for %i in (1 2) do @echo n%i"), "n1\nn2")
        self.assertEqual(self.out("if 1==2 echo no"), "")
        self.assertEqual(self.out("for /d %d in (one) do @cd . & if exist x.bat (echo is) else echo isnt"), "isnt")
        self.assertEqual(self.out("(echo a & echo b) > c.txt && type c.txt").split(), ["a", "b"])
        self.assertEqual(self.out('echo né ü "quoted & kept"'), 'né ü "quoted & kept"')
        self.run_cmd("mkdir añö & cd añö")
        self.assertEqual(self.api.get_staff_console()["prompt"], f"{self.home / 'añö'}>")
        self.run_cmd("cd ..")
        self.assertNotIn("GDQUIET_LINE", self.out("set"))
        self.assertEqual(self.out("echo wow! ^& 100%%"), "wow! & 100%%")
        nope = self.run_cmd("notacommandatall")
        self.assertFalse(nope["ok"])
        self.assertIn("notacommandatall", nope["out"])
        (self.home / "x.bat").write_text("@echo off\nset FROM_BAT=yes\necho in it\n", encoding="utf-8")
        self.assertEqual(self.out(".\\x.bat"), "in it")
        self.assertEqual(self.out("echo %FROM_BAT%"), "yes")
        self.assertFalse(self.run_cmd(f'"{sys.executable}" -c "raise SystemExit(3)"')["ok"])
        self.assertEqual(self.out("echo %errorlevel%"), "3")

    def test_gd_quiets_commands_and_windows_go_together(self) -> None:
        self.app.cfg["theme"] = "dark"
        self.assertEqual(self.out("cfg theme | findstr dark"), '"dark"')
        self.assertFalse(self.run_cmd("cfg theme | findstr nothing")["ok"])
        self.assertEqual(self.out("cfg theme > t.txt"), "")
        self.assertEqual((self.home / "t.txt").read_text(encoding="utf-8"), '"dark"\n')
        self.run_cmd("cfg theme >> t.txt")
        self.assertEqual(self.out("type t.txt"), '"dark"\n"dark"')
        self.assertEqual(self.out("echo a&& cfg theme && echo b"), 'a\n"dark"\nb')
        self.assertEqual(self.out("notacommandatall 2>nul || cfg theme"), '"dark"')
        self.assertEqual(self.out("notacommandatall 2>nul && cfg theme"), "")
        self.assertEqual(self.out("cfg theme\necho next"), '"dark"\nnext')
        self.assertEqual(self.out('py ">".join("a|b&c")'), "'a>|>b>&>c'", "py's line is all its own")
        self.assertEqual(self.out("py x = 1\nfor i in range(2):\n    print(i)"), "0\n1")
        self.assertRegex(self.out("timeit echo hi"), r"^hi\n\(\d+\.\d ms\)$")

    def test_a_page_method_by_its_name(self) -> None:
        self.assertIn('"addons"', self.out("get_addon_store"))
        self.assertIn("get_addon_store", self.api.get_staff_console()["methods"])
        self.assertNotIn("staff_console", self.api.get_staff_console()["methods"])

    def test_a_button_says_what_it_did_not_the_whole_state(self) -> None:
        with patch.object(self.app, "_notify", return_value=True):
            for _ in range(2):   # (the same again: said again)
                self.assertEqual(self.out("test_notification"), "Test notification sent.")
        with patch.object(self.app, "_notify", return_value=False):
            self.assertIn("Couldn't show a notification", self.out("api test_notification"))
        self.app._footer_message = "from before"
        self.assertEqual(self.out('set_setting ["theme", "light"]'), 'theme = "light"')
        self.assertEqual(self.app._footer_message, "from before", "it's still what the window says")
        with patch.object(self.app, "force_restore_all", side_effect=self.app.get_state):
            self.assertIn("said nothing", self.out("force_restore_all"))

    def test_a_setting_turned_down_is_never_said_to_be_done(self) -> None:
        self.app.set_setting("theme", "light")
        self.assertEqual(self.out('set_setting ["theme", "purple"]'), 'theme is still "light": nothing was changed.')
        self.assertEqual(self.out('set_setting ["theme", "light"]'), 'theme = "light"', "it is that already")
        self.assertEqual(self.out('set_setting ["nosuch", 1]'), "No setting called nosuch.")
        self.app.cfg["deck_token"] = "t0ken-of-the-deck"
        with patch.object(self.app, "_console_full_access", return_value=True):
            self.assertIn("nothing was changed", self.out('set_setting ["deck_token", "mine"]'))
        self.assertEqual(self.app.cfg["deck_token"], "t0ken-of-the-deck")

    def test_what_the_window_says_stays_its_own(self) -> None:
        self.assertEqual(self.out('set_threshold ["abc"]'), "That needs to be a number.")
        self.assertEqual(json.loads(self.out("api get_state"))["footer_message"], "That needs to be a number.")
        self.out("set_threshold [60]")
        self.assertEqual(self.app._footer_message, "", "the error went with the value that fixed it")

        self.app._footer_message = "from before"
        during = []

        def slow() -> dict:
            during.append(self.app._footer_message)
            other = threading.Thread(target=lambda: setattr(self.app, "_footer_message", "Downloading 9.9.9..."))
            other.start()
            other.join()
            return self.app.get_state()

        with patch.object(self.app, "force_restore_all", side_effect=slow):
            self.assertIn("said nothing", self.out("force_restore_all"))
        self.assertEqual(during, ["from before"], "never blank while it runs")
        self.assertEqual(self.app._footer_message, "Downloading 9.9.9...")

    def test_the_remotes_links_come_without_their_key(self) -> None:
        self.app.cfg["remote_token"] = "t0ken-of-the-phone"
        with patch.object(self.app, "_remote_state", return_value={"links": ["http://pc:1/r/t0ken-of-the-phone/"]}):
            out = self.out("remote")
        self.assertIn("http://pc:1/r/(hidden)/", out)
        self.assertNotIn("t0ken", out)

    def test_no_secrets_in_the_state(self) -> None:
        self.app.cfg.update(remote_token="t0ken-of-the-phone", rules_webhook_enc="c1pher")
        state = {"app_version": "1", "cfg": dict(self.app.cfg), "remote": {"links": ["http://pc/?k=t0ken-of-the-phone"]}}
        with patch.object(self.app, "get_state", return_value=state):
            for line in ("state", "state cfg", "state remote", "api get_state", "get_state"):
                out = self.out(line)
                self.assertNotRegex(out, "t0ken|c1pher", line)
            self.assertEqual(self.out("state remote.links"), '[\n "http://pc/?k=(hidden)"\n]')
            self.assertEqual(self.out("state cfg.remote_token"), '"t0ken-of-the-phone"', "asked for by its name")
            with patch.object(self.app, "_console_full_access", return_value=False):
                self.assertEqual(self.out("state cfg.remote_token"), '"(hidden)"')

    def test_output_comes_as_its_written_and_typing_goes_to_it(self) -> None:
        (self.home / "ask.py").write_text("print('name?', flush=True)\nprint('hi ' + input())\n", encoding="utf-8")
        got = self.until(self.api.staff_console(f'"{sys.executable}" ask.py'), "name?")
        self.assertFalse(got["done"])
        self.assertIn("Still running", self.api.staff_console("status")["out"])
        self.assertTrue(self.api.staff_console_type(got["run"], "zoë"))
        self.assertIn("hi ", self.finish(got)["out"])
        self.assertFalse(self.api.staff_console_type(got["run"], "late"), "it's over")

    def test_ctrl_c_stops_it_and_what_it_started_only(self) -> None:
        import psutil

        other = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(60)"], creationflags=staff_shell.NO_WINDOW)
        self.addCleanup(other.wait)
        self.addCleanup(other.kill)
        got = self.until(self.api.staff_console(f'"{sys.executable}" -c "import os,time; print(os.getpid(), flush=True); time.sleep(60)"'), "\n")
        pid = int(self.app._console_now.text.split()[0])
        self.assertTrue(psutil.pid_exists(pid))
        self.assertTrue(self.api.staff_console_stop(got["run"]))
        end = self.finish(got)
        self.assertFalse(end["ok"])
        self.assertIn("^C", self.app._console_now.text)
        self.assertFalse(psutil.pid_exists(pid) and psutil.Process(pid).status() != psutil.STATUS_ZOMBIE)
        self.assertIsNone(other.poll(), "nothing else is stopped")
        self.assertEqual(self.out("echo still here"), "still here")
        got = self.api.staff_console("py while True: pass")
        self.api.staff_console_stop(got["run"])
        self.assertIn("^C", self.finish(got)["out"])

    def test_closing_gd_quiet_stops_it(self) -> None:
        got = self.api.staff_console("ping -n 60 127.0.0.1 >nul")
        self.assertFalse(got["done"])
        self.app._console_close()
        self.assertFalse(self.finish(got)["ok"])

    def test_a_program_with_a_window_isnt_waited_for(self) -> None:
        shell = staff_shell.Shell(self.home)
        self.assertTrue(shell._opens_a_window("notepad a.txt"))
        for line in ("findstr x", "notepad a.txt & echo b", "echo hi", "nosuchprogram", ""):
            self.assertFalse(shell._opens_a_window(line), line)

    def test_a_lot_of_output_keeps_the_end(self) -> None:
        with patch.object(staff_shell, "KEEP", 5000):
            started = time.monotonic()
            self.run_cmd("for /l %i in (1,1,2000) do @echo line %i")
            self.assertLess(time.monotonic() - started, 4, "nothing else is done each time round")
            text = self.app._console_now.text
        self.assertLessEqual(len(text), 5000)
        self.assertTrue(text.endswith("line 2000\n"))

    def test_tab_goes_through_the_files(self) -> None:
        (self.home / "my folder").mkdir()
        (self.home / "my file.txt").write_text("x", encoding="utf-8")
        self.assertEqual(self.api.staff_console_complete("type my"), ['type "my file.txt"', 'type "my folder"'])
        self.assertEqual(self.api.staff_console_complete("cd m"), ['cd "my folder"'])
        (self.home / "my folder" / "in.log").write_text("x", encoding="utf-8")
        self.assertEqual(self.api.staff_console_complete('type "my folder\\i'), ['type "my folder\\in.log"'])
        self.assertEqual(self.api.staff_console_complete("type zzz"), [])


class ServerTests(PromptCase):
    """`server`: anything, sent to GD Quiet's server (a fake one here)."""

    def setUp(self) -> None:
        super().setUp()
        seen = self.seen = []

        class Fake(http.server.BaseHTTPRequestHandler):
            def do_GET(self) -> None:
                size = int(self.headers.get("Content-Length") or 0)
                seen.append((self.command, self.path, self.headers.get("Authorization"), json.loads(self.rfile.read(size)) if size else None))
                if self.path == "/v1/away":
                    self.send_response(302)
                    self.send_header("Location", "/v1/admin/stolen")
                    self.end_headers()
                    return
                answers = {"/v1/admin": {"endpoints": [["GET", "/v1/admin/roles", "the roles"], ["POST", "/v1/admin/perks", "perks"]], "jobs": [["cron", "the cron"]]}}
                body = json.dumps(answers.get(self.path, {"ok": True})).encode()
                self.send_response(404 if self.path == "/v1/nope" else 200)
                self.end_headers()
                self.wfile.write(body)

            do_POST = do_DELETE = do_PUT = do_GET

            def log_message(self, *_a: object) -> None:
                pass

        server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Fake)
        threading.Thread(target=server.serve_forever, daemon=True).start()
        self.addCleanup(server.server_close)
        self.addCleanup(server.shutdown)
        for p in (patch("online_api.API_BASE", f"http://127.0.0.1:{server.server_port}"), patch("online_api.allowed", return_value=True),
                  patch.object(self.app.auth, "user_id", return_value="u1"), patch.object(self.app.auth, "access_token", return_value="sign-in")):
            p.start()
            self.addCleanup(p.stop)

    def test_the_owner_sends_anything(self) -> None:
        self.assertIn('"ok": true', self.out("server admin/roles"))
        self.out('server admin/perks {"username": "x & y", "remove": true}')
        self.out("server delete /v1/saves/1")
        self.out("server run cron")
        self.assertEqual(self.seen, [
            ("GET", "/v1/admin/roles", f"Bearer {KEY}", None), ("POST", "/v1/admin/perks", f"Bearer {KEY}", {"username": "x & y", "remove": True}),
            ("DELETE", "/v1/saves/1", "Bearer sign-in", None), ("POST", "/v1/admin/run", f"Bearer {KEY}", {"job": "cron"})])
        listed = self.out("server list")
        for line in ("server admin/roles ", "server post admin/perks ", "server run cron "):
            self.assertIn(line, listed)
        gone = self.run_cmd("server nope")
        self.assertFalse(gone["ok"])
        self.assertIn("HTTP 404", gone["out"])

    def test_a_key_never_goes_anywhere_else(self) -> None:
        for line in ("server https://evil.example/x", "server //evil.example/x", "server @evil.example", "server admin/../x"):
            self.out(line)
        self.assertTrue(all(path.startswith("/") and "evil" not in (auth or "") for _m, path, auth, _b in self.seen))
        self.seen.clear()
        self.assertIn("HTTP 302", self.out("server away"))
        self.assertEqual(len(self.seen), 1, "a link somewhere else isn't followed")
        self.assertIn("JSON", self.out("server admin/run {nope}"))

    def test_staff_only_ask_for_the_staff_tabs(self) -> None:
        (self.home / ".gdquiet-admin-key").unlink()
        for line in ("server admin/roles", "server list", "server run cron", "server saves", "server staff/../admin/roles", 'server admin/run {"job": "cron"}'):
            got = self.api.staff_console(line)
            if not got["done"]:   # (asked first: yes)
                self.api.staff_console_type(self.until(got, "(y/n)")["run"], "y")
                got = self.finish(got)
            self.assertIn("Staff can only", self.app._console_now.text, line)
        self.assertEqual(self.seen, [])
        self.assertIn('"ok"', self.out("server staff/bugs?show=all"))
        self.assertEqual(self.seen, [("GET", "/v1/staff/bugs?show=all", "Bearer sign-in", None)])


class StaffTests(PromptCase):
    owner = False

    def setUp(self) -> None:
        super().setUp()
        import config

        self.data = config.app_data_dir()
        self.data.mkdir(parents=True, exist_ok=True)
        (self.data / "gdquiet.log").write_text("one\nan ERROR here\nthree\n", encoding="utf-8")
        (self.data / "config.json").write_text('{"deck_token": "s3cret"}', encoding="utf-8")
        # (Never cmd.exe, whatever is typed.)
        real = subprocess.Popen

        def popen(cmd, *a, **k):
            self.assertIsInstance(cmd, list)
            self.assertNotIn("cmd.exe", str(cmd).lower())
            self.assertFalse(k.get("shell"))
            return real(cmd, *a, **k)

        p = patch.object(staff_shell.subprocess, "Popen", popen)
        p.start()
        self.addCleanup(p.stop)

    def refused(self, line: str, why: str) -> None:
        got = self.run_cmd(line)
        self.assertFalse(got["ok"], line)
        self.assertIn(why, got["out"], line)

    def test_windows_commands_are_the_owners(self) -> None:
        victim = self.data / "keep.txt"
        victim.write_text("x", encoding="utf-8")
        for line in ("del keep.txt", "powershell -c 1", "cmd /c dir", "notepad", "echo x & del keep.txt", "status | del keep.txt", "rd /s /q .",
                     "get_addon_store", "start calc", "reg query HKCU", ".\\x.bat", "curl example.com"):
            got = self.run_cmd(line)
            self.assertFalse(got["ok"], line)
            self.assertRegex(got["out"], "Unknown command|After a \\|", line)
        self.assertTrue(victim.exists())
        self.refused("help tasklist", "tasklist isn't one of GD Quiet's commands")
        for line in ("status > x.txt", "dir >> x.txt", "cfg | findstr a > x.txt"):
            self.refused(line, "can't write to files")
        for line in ("py 1", "js 1", "api get_state", "restart", "timeit py 1", ">>> 1"):
            self.refused(line, "for the owner")

    def test_only_gd_quiets_own_folders_and_logs(self) -> None:
        self.assertIn("gdquiet.log", self.out("dir"))
        self.assertIn("an ERROR here", self.out("type gdquiet.log"))
        self.assertEqual(self.out("type gdquiet.log | findstr /i error"), "an ERROR here")
        self.assertEqual(self.out('type gdquiet.log | find /c "e"'), "3")
        self.assertEqual(self.out("log 3 | sort"), "an ERROR here\none\nthree")
        self.refused("type config.json", "For settings, use cfg")
        for line in ("cd ..", "dir C:\\", f'type "{self.home / ".gdquiet-admin-key"}"', "type ..\\..\\x.txt"):
            got = self.run_cmd(line)
            self.assertFalse(got["ok"], line)
        self.assertEqual(self.api.get_staff_console()["prompt"], f"{self.data.resolve()}>")
        self.assertEqual(self.api.staff_console_complete("type gdquiet.l"), ["type gdquiet.log"])
        (self.data.parent / "someone elses").mkdir(exist_ok=True)
        self.assertNotIn("someone", str(self.api.staff_console_complete("dir ..\\")))

    @unittest.skipUnless(sys.platform == "win32", "Windows' tools")
    def test_the_tools_that_only_look(self) -> None:
        self.assertTrue(self.out("hostname"))
        self.assertIn("127.0.0.1", self.out("ping -n 1 127.0.0.1 | findstr 127"))
        for line in ("ipconfig /release", "ping -t localhost", "ping localhost & calc", "ping -n 1 a b", "tasklist /s other", "nslookup -x"):
            self.assertFalse(self.run_cmd(line)["ok"], line)

    def test_it_asks_before_changing_something(self) -> None:
        self.app.cfg["theme"] = "dark"
        got = self.until(self.api.staff_console("cfg theme = light"), "(y/n)")
        self.assertEqual(self.app.cfg["theme"], "dark")
        self.api.staff_console_type(got["run"], "n")
        self.assertIn("Left as it was", self.finish(got)["out"])
        self.assertEqual(self.app.cfg["theme"], "dark")
        got = self.until(self.api.staff_console("cfg theme = light"), "(y/n)")
        self.api.staff_console_type(got["run"], "y")
        self.finish(got)
        self.assertEqual(self.app.cfg["theme"], "light")
        got = self.until(self.api.staff_console("cfg theme = dark"), "(y/n)")
        self.api.staff_console_stop(got["run"])
        self.assertIn("^C", self.finish(got)["out"])
        self.assertEqual(self.app.cfg["theme"], "light")
        got = self.until(self.api.staff_console("cfg deck_token = x"), "(y/n)")
        self.api.staff_console_type(got["run"], "y")
        self.assertIn("owner only", self.finish(got)["out"])

    def test_the_key_file_makes_it_the_owners_and_back(self) -> None:
        self.assertFalse(self.api.get_staff_console()["owner"])
        key = self.home / ".gdquiet-admin-key"
        key.write_text(KEY, encoding="utf-8")
        self.assertEqual(self.api.get_staff_console()["prompt"], f"{self.home}>")
        key.unlink()
        self.assertEqual(self.api.get_staff_console()["prompt"], f"{self.data.resolve()}>")

    def test_nothing_for_anyone_else(self) -> None:
        got = self.api.staff_console("ping -n 1 127.0.0.1")
        self.app._staff_access.return_value = {"staff": True, "developer": False, "owner": False, "status": False}
        self.assertFalse(self.api.staff_console("status")["ok"])
        self.assertFalse(self.api.staff_console_type(got["run"], "x"))
        self.assertFalse(self.api.staff_console_stop(got["run"]))
        self.assertEqual(self.api.staff_console_more(got["run"], 0)["out"], "")
        self.assertEqual(self.api.staff_console_complete("type g"), [])


class GuideTests(unittest.TestCase):
    """staffconsole.md: every command is in it, and what it shows is real."""
    text = (ROOT / "staffconsole.md").read_text(encoding="utf-8")

    def test_every_command_is_in_it(self) -> None:
        for name in staff_commands.COMMANDS:
            self.assertRegex(self.text, rf"[`\n]{name}\b", name)
        jobs = (ROOT / "cloudflare" / "src" / "console.js").read_text(encoding="utf-8").split("export const JOBS = {")[1].split("\n};")[0]
        for job in re.findall(r'^  "([\w-]+)": \[', jobs, re.M):
            self.assertIn(f"`server run {job}`", self.text)

    def test_what_it_types_is_understood(self) -> None:
        lines = [c for row in re.findall(r"^\| (.+?) \|", self.text, re.M) for c in re.findall(r"`([a-z][^`]*)`", row)]
        self.assertGreater(len(lines), 50)
        for line in lines:
            name = line.split()[0]
            self.assertTrue(name in staff_commands.COMMANDS or name in ("cls",), line)
            self.assertIsNotNone(name == "cls" or staff_commands.find_command(name, line[len(name):].strip()), line)


class TestCommandTests(PromptCase):
    """`test <feature>`: what it looks at in the running app (scripts/test_feature.py has its own tests' half)."""

    def setUp(self) -> None:
        super().setUp()
        self.page = {"heart": {"page": "heart", "name": "Heart rate"}}
        self.wrong: list[str] = []
        self.asked: list[str] = []

        def evaluate(code: str) -> object:
            self.asked.append(code)
            if "staffCheck.find(" in code:
                return self.page.get(json.loads(code.split("find(")[1][:-1]))
            if "staffCheck.tabs()" in code:
                return ["heart rate", "levels"]
            if "staffCheck.open(" in code:
                return 12.0
            if "staffCheck.look(" in code:
                return self.wrong
            return "staffconsole" if "now()" in code else [] if "errors()" in code else True

        self.app.window = SimpleNamespace(evaluate_js=evaluate)
        for p in (patch.object(staff_checks.time, "sleep"), patch.object(staff_checks, "find_repo", return_value=None)):
            p.start()
            self.addCleanup(p.stop)

    def test_a_tab(self) -> None:
        got = self.run_cmd("test heart 2")
        self.assertTrue(got["ok"], got["out"])
        self.assertIn("Heart rate tab: opened 16 times, usually 12 ms", got["out"])
        self.assertIn("get_heart: asked 50 times", got["out"])
        self.assertIn("nothing wrong", got["out"])
        self.assertIn('showPage("staffconsole")', self.asked[-1], "back to the console")
        bars = [a for a in self.asked if "staffCheck.bar(" in a]
        self.assertEqual(bars[15], f'staffCheck.bar("Heart rate", 16, 16, {self.app._console_now.number})')
        self.assertIn("staffCheck.bar('', 0)", bars[-1], "and the bar goes")
        self.wrong = ['a text says "undefined%"']
        got = self.run_cmd("test heart 1")
        self.assertFalse(got["ok"])
        self.assertIn('a text says "undefined%"', got["out"])

    def test_stopped_while_its_tab_is_opened(self) -> None:
        opened = [0]
        real = self.app.window.evaluate_js

        def evaluate(code: str) -> object:
            opened[0] += "staffCheck.look(" in code
            if opened[0] == 3:   # (Stop, on the bar)
                self.api.staff_console_stop(self.app._console_now.number)
            return real(code)

        self.app.window = SimpleNamespace(evaluate_js=evaluate)
        self.assertFalse(self.run_cmd("test heart 20")["ok"])
        self.assertEqual(opened[0], 3)
        self.assertIn("staffCheck.bar('', 0), showPage(\"staffconsole\")", self.asked[-1])

    def test_something_that_fails(self) -> None:
        with patch.object(self.app, "get_heart", side_effect=ValueError("no belt")):
            self.assertIn("get_heart failed: ValueError: no belt", self.out("test heart 1"))

    def test_what_there_is_and_what_there_isnt(self) -> None:
        self.assertIn("Tabs: heart rate, levels", self.out("test"))
        self.assertIn("Nothing called zzz", self.out("test zzz"))
        self.assertIn("like: test heart 5", self.out('test "a|b"'))
        with patch.object(self.app, "_in_level_now", return_value=True):
            self.assertIn("Not while you're in a level", self.out("test heart"))

    def test_it_only_reads(self) -> None:
        for name in staff_checks.methods_about(self.api, ["a", "e", "o"]):
            self.assertTrue(name.startswith("get_"), name)

    def test_its_own_tests_run_from_the_code_on_this_pc(self) -> None:
        self.assertEqual(REAL_FIND_REPO(ROOT / "app" / "ui"), ROOT)
        self.assertIsNone(REAL_FIND_REPO(self.home))
        with patch.object(staff_checks, "find_repo", return_value=ROOT), patch.object(staff_shell.Shell, "run", return_value=True) as ran:
            self.out("test heart 4")
        self.assertRegex(ran.call_args.args[1], r'^python ".*test_feature\.py" "heart" --rounds 4$')


class FeatureScriptTests(unittest.TestCase):
    """scripts/test_feature.py: which tests go with a word, and what it says of one that fails sometimes."""

    @classmethod
    def setUpClass(cls) -> None:
        spec = importlib.util.spec_from_file_location("test_feature_script", ROOT / "scripts" / "test_feature.py")
        cls.script = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(cls.script)

    def test_which_tests(self) -> None:
        names = lambda what: {p.stem: only for p, only in self.script.files_for(what).items()}   # noqa: E731
        self.assertEqual(names("heart")["test_heart_rate"], [], "all of its own files")
        self.assertTrue(names("console")["test_page_smoke"], "from a shared one, only what's about it")
        self.assertNotIn("test_heart_rate", names("isolation"), "one that only uses it, with nothing about it")
        self.assertIn("worker_bot", names("bot"))
        self.assertIn("test_tracker", names("tracker"))
        self.assertEqual(names("zzz"), {})
        self.assertIn("heart", self.script.features())

    def test_a_test_that_fails_sometimes(self) -> None:
        tests = Path(tempfile.mkdtemp())
        (tests / "tests").mkdir()
        (tests / "addons").mkdir()
        (tests / "scripts").mkdir()
        shutil.copy(ROOT / "scripts" / "test_feature.py", tests / "scripts")
        (tests / "tests" / "test_shaky.py").write_text(
            "import unittest, pathlib\nseen = pathlib.Path(__file__).with_name('seen')\nclass T(unittest.TestCase):\n"
            "    def test_fine(self): pass\n    def test_shaky(self):\n        first = not seen.exists(); seen.touch()\n"
            "        self.assertFalse(first, 'the first time')\n", encoding="utf-8")
        run = lambda *a: subprocess.run([sys.executable, str(tests / "scripts" / "test_feature.py"), *a], capture_output=True, text=True, encoding="utf-8", timeout=120)   # noqa: E731
        out = run("shaky", "--rounds", "3", "--seed", "7")
        self.assertEqual(out.returncode, 1, out.stdout + out.stderr)
        self.assertIn("test_shaky failed SOMETIMES: 1 of 3 times (again: --seed 7 --rounds 1)", out.stdout)
        self.assertIn("the first time", out.stdout)
        self.assertIn("2 tests, 3 times each, in", out.stdout)
        self.assertEqual(run("shaky", "--rounds", "2").returncode, 0)
        self.assertEqual(run("nothing").returncode, 2)


if __name__ == "__main__":
    unittest.main()
