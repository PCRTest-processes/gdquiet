"""Time in Geometry Dash (the Overview, GD Replay): GD Quiet noting when Geometry Dash is open.

It's looked at with the rules' own check, every few seconds (app_rules._rules_tick). While GD Quiet
is closed GD Quiet Watcher notes it, if it's on, and app_background.py adds that. What a session is,
and how they're kept: play_time.py. Only on this PC: nothing here is sent anywhere.

Methods of GDQuietWebApp (web_ui.py), kept in their own file by feature.
"""

from __future__ import annotations

import ctypes
import datetime as _dt
import time
from typing import Any

import psutil

import play_time
from app_helpers import AppPart
from config import app_data_dir
from diagnostics import log
from memory_reader import DIFFICULTIES


def awake_since() -> float | None:
    """When this PC was last started or woken up (unix time). None if Windows can't say, which is
    also a PC with "Modern Standby": there it counts as awake while it sleeps."""
    try:
        power = ctypes.WinDLL("powrprof")
        can = ctypes.create_string_buffer(256)   # SYSTEM_POWER_CAPABILITIES
        if not power.GetPwrCapabilities(can) or can.raw[20] != 0:   # AoAc
            return None
        woke, now = ctypes.c_ulonglong(0), ctypes.c_ulonglong(0)    # (in 100 ns since Windows started; 0: it hasn't slept since)
        if power.CallNtPowerInformation(14, None, 0, ctypes.byref(woke), 8) != 0:   # LastWakeTime
            return None
        ctypes.WinDLL("kernelbase").QueryInterruptTime(ctypes.byref(now))
        return time.time() - (now.value - woke.value) / 1e7 if now.value > woke.value else None
    except Exception:
        return None


def open_since(pid: int) -> float | None:
    """Since when that program has been open with the PC awake: Geometry Dash was often opened
    before GD Quiet. None if that can't be told."""
    try:
        started = float(psutil.Process(pid).create_time())
    except Exception:
        return None
    awake = awake_since()
    return None if awake is None else max(started, awake)


class PlayTimeMixin(AppPart):
    """Time in Geometry Dash. Part of GDQuietWebApp (web_ui.py)."""

    PLAY_SAVE_S = 60.0
    PLAY_DAYS = 30
    _play_saved_at = float("-inf")
    _play_trouble = False

    def _play_init(self) -> None:
        """Called once from GDQuietWebApp.__init__ (before the rules' thread starts)."""
        self.play_time = play_time.PlayTime(app_data_dir() / "play_time.json")
        self._play_now = play_time.Watching()

    def _play_look(self, pid: int | None) -> None:
        """Geometry Dash is open (its process id) or isn't (None), as just looked at."""
        try:
            now = self._play_now
            ended = now.closed() if pid is None else now.open(time.time(), None if now.going else open_since(pid))
            for session in (ended, now.so_far()):   # (the one that's going on too: it just gets longer)
                if session is not None:
                    self.play_time.add(*session)
            if ended is not None or time.monotonic() - self._play_saved_at >= self.PLAY_SAVE_S:
                self._play_saved_at = time.monotonic()
                self.play_time.save()
        except Exception as exc:   # (never in the way of the rules)
            if not self._play_trouble:
                self._play_trouble = True
                log().warning("Couldn't note that Geometry Dash is open: %s", exc)

    THEN_MIN_BEST = 20.0   # (a day that only got to 3% isn't worth a line)

    def _on_this_day(self, today: _dt.date) -> dict[str, Any] | None:
        """The Overview's "A year ago today": the best thing done on this day a year ago, or two or
        more, else half a year or a month ago: {months, name, best, beaten}. None: nothing then.
        (Only runs from the start: getting to the end from a start position isn't beating it.)"""
        for months in (12, 24, 36, 48, 60, 6, 1):
            year, month = divmod(today.year * 12 + today.month - 1 - months, 12)
            try:
                day = _dt.date(year, month + 1, today.day)
            except ValueError:
                continue   # (February 30)
            done = [lv for lv in self.run_stats.on_day(day.isoformat()) if lv["best"] >= self.THEN_MIN_BEST]
            if not done:
                continue
            with self.cfg_lock:
                profiles = self.cfg.get("level_profiles") or {}
                hard = {lv["key"]: str((profiles.get(lv["key"]) or {}).get("difficulty") or "") for lv in done}
            order = {name: i for i, name in enumerate(DIFFICULTIES)}
            top = max(done, key=lambda lv: (lv["best"] >= 100, order.get(hard[lv["key"]], -1), lv["best"]))
            return {"months": months, "name": top["name"], "best": round(top["best"], 2), "beaten": top["best"] >= 100}
        return None

    def get_play_time(self) -> dict[str, Any]:
        """The Overview's "Time in Geometry Dash": {days: [[day, seconds], ...] (the last 30, oldest first),
        longest: the longest session in them, since: the day it's been noted from ("" if it never was; the days
        before are from the runs), watcher: does GD Quiet Watcher count it while GD Quiet is closed (None:
        it isn't there to turn on)}."""
        today = _dt.date.today()
        days = [(today - _dt.timedelta(days=n)).isoformat() for n in range(self.PLAY_DAYS - 1, -1, -1)]
        start = time.mktime((*map(int, days[0].split("-")), 0, 0, 0, 0, 0, -1))
        spans = play_time.played(self.run_stats.times_since(start), self.play_time.spans(start))
        each = play_time.by_day(spans)
        first = self.play_time.first()
        return {"then": self._on_this_day(today), "days": [[day, each.get(day, 0)] for day in days], "longest": max((end - begin for begin, end in spans), default=0),
                "since": play_time.day_of(first) if first is not None else "",
                "watcher": True if self._background_on() else False if self._background_exe() is not None else None}
