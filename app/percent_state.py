"""Turning a stream of % readings into a steady state: when a run starts, is playing, or
has ended, without flickering on one bad reading."""

from __future__ import annotations

import time


class PercentStateDebouncer:
    """Converts noisy frame-by-frame OCR readings into clean mute/unmute transitions."""

    # A rise bigger than this between two consecutive readings can't be real play.
    # (plus MAX_RISE_PER_S for each second between them, so slow scans or very
    # short levels never trip it).
    MAX_JUMP_PER_FRAME = 5.0
    MAX_RISE_PER_S = 10.0
    # While muted, how long the % may be unreadable before audio is restored.
    MUTED_MISSING_HOLD_S = 2.5
    # Only treat the previous reading as context if it's this recent.
    MAX_JUMP_CONTEXT_S = 1.0
    # Death detection: in a classic level the % rises every frame, and it
    # freezes the moment you die. Frozen for STALL_FACTOR times the usual gap
    # between changes (at least STALL_MIN_S) means you died (or paused), so
    # audio comes back then instead of only after the respawn resets the %.
    # The usual gap is learned per level, so very long or slow levels and
    # whole-number % displays just take longer to count as frozen.
    STALL_MIN_S = 0.3
    STALL_FACTOR = 4.0
    STALL_MIN_CHANGES = 5
    STALL_MAX_GAP_S = 2.0
    # Frozen this long without a respawn: it's a pause, not a death (after a
    # death Geometry Dash respawns you within about a second).
    PAUSE_AFTER_S = 1.6

    def __init__(self, missing_timeout_s: float = 0.35) -> None:
        self.missing_timeout_s = missing_timeout_s
        self.is_muted = False
        self.last_percent: float | None = None
        self.last_seen_at = 0.0
        self._low_streak = 0
        self._full_streak = 0
        self._high_streak = 0   # readings in a row at or past the mute %
        self.confirming = False  # past the mute %, waiting for the next reading to agree
        self._pending_jump = False
        self._reset_stall()

    def reset(self) -> None:
        self.is_muted = False
        self.last_percent = None
        self.last_seen_at = 0.0
        self._low_streak = 0
        self._full_streak = 0
        self._high_streak = 0
        self.confirming = False
        self._pending_jump = False
        self._reset_stall()

    def _reset_stall(self) -> None:
        self._changed_at = 0.0
        self._change_gap: float | None = None
        self._changes = 0
        self.stalled = False
        # Seen the % go up since watching started. Until it has, it hasn't been seen
        # playing: GD Quiet may have opened on a death or pause screen.
        self._rose = False

    def _track_stall(self, prev: float | None, percent: float, ts: float, prev_at: float = 0.0) -> None:
        """Learn how often the % changes, and flag when it has stopped (death or pause).

        Only the % going up means you're playing again. After a death the % can
        read a little lower for a moment (the death screen showing "15%" after
        "15.72%", or a misread); counting that as "moving" muted again and
        flipped Discord deafen off-on-off. A respawn still ends the stall as
        soon as the % starts rising from the start.
        """
        if prev is not None and percent < prev:
            if self.stalled:
                return          # dead: a lower read doesn't bring the run back
            self._changed_at = ts
            return
        if prev is None or percent != prev:
            if prev is not None and percent > prev and (
                percent - prev <= self.MAX_JUMP_PER_FRAME + self.MAX_RISE_PER_S * max(0.0, ts - prev_at)
            ):
                self._rose = True   # going up like a run does (not a one-frame misread jump)
            if prev is not None and percent > prev and self._changed_at > 0:
                gap = ts - self._changed_at
                if gap <= self.STALL_MAX_GAP_S:
                    self._change_gap = gap if self._change_gap is None else 0.8 * self._change_gap + 0.2 * gap
                    self._changes += 1
            self._changed_at = ts
            self.stalled = False
            return
        if not self._rose:
            # The same % since watching started, never seen moving: stopped (dead or paused).
            self.stalled = True
        elif self._changes >= self.STALL_MIN_CHANGES and self._change_gap is not None and self._changed_at > 0:
            frozen_for = ts - self._changed_at
            self.stalled = frozen_for >= max(self.STALL_MIN_S, self.STALL_FACTOR * self._change_gap)

    def update(
        self,
        percent: float | None,
        threshold: float,
        unmute_at_100: bool,
        now: float | None = None,
        unmute_on_death: bool = False,
        mute_until: float | None = None,
        unmute_on_pause: bool | None = None,
        confirm_mute: bool = False,
    ) -> tuple[bool, bool]:
        """Returns (should_mute, is_playing). With `unmute_on_death`, a % that
        stops moving (you died) restores audio without waiting for the respawn.
        `mute_until` ends the mute zone: from that % on, audio is back (like 100%).
        With `confirm_mute` (the % read from the screen), muting waits for a second
        reading at or past the mute %: one misread ("15.76" for 14.76) muted early."""
        ts = time.monotonic() if now is None else now
        self.confirming = False

        if percent is None:
            # Keep _low_streak: after a death the % often reads on and off
            # (low, unreadable, low). Two low readings with gaps between them
            # still mean you died, so a gap must not reset the count.
            self._full_streak = 0
            if self.last_seen_at > 0:
                gap = ts - self.last_seen_at
                # Hold mute longer when already muted: the % can go unreadable for a
                # second or more mid-run, and unmuting then blips audio back on.
                # When not muted, use the shorter configured timeout.
                effective_timeout = (
                    max(self.missing_timeout_s, self.MUTED_MISSING_HOLD_S) if self.is_muted else self.missing_timeout_s
                )
                if gap >= effective_timeout:
                    self.is_muted = False
                    self.last_percent = None
                    self._high_streak = 0
                    return False, False
                return self.is_muted, True
            return False, False

        prev_percent = self.last_percent
        prev_seen_at = self.last_seen_at
        self.last_seen_at = ts
        self.last_percent = percent
        self._track_stall(prev_percent, percent, ts, prev_seen_at)

        past_zone = (unmute_at_100 and percent >= 99.95) or (
            mute_until is not None and mute_until > threshold and percent >= mute_until
        )
        if percent < threshold or past_zone:
            self._pending_jump = False
            self._high_streak = 0

        if past_zone:
            self._low_streak = 0
            self._full_streak += 1
            # Like dying, finishing needs 2 frames in a row: a one-frame misread
            # of "100%" mid-run would otherwise blip audio back on.
            if not self.is_muted or self._full_streak >= 2:
                self.is_muted = False
            return self.is_muted, True
        self._full_streak = 0

        if percent < threshold:
            self._low_streak += 1
            # Require 2 consecutive below-threshold frames to unmute (avoids 1-frame OCR glitches including false 0%).
            if not self.is_muted or self._low_streak >= 2:
                self.is_muted = False
            return self.is_muted, True

        self._low_streak = 0
        pause_unmutes = unmute_on_death if unmute_on_pause is None else unmute_on_pause
        if percent >= 99.95:
            # Finished, with "Unmute at 100%" off (on, it returned above): the % stops on
            # the end screen, and that freeze is not a death. Counted as one, audio came
            # back ~0.3 s after finishing, so the setting did nothing.
            self._pending_jump = False
            self.is_muted = True
            return True, True
        if self.stalled and (pause_unmutes if self.paused_at(ts) else unmute_on_death):
            # Died (or paused) above the threshold: audio back now. It mutes
            # again as soon as the % moves (resume, or respawn at a checkpoint).
            self.is_muted = False
            self._pending_jump = False
            return False, True
        if not self._rose and not self.is_muted and (unmute_on_death or pause_unmutes):
            # GD Quiet started (or the % came back) on a % above the threshold that
            # hasn't moved yet: a death or pause screen, not a run. Muting here kept
            # you muted until you played again (38 s in a real log after an update).
            # It mutes the moment the % goes up.
            self._pending_jump = False
            return False, True
        if not self.is_muted and self._is_suspicious_jump(prev_percent, percent, prev_seen_at, ts):
            # A jump of several percent in one frame is physically impossible in
            # GD (progress creeps up a fraction of a percent per frame).  It's
            # almost always OCR dropping a decimal point (4.4% -> 44%), so wait
            # for the next frame to confirm before muting.
            self._pending_jump = True
            self._high_streak = 1   # this reading counts as the first one past the mute %
            self.confirming = confirm_mute
            return False, True
        self._pending_jump = False
        if confirm_mute and not self.is_muted:
            # Only mute once the % has really passed the mute %: a second reading has
            # to agree (one more scan, well under a tenth of a second).
            self._high_streak += 1
            if self._high_streak < 2:
                self.confirming = True
                return False, True
        # percent >= threshold: mute immediately (1 frame).  The 2-frame guard
        # is only used for *un*muting to avoid false unmutes from OCR glitches.
        self.is_muted = True

        return True, True

    def paused_at(self, ts: float | None = None) -> bool:
        """Stalled for longer than a respawn takes: you paused (didn't die)."""
        now = time.monotonic() if ts is None else ts
        return self.stalled and self._changed_at > 0 and now - self._changed_at >= self.PAUSE_AFTER_S

    def _is_suspicious_jump(
        self,
        prev_percent: float | None,
        percent: float,
        prev_seen_at: float,
        now: float,
    ) -> bool:
        if self._pending_jump:
            # This frame is the confirmation of an earlier jump.
            return False
        if prev_percent is None or prev_seen_at <= 0:
            return False
        if now - prev_seen_at > self.MAX_JUMP_CONTEXT_S:
            return False
        allowed = self.MAX_JUMP_PER_FRAME + self.MAX_RISE_PER_S * max(0.0, now - prev_seen_at)
        return percent - prev_percent > allowed
