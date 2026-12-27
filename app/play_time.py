"""Play sessions: from when to when Geometry Dash was open, so a day's play time is all of it (the
menus, practice and the editor too) and not only the runs that were seen.

GD Quiet notes it while it's open (app_play_time.py). While GD Quiet is closed GD Quiet Watcher
does, if the player turned it on (background.py: lines in its own file, added here when GD Quiet
opens). Both look every few seconds whether Geometry Dash is open; `Watching` makes sessions of
those looks.

`PlayTime` keeps them in play_time.json on this PC (never sent anywhere), as times that never
overlap: a session added twice, or noted by both programs, counts once.

Pure: nothing about Windows in here, and nothing GD Quiet Watcher mustn't have.
"""

from __future__ import annotations

import bisect
import json
import threading
import time
from pathlib import Path
from typing import Any, Iterable

JOIN_S = 90                     # closed for less than this: the same session (a restart, or one program handing over to the other)
AWAY_S = 60                     # longer than this between two looks: the PC was asleep, which isn't playing
LONGEST_S = 7 * 86400           # (a session longer than a week isn't one: a damaged file, or a clock set wrong)
FIRST_AT, LAST_AT = 1.6e9, 1e11
MAX_SESSIONS = 20_000           # (over ten years of five a day)

# Runs, for the days before any of this was noted: the ones close together are one sitting.
SITTING_GAP_S = 15 * 60
RUN_TAIL_S = 30                 # the time after a sitting's last run, counted as played

Span = list[int]                # [from, to], unix seconds


class Watching:
    """Whether Geometry Dash is open, as it's looked at again and again, made into sessions."""

    def __init__(self) -> None:
        self.start = self.last = 0.0   # the session that's going on: since when, and the last look it was open at

    @property
    def going(self) -> bool:
        return self.start > 0

    def open(self, now: float, since: float | None = None) -> tuple[int, int] | None:
        """It's open now, and has been since `since` if that's known. Gives the session that ended
        when nobody looked for a while (the PC slept) or its clock was changed: a new one starts."""
        ended = self.closed() if self.going and not 0 <= now - self.last <= AWAY_S else None
        if not self.going:
            self.start = since if since is not None and now - LONGEST_S < since < now else now
        self.last = now
        return ended

    def closed(self) -> tuple[int, int] | None:
        """It isn't open (any more). Gives the session that just ended, if there was one."""
        session = self.so_far()
        self.start = self.last = 0.0
        return session

    def so_far(self) -> tuple[int, int] | None:
        return (int(self.start), int(self.last)) if self.going and int(self.last) > int(self.start) else None


def join(rows: list[Span], start: int, end: int, gap: int = JOIN_S) -> None:
    """Put a session in its place among the others (oldest first), together with those it overlaps
    or nearly touches."""
    i = len(rows)
    while i and rows[i - 1][1] >= start - gap:   # (nearly always the last one)
        i -= 1
    j = i
    while j < len(rows) and rows[j][0] <= end + gap:
        start, end = min(start, rows[j][0]), max(end, rows[j][1])
        j += 1
    rows[i:j] = [[start, end]]


def seconds(spans: Iterable[Span]) -> int:
    return sum(end - start for start, end in spans)


def day_of(at: float) -> str:
    return time.strftime("%Y-%m-%d", time.localtime(at))


def by_day(spans: Iterable[Span]) -> dict[str, int]:
    """Seconds played on each day (this PC's days). One that goes past midnight is split there."""
    out: dict[str, int] = {}
    for start, end in spans:
        while start < end:
            lt = time.localtime(start)
            midnight = int(time.mktime((lt.tm_year, lt.tm_mon, lt.tm_mday + 1, 0, 0, 0, 0, 0, -1)))
            upto = min(end, midnight if midnight > start else start + 3600)
            day = time.strftime("%Y-%m-%d", lt)
            out[day] = out.get(day, 0) + upto - start
            start = upto
    return out


def played(run_times: Iterable[float], sessions: list[Span]) -> list[Span]:
    """Every session, together with the runs that aren't in one (from before sessions were noted):
    those close together are one sitting, from its first run to just after its last."""
    out = [list(s) for s in sessions]
    starts = [s[0] for s in sessions]
    sitting: Span | None = None
    for at in sorted(int(t) for t in run_times):
        i = bisect.bisect_right(starts, at + JOIN_S) - 1
        if i >= 0 and at <= sessions[i][1] + JOIN_S:
            continue
        if sitting is not None and at - sitting[1] <= SITTING_GAP_S:
            sitting[1] = at
            continue
        if sitting is not None:
            join(out, sitting[0], sitting[1] + RUN_TAIL_S, 0)
        sitting = [at, at]
    if sitting is not None:
        join(out, sitting[0], sitting[1] + RUN_TAIL_S, 0)
    return out


def sittings(spans: list[Span]) -> list[int]:
    """The seconds played in each sitting: Geometry Dash closed for up to a quarter of an hour is
    still the same one (its time closed isn't counted)."""
    out: list[int] = []
    last = None
    for start, end in spans:
        if last is not None and start - last <= SITTING_GAP_S - RUN_TAIL_S:
            out[-1] += end - start
        else:
            out.append(end - start)
        last = end
    return out


class PlayTime:
    """Every session so far, oldest first. Thread-safe."""

    def __init__(self, path: Path) -> None:
        self._path = Path(path)
        self._lock = threading.RLock()
        self._saving = threading.Lock()
        self._dirty = False
        self._rows: list[Span] = []
        for start, end in self._read():
            self.add(start, end)
        self._dirty = False

    def _read(self) -> list[tuple[Any, Any]]:
        try:
            data = json.loads(self._path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return []
        rows = data.get("sessions") if isinstance(data, dict) else None
        return [(r[0], r[1]) for r in rows if isinstance(r, list) and len(r) == 2] if isinstance(rows, list) else []

    def add(self, start: Any, end: Any) -> bool:
        """A session (one that's still going too: added again once it's longer). False if it makes no sense."""
        for at in (start, end):
            if isinstance(at, bool) or not isinstance(at, (int, float)) or not FIRST_AT <= at <= LAST_AT:
                return False
        start, end = int(start), int(end)
        if not 0 < end - start <= LONGEST_S:
            return False
        with self._lock:
            join(self._rows, start, end)
            del self._rows[:-MAX_SESSIONS]
            self._dirty = True
        return True

    def spans(self, since: float = 0.0, until: float = LAST_AT) -> list[Span]:
        """The sessions between two moments, cut off there."""
        with self._lock:
            return [[max(s, int(since)), min(e, int(until))] for s, e in self._rows if e > since and s < until]

    def first(self) -> int | None:
        """When the first session was: sessions have been noted since then."""
        with self._lock:
            return self._rows[0][0] if self._rows else None

    def save(self) -> bool:
        """True once everything is on disk (False: it couldn't be written, and is tried again next time)."""
        with self._saving:   # (one at a time: "nothing new" is only true once the last one has worked)
            with self._lock:
                if not self._dirty:
                    return True
                text = json.dumps({"sessions": self._rows}, separators=(",", ":"))
                self._dirty = False
            try:
                tmp = self._path.with_name(f"{self._path.name}.{threading.get_ident()}.tmp")
                tmp.write_text(text, encoding="utf-8")
                tmp.replace(self._path)
                return True
            except OSError:
                with self._lock:
                    self._dirty = True
                return False
