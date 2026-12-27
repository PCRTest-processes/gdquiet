"""Discord deafen through the player's own Discord app (discord_rpc.py, app_discord_app.py)."""

from __future__ import annotations

import itertools
import os
import sys
import threading
import time
import unittest
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "app"))
sys.path.insert(0, str(Path(__file__).resolve().parent))

import _isolation  # noqa: E402,F401

from _helpers import make_app  # noqa: E402

import app_discord_app  # noqa: E402
import backup  # noqa: E402
import config  # noqa: E402
import discord_hotkey  # noqa: E402
import discord_rpc as rpc  # noqa: E402

APP_ID = "123456789012345678"
SECRET = "abcdefghijklmnopqrstuvwxyzABCDEF"


class FakeDiscord:
    """Discord's side of the pipe: answers the handshake and each command."""

    def __init__(self, known_id: str = APP_ID, deaf: bool = False, good_tokens: tuple[str, ...] = ("tok1",)) -> None:
        self.known_id = known_id
        self.deaf = deaf
        self.good_tokens = set(good_tokens)
        self.sent: list[tuple[str, dict]] = []
        self.pipes: list["FakePipe"] = []

    def open(self) -> "FakePipe":
        pipe = FakePipe(self)
        self.pipes.append(pipe)
        return pipe


class FakePipe:
    def __init__(self, discord: FakeDiscord) -> None:
        self.d = discord
        self.queue: list[tuple[int, dict]] = []
        self.closed = False

    def send(self, op: int, payload: dict) -> None:
        if op == rpc.OP_HANDSHAKE:
            if payload.get("client_id") == self.d.known_id:
                self.queue.append((rpc.OP_FRAME, {"cmd": "DISPATCH", "evt": "READY", "data": {}}))
            else:
                self.queue.append((rpc.OP_CLOSE, {"code": 4000, "message": "Invalid Client ID"}))
            return
        cmd, args, nonce = payload["cmd"], payload.get("args") or {}, payload.get("nonce")
        self.d.sent.append((cmd, args))
        data: dict = {}
        if cmd == "AUTHORIZE":
            data = {"code": "the-code"}
        elif cmd == "AUTHENTICATE":
            if args.get("access_token") not in self.d.good_tokens:
                self.queue.append((rpc.OP_FRAME, {"cmd": cmd, "evt": "ERROR", "nonce": nonce, "data": {"message": "Invalid access token"}}))
                return
            data = {"user": {"username": "player", "global_name": "Player"}}
        elif cmd == "GET_VOICE_SETTINGS":
            data = {"deaf": self.d.deaf}
        elif cmd == "SET_VOICE_SETTINGS":
            self.d.deaf = bool(args.get("deaf"))
            data = {"deaf": self.d.deaf}
        self.queue.append((rpc.OP_FRAME, {"cmd": "DISPATCH", "evt": "VOICE_SETTINGS_UPDATE", "data": {}}))   # (events are skipped)
        self.queue.append((rpc.OP_FRAME, {"cmd": cmd, "nonce": nonce, "data": data}))

    def recv(self) -> tuple[int, dict]:
        return self.queue.pop(0)

    def close(self) -> None:
        self.closed = True


class Store:
    def __init__(self, client_id: str = APP_ID, secret: str = SECRET, tokens: dict | None = None) -> None:
        self.client_id, self.secret, self.tokens = client_id, secret, dict(tokens or {})

    def load(self):
        return self.client_id, self.secret, dict(self.tokens)

    def save(self, tokens: dict) -> None:
        self.tokens = dict(tokens)


def token_answer(access: str = "tok1", refresh: str = "ref1") -> dict:
    return {"access_token": access, "refresh_token": refresh, "expires_in": 604800}


