"""Windows notifications: an update is ready, a new best or a level beaten, a goal
reached, a problem on GD Quiet's status page.

Only while GD Quiet's window is out of sight (in the tray, minimized or behind other
windows): when you're looking at it, the alert in the window says it already. Shown
through the tray icon, so Windows puts them in its notification center too. Each kind
can be switched off in Settings; Windows' own Do not disturb (and "when playing a game")
still applies.

Methods of GDQuietWebApp (web_ui.py), kept in their own file by feature."""

from __future__ import annotations

import ctypes
import json
import os
import re
import time
from typing import Any

from app_helpers import AppPart
from common import _resource_path
from diagnostics import log

NOTIFY_KINDS = ("update", "best", "goal", "problem")
NOTIFY_GAP_S = 6.0          # one of each kind at most this often (a quick run of bests is one)
_TABLES: dict[str, dict[str, str]] = {}


def translate(text: str, lang: str, *args: Any) -> str:
    """`text` in the app's language (the page's own tables, app/ui/app-lang-<lang>.js),
    with {0}, {1}... filled in. English, or anything not in the table, stays as it is."""
    table = _TABLES.get(lang)
    if table is None and lang in ("es", "pt"):
        try:
            raw = _resource_path(f"ui/app-lang-{lang}.js").read_text(encoding="utf-8")
            table = json.loads(raw[raw.index("{"):raw.rindex("}") + 1])
        except Exception:
            table = {}
        _TABLES[lang] = table
    out = (table or {}).get(text, text)
    for i, arg in enumerate(args):
        out = out.replace("{" + str(i) + "}", str(arg))
    return out


class NotifyMixin(AppPart):
    """Windows notifications. Part of GDQuietWebApp (web_ui.py)."""

    def _window_out_of_sight(self) -> bool:
        """In the tray, minimized, or another app's window in front."""
        try:
            if self._window_hidden():
                return True
        except Exception:
            pass
        try:
            user32 = ctypes.windll.user32
            hwnd = user32.GetForegroundWindow()
            pid = ctypes.c_ulong(0)
            user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
            return pid.value != os.getpid()
        except Exception:
            return False

    def _game_in_front(self) -> bool:
        """Geometry Dash (the app GD Quiet watches) is the window in front: you're playing."""
        with self.cfg_lock:
            target = str(self.cfg.get("target_process") or "geometrydash.exe").lower()
        try:
            user32 = ctypes.windll.user32
            pid = ctypes.c_ulong(0)
            user32.GetWindowThreadProcessId(user32.GetForegroundWindow(), ctypes.byref(pid))
            import psutil

            return psutil.Process(pid.value).name().lower() == target
        except Exception:
            return False

    def _notify(self, kind: str, title: str, text: str, *args: Any, force: bool = False) -> bool:
        """Show a Windows notification (title and text in English: translated here). True if shown.

        Never over Geometry Dash while you play: a toast (and its sound) would land on your
        recording at the moment a run ends. New bests and goals are said in the game window
        already; an update or a problem waits (self._notify_later) and is told afterwards."""
        self._notify_later = False
        with self.cfg_lock:
            on = bool(self.cfg.get("notify_enabled", True)) and bool(self.cfg.get(f"notify_{kind}", True))
            lang = str(self.cfg.get("language") or "en")
        if not force and (not on or not self._window_out_of_sight()):
            return False
        if not force and self._game_in_front():
            self._notify_later = kind in ("update", "problem")
            return False
        now = time.monotonic()
        last = getattr(self, "_notified_at", None)
        if last is None:
            last = self._notified_at = {}
        if not force and now - last.get(kind, -1e9) < NOTIFY_GAP_S:
            return False
        icon = getattr(self, "tray_icon", None)
        if icon is None:
            return False
        last[kind] = now
        body = translate(text, lang, *args)
        head = translate(title, lang)
        # (Windows shows about 250 characters; control characters break the balloon.)
        body = re.sub(r"[\x00-\x1f]+", " ", body)[:250]
        try:
            icon.notify(body, head[:60])
            return True
        except Exception as exc:
            log().warning("Couldn't show a Windows notification: %s", exc)
            return False

    def test_notification(self) -> dict[str, Any]:
        """Settings' "Send a test notification" (shown even with the window in front)."""
        shown = self._notify("update", "GD Quiet", "Notifications are working. You'll see them like this while GD Quiet is in the tray.",
                             force=True)
        self._footer_message = "Test notification sent." if shown else "Couldn't show a notification (no tray icon)."
        return self.get_state()

    # ---- what's announced ----

    def _notify_update(self, version: str) -> None:
        """Once per version (the update check runs every few minutes: one put off while you
        played is told at the next check)."""
        if version and version != getattr(self, "_notified_update", ""):
            self._notify("update", "GD Quiet update ready", "Version {0} is ready to install. Open GD Quiet to update.", version)
            if not getattr(self, "_notify_later", False):
                self._notified_update = version

    def _notify_problems(self, known: dict[str, Any]) -> None:
        """Each new problem once, by its name: not again when its status changes, and not one
        you've hidden in GD Quiet. A problem that's gone can be told again if it comes back."""
        items = known.get("items") or []
        told: set[str] = getattr(self, "_notified_problems", None) or set()
        titles = {str(i.get("title") or "") for i in items}
        told &= titles   # (gone from the status page: forgotten)
        self._notified_problems = told
        with self.cfg_lock:
            hidden = str(self.cfg.get("known_problems_hidden") or "")
        if not items or (hidden and hidden == str(known.get("sig") or "")):
            return
        for item in items:
            title, text = str(item.get("title") or ""), str(item.get("text") or "")
            if not title or title in told:
                continue
            if text and text != title:
                self._notify("problem", "GD Quiet: known problem", "{0}: {1}", title, text)
            else:
                self._notify("problem", "GD Quiet: known problem", "{0}", title)
            if getattr(self, "_notify_later", False):
                return   # (you're playing: all of them at the next check)
            told.add(title)
            return   # one at a time (the next one at the next check, a few minutes later)
