"""GD Quiet: deafen through the player's own Discord app (Discord's local RPC).

The "exact" way to deafen: instead of pressing Discord's deafen hotkey (a toggle, which
gets out of step if you deafened yourself first), GD Quiet tells the Discord app on this
PC "deafen: on" or "deafen: off".

Discord only lets an app control voice for the app's owner (and testers), so each player
makes their own app in Discord's Developer Portal and gives GD Quiet its Client ID and
Client Secret. Discord asks them once to approve it; after that GD Quiet keeps a refresh
token (encrypted to their Windows account) and never asks again.

GD Quiet connects only while it has you deafened and lets go right after: Discord puts
voice settings back when an app disconnects, so a crash can't leave you deafened, and
your voice settings are never held while you're not in a run.
"""

from __future__ import annotations

import ctypes
import json
import re
import struct
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
import uuid
from typing import Any, Callable

OP_HANDSHAKE, OP_FRAME, OP_CLOSE, OP_PING, OP_PONG = 0, 1, 2, 3, 4
SCOPES = ["rpc", "rpc.voice.read", "rpc.voice.write"]
REDIRECT_URI = "http://localhost"
TOKEN_URL = "https://discord.com/api/v10/oauth2/token"
PORTAL_URL = "https://discord.com/developers/applications"
CALL_TIMEOUT_S = 5.0          # one deafen or undeafen, start to finish
AUTHORIZE_TIMEOUT_S = 180.0   # waiting for you to click Authorize in Discord

_ID_RE = re.compile(r"\d{17,21}")
_SECRET_RE = re.compile(r"[A-Za-z0-9_-]{32}")


def looks_like_client_id(text: Any) -> bool:
    return isinstance(text, str) and bool(_ID_RE.fullmatch(text.strip()))


def looks_like_secret(text: Any) -> bool:
    return isinstance(text, str) and bool(_SECRET_RE.fullmatch(text.strip()))


class RpcError(Exception):
    """Something a player can act on; the message says what."""


class Refused(RpcError):
    """Discord answered and said no (a bad token, client or secret): not a network blip."""


class NeedsApproval(RpcError):
    """No sign-in Discord accepts: the player has to press Connect (and Authorize) again."""


def _cancel_io(thread: threading.Thread) -> None:
    """Stop a read or write the thread is stuck in (Discord stopped answering). Closing
    the pipe from another thread doesn't: on Windows that waits for the stuck read too,
    so GD Quiet froze. CancelSynchronousIo makes the read fail at once."""
    try:
        k32 = ctypes.windll.kernel32
        handle = k32.OpenThread(0x0001, False, thread.native_id)   # THREAD_TERMINATE (what it needs)
    except Exception:
        return
    if not handle:
        return
    try:
        for _ in range(40):   # (it may be between two reads: keep at it until it's done)
            k32.CancelSynchronousIo(handle)
            thread.join(0.05)
            if not thread.is_alive():
                break
    finally:
        k32.CloseHandle(handle)


def _timed(fn: Callable[[], Any], timeout: float, on_timeout: Callable[[], None],
           flag: dict[str, Any] | None = None) -> Any:
    """Run `fn` with a time limit (a pipe read can hang if Discord does). On a timeout,
    `flag["cancelled"]` is set first (so `fn` stops at its next step), then its stuck read
    is stopped, then `on_timeout` runs."""
    box: dict[str, Any] = {}

    def run() -> None:
        try:
            box["value"] = fn()
        except BaseException as exc:   # handed back to the caller
            box["error"] = exc

    t = threading.Thread(target=run, daemon=True, name="discord-rpc")
    t.start()
    t.join(timeout)
    if t.is_alive():
        if flag is not None:
            flag["cancelled"] = True
        _cancel_io(t)   # before on_timeout, or closing the pipe there would hang too
        on_timeout()
        raise RpcError("Discord didn't answer in time.")
    if "error" in box:
        raise box["error"]
    return box.get("value")