class RpcTests(unittest.TestCase):
    def make(self, discord: FakeDiscord, store: Store, http=None):
        posted: list[dict] = []

        def post(url, fields):
            posted.append(fields)
            return http(fields) if http else token_answer()

        client = rpc.DiscordRpc(store.load, store.save, opener=discord.open, http_post=post, clock=lambda: 1000.0)
        return client, posted

    def test_connect_asks_discord_once_and_keeps_the_sign_in(self) -> None:
        d, store = FakeDiscord(), Store()
        client, posted = self.make(d, store)
        self.assertEqual(client.connect(), "Player")
        self.assertEqual([c for c, _ in d.sent], ["AUTHORIZE", "AUTHENTICATE"])
        self.assertEqual(d.sent[0][1]["scopes"], rpc.SCOPES)
        self.assertEqual(posted[0]["grant_type"], "authorization_code")
        self.assertEqual(posted[0]["redirect_uri"], rpc.REDIRECT_URI)
        self.assertEqual(store.tokens["access_token"], "tok1")
        self.assertTrue(all(p.closed for p in d.pipes))   # lets go right after
        d.sent.clear()
        client.connect()
        self.assertEqual([c for c, _ in d.sent], ["AUTHENTICATE"])   # no second Authorize

    def test_deafen_is_exact_and_undoes_to_how_you_were(self) -> None:
        for before in (False, True):
            d = FakeDiscord(deaf=before)
            client, _ = self.make(d, Store(tokens={"access_token": "tok1", "expires_at": 10_000_000}))
            client.deafen()
            self.assertTrue(d.deaf)
            self.assertFalse(d.pipes[-1].closed)              # held while deafened
            client.undeafen()
            self.assertEqual(d.deaf, before)                   # already deafened: stays deafened
            self.assertTrue(d.pipes[-1].closed)                # then lets go
            self.assertEqual([c for c, _ in d.sent], ["AUTHENTICATE", "GET_VOICE_SETTINGS", "SET_VOICE_SETTINGS", "SET_VOICE_SETTINGS"])

    def test_an_old_sign_in_is_refreshed(self) -> None:
        d = FakeDiscord(good_tokens=("tok2",))
        store = Store(tokens={"access_token": "old", "refresh_token": "ref1", "expires_at": 10_000_000})
        client, posted = self.make(d, store, http=lambda f: token_answer("tok2", "ref2"))
        client.deafen()
        self.assertEqual(posted[0]["grant_type"], "refresh_token")
        self.assertEqual(store.tokens["access_token"], "tok2")
        self.assertTrue(d.deaf)

    def test_mid_run_it_never_asks_for_approval(self) -> None:
        d = FakeDiscord()
        client, _ = self.make(d, Store(tokens={}))
        with self.assertRaises(rpc.NeedsApproval):
            client.deafen()
        self.assertNotIn("AUTHORIZE", [c for c, _ in d.sent])
        self.assertFalse(d.deaf)

    def test_clear_messages_for_setup_mistakes(self) -> None:
        client, _ = self.make(FakeDiscord(known_id="999999999999999999"), Store())
        with self.assertRaisesRegex(rpc.RpcError, "doesn't know that Client ID"):
            client.connect()
        client, _ = self.make(FakeDiscord(), Store(), http=lambda f: {"error": "invalid_client"})
        with self.assertRaisesRegex(rpc.RpcError, "Client Secret is wrong"):
            client.connect()
        client, _ = self.make(FakeDiscord(), Store(), http=lambda f: {"error": "invalid_request", "error_description": "Invalid \"redirect_uri\" in request."})
        with self.assertRaisesRegex(rpc.RpcError, "Add http://localhost under Redirects"):
            client.connect()
        client, _ = self.make(FakeDiscord(), Store(client_id="", secret=""))
        with self.assertRaisesRegex(rpc.RpcError, "Set up your Discord app first"):
            client.connect()

    def test_a_network_blip_keeps_the_sign_in(self) -> None:
        def offline(fields):
            raise rpc.RpcError("Couldn't reach Discord. Check your internet and try again.")
        d = FakeDiscord(good_tokens=("new",))
        store = Store(tokens={"access_token": "expired", "refresh_token": "ref1", "expires_at": 0})
        client, _ = self.make(d, store, http=offline)
        with self.assertRaises(rpc.RpcError) as err:
            client.deafen()
        self.assertNotIsInstance(err.exception, rpc.NeedsApproval)   # (so the sign-in isn't forgotten)
        self.assertEqual(store.tokens["refresh_token"], "ref1")

    def test_a_refused_refresh_needs_approval(self) -> None:
        d = FakeDiscord(good_tokens=("new",))
        store = Store(tokens={"access_token": "expired", "refresh_token": "ref1", "expires_at": 0})
        client, _ = self.make(d, store, http=lambda f: {"error": "invalid_grant"})
        with self.assertRaises(rpc.NeedsApproval):
            client.deafen()

    def test_an_older_session_cant_undo_a_newer_deafen(self) -> None:
        d = FakeDiscord()
        client, _ = self.make(d, Store(tokens={"access_token": "tok1", "expires_at": 10_000_000}))
        test_session = client.deafen()
        run_session = client.deafen()          # a run reaches its % during Test
        client.undeafen(test_session)          # the test ends: not its deafen any more
        self.assertTrue(d.deaf)
        client.undeafen(run_session)
        self.assertFalse(d.deaf)

    def test_a_slow_deafen_is_cancelled_and_undone(self) -> None:
        d = FakeDiscord()
        client, _ = self.make(d, Store(tokens={"access_token": "tok1", "expires_at": 10_000_000}))
        real_send = FakePipe.send

        def slow_send(pipe, op, payload):
            if payload.get("cmd") == "GET_VOICE_SETTINGS":
                time.sleep(0.3)
            real_send(pipe, op, payload)

        with patch.object(FakePipe, "send", slow_send), patch.object(rpc, "CALL_TIMEOUT_S", 0.1):
            with self.assertRaisesRegex(rpc.RpcError, "in time"):
                client.deafen()
            time.sleep(0.5)   # the worker finishes after giving up
        self.assertFalse(d.deaf)                       # never deafened after the timeout
        self.assertTrue(all(p.closed for p in d.pipes))
        self.assertIsNone(client._pipe)

    def test_key_shapes(self) -> None:
        self.assertTrue(rpc.looks_like_client_id(APP_ID))
        self.assertFalse(rpc.looks_like_client_id("12345"))
        self.assertTrue(rpc.looks_like_secret(SECRET))
        self.assertFalse(rpc.looks_like_secret("short"))
        self.assertFalse(rpc.looks_like_secret(APP_ID))


