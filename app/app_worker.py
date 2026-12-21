"""The audio worker: applying mute and unmute, recording mode, game audio, and
the stats GD Quiet keeps about itself."""

from __future__ import annotations

import psutil
import time

from app_helpers import AppPart, mute_levels, pre_mute_levels
from diagnostics import log
from run_tracker import FULL_RUN_MAX_START
from screen_reader import ScreenReading
from window_audio import GAME_EXES


class WorkerMixin(AppPart):
    def _track_stats(self, reading: ScreenReading, testing: bool) -> None:
        """Record the best % and attempt count for the saved level being played.

        A new best needs three frames in a row above it (OCR often misreads
        the same way on back-to-back frames, so two isn't enough). A confirmed drop below the attempt's peak (death or
        restart) counts as a new attempt; entering a level counts as one too.

        Only runs that started at the beginning of the level count toward the
        best: a start position or a practice checkpoint starts part-way in, so
        reaching 100% from there isn't a real best. Game memory, when on,
        replaces all of this with Geometry Dash's own numbers.
        """
        key = self._active_level_key
        pct = reading.percent
        if testing or not key or pct is None or not reading.is_playing:
            self._stats_prev = None
            self._stats_prev2 = None
            return
        with self.cfg_lock:
            profile = (self.cfg.get("level_profiles") or {}).get(key)
        if not isinstance(profile, dict):
            return
        pending = self._stats_pending.setdefault(key, {"best": 0.0, "attempts": 0})
        if key != self._stats_key:
            self._flush_stats(force=True)
            pending = self._stats_pending.setdefault(key, {"best": 0.0, "attempts": 0})
            self._stats_key = key
            self._stats_peak = pct
            self._stats_low = 0
            self._stats_prev = None
            self._stats_prev2 = None
            self._stats_best = float(profile.get("best_percent") or 0.0)
            self._stats_run_start = pct
            pending["attempts"] += 1
        # A death or restart: the % falls back. Deaths right at the start
        # (peak under 1%) count too when the % goes back to 0.
        origin = self._stats_run_start or 0.0
        dropped = pct < self._stats_peak - 1.0 or (pct <= origin + 0.05 and self._stats_peak >= origin + 0.3)
        if dropped:
            self._stats_low += 1
            if self._stats_low >= 2:
                pending["attempts"] += 1
                self._stats_peak = pct
                self._stats_low = 0
                self._stats_run_start = pct
                self._stats_prev = self._stats_prev2 = None
        else:
            self._stats_low = 0
            # A jump too big for real play waits for a second reading: one misread frame
            # raised the peak, and the real readings after it then counted as a death
            # (an attempt that never happened).
            prev = self._stats_prev
            confirmed = pct if prev is None or pct <= prev + 10.0 else min(pct, prev)
            self._stats_peak = max(self._stats_peak, confirmed)
        from_start = self._stats_run_start is not None and self._stats_run_start <= FULL_RUN_MAX_START
        if from_start and self._stats_prev is not None and self._stats_prev2 is not None:
            confirmed = min(pct, self._stats_prev, self._stats_prev2)
            if confirmed > self._stats_best + 0.005:
                self._stats_best = round(confirmed, 2)
                pending["best"] = self._stats_best
                if self._stats_best >= 99.95:
                    log().info("Level complete: %s (100%%)", self._active_level_name)
        self._stats_prev2 = self._stats_prev
        self._stats_prev = pct
        due = time.monotonic() - self._stats_last_flush
        if (pending["best"] and due >= 5.0) or due >= 30.0:
            self._flush_stats()

    def _flush_stats(self, force: bool = False) -> None:
        """Write pending bests/attempts into the level profiles (and so to sync)."""
        if not self._stats_pending:
            return
        self._stats_last_flush = time.monotonic()
        changed = False
        with self.cfg_lock:
            profiles = dict(self.cfg.get("level_profiles") or {})
            for key, pending in list(self._stats_pending.items()):
                profile = profiles.get(key)
                if not isinstance(profile, dict) or not (pending["best"] or pending["attempts"]):
                    continue
                updated = dict(profile)
                old_best = float(profile.get("best_percent") or 0.0)
                if pending["best"] > old_best:
                    updated["best_percent"] = pending["best"]
                    # Saved every few seconds mid-run: not worth a line each time
                    # (the alert at the end of the run is logged).
                    log().debug("Best so far on %s: %g%%", profile.get("name") or key, pending["best"])
                if pending["attempts"]:
                    updated["attempts"] = int(profile.get("attempts") or 0) + int(pending["attempts"])
                if updated != profile:
                    profiles[key] = updated
                    changed = True
            self._stats_pending = {}
            if changed:
                self.cfg["level_profiles"] = profiles
        if changed:
            self._save_cfg()

    def _apply_worker(self) -> None:
        restore_retries = 0
        while True:
            idle = False
            with self._apply_cond:
                while (
                    self._pending_mute is None
                    and not self._force_reapply
                    and not self._apply_stop
                ):
                    if not self._apply_cond.wait(timeout=self._worker_wait_s()):
                        idle = True
                        break
                if self._apply_stop:
                    return
            if idle:
                self._background_checks()
                now_idle = time.monotonic()
                if now_idle - self._idle_work_at < self.PENDING_UNROUTE_RETRY_S:
                    continue   # woken early for the game-audio check: the rest keeps its pace
                self._idle_work_at = now_idle
                # Apps that were moved to the recording output but weren't running
                # when we moved them back: try again now they may have started.
                try:
                    route = self.audio_ctrl.route
                    quiet = not self.current_want_mute and not self._pre_active() and not self._previewing
                    if quiet and route.has_pending_unroute:
                        with self.apply_lock:
                            route.retry_pending_unroute()
                    if quiet:
                        # An app's muted session ended before the unmute (Chrome does this):
                        # Windows gives its next session that mute. Unmute it when it shows up.
                        with self.apply_lock:
                            for controller in (self.audio_ctrl.apps, route.fallback):
                                fixed = controller.retry_pending_unmute()
                                if fixed:
                                    log().info("Unmuted %s (it came back muted after GD Quiet's mute)", ", ".join(fixed))
                except Exception:
                    pass
                if time.monotonic() - self._stuck_checked_at >= self.STUCK_CHECK_S:
                    self._stuck_checked_at = time.monotonic()
                    self._release_stuck_apps(everything=False)
                continue
            with self._apply_cond:
                want_mute = self._pending_mute
                fade_volume = self._pending_fade_volume
                stage_volume = self._pending_stage
                self._pending_mute = None
                self._force_reapply = False

            if want_mute is None:
                want_mute = self.current_want_mute
                fade_volume = self._current_fade_volume
                stage_volume = self._current_stage

            with self.cfg_lock:
                hk = self.cfg.get("deafen_hotkey")
                auto_deaf = bool(self.cfg.get("auto_deafen", False))
                pause_now = self._pause_targets() if want_mute else frozenset()
                profile = self._mixer_profile()
                pre = fade_volume is not None or stage_volume is not None
                if want_mute:
                    levels = mute_levels(self.cfg, profile)
                elif pre:
                    levels = pre_mute_levels(self.cfg, fade_volume, stage_volume, profile)
                else:
                    levels = {}

            try:
                with self.apply_lock:
                    self._previewing = False   # a real mute or restore ends a mixer preview
                    if levels:
                        self.audio_ctrl.apply_levels(levels)
                    else:
                        self.audio_ctrl.restore()
                    # Always: it only presses the hotkey when Discord's state has to change.
                    # Skipping it on a re-apply lost a deafen or undeafen whenever one was
                    # waiting at the same moment (Discord then stayed deafened after a death).
                    # Before the music: pausing or playing it goes through Windows' media
                    # controls and the app (up to a few seconds), and Discord waited on that.
                    self.discord_ctrl.set_deafened(want_mute, hk, auto_deaf)
                    self._sync_media_pause(pause_now)
            except Exception as exc:
                # Never let this thread end: with it gone nothing could be muted or
                # unmuted again until GD Quiet restarted (an output unplugged mid-mute
                # did it: Windows' audio calls fail while the default device changes).
                # Log it, wait a moment and try the same state again.
                now_err = time.monotonic()
                if now_err - getattr(self, "_apply_error_logged_at", 0.0) >= 60.0:
                    self._apply_error_logged_at = now_err
                    log().error("Changing app audio failed (trying again): %s", exc, exc_info=True)
                time.sleep(1.0)
                with self._apply_cond:
                    if self._pending_mute is None and not self._apply_stop:
                        self._force_reapply = True
                continue
            # After the mute, not before: a mute waiting at your % never waits on these.
            self._background_checks()
            if want_mute and getattr(self.audio_ctrl, "route_mode", False):
                self._remember_routed_apps(self.audio_ctrl.route.routed_apps)

            if want_mute or pre or not self.audio_ctrl.has_active_effect:
                restore_retries = 0

            if not want_mute and not pre and self.audio_ctrl.has_active_effect:
                # Retry a restore that didn't fully succeed, backing off so a
                # persistent WASAPI failure can't turn into a busy loop.
                restore_retries += 1
                time.sleep(min(2.0, 0.08 * (2 ** min(restore_retries - 1, 5))))
                with self._apply_cond:
                    if self._pending_mute is None and not self._apply_stop:
                        self._pending_mute = False
                        self._pending_fade_volume = None
                        self._pending_stage = None
                        self._force_reapply = False

    def _apply_mute_state(
        self,
        muted: bool,
        force_reapply: bool = False,
        fade_volume: float | None = None,
        stage_volume: float | None = None,
        why: str = "",
        percent: float | None = None,
        source: str = "",
        logged: bool = False,
    ) -> None:
        """`why` (and the % read, and where from) go in Troubleshooting's Why it muted."""
        was = self.current_want_mute
        self.current_want_mute = muted
        if was != muted:
            self._note_mute(muted, why, percent, source, log_it=not logged)
            self._dnd_on_mute(muted)   # (Windows' Do not disturb while muted)
        if was != muted:
            self._headphones_on_mute(muted)   # (Headphones tab: noise cancelling while muted)
        self._current_fade_volume = None if muted else fade_volume
        self._current_stage = None if muted else stage_volume
        with self._apply_cond:
            self._pending_mute = muted
            self._pending_fade_volume = None if muted else fade_volume
            self._pending_stage = None if muted else stage_volume
            if force_reapply:
                self._force_reapply = True
            self._apply_cond.notify_all()

    def _apply_recording_mode(self) -> None:
        """Pick how muting works.

        "Keep audio in recordings" + a recording output: muted apps move to that
        output (muted there, recorded by OBS) and Geometry Dash stays in the
        headphones. Otherwise apps are muted directly. Muting the whole output
        device is no longer used: it silenced Geometry Dash too.
        """
        with self.cfg_lock:
            keep = bool(self.cfg.get("keep_audio_in_recordings", True))
            target = str(self.cfg.get("recording_output_id") or "") or None
        # Under apply_lock, like every other change the audio worker acts on: the
        # game's sound and the recording output's mute change hands between the
        # mute and "Hear Geometry Dash only in recordings" only while it's held.
        with self.apply_lock:
            self.audio_ctrl.device_mode = False
            self.audio_ctrl.route.set_target(target)
            self.audio_ctrl.route_mode = bool(keep and target)
            self._apply_game_audio()

    def _background_checks(self) -> None:
        """The audio worker's regular checks (each keeps its own pace)."""
        self._check_game_audio()
        self._check_clip_recording()

    def _worker_wait_s(self) -> float:
        """How long the audio worker sleeps with nothing to do: only briefly while
        Geometry Dash is kept on the recording output (see GAME_AUDIO_QUICK_S)."""
        try:
            if self.audio_ctrl.game.active:
                return self.GAME_AUDIO_QUICK_S
        except Exception:
            pass
        return self.PENDING_UNROUTE_RETRY_S

    def _check_clip_recording(self) -> None:
        """Geometry Dash closed (or crashed) while in a level: GD Quiet never sees you
        leave it, so finish the long-attempt clips and stop its own recording now
        instead of recording until GD Quiet closes."""
        now = time.monotonic()
        if now - self._clip_recording_checked_at < self.CLIP_RECORDING_CHECK_S:
            return
        self._clip_recording_checked_at = now
        try:
            if not self.obs_clipper.recording_open:
                return
            running = any((p.info.get("name") or "").lower() in GAME_EXES for p in psutil.process_iter(["name"]))
            if not running:
                log().info("Geometry Dash closed in a level: finishing clips and stopping GD Quiet's recording")
                self._clip_in_level = False
                self.obs_clipper.level_left()
        except Exception:
            pass

    def _check_game_audio(self) -> None:
        """While "Hear Geometry Dash only in recordings" is on: put Geometry Dash back
        on the recording output if it isn't there (a restarted game, Windows resetting
        it as a level starts, the device unmuted), whether or not audio is being
        muted right now. A full check every GAME_AUDIO_CHECK_S, and a quick look at
        where Windows has it every GAME_AUDIO_QUICK_S in between (the worker wakes
        that often while it's on: it used to sleep 5 s, so the game could play in
        your headphones that long)."""
        now = time.monotonic()
        if now - self._game_audio_checked_at < self.GAME_AUDIO_CHECK_S:
            # Between full checks, a quick look at where Windows has it.
            if now - self._game_audio_quick_at < self.GAME_AUDIO_QUICK_S:
                return
            self._game_audio_quick_at = now
            try:
                if not self.audio_ctrl.game.drifted():
                    return
            except Exception:
                return
        self._game_audio_checked_at = now
        self._game_audio_quick_at = now
        try:   # never let this stop the audio worker
            with self.cfg_lock:
                wanted = bool(self.cfg.get("hide_game_audio", False))
            game = self.audio_ctrl.game
            if not wanted and not game.active:
                return
            before = game.reroutes
            with self.apply_lock:
                self._apply_game_audio()
        except Exception:
            return
        if game.reroutes != before:
            log().info("Geometry Dash's sound was back on your headphones: moved it to the recording output again")

    def _apply_game_audio(self) -> None:
        """"Hear Geometry Dash only in recordings" (beta): keep Geometry Dash on the
        recording output, or put it back on the headphones.

        It only needs a recording output, not "Keep audio in recordings": with
        that off, muted apps are still silenced completely (OBS doesn't get
        them) and only Geometry Dash goes to the recording output."""
        with self.cfg_lock:
            wanted = bool(self.cfg.get("hide_game_audio", False))
            target = str(self.cfg.get("recording_output_id") or "") or None
        if getattr(self, "_closing", False):
            wanted = False
        try:
            if wanted and target:
                self.audio_ctrl.hide_game(target)
            else:
                self.audio_ctrl.show_game()
                if wanted:
                    self.audio_ctrl.game.status = "Pick a recording output first (step 2 above)."
        except Exception as exc:
            log().warning("Couldn't move Geometry Dash's sound: %s", exc)
