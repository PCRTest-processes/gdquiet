"""The Twitch chat add-on: viewers type !level, !best or !attempts in your chat and GD Quiet
answers (as you), plus an optional "muting now" message.

Signing in uses Twitch's device code flow (Twitch's own page and a short code: GD Quiet
never sees your password), with GD Quiet's Twitch app (TWITCH_CLIENT_ID, a public ID). The
key Twitch gives back is kept on this PC only, encrypted for your Windows account. Chat is
Twitch's IRC (irc.chat.twitch.tv:6697, over TLS), only your own channel."""

from __future__ import annotations

import json
import socket
import ssl
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
from typing import Any

from diagnostics import log
from addon_kit import cfg

TWITCH_CLIENT_ID = "cn06v0h1kcobtlx98bzxanj7s06tja"   # GD Quiet's Twitch application (a public ID, not a secret)
SCOPES = "chat:read chat:edit"
IRC = ("irc.chat.twitch.tv", 6697)
COOLDOWN_S = 5.0
TOKENS_KEY = "lab_twitch_tokens_enc"
COMMANDS = ("!level", "!best", "!attempts", "!gdquiet")


def _post(url: str, fields: dict[str, str]) -> dict[str, Any]:
    req = urllib.request.Request(url, data=urllib.parse.urlencode(fields).encode("utf-8"),
                                 headers={"Content-Type": "application/x-www-form-urlencoded", "User-Agent": "GDQuiet"})
    try:
        with urllib.request.urlopen(req, timeout=10) as resp:
            return json.loads(resp.read().decode("utf-8") or "{}")
    except urllib.error.HTTPError as exc:
        try:
            return json.loads(exc.read().decode("utf-8") or "{}") | {"_status": exc.code}
        except ValueError:
            return {"_status": exc.code}


def parse_line(line: str) -> tuple[str, str, str] | None:
    """An IRC line -> (user, channel, message) for a chat message, else None."""
    if line.startswith("@"):   # (tags, when asked for)
        line = line.split(" ", 1)[1] if " " in line else ""
    if not line.startswith(":") or " PRIVMSG #" not in line:
        return None
    prefix, _, rest = line[1:].partition(" PRIVMSG #")
    channel, _, message = rest.partition(" :")
    return prefix.split("!", 1)[0], channel.strip(), message.strip()


def answer(command: str, info: dict[str, Any]) -> str:
    """What GD Quiet says for a chat command (from the level being played)."""
    level = info.get("level") or ""
    if command == "!gdquiet":
        return "GD Quiet mutes music and apps for the hard part of Geometry Dash levels."
    if not level:
        return "Not in a level right now."
    if command == "!level":
        bits = [level] + ([info["difficulty"]] if info.get("difficulty") else [])
        return "Playing " + " · ".join(bits)
    if command == "!best":
        best = info.get("best")
        return f"Best on {level}: {best:g}%" if isinstance(best, (int, float)) and best else f"No best on {level} yet."
    if command == "!attempts":
        att = info.get("attempts")
        return f"{level}: {int(att):,} attempts" if isinstance(att, (int, float)) and att else f"{level}: no attempts counted yet."
    return ""