class Pipe:
    """Discord's local connection: a Windows named pipe (discord-ipc-0 to 9, one per
    running Discord: Stable, PTB, Canary), messages of [op, length, JSON]."""

    def __init__(self, f: Any) -> None:
        self._f = f

    @classmethod
    def open(cls) -> "Pipe":
        for i in range(10):
            try:
                return cls(open(rf"\\.\pipe\discord-ipc-{i}", "r+b", buffering=0))
            except OSError:
                continue
        raise RpcError("Discord isn't open. Open the Discord app (not Discord in a browser) and try again.")

    def send(self, op: int, payload: dict[str, Any]) -> None:
        data = json.dumps(payload).encode("utf-8")
        try:
            self._f.write(struct.pack("<II", op, len(data)) + data)
        except (OSError, ValueError) as exc:   # Discord quit (or the pipe was closed)
            raise RpcError("Discord closed the connection.") from exc

    def recv(self) -> tuple[int, dict[str, Any]]:
        op, length = struct.unpack("<II", self._read(8))
        body = self._read(length)
        try:
            payload = json.loads(body.decode("utf-8")) if body else {}
        except ValueError:
            payload = {}
        return op, payload if isinstance(payload, dict) else {}

    def _read(self, n: int) -> bytes:
        buf = b""
        while len(buf) < n:
            try:
                chunk = self._f.read(n - len(buf))
            except (OSError, ValueError) as exc:   # Discord quit, or the read was cancelled
                raise RpcError("Discord closed the connection.") from exc
            if not chunk:
                raise RpcError("Discord closed the connection.")
            buf += chunk
        return buf

    def close(self) -> None:
        try:
            self._f.close()
        except Exception:
            pass


def post_form(url: str, fields: dict[str, str]) -> dict[str, Any]:
    """POST a form to Discord's API; its JSON answer (errors included)."""
    req = urllib.request.Request(
        url, data=urllib.parse.urlencode(fields).encode("ascii"), method="POST",
        headers={"Content-Type": "application/x-www-form-urlencoded", "User-Agent": "GDQuiet (Discord deafen)"},
    )
    try:
        with urllib.request.urlopen(req, timeout=10) as resp:
            return json.loads(resp.read().decode("utf-8") or "{}")
    except urllib.error.HTTPError as exc:
        try:
            return json.loads(exc.read().decode("utf-8") or "{}")
        except Exception:
            return {"error": f"HTTP {exc.code}"}
    except (urllib.error.URLError, OSError) as exc:
        raise RpcError("Couldn't reach Discord. Check your internet and try again.") from exc


