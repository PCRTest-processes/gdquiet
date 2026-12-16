"""GD Quiet: the Discord deafen tab's "Discord app" way (see discord_rpc.py).

The player makes their own Discord app and gives GD Quiet its Client ID and Client
Secret; GD Quiet then deafens exactly (on or off, never a toggle). The secret and the
sign-in are saved encrypted to the Windows account (like the OBS password) and never
leave this PC except to Discord itself. With the app not set up, not signed in, or
Discord closed, the deafen hotkey is used instead.
"""

from __future__ import annotations

import base64
import ctypes
import json
import threading
import time
from typing import Any

from app_helpers import AppPart
from diagnostics import log
from discord_rpc import NeedsApproval, PORTAL_URL, REDIRECT_URI, DiscordRpc, looks_like_client_id, looks_like_secret

DEAFEN_MODES = ("hotkey", "app")
TEST_DEAFEN_S = 2.0


def _protect(text: str) -> str:
    from auth import _dpapi

    return base64.b64encode(_dpapi(text.encode("utf-8"), protect=True)).decode("ascii") if text else ""


def _unprotect(stored: str) -> str:
    if not stored:
        return ""
    try:
        from auth import _dpapi

        return _dpapi(base64.b64decode(stored), protect=False).decode("utf-8")
    except Exception:
        return ""   # saved on another PC or Windows account


def clipboard_text() -> str:
    """The text on the Windows clipboard ("" if none or it's busy)."""
    CF_UNICODETEXT = 13
    u32 = ctypes.windll.user32
    k32 = ctypes.windll.kernel32
    u32.GetClipboardData.restype = ctypes.c_void_p
    k32.GlobalLock.restype = ctypes.c_void_p
    k32.GlobalLock.argtypes = [ctypes.c_void_p]
    k32.GlobalUnlock.argtypes = [ctypes.c_void_p]
    if not u32.OpenClipboard(None):
        return ""
    try:
        handle = u32.GetClipboardData(CF_UNICODETEXT)
        if not handle:
            return ""
        ptr = k32.GlobalLock(handle)
        if not ptr:
            return ""
        try:
            return ctypes.wstring_at(ptr)[:200]
        finally:
            k32.GlobalUnlock(handle)
    finally:
        u32.CloseClipboard()


