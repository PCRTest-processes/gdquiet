"""Discord Rich Presence (Settings > Discord & levels, off until turned on): your Discord
profile shows what you're playing, like "Bloodbath · Best 87% · 5,321 attempts".

It talks to the Discord app on this PC (its local pipe, the same one Discord deafen's
"Discord app" way uses) as GD Quiet's own Discord application, DISCORD_PRESENCE_APP_ID:
that name ("GD Quiet") is what Discord shows above the text. Showing a status needs no
sign-in. Nothing else is read or changed in Discord, and nothing is sent to Geometry Dash.

This file is the talking part; app_presence.py decides what to show."""

from __future__ import annotations

import os
import uuid
from typing import Any

from discord_rpc import OP_CLOSE, OP_FRAME, OP_HANDSHAKE, OP_PING, OP_PONG, Pipe, RpcError

# GD Quiet's Discord application (the same one "Sign in with Discord" uses through Supabase):
# Discord Developer Portal > Applications > GD Quiet > Application ID. Public, not a secret;
# only its ID and name are used here. Empty: Rich Presence isn't offered.
DISCORD_PRESENCE_APP_ID = "1576004743782735874"
MIN_UPDATE_S = 15.0   # Discord takes at most 5 status changes in 20 s


class Presence:
    """One connection to Discord, kept while a status is shown."""

    def __init__(self, client_id: str, open_pipe: Any = Pipe.open) -> None:
        self.client_id = client_id
        self._open = open_pipe
        self._pipe: Pipe | None = None

    @property
    def connected(self) -> bool:
        return self._pipe is not None

    def _connect(self) -> Pipe:
        pipe = self._open()
        try:
            pipe.send(OP_HANDSHAKE, {"v": 1, "client_id": self.client_id})
            op, payload = pipe.recv()
            if op == OP_CLOSE or payload.get("evt") != "READY":
                raise RpcError(str(payload.get("message") or "Discord didn't accept the connection."))
        except BaseException:
            pipe.close()
            raise
        return pipe

    def set(self, activity: dict[str, Any] | None) -> None:
        """Show `activity` (None clears it). Connects first if needed. Raises RpcError."""
        if self._pipe is None:
            if activity is None:
                return   # nothing shown, nothing to clear
            self._pipe = self._connect()
        pipe = self._pipe
        nonce = uuid.uuid4().hex
        try:
            pipe.send(OP_FRAME, {"cmd": "SET_ACTIVITY", "args": {"pid": os.getpid(), "activity": activity}, "nonce": nonce})
            while True:
                op, payload = pipe.recv()
                if op == OP_PING:
                    pipe.send(OP_PONG, payload)
                    continue
                if op == OP_CLOSE:
                    raise RpcError(str(payload.get("message") or "Discord closed the connection."))
                if payload.get("nonce") != nonce:
                    continue
                if payload.get("evt") == "ERROR":
                    raise RpcError(str((payload.get("data") or {}).get("message") or "Discord refused the status."))
                return
        except RpcError:
            self.close()
            raise

    def close(self) -> None:
        """Let go: Discord clears the status when GD Quiet disconnects."""
        if self._pipe is not None:
            self._pipe.close()
            self._pipe = None


def level_activity(name: str, best: float | None, attempts: int | None, since: int | None) -> dict[str, Any]:
    """What Discord shows while you're in a level."""
    bits = []
    if best is not None and best > 0:
        bits.append("Beaten" if best >= 100 else f"Best {best:g}%")
    if attempts:
        bits.append(f"{attempts:,} attempt{'s' if attempts != 1 else ''}")
    name = (name or "").strip()
    # Discord refuses a status line shorter than 2 characters (a level called "X").
    details = name if len(name) >= 2 else f"Playing {name}" if name else "A level"
    activity: dict[str, Any] = {"details": details[:128], "instance": False}
    if bits:
        activity["state"] = " · ".join(bits)[:128]
    if since:
        activity["timestamps"] = {"start": int(since)}
    return activity


def menu_activity() -> dict[str, Any]:
    return {"details": "In the menus", "instance": False}