class ControllerTests(unittest.TestCase):
    def setUp(self) -> None:
        self.ctrl = discord_hotkey.DiscordDeafenController(toggle_cooldown_s=0)
        self.calls: list[str] = []
        self.fail = False
        outer = self

        class App:
            def deafen(self):
                if outer.fail:
                    raise rpc.RpcError("Discord isn't open.")
                outer.calls.append("app-deafen")
                return 7

            def undeafen(self, session=None):
                outer.calls.append(f"app-undeafen:{session}")

        self.app = App()
        self.ctrl.app = lambda: self.app
        self.hotkey = {"vk": 0x77, "modifiers": [], "label": "F8"}

    def test_uses_the_app_and_undoes_with_it(self) -> None:
        with patch.object(discord_hotkey, "send_hotkey", side_effect=lambda hk: self.calls.append("hotkey") or True):
            self.ctrl.set_deafened(True, self.hotkey, True)
            self.assertTrue(self.ctrl.deafened_by_us)
            self.ctrl.set_deafened(False, self.hotkey, True)
        self.assertEqual(self.calls, ["app-deafen", "app-undeafen:7"])   # (its own session)
        self.assertFalse(self.ctrl.deafened_by_us)

    def test_works_without_a_hotkey(self) -> None:
        self.ctrl.set_deafened(True, None, True)
        self.ctrl.set_deafened(False, None, True)
        self.assertEqual(self.calls, ["app-deafen", "app-undeafen:7"])

    def test_reading_the_state_never_waits_on_discord(self) -> None:
        started = threading.Event()

        class Slow:
            def deafen(self):
                started.set()
                time.sleep(0.5)
                return 1

            def undeafen(self, session=None):
                pass

        self.ctrl.app = lambda: Slow()
        t = threading.Thread(target=lambda: self.ctrl.set_deafened(True, None, True))
        t.start()
        started.wait(1)
        t0 = time.monotonic()
        self.assertFalse(self.ctrl.deafened_by_us)
        self.assertLess(time.monotonic() - t0, 0.1)
        t.join()
        self.assertTrue(self.ctrl.deafened_by_us)

    def test_falls_back_to_the_hotkey(self) -> None:
        self.fail = True
        errors: list[Exception] = []
        self.ctrl.on_app_error = errors.append
        with patch.object(discord_hotkey, "send_hotkey", side_effect=lambda hk: self.calls.append("hotkey") or True):
            self.ctrl.set_deafened(True, self.hotkey, True)
            self.fail = False
            self.ctrl.set_deafened(False, self.hotkey, True)
        self.assertEqual(self.calls, ["hotkey", "hotkey"])   # undone the way it was made
        self.assertEqual(len(errors), 1)


