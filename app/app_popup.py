"""Messages for the player while they play (Settings > Messages while you play): break reminders,
level notes, warm-up steps, milestones, a rule's alert. Add-ons send theirs with tell_player().

They're shown in GD Quiet's own small window (popup.py) for a few seconds:
  - on the screen Geometry Dash is on, once nothing is being played: in the game's menus, on the end
    screen, or with another window in front (beside the game right away, if it's in a small window).
    Ones that are only about right now ("quick") aren't kept that long;
  - on another screen, for whoever picked one in Settings > Messages (get_popup_place): there, right away.
    That tab also has where on the screen they come up, and how big;
  - over a level being played only with "Over the game too" on (off until it's turned on), right after
    you die, and never in a platformer level: the program list for Pemonlist, TPL and AREDL's
    platformer records doesn't allow "any visual overlaying software". GD Quiet can't always tell that
    a level is one, but it never shows a %: over a level means one with a %.

Methods of GDQuietWebApp (web_ui.py), kept in their own file by feature."""

from __future__ import annotations

import os
import re
import threading
import time
from typing import Any, Callable

import addons
import languages
import popup
from app_helpers import AppPart
from diagnostics import log
from screen_reader import find_window_client_rect


class PopupMixin(AppPart):
    POPUP_QUICK_S = 5.0       # one about right now isn't shown later than this
    POPUP_MOST = 6            # this many wait at most (the oldest go)
    POPUP_BETWEEN_S = 1.5     # an attempt this young: you just died
    POPUP_MENU_S = 12.0       # without game memory: this long after the last % was seen it's still the menus
    POPUP_READ_S = 2.5        # taken away sooner than this (a level was opened): shown again later
    POPUP_LOOK_S = 0.25
    POPUP_OPEN_S = 0.05
    POPUP_FAR_PCT = 20.0      # from here on a friend's message waits (tell_player's `calm`)

    def tell_player(self, text: str, *args: Any, kind: str = "", quick: bool = False, overlay: bool = True, calm: bool = False,
                    shown: Callable[[], None] | None = None) -> str:
        """Say something to whoever plays. `text` is in English, with {0}, {1}... for `args`, and is shown in
        the app's language (in_language). `kind`: a newer one takes the place of one still waiting.
        `quick`: only about right now, never shown later. `overlay`: on the OBS overlay too (not for
        anything private: viewers see that). `calm`: never far into a level, on another screen either.
        `shown`: called once it's up; one with this always waits its turn, however many there are. Gives the
        text as it's shown."""
        said = re.sub(r"[\x00-\x1f]+", " ", self.in_language(text, *args)).strip()[:popup.MAX_TEXT]
        if not said:
            return ""
        if overlay:
            self._raise_alert(said)
        with self.cfg_lock:
            on = bool(self.cfg.get("popup_on", True))
        if on:
            self._popup_add(said, kind, quick, **({"calm": calm, "shown": shown} if calm or shown else {}))
        return said

    def in_language(self, text: str, *args: Any) -> str:
        """`text` in the app's language, from GD Quiet's own table or an add-on's."""
        with self.cfg_lock:
            lang = str(self.cfg.get("language") or "en")
        return languages.translate(addons.strings(lang).get(text, text) if lang != "en" else text, lang, *args)

    def popup_test(self) -> dict[str, Any]:
        """Settings > Messages while you play > Show one now."""
        self._popup_add(self.in_language(self.POPUP_SAMPLE), "test", False, sound=True)
        return self.get_state()

    # ---- where they come up (Settings > Messages) ----

    POPUP_SAMPLE = "This is how messages look. They go away by themselves."

    def _popup_where(self) -> popup.Where:
        with self.cfg_lock:
            return popup.where(self.cfg)

    def get_popup_place(self) -> dict[str, Any]:
        """The screens as they are now, for the tab's picture: each one's place and size in pixels, how big a
        message is on it (and its text's scaling) and how far that stays from its edges, where the game is on
        them, and where a message would come up now."""
        pick, text = self._popup_where(), self.in_language(self.POPUP_SAMPLE)
        with popup.per_monitor():
            there, game = popup.monitors(), self._popup_game()
            screens = [{"id": m.id, "all": m.all, "work": m.work, "main": m.main, "note": popup.measure(text, m.scale * pick.size), "edge": round(popup.EDGE * m.scale),
                        "scale": m.scale * pick.size}
                       for m in there]
        on = max(there, key=lambda m: self._popup_shared(m.all, game), default=None) if game else None
        spot = popup.find_spot(text, lambda: game, True, pick)
        found = any(m.id == pick.screen for m in there)
        return {"screens": screens, "game": on.id if on else "", "picked": pick.screen if found else "", "gone": "" if found else pick.screen,
                "at": pick.at, "size": round(pick.size * 100), "spot": spot[:4] if spot else None, "text": text, "game_at": game}

    @staticmethod
    def _popup_shared(a: popup.Rect, b: popup.Rect) -> int:
        return max(0, min(a[2], b[2]) - max(a[0], b[0])) * max(0, min(a[3], b[3]) - max(a[1], b[1]))

    def set_popup_place(self, screen: Any, at: Any, size: Any) -> dict[str, Any]:
        """The player picked a screen, a spot on it or a size: kept, and one comes up there to see it."""
        pick = popup.where({"popup_screen": screen, "popup_at": at, "popup_size": size})
        with self.cfg_lock:
            self.cfg.update(popup_screen=pick.screen[:40], popup_at=[round(v, 4) for v in pick.at] if pick.at else [], popup_size=round(pick.size * 100))
        self._save_cfg()
        self._popup_add(self.in_language(self.POPUP_SAMPLE), "test", False)
        return self.get_popup_place()

    # ---- showing them ----

    def _popup_add(self, text: str, kind: str, quick: bool, calm: bool = False, shown: Callable[[], None] | None = None,
                   sound: bool = False) -> None:
        """`sound`: it has one like a friend's message ("Show one now": to hear it too)."""
        if os.environ.get("GDQUIET_NO_POPUPS"):
            return
        with self._popup_lock:
            waiting = [m for m in self._popup_waiting if not kind or m["kind"] != kind]
            waiting.append({"text": text, "kind": kind, "calm": calm, "shown": shown, "sound": sound, "until": time.monotonic() + self.POPUP_QUICK_S if quick else None})
            too_many = [m for m in waiting if not m.get("shown")][:-self.POPUP_MOST]
            self._popup_waiting = [m for m in waiting if not any(m is old for old in too_many)]
            if self._popup_thread is None:
                self._popup_thread = threading.Thread(target=self._popup_run, daemon=True, name="GDQuiet-Messages")
                self._popup_thread.start()

    def _popup_run(self) -> None:
        """Only runs while there's a message up or waiting."""
        window = popup.PopupWindow()
        try:
            while not getattr(self, "_closing", False):
                with self._popup_lock:
                    now = time.monotonic()
                    self._popup_waiting = [m for m in self._popup_waiting if m["until"] is None or m["until"] > now]
                    if not self._popup_waiting and not window.hwnd:
                        self._popup_thread = None
                        return
                self._popup_step(window)
                time.sleep(self.POPUP_OPEN_S if window.hwnd else self.POPUP_LOOK_S)
        except Exception:
            log().exception("Messages while you play: the window failed")
            with self._popup_lock:
                self._popup_waiting = []
        finally:
            window.close()
            with self._popup_lock:
                if self._popup_thread is threading.current_thread():
                    self._popup_thread = None

    def _popup_step(self, window: popup.PopupWindow) -> None:
        window.pump()
        if window.rect is not None and self._popup_up[0]["kind"] == "test":
            with self._popup_lock:
                again = any(m["kind"] == "test" for m in self._popup_waiting)
            if again:   # (it was moved, or made bigger: the new one instead)
                window.close()
        if window.rect is not None:
            now = time.monotonic()
            if now - self._popup_looked >= self.POPUP_LOOK_S:
                self._popup_looked = now
                if not self._popup_may_stay():   # (a level was opened while it was up over the menus)
                    with popup.per_monitor():
                        game = self._popup_game()
                    if game is not None and popup.meets(window.rect, game):
                        window.close()
                        up, since = self._popup_up
                        if up["until"] is None and now - since < self.POPUP_READ_S:
                            with self._popup_lock:
                                self._popup_waiting.insert(0, up)
            return
        with self._popup_lock:
            waiting = list(self._popup_waiting)
        first = next((m for m in waiting if not m.get("calm")), None) if waiting and self._popup_far() else next(iter(waiting), None)
        if first is None:
            return
        spot = popup.find_spot(first["text"], self._popup_game, self._popup_may_open(), self._popup_where())
        if spot is None:
            return
        with self._popup_lock:
            self._popup_waiting = [m for m in self._popup_waiting if m is not first]
        if window.open(first["text"], spot):
            self._popup_up = first, time.monotonic()
            log().info("Messages while you play: one shown at %s", window.rect)   # (never what it says)
            with self.cfg_lock:
                heard = first["kind"] != "test" and popup.with_sound(self.cfg, bool(first.get("calm"))) or bool(first.get("sound")) and popup.with_sound(self.cfg, True)
            if heard:
                popup.chime()
            if first.get("shown"):
                first["shown"]()

    def _popup_game(self) -> popup.Rect | None:
        """The game's window, without its frame (None: not open, or minimized)."""
        with self.cfg_lock:
            target = str(self.cfg.get("target_process") or "geometrydash.exe")
        found = find_window_client_rect(target)
        return None if found is None else (found[0], found[1], found[0] + found[2], found[1] + found[3])

    def _popup_nothing_played(self, for_s: float = 0.0) -> bool:
        """In Geometry Dash's menus, on the end screen, or with another window in front. `for_s`: and
        without game memory, sure to be for that long still."""
        if not self._game_in_front():
            return True
        if self.runs.completed:
            return True
        in_level = getattr(getattr(self, "watcher", None), "in_level", None)
        if isinstance(in_level, bool):
            return not in_level
        # From the screen alone, a platformer level looks like the menus (it has no %): only
        # just after a level with one was left is it sure to be the menus.
        seen = getattr(self, "_last_percent_seen_at", None)
        return seen is not None and self.IN_LEVEL_RECENT_S <= time.monotonic() - seen <= self.POPUP_MENU_S - for_s

    def _popup_over_level(self) -> bool:
        """"Over the game too" is on, and it's a level with a % (never a platformer level)."""
        with self.cfg_lock:
            on = bool(self.cfg.get("popup_over_game", False))
        seen = getattr(self, "_last_percent_seen_at", None)
        return (on and self._in_level_now() and seen is not None and time.monotonic() - seen < self.IN_LEVEL_RECENT_S
                and self._platformer_level() is None)

    def _popup_far(self) -> bool:
        """Far into a level, or in one without a % (nobody knows how far)."""
        if self._popup_nothing_played():
            return False
        seen = getattr(self, "_last_percent_seen_at", None)
        fresh = seen is not None and time.monotonic() - seen < self.IN_LEVEL_RECENT_S
        return not fresh or float(getattr(self, "_last_percent_value", None) or 0.0) >= self.POPUP_FAR_PCT

    def _popup_may_open(self) -> bool:
        """May it come up over the game right now?"""
        return self._popup_nothing_played(self.POPUP_READ_S) or (
            self._popup_over_level() and time.monotonic() - self.runs.started_at < self.POPUP_BETWEEN_S)

    def _popup_may_stay(self) -> bool:
        return self._popup_nothing_played() or self._popup_over_level()