class DiscordAppMixin(AppPart):
    discord_rpc: DiscordRpc
    _dapp_status = ""      # "" | "connecting" | "waiting" | "testing" | "error"
    _dapp_message = ""
    _dapp_user = ""        # (only while GD Quiet runs: never saved)

    def _setup_discord_app(self) -> None:
        self.discord_rpc = DiscordRpc(self._discord_app_creds, self._save_discord_tokens)
        self.discord_ctrl.app = self._discord_app_for_deafen
        self.discord_ctrl.on_app_error = self._on_discord_app_error
        self.discord_ctrl.on_app_ok = self._on_discord_app_ok

    # ---- what it's set up with ----

    def _discord_app_creds(self) -> tuple[str, str, dict[str, Any]]:
        with self.cfg_lock:
            client_id = str(self.cfg.get("discord_app_id") or "")
            secret_enc = str(self.cfg.get("discord_app_secret_enc") or "")
            tokens_enc = str(self.cfg.get("discord_app_tokens_enc") or "")
        try:
            tokens = json.loads(_unprotect(tokens_enc) or "{}")
        except ValueError:
            tokens = {}
        return client_id, _unprotect(secret_enc), tokens if isinstance(tokens, dict) else {}

    def _save_discord_tokens(self, tokens: dict[str, Any]) -> None:
        enc = _protect(json.dumps(tokens)) if tokens else ""
        with self.cfg_lock:
            self.cfg["discord_app_tokens_enc"] = enc
        self._save_cfg()

    def _discord_app_for_deafen(self) -> DiscordRpc | None:
        """The Discord app, when it's the chosen way and it's set up and signed in."""
        with self.cfg_lock:
            ready = (self.cfg.get("discord_deafen_mode") == "app" and bool(self.cfg.get("discord_app_id"))
                     and bool(self.cfg.get("discord_app_secret_enc")) and bool(self.cfg.get("discord_app_tokens_enc")))
        return self.discord_rpc if ready else None

    def _on_discord_app_error(self, exc: Exception) -> None:
        log().warning("Discord app deafen failed (the hotkey is used instead): %s", exc)
        self._dapp_status = "error"
        self._dapp_message = str(exc)
        if isinstance(exc, NeedsApproval):
            self._save_discord_tokens({})

    def _on_discord_app_ok(self) -> None:
        """A deafen or undeafen through the app worked: an earlier error no longer applies."""
        if self._dapp_status == "error":
            self._dapp_status, self._dapp_message = "", ""

    def _discord_app_state(self, cfg: dict[str, Any]) -> dict[str, Any]:
        has_id = bool(cfg.get("discord_app_id"))
        has_secret = bool(cfg.get("discord_app_secret_enc"))
        signed_in = bool(cfg.get("discord_app_tokens_enc"))
        status = self._dapp_status or ("connected" if signed_in else "ready" if has_id and has_secret else "setup")
        return {
            "mode": cfg.get("discord_deafen_mode") if cfg.get("discord_deafen_mode") in DEAFEN_MODES else "hotkey",
            "client_id": str(cfg.get("discord_app_id") or ""),
            "has_secret": has_secret,
            "signed_in": signed_in,
            "status": status,
            "message": self._dapp_message,
            "user": self._dapp_user,
            "redirect": REDIRECT_URI,
            "portal": PORTAL_URL,
        }

    # ---- the page's buttons ----

    def set_discord_deafen_mode(self, mode: Any) -> dict[str, Any]:
        if mode not in DEAFEN_MODES:
            return self.get_state()
        with self.cfg_lock:
            self.cfg["discord_deafen_mode"] = mode
        self._save_cfg()
        return self.get_state()

    def save_discord_app(self, client_id: Any, secret: Any) -> dict[str, Any]:
        """Keep the app's Client ID and Client Secret (checked, the secret encrypted)."""
        client_id = str(client_id or "").strip()
        secret = str(secret or "").strip()
        if not looks_like_client_id(client_id):
            self._dapp_status, self._dapp_message = "error", "That isn't a Client ID: it's a long number on your app's OAuth2 page."
            return self.get_state()
        if not looks_like_secret(secret):
            self._dapp_status, self._dapp_message = "error", "That isn't a Client Secret: press Reset Secret on your app's OAuth2 page and copy what it shows."
            return self.get_state()
        try:
            secret_enc = _protect(secret)
        except Exception as exc:
            self._dapp_status, self._dapp_message = "error", f"Couldn't save it: {exc}"
            return self.get_state()
        with self.cfg_lock:
            changed = self.cfg.get("discord_app_id") != client_id or _unprotect(str(self.cfg.get("discord_app_secret_enc") or "")) != secret
            self.cfg["discord_app_id"] = client_id
            self.cfg["discord_app_secret_enc"] = secret_enc
            if changed:
                self.cfg["discord_app_tokens_enc"] = ""   # a sign-in for another app is no use
            self.cfg["discord_deafen_mode"] = "app"
        self._save_cfg()
        self._dapp_status, self._dapp_message = "", ""
        log().info("Discord app saved for deafening")
        return self.connect_discord_app()

    def connect_discord_app(self) -> dict[str, Any]:
        """Sign in: Discord shows its Authorize prompt the first time."""
        if self._dapp_status in ("connecting", "waiting", "testing"):
            return self.get_state()
        self._dapp_status, self._dapp_message = "waiting", "Discord is asking: click Authorize in Discord."

        def run() -> None:
            try:
                name = self.discord_rpc.connect()
                self._dapp_user = name
                self._dapp_status, self._dapp_message = "", ""
                log().info("Discord app connected")
            except Exception as exc:
                self._dapp_status, self._dapp_message = "error", str(exc)
                log().warning("Discord app connect failed: %s", exc)

        threading.Thread(target=run, daemon=True, name="discord-app-connect").start()
        return self.get_state()

    def test_discord_app(self) -> dict[str, Any]:
        """Deafen for 2 seconds, then back."""
        if self.discord_ctrl.deafened_by_us:
            self._footer_message = "GD Quiet has you deafened right now. Test once you're out of the mute zone."
            return self.get_state()
        if self._dapp_status in ("connecting", "waiting", "testing"):
            return self.get_state()
        self._dapp_status, self._dapp_message = "testing", "Deafened for 2 seconds…"

        def run() -> None:
            try:
                session = self.discord_rpc.deafen()
                time.sleep(TEST_DEAFEN_S)
                # Only the test's own deafen: if a run reached its % meanwhile, GD Quiet's
                # real deafen took over the connection and stays (undeafen ignores us).
                self.discord_rpc.undeafen(session)
                self._dapp_status, self._dapp_message = "", "It works: you were deafened for 2 seconds."
            except Exception as exc:
                self._on_discord_app_error(exc)

        threading.Thread(target=run, daemon=True, name="discord-app-test").start()
        return self.get_state()

    def forget_discord_app(self) -> dict[str, Any]:
        self.discord_rpc.close()
        with self.cfg_lock:
            for key in ("discord_app_id", "discord_app_secret_enc", "discord_app_tokens_enc"):
                self.cfg[key] = ""
            self.cfg["discord_deafen_mode"] = "hotkey"
        self._save_cfg()
        self._dapp_status, self._dapp_message, self._dapp_user = "", "", ""
        return self.get_state()

    def discord_app_clipboard(self) -> dict[str, str]:
        """For the setup's auto-fill: a Client ID or Client Secret on the clipboard, and
        nothing else (anything that isn't one of those is never sent to the page)."""
        try:
            text = clipboard_text().strip()
        except Exception:
            text = ""
        if looks_like_client_id(text):
            return {"client_id": text}
        if looks_like_secret(text):
            return {"secret": text}
        return {}