class DiscordRpc:
    """`load_creds()` gives (client_id, client_secret, tokens); `save_tokens(tokens)` keeps
    new ones ({} forgets them). Both are called with no lock of ours held."""

    def __init__(
        self,
        load_creds: Callable[[], tuple[str, str, dict[str, Any]]],
        save_tokens: Callable[[dict[str, Any]], None],
        opener: Callable[[], Pipe] = Pipe.open,
        http_post: Callable[[str, dict[str, str]], dict[str, Any]] = post_form,
        clock: Callable[[], float] = time.time,
    ) -> None:
        self._load_creds = load_creds
        self._save_tokens = save_tokens
        self._open = opener
        self._post = http_post
        self._clock = clock
        self._lock = threading.Lock()   # only around _pipe/_prior_deaf/_session: never while waiting on Discord
        self._pipe: Pipe | None = None
        self._prior_deaf: bool | None = None
        self._session = 0                # which deafen() the held connection belongs to
        self.user = ""   # the Discord name it's signed in as (after a connect)

    # ---- talking to Discord ----

    def _call(self, pipe: Pipe, cmd: str, args: dict[str, Any] | None = None) -> dict[str, Any]:
        nonce = uuid.uuid4().hex
        pipe.send(OP_FRAME, {"cmd": cmd, "args": args or {}, "nonce": nonce})
        while True:
            op, payload = pipe.recv()
            if op == OP_PING:
                pipe.send(OP_PONG, payload)
                continue
            if op == OP_CLOSE:
                raise RpcError(str(payload.get("message") or "Discord closed the connection."))
            if payload.get("nonce") != nonce:
                continue   # an event, or an answer to something else
            if payload.get("evt") == "ERROR":
                data = payload.get("data") or {}
                raise Refused(str(data.get("message") or "Discord refused it."))
            data = payload.get("data")
            return data if isinstance(data, dict) else {}

    def _handshake(self, client_id: str) -> Pipe:
        pipe = self._open()
        try:
            pipe.send(OP_HANDSHAKE, {"v": 1, "client_id": client_id})
            op, payload = pipe.recv()
            if op == OP_CLOSE or payload.get("evt") != "READY":
                message = str(payload.get("message") or "")
                if "client" in message.lower() or payload.get("code") == 4000:
                    raise RpcError("Discord doesn't know that Client ID. Check it on your app's OAuth2 page.")
                raise RpcError(message or "Discord didn't accept the connection.")
        except BaseException:
            pipe.close()
            raise
        return pipe

    def _token(self, client_id: str, secret: str, fields: dict[str, str]) -> dict[str, Any]:
        answer = self._post(TOKEN_URL, {"client_id": client_id, "client_secret": secret, **fields})
        if not answer.get("access_token"):
            code = str(answer.get("error") or "")
            err = str(answer.get("error_description") or code)
            if code == "invalid_client" or ("client" in err.lower() and "secret" in err.lower()):
                raise Refused("Discord says the Client Secret is wrong. Reset it on your app's OAuth2 page and paste the new one.")
            if code in ("invalid_grant", "unauthorized_client", "invalid_request", "invalid_scope", "access_denied"):
                raise Refused(err or "Discord refused the sign-in.")
            raise RpcError(err or "Discord didn't give GD Quiet a sign-in.")   # (a server hiccup: not a refusal)
        return {
            "access_token": str(answer["access_token"]),
            "refresh_token": str(answer.get("refresh_token") or ""),
            "expires_at": self._clock() + float(answer.get("expires_in") or 0),
        }

    def _authorize(self, pipe: Pipe, client_id: str, secret: str) -> dict[str, Any]:
        """Discord shows its "Authorize" prompt; then the code it gives becomes a sign-in."""
        data = self._call(pipe, "AUTHORIZE", {"client_id": client_id, "scopes": SCOPES})
        code = str(data.get("code") or "")
        if not code:
            raise RpcError("Discord didn't approve GD Quiet.")
        fields = {"grant_type": "authorization_code", "code": code, "redirect_uri": REDIRECT_URI}
        try:
            return self._token(client_id, secret, fields)
        except RpcError as exc:
            if "redirect" not in str(exc).lower():
                raise
            raise RpcError(f"Add {REDIRECT_URI} under Redirects on your app's OAuth2 page (step 2), save, then press Connect again.") from exc

    def _signed_in(self, pipe: Pipe, client_id: str, secret: str, tokens: dict[str, Any], interactive: bool) -> None:
        """AUTHENTICATE with the saved sign-in, refreshing it (or, when `interactive`,
        asking Discord for a new one) when it doesn't work."""
        def authenticate(access: str) -> None:
            data = self._call(pipe, "AUTHENTICATE", {"access_token": access})
            u = data.get("user") or {}
            self.user = str(u.get("global_name") or u.get("username") or "")

        # Only a definite "no" from Discord moves on (and, mid-run, asks for approval again,
        # which forgets the saved sign-in). A dropped connection or no internet is passed
        # up as it is: the sign-in is kept for next time.
        if tokens.get("access_token") and float(tokens.get("expires_at") or 0) > self._clock() + 60:
            try:
                authenticate(tokens["access_token"])
                return
            except Refused:
                pass
        if tokens.get("refresh_token"):
            try:
                fresh = self._token(client_id, secret, {"grant_type": "refresh_token", "refresh_token": tokens["refresh_token"]})
            except Refused:
                fresh = None
            if fresh is not None:
                self._save_tokens(fresh)
                authenticate(fresh["access_token"])
                return
        if not interactive:
            raise NeedsApproval("GD Quiet needs your OK in Discord again: press Connect on the Discord deafen tab.")
        fresh = self._authorize(pipe, client_id, secret)
        self._save_tokens(fresh)
        authenticate(fresh["access_token"])

    def _creds(self) -> tuple[str, str, dict[str, Any]]:
        client_id, secret, tokens = self._load_creds()
        if not looks_like_client_id(client_id) or not looks_like_secret(secret):
            raise RpcError("Set up your Discord app first (Discord deafen tab).")
        return client_id, secret, tokens if isinstance(tokens, dict) else {}

    # ---- what GD Quiet does ----

    def connect(self) -> str:
        """The setup's Connect: sign in, asking Discord for approval if needed (it waits
        for you to click Authorize). Lets go right after. Returns your Discord name."""
        client_id, secret, tokens = self._creds()
        pipe = self._handshake(client_id)
        try:
            _timed(lambda: self._signed_in(pipe, client_id, secret, tokens, interactive=True),
                   AUTHORIZE_TIMEOUT_S, pipe.close)
        finally:
            pipe.close()
        return self.user

    def deafen(self) -> int:
        """Deafen now, remembering whether you already were. Stays connected until
        undeafen() (Discord undoes it by itself if GD Quiet goes away). Returns this
        deafen's session, for undeafen() to undo only this one."""
        client_id, secret, tokens = self._creds()
        with self._lock:
            self._session += 1
            session = self._session
            held, held_prior = self._pipe, self._prior_deaf
        if held is not None:
            # Already deafened through a held connection (Test, then a run's %): take it
            # over, keeping how you were before the first deafen.
            try:
                _timed(lambda: self._call(held, "SET_VOICE_SETTINGS", {"deaf": True}), CALL_TIMEOUT_S, held.close)
                with self._lock:
                    if self._pipe is held:
                        return session
            except RpcError:
                pass
            with self._lock:
                if self._pipe is held:
                    self._pipe, self._prior_deaf = None, None
            held.close()
        box: dict[str, Any] = {"pipe": None, "cancelled": False}

        def run() -> None:
            pipe = self._handshake(client_id)
            box["pipe"] = pipe
            try:
                self._signed_in(pipe, client_id, secret, tokens, interactive=False)
                voice = self._call(pipe, "GET_VOICE_SETTINGS")
                prior = held_prior if held_prior is not None else bool(voice.get("deaf", False))
                if box["cancelled"]:
                    raise RpcError("Discord didn't answer in time.")
                self._call(pipe, "SET_VOICE_SETTINGS", {"deaf": True})
            except BaseException:
                pipe.close()
                raise
            with self._lock:
                if box["cancelled"] or session != self._session:
                    pipe.close()   # (too late, or replaced: letting go puts it back)
                    return
                self._pipe, self._prior_deaf = pipe, prior

        def cancel() -> None:
            # Too slow: whatever it got to is undone (closing puts Discord back), even if it
            # finished just as time ran out.
            pipe = box["pipe"]
            with self._lock:
                if pipe is not None and self._pipe is pipe:
                    self._pipe, self._prior_deaf = None, None
            if pipe is not None:
                pipe.close()

        _timed(run, CALL_TIMEOUT_S, cancel, flag=box)
        return session

    def undeafen(self, session: int | None = None) -> None:
        """Back to how you were before deafen(), then let go. With `session`, only if
        that deafen is still the one held (a newer one isn't undone by an older caller)."""
        with self._lock:
            if session is not None and session != self._session:
                return
            pipe, prior = self._pipe, self._prior_deaf
            self._pipe, self._prior_deaf = None, None
        if pipe is None:
            return   # (the connection was lost: Discord already put it back)
        try:
            _timed(lambda: self._call(pipe, "SET_VOICE_SETTINGS", {"deaf": bool(prior)}), CALL_TIMEOUT_S, pipe.close)
        except RpcError:
            pass   # letting go below puts it back anyway
        finally:
            pipe.close()

    def _drop(self) -> None:
        with self._lock:
            pipe, self._pipe, self._prior_deaf = self._pipe, None, None
        if pipe is not None:
            pipe.close()

    def close(self) -> None:
        self._drop()
