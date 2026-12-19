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

APP_USER_MODEL_ID = "gdquiet.desktop.app"
APP_NAME = "GD Quiet"


def register_app_name(aumid: str = APP_USER_MODEL_ID) -> bool:
    """Give Windows GD Quiet's name and icon for its notifications. Without this
    Windows shows the app's ID ("gdquiet.desktop.app") as the sender. The icon is
    copied next to the settings: the packaged app unpacks to a new folder each start.
    Per user (HKCU), nothing to undo by hand. True once it's written."""
    if os.name != "nt":
        return False
    try:
        import shutil
        import winreg

        from config import app_data_dir

        icon = ""
        src = _resource_path("assets/gdquiet.ico")
        if src.is_file():
            dest = app_data_dir() / "gdquiet.ico"
            try:
                if not dest.is_file() or dest.stat().st_size != src.stat().st_size:
                    dest.parent.mkdir(parents=True, exist_ok=True)
                    shutil.copyfile(src, dest)
                icon = str(dest)
            except OSError:
                icon = ""
        with winreg.CreateKeyEx(winreg.HKEY_CURRENT_USER,
                                rf"Software\Classes\AppUserModelId\{aumid}", 0, winreg.KEY_SET_VALUE) as key:
            winreg.SetValueEx(key, "DisplayName", 0, winreg.REG_SZ, APP_NAME)
            if icon:
                winreg.SetValueEx(key, "IconUri", 0, winreg.REG_SZ, icon)
        return True
    except Exception as exc:
        log().info("Couldn't give Windows GD Quiet's name for notifications: %s", exc)
        return False


NOTIFY_KINDS = ("update", "best", "goal", "problem")
NOTIFY_GAP_S = 6.0          # one of each kind at most this often (a quick run of bests is one)
NOTIFY_LOG_FILE = "notifications.json"   # Settings > Windows notifications > Recent notifications
NOTIFY_LOG_KEEP = 50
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
        body = translate(text, lang, *args)
        head = translate(title, lang)
        # (Windows shows about 250 characters; control characters break the balloon.)
        body = re.sub(r"[\x00-\x1f]+", " ", body)[:250]
        if not force and not on:
            self._remember_notification(kind, head, body, "off")
            return False
        if not force and not self._window_out_of_sight():
            self._remember_notification(kind, head, body, "window")
            return False
        if not force and self._game_in_front():
            self._notify_later = kind in ("update", "problem")
            self._remember_notification(kind, head, body, "later" if self._notify_later else "playing")
            return False
        now = time.monotonic()
        last = getattr(self, "_notified_at", None)
        if last is None:
            last = self._notified_at = {}
        if not force and now - last.get(kind, -1e9) < NOTIFY_GAP_S:
            return False   # (one of a quick run of the same kind: not worth a row either)
        icon = getattr(self, "tray_icon", None)
        if icon is None:
            self._remember_notification(kind, head, body, "no_tray")
            return False
        last[kind] = now
        try:
            icon.notify(body, head[:60])
            self._remember_notification(kind, head, body, "test" if force else "shown")
            return True
        except Exception as exc:
            log().warning("Couldn't show a Windows notification: %s", exc)
            self._remember_notification(kind, head, body, "failed")
            return False

    # ---- Settings > Windows notifications > Recent notifications ----

    def _notification_log(self) -> list[dict[str, Any]]:
        rows = getattr(self, "_notify_rows", None)
        if rows is None:
            rows = []
            try:
                from config import app_data_dir

                data = json.loads((app_data_dir() / NOTIFY_LOG_FILE).read_text(encoding="utf-8"))
                rows = [r for r in data if isinstance(r, dict) and isinstance(r.get("title"), str)][-NOTIFY_LOG_KEEP:] \
                    if isinstance(data, list) else []
            except Exception:
                rows = []
            self._notify_rows = rows
        return rows

    def _remember_notification(self, kind: str, title: str, text: str, why: str) -> None:
        """One row in the list of what GD Quiet told you (or would have, and why it didn't)."""
        try:
            with self._notify_log_lock:
                rows = self._notification_log()
                now = time.time()
                last = rows[-1] if rows else None
                if last and last.get("title") == title and last.get("text") == text and last.get("why") == why:
                    last["at"] = now   # (an update put off while you play is asked again every check)
                    last["times"] = int(last.get("times") or 1) + 1
                else:
                    rows.append({"at": now, "kind": kind, "title": title[:80], "text": text[:250], "why": why})
                    del rows[:-NOTIFY_LOG_KEEP]
                from config import app_data_dir

                (app_data_dir() / NOTIFY_LOG_FILE).write_text(json.dumps(rows), encoding="utf-8")
        except Exception as exc:
            log().info("Couldn't keep the notification: %s", exc)

    def get_notifications(self) -> dict[str, Any]:
        with self._notify_log_lock:
            rows = [dict(r) for r in self._notification_log()]
        return {"rows": list(reversed(rows))}

    def clear_notifications(self) -> dict[str, Any]:
        with self._notify_log_lock:
            self._notify_rows = []
            try:
                from config import app_data_dir

                (app_data_dir() / NOTIFY_LOG_FILE).unlink(missing_ok=True)
            except Exception:
                pass
        return self.get_notifications()

    def _dnd_on_mute(self, muted: bool) -> None:
        """Settings > Windows notifications > Do not disturb while muted: every app's
        notifications wait in Windows' notification center while GD Quiet mutes. Never
        waits (the switching is on dnd.DndSwitch's own thread)."""
        try:
            with self.cfg_lock:
                on = bool(self.cfg.get("dnd_while_muted", False))
            if muted and on:
                self.dnd.want(True)
            elif not muted and (on or self.dnd.is_ours):
                self.dnd.want(False)
        except Exception as exc:
            log().warning("Do not disturb while muted: %s", exc)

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