class Twitch:
    PAGE_METHODS = ("state", "twitch_sign_in", "twitch_sign_out")

    def __init__(self, app: Any) -> None:
        self.app = app
        self.status = "off"          # off | signing_in | connecting | connected | error | needs_app
        self.message = ""
        self.code: dict[str, Any] | None = None
        self._sock: ssl.SSLSocket | None = None
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None
        self._last: dict[str, float] = {}
        self._gave_up: tuple[Any, ...] | None = None   # (settings and key when it stopped for good)
        self.said: list[str] = []    # (the tests: what was sent to chat)

    # ---- settings and keys ----

    def _tokens(self) -> dict[str, Any]:
        try:
            return json.loads(self.app._secret(TOKENS_KEY) or "{}")
        except ValueError:
            return {}

    def _save_tokens(self, tokens: dict[str, Any]) -> None:
        self.app._set_secret(TOKENS_KEY, json.dumps(tokens) if tokens else "")
        self.app._save_cfg()

    def state(self) -> dict[str, Any]:
        login = str(cfg(self.app, "lab_twitch_login")["lab_twitch_login"] or "")
        return {"status": "needs_app" if not TWITCH_CLIENT_ID else self.status, "message": self.message,
                "login": login, "code": self.code}

    # ---- signing in ----

    def twitch_sign_in(self) -> dict[str, Any]:
        if not TWITCH_CLIENT_ID:
            self.message = "Twitch chat isn't set up in this beta yet (GD Quiet's Twitch app ID is missing)."
            return self.state()
        try:
            got = _post("https://id.twitch.tv/oauth2/device", {"client_id": TWITCH_CLIENT_ID, "scopes": SCOPES})
        except Exception as exc:   # (no network: said, not a stuck page)
            self.status, self.message = "error", f"Couldn't reach Twitch: {exc}"
            return self.state()
        if not got.get("device_code"):
            self.message = f"Twitch said no: {got.get('message') or got.get('_status') or 'unknown'}"
            return self.state()
        self.code = {"user_code": got.get("user_code"), "url": got.get("verification_uri")}
        self.status = "signing_in"
        threading.Thread(target=self._poll, args=(got,), daemon=True, name="GDQuiet-TwitchSignIn").start()
        try:
            import webbrowser

            webbrowser.open(str(got.get("verification_uri") or "https://www.twitch.tv/activate"))
        except Exception:
            pass
        return self.state()

    def _poll(self, device: dict[str, Any]) -> None:
        try:
            self._poll_until_done(device)
        except Exception as exc:   # (never stuck showing the code)
            log().info("Twitch sign-in: %s", exc)
            self.code = None
            self.status, self.message = "error", f"Signing in to Twitch didn't finish: {exc}"

    def _poll_until_done(self, device: dict[str, Any]) -> None:
        end = time.monotonic() + float(device.get("expires_in") or 600)
        wait = float(device.get("interval") or 5)
        while time.monotonic() < end and self.status == "signing_in":
            time.sleep(wait)
            got = _post("https://id.twitch.tv/oauth2/token", {
                "client_id": TWITCH_CLIENT_ID, "scopes": SCOPES, "device_code": str(device["device_code"]),
                "grant_type": "urn:ietf:params:oauth:grant-type:device_code"})
            if got.get("access_token"):
                login = self._login(str(got["access_token"]))
                self._save_tokens({"access": got["access_token"], "refresh": got.get("refresh_token", "")})
                with self.app.cfg_lock:
                    self.app.cfg["lab_twitch_login"] = login
                self.app._save_cfg()
                self.code, self.message = None, f"Signed in as {login}."
                self.status = "off"
                self.start()
                return
            if got.get("message") not in ("authorization_pending", None) and got.get("_status") not in (400,):
                break
        self.code = None
        if self.status == "signing_in":
            self.status, self.message = "error", "Signing in to Twitch didn't finish. Try again."

    @staticmethod
    def _login(access: str) -> str:
        req = urllib.request.Request("https://id.twitch.tv/oauth2/validate", headers={"Authorization": f"OAuth {access}"})
        with urllib.request.urlopen(req, timeout=10) as resp:
            return str(json.loads(resp.read().decode("utf-8")).get("login") or "")

    def _refresh(self) -> str:
        tokens = self._tokens()
        if not tokens.get("refresh"):
            return ""
        got = _post("https://id.twitch.tv/oauth2/token", {"client_id": TWITCH_CLIENT_ID, "grant_type": "refresh_token",
                                                           "refresh_token": str(tokens["refresh"])})
        if not got.get("access_token"):
            if got.get("_status") not in (400, 401, 403):
                raise OSError(f"Twitch isn't answering right now ({got.get('_status') or got.get('message') or 'no answer'})")
            return ""   # (Twitch says this sign-in is over)
        self._save_tokens({"access": got["access_token"], "refresh": got.get("refresh_token") or tokens["refresh"]})
        return str(got["access_token"])

    def twitch_sign_out(self) -> dict[str, Any]:
        self.stop()
        self._save_tokens({})
        with self.app.cfg_lock:
            self.app.cfg["lab_twitch_login"] = ""
        self.app._save_cfg()
        self.status, self.message = "off", "Signed out of Twitch."
        return self.state()

    # ---- chat ----

    def wanted(self) -> bool:
        c = cfg(self.app, "lab_twitch_on", "lab_twitch_login")
        return bool(c["lab_twitch_on"]) and bool(c["lab_twitch_login"]) and bool(TWITCH_CLIENT_ID)

    def _key(self) -> tuple[Any, ...]:
        c = cfg(self.app, "lab_twitch_on", "lab_twitch_login")
        return (c["lab_twitch_on"], c["lab_twitch_login"], self.app._secret(TOKENS_KEY))

    def sync(self) -> None:
        """Connected when it's on and signed in, else not. After it stopped for good (signed
        out by Twitch), it stays stopped until that changes (turned off and on, signed in
        again): it used to try again every 2 seconds."""
        if self._gave_up is not None:
            if self._key() == self._gave_up:
                return
            self._gave_up = None
        if self.wanted() and (self._thread is None or not self._thread.is_alive()):
            self.start()
        elif not self.wanted() and self._thread is not None and self._thread.is_alive():
            self.stop()

    def start(self) -> None:
        if not self.wanted():
            return
        self._stop.clear()
        self._thread = threading.Thread(target=self._run, daemon=True, name="GDQuiet-Twitch")
        self._thread.start()

    def stop(self) -> None:
        self._stop.set()
        sock, self._sock = self._sock, None
        if sock is not None:
            try:
                sock.close()
            except OSError:
                pass
        if self.status in ("connected", "connecting"):
            self.status = "off"

    def _run(self) -> None:
        backoff = 5.0
        refreshed = False
        while not self._stop.is_set() and self.wanted():
            login = str(cfg(self.app, "lab_twitch_login")["lab_twitch_login"])
            access = str(self._tokens().get("access") or "")
            try:
                self.status = "connecting"
                raw = socket.create_connection(IRC, timeout=15)
                sock = ssl.create_default_context().wrap_socket(raw, server_hostname=IRC[0])
                self._sock = sock
                sock.sendall(f"PASS oauth:{access}\r\nNICK {login}\r\nJOIN #{login}\r\n".encode("utf-8"))
                sock.settimeout(360)
                buf = b""
                while not self._stop.is_set():
                    chunk = sock.recv(4096)
                    if not chunk:
                        raise OSError("Twitch closed the connection")
                    buf += chunk
                    while b"\r\n" in buf:
                        line, buf = buf.split(b"\r\n", 1)
                        self._line(line.decode("utf-8", "replace"), login)
                    if self.status == "connected":
                        backoff, refreshed = 5.0, False   # (a good connection: the next wait is short again)
            except Exception as exc:
                if self._stop.is_set():
                    break
                if "Login authentication failed" in str(exc) or self.status == "auth_failed":
                    try:
                        if not self._refresh():
                            self.status, self.message = "error", "Twitch signed you out: sign in again."
                            self._gave_up = self._key()
                            return
                        if not refreshed:   # (at once; a new sign-in that's refused too waits like any error)
                            refreshed = True
                            continue
                    except Exception as err:   # (a problem at Twitch or with the network: tried again later)
                        exc = err
                self.status, self.message = "error", f"Twitch chat: {exc}"
                log().info("Twitch: %s", exc)
                self._stop.wait(backoff)
                backoff = min(120.0, backoff * 2)
        self._sock = None

    def _line(self, line: str, login: str) -> None:
        if line.startswith("PING"):
            self._send_raw("PONG" + line[4:])
            return
        if "Login authentication failed" in line:
            self.status = "auth_failed"
            raise OSError("Login authentication failed")
        if f" 366 {login} " in line or " JOIN #" in line:
            self.status, self.message = "connected", f"In #{login}'s chat."
            return
        msg = parse_line(line)
        if msg is None:
            return
        _user, channel, text = msg
        command = text.split(" ", 1)[0].lower()
        if command not in COMMANDS or not cfg(self.app, "lab_twitch_commands")["lab_twitch_commands"]:
            return
        now = time.monotonic()
        if now - self._last.get(command, -1e9) < COOLDOWN_S:
            return
        self._last[command] = now
        reply = answer(command, self._info())
        if reply:
            self.say(reply, channel)

    def _info(self) -> dict[str, Any]:
        values = self.app._rule_values()
        name = str(values.get("level.name") or "")
        return {"level": name, "difficulty": values.get("level.difficulty_name"), "best": values.get("level.best"),
                "attempts": values.get("level.attempts")}

    def say(self, text: str, channel: str = "") -> None:
        channel = channel or str(cfg(self.app, "lab_twitch_login")["lab_twitch_login"] or "")
        self.said.append(text)
        if channel:
            self._send_raw(f"PRIVMSG #{channel} :{text[:450]}")

    def _send_raw(self, line: str) -> None:
        sock = self._sock
        if sock is not None:
            try:
                sock.sendall((line + "\r\n").encode("utf-8"))
            except OSError:
                pass

    def on_mute(self, muted: bool) -> None:
        if muted and self.status == "connected" and cfg(self.app, "lab_twitch_say_mute")["lab_twitch_say_mute"]:
            self.say("GD Quiet is muting for the hard part.")

    def tick(self) -> None:
        self.sync()

    def close(self) -> None:
        self.stop()


DEFAULTS: dict[str, Any] = {
    "lab_twitch_on": False,
    TOKENS_KEY: "",
    "lab_twitch_login": "",
    "lab_twitch_commands": True,
    "lab_twitch_say_mute": False,
}
PAGE_NEVER_SETS = (TOKENS_KEY, "lab_twitch_login")
THIS_PC_KEYS = (TOKENS_KEY, "lab_twitch_login")


def make(app: Any) -> Twitch:
    return Twitch(app)