class SetupTests(unittest.TestCase):
    def setUp(self) -> None:
        self.web, self.app, self.done = make_app(dict(config.DEFAULT_CONFIG))
        self.api = self.web.WebApi(self.app)

    def tearDown(self) -> None:
        self.done()

    def test_hotkey_is_the_default(self) -> None:
        st = self.api.get_state()["discord_app"]
        self.assertEqual((st["mode"], st["status"]), ("hotkey", "setup"))
        self.assertIsNone(self.app._discord_app_for_deafen())

    def test_keys_are_checked_and_the_secret_is_encrypted(self) -> None:
        st = self.api.save_discord_app("12345", SECRET)
        self.assertIn("isn't a Client ID", st["discord_app"]["message"])
        st = self.api.save_discord_app(APP_ID, "nope")
        self.assertIn("isn't a Client Secret", st["discord_app"]["message"])
        with patch.object(self.app.discord_rpc, "connect", return_value="Player"):
            self.api.save_discord_app(APP_ID, SECRET)
        self.assertEqual(self.app.cfg["discord_app_id"], APP_ID)
        self.assertEqual(self.app.cfg["discord_deafen_mode"], "app")
        self.assertNotIn(SECRET, self.app.cfg["discord_app_secret_enc"])
        self.assertEqual(self.app._discord_app_creds()[1], SECRET)

    def test_page_cant_set_them_and_backups_leave_them_out(self) -> None:
        for key in ("discord_app_id", "discord_app_secret_enc", "discord_app_tokens_enc", "discord_deafen_mode"):
            self.assertIn(key, self.app.PAGE_NEVER_SETS)
            self.assertIn(key, backup.THIS_PC_KEYS)
        self.assertIn("discord_app_secret_enc", self.app.PAGE_SKIPS_CFG)

    def test_clipboard_only_passes_keys(self) -> None:
        for text, want in ((APP_ID, {"client_id": APP_ID}), (SECRET, {"secret": SECRET}),
                           ("my bank password hunter2", {}), ("", {})):
            with patch.object(app_discord_app, "clipboard_text", return_value=text):
                self.assertEqual(self.api.discord_app_clipboard(), want)

    def test_deafen_uses_it_only_when_signed_in(self) -> None:
        with self.app.cfg_lock:
            self.app.cfg.update(discord_deafen_mode="app", discord_app_id=APP_ID, discord_app_secret_enc="x")
        self.assertIsNone(self.app._discord_app_for_deafen())      # not signed in yet
        with self.app.cfg_lock:
            self.app.cfg["discord_app_tokens_enc"] = "y"
        self.assertIs(self.app._discord_app_for_deafen(), self.app.discord_rpc)

    def test_an_error_clears_once_a_deafen_works(self) -> None:
        self.app._on_discord_app_error(rpc.RpcError("Discord isn't open."))
        self.assertEqual(self.api.get_state()["discord_app"]["status"], "error")
        self.app._on_discord_app_ok()
        self.assertNotEqual(self.api.get_state()["discord_app"]["status"], "error")

    def test_rules_deafen_through_the_app_without_a_hotkey(self) -> None:
        calls = []
        with self.app.cfg_lock:
            self.app.cfg.update(discord_deafen_mode="app", discord_app_id=APP_ID, discord_app_secret_enc="x",
                                discord_app_tokens_enc="y", deafen_hotkey=None)
        with patch.object(self.app.discord_ctrl, "set_deafened", side_effect=lambda w, hk, en: calls.append((w, hk, en))):
            said = self.app._rule_action({"do": "deafen"}, {})
        self.assertEqual(said, "deafened")
        self.assertEqual(calls, [(True, None, True)])

    def test_forget(self) -> None:
        with self.app.cfg_lock:
            self.app.cfg.update(discord_deafen_mode="app", discord_app_id=APP_ID, discord_app_secret_enc="x", discord_app_tokens_enc="y")
        self.api.forget_discord_app()
        self.assertEqual((self.app.cfg["discord_deafen_mode"], self.app.cfg["discord_app_id"], self.app.cfg["discord_app_tokens_enc"]), ("hotkey", "", ""))



