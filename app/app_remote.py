"""Settings > Phone remote (off until turned on): see remote.py for who it answers.

What the phone can do is what the Stream Deck links already do (app_deck.py: pause or
resume watching, mute this attempt, unmute everything, the mute % up or down, save a clip)
plus switching setup profiles; what it shows is the same live status. The link's key is
random, kept on this PC only, and "New link" replaces it (the old link stops working).

Methods of GDQuietWebApp (web_ui.py), kept in their own file by feature."""

from __future__ import annotations

import re
import secrets
import time
from typing import Any

import languages

import qr
import remote
from app_helpers import AppPart
from common import _resource_path
from diagnostics import log

REMOTE_ACTIONS = ("pause", "resume", "toggle", "mute", "unmute", "threshold", "clip")
# The messages the phone gets back that have something filled in (app_deck._deck_do,
# use_setup_profile): only these are matched as patterns, the rest only word for word
# (a short table entry like "{0}s" would otherwise match nearly anything).
REMOTE_PATTERNS = ("Mute at {0}%", "Ran {0}", "{0}: its conditions weren't true (nothing to do)", "Switched to {0}.")


class RemoteMixin(AppPart):
    _remote_server: remote.RemoteServer | None = None
    _remote_error = ""
    _remote_addrs: tuple[float, list[str]] = (0.0, [])   # (looked up at, this PC's addresses)
    _remote_qr: tuple[str, str] = ("", "")                 # (link, its QR code's SVG)
    # The phone page's text and messages in GD Quiet's language: (language, table) -> its parts.
    _remote_i18n: tuple[Any, dict[str, str], list[tuple[re.Pattern[str], str]]] = (None, {}, [])

    def _remote_key(self) -> str:
        with self.cfg_lock:
            return str(self.cfg.get("remote_token") or "")

    def _remote_page(self) -> str:
        try:
            return _resource_path("ui/remote.html").read_text(encoding="utf-8")
        except OSError:
            return "<!doctype html><title>GD Quiet</title><p>The remote page is missing from this GD Quiet.</p>"

    def _remote_logo(self) -> bytes:
        try:
            return _resource_path("ui/logo.png").read_bytes()
        except OSError:
            return b""

    def _remote_language(self) -> tuple[str, dict[str, str], list[tuple[re.Pattern[str], str]]]:
        """(language, the phone page's strings, patterns for messages) in GD Quiet's language."""
        with self.cfg_lock:
            code = str(self.cfg.get("language") or "")
        pack = languages.load_pack(code) if code in languages.DOWNLOADED else None
        if pack is None:
            return "en", {}, []
        table = pack["strings"]
        cached = self._remote_i18n
        if cached[0] != (code, id(table)):
            page = self._remote_page()
            # Only what the page has (the whole table is ~2,400 entries), plus patterns
            # like "Mute at {0}%" for the messages the PC sends back.
            strings = {k: v for k, v in table.items() if k in page}
            patterns = []
            for k in REMOTE_PATTERNS:
                if k in table:
                    rx = re.escape(k).replace(re.escape("{0}"), "(.+)")
                    patterns.append((re.compile(f"^{rx}$"), table[k]))
            cached = self._remote_i18n = ((code, id(table)), strings, patterns)
        return code, cached[1], cached[2]

    def _remote_strings(self) -> dict[str, Any]:
        code, strings, _patterns = self._remote_language()
        return {"lang": code, "strings": strings}

    def _remote_say(self, text: str) -> str:
        """A message for the phone, in GD Quiet's language when its table has it."""
        code, _strings, patterns = self._remote_language()
        if code == "en" or not text:
            return text
        out = languages.translate(text, code)
        if out != text:
            return out
        for rx, value in patterns:
            m = rx.match(text)
            if m:
                for i, part in enumerate(m.groups()):
                    value = value.replace("{" + str(i) + "}", part)
                return value
        return text

    def _remote_status(self) -> dict[str, Any]:
        """What the phone shows (the Stream Deck status, plus the setup profiles)."""
        out = dict(self._deck_status())
        with self.cfg_lock:
            cfg = dict(self.cfg)
        out["threshold"] = self._current_mute_pct()   # (the playing level's own %, when it has one)
        setups = self._setups_state(cfg)
        out["profiles"] = [{"id": p["id"], "name": p["name"]} for p in setups["profiles"]] if setups["enabled"] else []
        out["active_profile"] = setups["active"]
        out["theme"] = cfg.get("theme") if cfg.get("theme") in ("dark", "light", "system") else "dark"
        out["lang"] = self._remote_language()[0]
        return out

    def _remote_do(self, action: str, arg: str) -> tuple[bool, str]:
        ok, message = self._remote_do_english(action, arg)
        return ok, self._remote_say(message)

    def _remote_do_english(self, action: str, arg: str) -> tuple[bool, str]:
        if action in REMOTE_ACTIONS:
            worked, message = self._deck_do(action, arg)
            return bool(worked), message or "Done"
        if action == "profile":
            with self.cfg_lock:
                on = bool(self.cfg.get("setup_profiles_enabled", False))
            if not on:
                return False, "Setup profiles are off (GD Quiet's Settings)"
            if not any(p["id"] == arg for p in self._setups()):
                return False, "That setup profile isn't there any more"
            self.use_setup_profile(arg)
            return True, self._footer_message or "Switched"
        return False, "Unknown action"

    def _start_remote(self) -> bool:
        if self._remote_server is None:
            self._remote_server = remote.RemoteServer(self._remote_key, self._remote_status, self._remote_do,
                                                      self._remote_page(), self._remote_logo(), self._remote_strings)
        if self._remote_server.running:
            return True
        with self.cfg_lock:
            port = int(self.cfg.get("remote_port") or remote.DEFAULT_PORT)
        try:
            got = self._remote_server.start(port)
        except OSError as exc:
            self._remote_error = f"Couldn't start the phone remote: {exc.strerror or exc}"
            log().warning("Phone remote: %s", exc)
            return False
        self._remote_error = ""
        log().info("Phone remote: on, port %d", got)
        return True

    def _stop_remote(self) -> None:
        if self._remote_server is not None and self._remote_server.running:
            self._remote_server.stop()
            log().info("Phone remote: off")

    def set_remote_enabled(self, enabled: Any) -> dict[str, Any]:
        on = bool(enabled) and not isinstance(enabled, str)
        with self.cfg_lock:
            self.cfg["remote_enabled"] = on
            if on and not self.cfg.get("remote_token"):
                self.cfg["remote_token"] = secrets.token_urlsafe(24)
        self._save_cfg()
        if on:
            self._start_remote()
        else:
            self._stop_remote()
        return self.get_state()

    def new_remote_link(self) -> dict[str, Any]:
        """A new key: the old link stops working straight away."""
        with self.cfg_lock:
            self.cfg["remote_token"] = secrets.token_urlsafe(24)
        self._save_cfg()
        return self.get_state()

    def get_remote_qr(self, link: Any = "") -> dict[str, Any]:
        """The QR code of one of the links shown (the first unless another is asked for),
        made on this PC: the link's key never leaves it."""
        with self.cfg_lock:
            cfg = dict(self.cfg)
        links = self._remote_state(cfg)["links"]
        want = link if isinstance(link, str) and link in links else (links[0] if links else "")
        if not want:
            return {"link": "", "svg": ""}
        if self._remote_qr[0] != want:
            self._remote_qr = (want, qr.svg(want, border=3))   # (the box round it adds to the quiet zone)
        return {"link": want, "svg": self._remote_qr[1]}

    def _remote_state(self, cfg: dict[str, Any]) -> dict[str, Any]:
        server = self._remote_server
        running = bool(server is not None and server.running)
        key = str(cfg.get("remote_token") or "")
        links: list[str] = []
        if running and key and server is not None:
            # (Looked up every 30 s at most: the page asks 4 times a second.)
            if time.monotonic() - self._remote_addrs[0] > 30.0:
                self._remote_addrs = (time.monotonic(), remote.lan_addresses())
            links = [f"http://{addr}:{server.port}/r/{key}/" for addr in self._remote_addrs[1]]
        return {"enabled": bool(cfg.get("remote_enabled", False)), "running": running, "links": links,
                "error": self._remote_error}
