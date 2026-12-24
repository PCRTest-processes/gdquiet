"""Muting and turning down apps through Windows' volume mixer, and putting their volume
back afterwards (even after a crash, from the file it keeps)."""

from __future__ import annotations

import json
import psutil
import threading
from typing import Any, Iterable, Mapping
from audio_common import EXCLUDED_PROCESSES, com_scope
from pycaw.pycaw import AudioUtilities


class AudioMuteController:
    """Applies per-app mute or ducking while preserving the previous session state.

    While apps are muted or ducked, which ones (and their old volumes) are kept
    in `marker_path`. Windows remembers an app's mute and volume, so if GD
    Quiet closes or crashes mid-mute they would otherwise stay muted for good;
    `restore_from_marker` undoes it on the next start.
    """

    def __init__(self, marker_path: Any = None) -> None:
        self._lock = threading.Lock()
        self._muted_sessions: set[tuple[str, int, str]] = set()
        self._ducked_sessions: dict[tuple[str, int, str], float] = {}
        self._is_muted = False
        self._marker_path = marker_path
        self._marker_state: Any = None
        # Windows remembers an app's mute and gives it to the app's next audio session.
        # Chrome opens and closes sessions all the time (each tab, each video), so:
        # apps GD Quiet muted in this mute (a new session of one that starts muted got
        # our mute from Windows, not from you), and apps whose muted session ended
        # before the unmute (their next session is unmuted when it appears). Without
        # this Chrome stayed muted after the run, in the menus.
        self._our_apps: set[str] = set()
        self._pending_unmute: set[str] = set()
        # The same for apps turned down: Windows gives an app's next session the turned-down
        # volume. Each app's own volume from before, and the volumes GD Quiet set since
        # (a new session at one of them got it from us, not from you).
        self._our_volumes: dict[str, float] = {}
        self._set_volumes: dict[str, set[float]] = {}
        self._pending_volumes: dict[str, float] = {}
        # This mute's sessions: None until it starts; sessions already muted when it
        # started (or not adopted) are yours and are never unmuted by GD Quiet.
        self._cycle_keys: set[tuple[str, int, str]] | None = None
        self._user_muted_keys: set[tuple[str, int, str]] = set()

    # ---- crash safety ----

    def _write_marker(self) -> None:
        """Write which apps are muted/ducked (lock held). Only when it changes."""
        if self._marker_path is None:
            return
        muted = sorted({key[0] for key in self._muted_sessions} | self._pending_unmute)
        ducked: dict[str, float] = dict(self._pending_volumes)
        for key, volume in self._ducked_sessions.items():
            ducked[key[0]] = max(ducked.get(key[0], 0.0), float(volume))
        state = (tuple(muted), tuple(sorted(ducked.items())))
        if state == self._marker_state:
            return
        self._marker_state = state
        try:
            if muted or ducked:
                self._marker_path.write_text(json.dumps({"muted": muted, "ducked": ducked}), encoding="utf-8")
            else:
                self._marker_path.unlink(missing_ok=True)
        except Exception:
            pass

    def restore_from_marker(self) -> list[str]:
        """Unmute (and un-duck) apps a previous run left muted. Returns the apps fixed."""
        if self._marker_path is None or not self._marker_path.is_file():
            return []
        try:
            data = json.loads(self._marker_path.read_text(encoding="utf-8"))
        except Exception:
            data = {}
        muted = {str(n).lower() for n in (data.get("muted") or [])} if isinstance(data, dict) else set()
        raw_ducked = data.get("ducked") if isinstance(data, dict) else None
        ducked = {
            str(n).lower(): float(v) for n, v in (raw_ducked or {}).items() if isinstance(v, (int, float))
        } if isinstance(raw_ducked, dict) else {}
        fixed = self.unmute_apps(muted, ducked)
        try:
            self._marker_path.unlink(missing_ok=True)
        except Exception:
            pass
        self._marker_state = None
        return fixed

    def unmute_apps(self, names: Iterable[str], volumes: dict[str, float] | None = None) -> list[str]:
        """Unmute every audio session of these apps, and put back `volumes` (0-1) for
        apps that were turned down. Used after a crash and by "Unmute & undeafen all"."""
        wanted = {n.lower() for n in names if n}
        volumes = {k.lower(): v for k, v in (volumes or {}).items()}
        fixed: set[str] = set()
        seen: set[str] = set()
        with self._lock, com_scope():
            try:
                sessions = AudioUtilities.GetAllSessions()
            except Exception:
                return []
            for session in sessions:
                try:
                    if not session.Process:
                        continue
                    name = session.Process.name().lower()
                    vol = session.SimpleAudioVolume
                    if name in wanted and int(vol.GetMute()):
                        vol.SetMute(0, None)
                        fixed.add(name)
                    if name in volumes and float(vol.GetMasterVolume()) < volumes[name]:
                        vol.SetMasterVolume(max(0.0, min(1.0, volumes[name])), None)
                        fixed.add(name)
                    key = self._session_key(session, name, int(session.Process.pid))
                    self._muted_sessions.discard(key)
                    self._ducked_sessions.pop(key, None)
                    if name in wanted:
                        seen.add(name)
                    self._pending_volumes.pop(name, None)
                except Exception:
                    continue
            # Not running (or silent) now: their next session gets the remembered mute.
            self._pending_unmute |= wanted - seen
            self._is_muted = bool(self._muted_sessions)
            self._write_marker()
        return sorted(fixed)

    @property
    def is_muted(self) -> bool:
        with self._lock:
            return self._is_muted

    @property
    def is_ducking(self) -> bool:
        with self._lock:
            return bool(self._ducked_sessions)

    @property
    def has_active_effect(self) -> bool:
        with self._lock:
            return bool(self._muted_sessions or self._ducked_sessions)

    @property
    def muted_session_count(self) -> int:
        with self._lock:
            return len(self._muted_sessions)

    def restore(self) -> None:
        """Unmute any audio sessions previously muted by this controller."""
        self.apply([], mute=False)

    def restore_process(self, proc_name: str) -> None:
        """Restore (unmute/unduck) audio sessions for a single process."""
        target = proc_name.lower().strip()
        if not target:
            return
        with self._lock:
            with com_scope():
                try:
                    sessions = AudioUtilities.GetAllSessions()
                except Exception:
                    return
                for session in sessions:
                    try:
                        if not session.Process:
                            continue
                        name = session.Process.name().lower()
                        if name != target:
                            continue
                        pid = int(session.Process.pid)
                        key = self._session_key(session, name, pid)
                        self._restore_session(key, session.SimpleAudioVolume)
                    except Exception:
                        continue
                self._is_muted = bool(self._muted_sessions)
                self._write_marker()

    def set_duck_volume(
        self,
        selected_processes: Iterable[str],
        volume_percent: float,
        force: bool = False,
    ) -> None:
        """Duck selected apps to `volume_percent` (0-100). Every call re-applies; `force` is kept for API compatibility."""
        self.apply(selected_processes, mute=True, duck_to=volume_percent)

    @staticmethod
    def _session_key(session: Any, proc_name: str, pid: int) -> tuple[str, int, str]:
        inst_id = str(getattr(session, "InstanceIdentifier", "") or "")
        return (proc_name, pid, inst_id)

    def apply(
        self,
        selected_processes: Iterable[str],
        mute: bool,
        duck_to: float | None = None,
        force: bool = False,
    ) -> None:
        """Mute (or, with `duck_to`, turn down to that %) every selected app."""
        if not mute:
            self.apply_levels({})
            return
        self.apply_levels({p: duck_to for p in selected_processes if p})

    def apply_levels(self, levels: Mapping[str, float | None]) -> None:
        """Give each app its own level while GD Quiet is muting.

        `levels` maps an app (exe name) to None to mute it, or to a volume
        (0-100) to turn it down to. Apps not in `levels` are put back the way
        they were. An app already at or below its level is left alone, and so
        is an app you muted yourself.
        """
        wanted: dict[str, float | None] = {}
        for name, level in levels.items():
            key = str(name or "").lower().strip()
            if key and key not in EXCLUDED_PROCESSES:
                wanted[key] = None if level is None else max(0.0, min(1.0, float(level) / 100.0))

        with self._lock:
            with com_scope():
                try:
                    sessions = AudioUtilities.GetAllSessions()
                except Exception:
                    return

                if not wanted:
                    self._restore_sessions(sessions)
                    self._is_muted = bool(self._muted_sessions)
                    self._write_marker()
                    return

                first_pass = self._cycle_keys is None
                cycle = self._cycle_keys = self._cycle_keys if self._cycle_keys is not None else set()
                for session in sessions:
                    try:
                        if not session.Process:
                            continue
                        proc_name = session.Process.name().lower()
                        pid = int(session.Process.pid)
                        key = self._session_key(session, proc_name, pid)
                        vol = session.SimpleAudioVolume
                        # A session that appeared during this mute (not there when it started).
                        appeared = not first_pass and key not in cycle
                        cycle.add(key)

                        if proc_name not in wanted:
                            self._restore_session(key, vol)
                            continue
                        target_volume = wanted[proc_name]
                        if target_volume is not None:
                            # Turn down. A mute of ours from before (the level changed) comes off first.
                            if key in self._muted_sessions:
                                vol.SetMute(0, None)
                                self._muted_sessions.discard(key)
                            if int(vol.GetMute()):
                                continue  # muted by you: leave it
                            original = self._ducked_sessions.get(key)
                            current = float(vol.GetMasterVolume())
                            if original is None and (appeared or proc_name in self._pending_volumes):
                                # Started at a volume we set: Windows carried it over from the
                                # session that ended (Chrome's next video). Ours to put back after.
                                before = self._pending_volumes.get(proc_name, self._our_volumes.get(proc_name))
                                if before is not None and current < before and self._we_set(proc_name, current):
                                    original = self._ducked_sessions[key] = before
                            if original is None and current > target_volume:
                                original = self._ducked_sessions[key] = current
                            if original is not None:
                                level = min(original, target_volume)
                                self._our_volumes[proc_name] = max(original, self._our_volumes.get(proc_name, 0.0))
                                self._set_volumes.setdefault(proc_name, set()).add(round(level, 3))
                                vol.SetMasterVolume(level, None)
                                self._pending_volumes.pop(proc_name, None)
                        else:
                            if key in self._ducked_sessions:
                                original = self._ducked_sessions[key]
                                vol.SetMasterVolume(original, None)
                                self._ducked_sessions.pop(key)
                            if int(vol.GetMute()) == 0:
                                vol.SetMute(1, None)
                                self._muted_sessions.add(key)
                                self._our_apps.add(proc_name)
                            elif key not in self._muted_sessions:
                                if (appeared and proc_name in self._our_apps) or proc_name in self._pending_unmute:
                                    # Started muted during this mute, in an app GD Quiet muted
                                    # (or left muted last time): Windows carried our mute over
                                    # to it. Ours to unmute after.
                                    self._muted_sessions.add(key)
                                    self._our_apps.add(proc_name)
                                else:
                                    self._user_muted_keys.add(key)   # muted by you: leave it
                    except Exception:
                        continue
                self._is_muted = bool(self._muted_sessions)
                self._write_marker()

    def _we_set(self, name: str, volume: float) -> bool:
        """GD Quiet turned this app down to (about) this volume since it was last at its own."""
        return any(abs(volume - v) < 0.006 for v in self._set_volumes.get(name, ()))

    def _restore_session(self, key: tuple[str, int, str], volume: Any) -> None:
        if key in self._muted_sessions:
            volume.SetMute(0, None)
            self._muted_sessions.discard(key)
        if key in self._ducked_sessions:
            volume.SetMasterVolume(self._ducked_sessions[key], None)
            self._ducked_sessions.pop(key)

    def _restore_sessions(self, sessions: Iterable[Any]) -> None:
        remaining_muted = set(self._muted_sessions)
        remaining_ducked = dict(self._ducked_sessions)
        seen: set[tuple[str, int, str]] = set()
        all_identified = True
        for session in sessions:
            key: tuple[str, int, str] | None = None
            try:
                if not session.Process:
                    continue
                key = self._session_key(
                    session,
                    session.Process.name().lower(),
                    int(session.Process.pid),
                )
                seen.add(key)
                self._restore_session(key, session.SimpleAudioVolume)
                remaining_muted.discard(key)
                remaining_ducked.pop(key, None)
            except Exception:
                if key is None:
                    all_identified = False
                if key in self._muted_sessions:
                    remaining_muted.add(key)
                if key in self._ducked_sessions:
                    remaining_ducked[key] = self._ducked_sessions[key]

        # Forget sessions that no longer exist (e.g. the app was closed while muted).
        # Without this they stay tracked forever, the controller reports "muted",
        # and the apply worker keeps retrying a restore that can never succeed.
        def is_gone(key: tuple[str, int, str]) -> bool:
            if key in seen:
                return False
            if all_identified:
                return True
            try:
                return not psutil.pid_exists(key[1])
            except Exception:
                return False

        gone_apps = {k[0] for k in remaining_muted if is_gone(k)}
        for k, v in remaining_ducked.items():
            if is_gone(k):   # its next session starts turned down
                self._pending_volumes[k[0]] = max(v, self._pending_volumes.get(k[0], 0.0))
        remaining_muted = {k for k in remaining_muted if not is_gone(k)}
        remaining_ducked = {k: v for k, v in remaining_ducked.items() if not is_gone(k)}
        self._muted_sessions = remaining_muted
        self._ducked_sessions = remaining_ducked
        self._is_muted = bool(self._muted_sessions)
        if not remaining_muted and not remaining_ducked:
            # Fully restored: sessions of our apps that got our mute from Windows (never
            # seen while muting) are unmuted too, and apps with no session right now
            # wait for their next one (see retry_pending_unmute).
            ours = self._our_apps | self._pending_unmute
            live: set[str] = set()
            for session in sessions:
                try:
                    if not session.Process:
                        continue
                    name = session.Process.name().lower()
                    if name in self._pending_volumes or name in self._our_volumes:
                        self._put_back_volume(name, session.SimpleAudioVolume)
                    if name not in ours:
                        continue
                    live.add(name)
                    key = self._session_key(session, name, int(session.Process.pid))
                    if key not in self._user_muted_keys and int(session.SimpleAudioVolume.GetMute()):
                        session.SimpleAudioVolume.SetMute(0, None)
                except Exception:
                    continue
            self._pending_unmute = (self._pending_unmute | gone_apps | self._our_apps) - live
            self._our_apps = set()
            self._cycle_keys = None
            self._user_muted_keys = set()
            self._our_volumes = {}
            # (Kept only for apps still waiting for their next session.)
            self._set_volumes = {n: v for n, v in self._set_volumes.items() if n in self._pending_volumes}

    def _put_back_volume(self, name: str, volume: Any) -> bool:
        """A session that started at a volume GD Quiet set: back to the app's own."""
        before = self._pending_volumes.get(name, self._our_volumes.get(name))
        current = float(volume.GetMasterVolume())
        back = before is not None and current < before and self._we_set(name, current)
        if back:
            volume.SetMasterVolume(before, None)
        # Seen once: from now on its volume is yours to set.
        self._pending_volumes.pop(name, None)
        return back

    def retry_pending_unmute(self) -> list[str]:
        """Apps whose muted (or turned-down) session ended before GD Quiet could put it back:
        Windows gives their next session that mute or volume. Put it back once it appears.
        Call while not muting."""
        if not (self._pending_unmute or self._pending_volumes) or self._muted_sessions or self._ducked_sessions:
            return []
        fixed: list[str] = []
        with self._lock, com_scope():
            try:
                sessions = AudioUtilities.GetAllSessions()
            except Exception:
                return []
            for session in sessions:
                try:
                    if not session.Process:
                        continue
                    name = session.Process.name().lower()
                    if name in self._pending_volumes and self._put_back_volume(name, session.SimpleAudioVolume):
                        fixed.append(name)
                    if name not in self._pending_unmute:
                        continue
                    if int(session.SimpleAudioVolume.GetMute()):
                        session.SimpleAudioVolume.SetMute(0, None)
                        fixed.append(name)
                    # Seen once: from now on its mute is yours to set.
                    self._pending_unmute.discard(name)
                except Exception:
                    continue
            self._write_marker()
        return sorted(set(fixed))