class RealPipeTests(unittest.TestCase):
    """discord_rpc on a real Windows named pipe, against a stand-in Discord: the pipe's own
    errors and a Discord that stops answering (closing the pipe alone froze GD Quiet)."""

    made = itertools.count()

    def serve(self, mode: str) -> str:
        """Starts a stand-in Discord on a pipe of its own; the pipe's name."""
        import ctypes
        import json as _json
        import struct
        from ctypes import wintypes

        k32 = ctypes.windll.kernel32
        k32.CreateNamedPipeW.restype = wintypes.HANDLE
        name = rf"\\.\pipe\gdq-test-{os.getpid()}-{next(self.made)}"   # (two test runs at once met on a fixed one)
        handle = k32.CreateNamedPipeW(name, 3, 0, 1, 65536, 65536, 0, None)

        def read(n: int) -> bytes:
            buf, got, out = ctypes.create_string_buffer(n), wintypes.DWORD(), b""
            while len(out) < n:
                if not k32.ReadFile(handle, buf, n - len(out), ctypes.byref(got), None) or not got.value:
                    raise EOFError
                out += buf.raw[:got.value]
            return out

        def write(op: int, payload: dict) -> None:
            data = _json.dumps(payload).encode()
            msg = struct.pack("<II", op, len(data)) + data
            k32.WriteFile(handle, msg, len(msg), ctypes.byref(wintypes.DWORD()), None)

        def run() -> None:
            k32.ConnectNamedPipe(handle, None)
            deaf = False
            try:
                while True:
                    op, n = struct.unpack("<II", read(8))
                    p = _json.loads(read(n))
                    if op == rpc.OP_HANDSHAKE:
                        write(rpc.OP_FRAME, {"cmd": "DISPATCH", "evt": "READY", "data": {}})
                        continue
                    cmd = p["cmd"]
                    if mode == "hang" and cmd == "GET_VOICE_SETTINGS":
                        time.sleep(3)
                        continue
                    if mode == "drop" and cmd == "SET_VOICE_SETTINGS" and p["args"].get("deaf") is False:
                        break   # Discord quits mid-run
                    data: dict = {}
                    if cmd == "GET_VOICE_SETTINGS":
                        data = {"deaf": deaf}
                    if cmd == "SET_VOICE_SETTINGS":
                        deaf = bool(p["args"]["deaf"])
                        data = {"deaf": deaf}
                    write(rpc.OP_FRAME, {"cmd": cmd, "nonce": p["nonce"], "data": data})
            except EOFError:
                pass
            finally:
                k32.DisconnectNamedPipe(handle)
                k32.CloseHandle(handle)

        threading.Thread(target=run, daemon=True).start()
        return name

    def client(self, name: str) -> rpc.DiscordRpc:
        creds = lambda: (APP_ID, SECRET, {"access_token": "t", "expires_at": time.time() + 9999})  # noqa: E731
        return rpc.DiscordRpc(creds, lambda t: None,
                              opener=lambda: rpc.Pipe(open(name, "r+b", buffering=0)))

    def stuck(self) -> int:
        return sum(1 for th in threading.enumerate() if th.name == "discord-rpc" and th.is_alive())

    def test_deafen_and_undeafen(self) -> None:
        c = self.client(self.serve("ok"))
        c.undeafen(c.deafen())

    def test_discord_quitting_mid_run_is_handled(self) -> None:
        c = self.client(self.serve("drop"))
        c.undeafen(c.deafen())   # (no raw OSError: Discord's own revert covers it)

    def test_a_silent_discord_cant_freeze_gd_quiet(self) -> None:
        c = self.client(self.serve("hang"))
        t0 = time.monotonic()
        with patch.object(rpc, "CALL_TIMEOUT_S", 0.5):
            with self.assertRaisesRegex(rpc.RpcError, "in time"):
                c.deafen()
        self.assertLess(time.monotonic() - t0, 3)
        time.sleep(0.3)
        self.assertEqual(self.stuck(), 0)


if __name__ == "__main__":
    unittest.main()
