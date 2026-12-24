"""Settings > Language: downloading the language picked (only that one), and handing its
table to the page. See languages.py.

Methods of GDQuietWebApp (web_ui.py), kept in their own file by feature."""

from __future__ import annotations

import threading
import time
from typing import Any

import addons
import languages
from app_helpers import AppPart
from diagnostics import log
from updater import APP_VERSION


class LanguagesMixin(AppPart):
    # A failed download is tried again after this long (or when the language is picked again).
    LANGUAGE_RETRY_S = 300.0

    _lang_lock = threading.Lock()
    _lang_busy: str = ""                      # the language being downloaded
    _lang_error: dict[str, str] = {}          # code -> why its last download failed
    _lang_failed_at: dict[str, float] = {}

    def _want_language(self, code: str, force: bool = False) -> None:
        """Make sure `code`'s table is on this PC and up to date (downloading it in the
        background if not). English needs nothing."""
        if code not in languages.DOWNLOADED:
            return
        pack = languages.load_pack(code)
        if pack is not None and pack["version"] == APP_VERSION:
            return   # downloaded for this version
        with self._lang_lock:
            if self._lang_busy:
                return
            failed = self._lang_failed_at.get(code, 0.0)
            if not force and failed and time.monotonic() - failed < self.LANGUAGE_RETRY_S:
                return
            self._lang_busy = code
        threading.Thread(target=self._download_language, args=(code,), daemon=True,
                         name="GDQuiet-Language").start()

    def _download_language(self, code: str) -> None:
        try:
            pack = languages.download_pack(code, APP_VERSION)
            log().info("Language: downloaded %s (%d entries)", code, len(pack["strings"]))
            with self._lang_lock:
                self._lang_error = {k: v for k, v in self._lang_error.items() if k != code}
                self._lang_failed_at = {k: v for k, v in self._lang_failed_at.items() if k != code}
        except Exception as exc:
            message = str(exc) if isinstance(exc, languages.LanguageError) else f"Couldn't download it: {exc}"
            log().info("Language: %s", message)
            with self._lang_lock:
                self._lang_error = {**self._lang_error, code: message}
                self._lang_failed_at = {**self._lang_failed_at, code: time.monotonic()}
        finally:
            with self._lang_lock:
                self._lang_busy = ""
            # Another language was picked while this one downloaded: that one now.
            with self.cfg_lock:
                now = str(self.cfg.get("language") or "")
            if now != code:
                self._want_language(now, force=True)

    def _language_state(self, cfg: dict[str, Any]) -> dict[str, Any]:
        """For Settings > Language: the languages there are, and how the one picked is doing."""
        code = cfg.get("language") if isinstance(cfg.get("language"), str) else ""
        pack = languages.load_pack(code) if code in languages.DOWNLOADED else None
        if code not in languages.DOWNLOADED:
            status = "ready"
        elif self._lang_busy == code and pack is None:
            status = "downloading"
        elif pack is not None:
            status = "ready"
        elif code in self._lang_error:
            status = "failed"
        else:
            status = "downloading"   # (about to start)
        return {
            "languages": [{"code": c, "name": name, "locale": locale} for c, (name, locale) in languages.LANGUAGES.items()],
            "code": code or "en",
            "status": status,
            "version": pack["version"] if pack else "",
            "error": self._lang_error.get(code, "") if status == "failed" else "",
        }

    def get_language_pack(self, code: Any) -> dict[str, Any]:
        """The table the page translates with: {"code", "version", "strings"} (strings None
        if that language isn't downloaded yet)."""
        code = code if isinstance(code, str) else ""
        pack = languages.load_pack(code) if code in languages.DOWNLOADED else None
        strings = pack["strings"] if pack else None
        extra = addons.strings(code) if pack else {}   # (the add-ons' own text)
        if extra:
            strings = {**strings, **extra}
        return {"code": code, "version": pack["version"] if pack else "", "strings": strings}

    def retry_language_download(self) -> dict[str, Any]:
        with self.cfg_lock:
            code = str(self.cfg.get("language") or "")
        self._want_language(code, force=True)
        return self.get_state()
