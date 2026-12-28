"""Nerves mode (Heart rate tab): your heart rate jumps close to your best, so your apps go down
bit by bit on the way to the mute % instead of cutting out there.

It starts in the last FADE_PCT before the mute %, once the run is within NEAR_BEST of the level's
best and the heart rate is JUMP_BPM over what it usually is. From then on it only ever goes further
down, and ends at the mute %: your apps are never muted later than without it.

Pure: app_screen.py gives it the readings, app_heart.py the heart rate.
"""

from __future__ import annotations

from collections import deque
from statistics import median

NEAR_BEST = 20.0      # this close to the level's best (or past it)
FADE_PCT = 20.0       # it never starts further than this before the mute %
JUMP_BPM = 12         # over the usual heart rate
USUAL_S = 180.0       # the usual one: the middle one of this long...
JUST_NOW_S = 8.0      # ...without the last few seconds (they're the jump)
MIN_READINGS = 20     # (one a second) fewer than this: too early to say what's usual
DROP = 1.0            # the % falling by more than this: another run


class Nerves:
    def __init__(self) -> None:
        self._bpm: deque[tuple[float, int]] = deque()
        self._from: float | None = None   # the % the fade started at in this run
        self._last = 0.0

    @property
    def fading(self) -> bool:
        return self._from is not None

    def heart(self, now: float, bpm: int | None) -> None:
        """The heart rate right now (None: no signal). One a second is kept."""
        if bpm and (not self._bpm or now - self._bpm[-1][0] >= 1.0):
            self._bpm.append((now, int(bpm)))
        while self._bpm and now - self._bpm[0][0] > USUAL_S:
            self._bpm.popleft()

    def usual(self, now: float) -> float | None:
        before = [bpm for at, bpm in self._bpm if now - at >= JUST_NOW_S]
        return float(median(before)) if len(before) >= MIN_READINGS else None

    def jumped(self, now: float) -> bool:
        if not self._bpm or now - self._bpm[-1][0] > JUST_NOW_S:
            return False
        usual = self.usual(now)
        return usual is not None and self._bpm[-1][1] >= usual + JUMP_BPM

    def run_over(self) -> None:
        self._from, self._last = None, 0.0

    def close(self, percent: float, threshold: float) -> bool:
        """Is this the part of the level it can start in?"""
        return threshold > 0 and threshold - FADE_PCT <= percent < threshold

    def fade(self, now: float, percent: float | None, threshold: float, best: float, may_start: bool = True) -> float | None:
        """How far into the fade it is, like common.fade_volume_for_percent: 100 at its start, 0 at
        the mute %, None when it isn't fading. `may_start`: False while the run stands still (dead or
        paused): one that's going on keeps its place, and none begins."""
        if percent is None:
            return None
        if percent < self._last - DROP:
            self._from = None
        self._last = percent
        if not self.close(percent, threshold):
            return None
        if self._from is None:
            if not may_start or best <= 0 or percent < best - NEAR_BEST or not self.jumped(now):
                return None
            self._from = percent
        if percent <= self._from:
            return 100.0
        return 100.0 * (threshold - percent) / (threshold - self._from)
