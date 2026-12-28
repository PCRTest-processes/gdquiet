"""Settings > Trigger & muting > Sounds: the player's own .wav for a new best, for muting and
for unmuting, instead of GD Quiet's chimes. The file picked is checked (Windows plays plain
WAV only) and copied into GD Quiet's folder (sounds\\<kind>.wav), so moving or deleting the
original doesn't break it. The hype song (hype.py), when a level is beaten, is kept the same way
and can be an .mp3 as well. Kept on this PC (backups and online backup leave it out).

Methods of GDQuietWebApp (web_ui.py), kept in their own file by feature."""

from __future__ import annotations

import shutil
from pathlib import Path
from typing import Any

import webview

from app_helpers import AppPart
from config import app_data_dir
from diagnostics import log
from sounds import SOUND_KINDS, play_chime, wav_problem
import hype

SOUND_FILE_TYPES = ("Sounds (*.wav)", "All files (*.*)")
HYPE_FILE_TYPES = ("Songs and sounds (*.mp3;*.wav)", "All files (*.*)")


def sound_dir() -> Path:
    return app_data_dir() / "sounds"


class SoundsMixin(AppPart):
    def _custom_sound(self, kind: str) -> Path | None:
        """The player's own sound for `kind`, if one is set and still there."""
        with self.cfg_lock:
            names = self.cfg.get("custom_sounds") if isinstance(self.cfg.get("custom_sounds"), dict) else {}
        if kind not in SOUND_KINDS or not names.get(kind):
            return None
        path = sound_dir() / f"{kind}.wav"
        return path if path.is_file() else None

    def _sounds_state(self, cfg: dict[str, Any]) -> dict[str, Any]:
        names = cfg.get("custom_sounds") if isinstance(cfg.get("custom_sounds"), dict) else {}
        return {kind: str(names.get(kind) or "") for kind in (*SOUND_KINDS, "hype")}

    # ---- the hype song ----

    def _hype_file(self) -> Path | None:
        """The player's own song, if one is set and still there."""
        with self.cfg_lock:
            names = self.cfg.get("custom_sounds") if isinstance(self.cfg.get("custom_sounds"), dict) else {}
        path = sound_dir() / f"hype{Path(str(names.get('hype') or '')).suffix.lower()}"
        return path if path.suffix in hype.FILE_TYPES and path.is_file() else None

    def _hype_play(self) -> bool:
        """A level was just beaten: its song, if that's on (True: it plays, so no chime)."""
        with self.cfg_lock:
            on, loudest = bool(self.cfg.get("hype_song", False)), float(self.cfg.get("hype_volume", 70))
        if on:
            self.hype.play(self._hype_file(), hype.loudness(self._active_difficulty(), loudest))
        return on

    def _set_hype_song(self, src: Path) -> dict[str, Any]:
        problem = hype.problem(src)
        if problem:
            return self._refused(problem)
        self.hype.let_go()   # (Windows doesn't let a file go that's still playing)
        kept = f"hype{src.suffix.lower()}"
        try:
            sound_dir().mkdir(parents=True, exist_ok=True)
            fresh = sound_dir() / f"new-{kept}"   # (the old one stays if the copy fails)
            shutil.copyfile(src, fresh)
            fresh.replace(sound_dir() / kept)
        except OSError as exc:
            self._drop_sound(f"new-{kept}")
            return self._refused(f"Couldn't keep that sound: {exc.strerror or exc}")
        self._note_sound("hype", src)
        for other in hype.FILE_TYPES:
            if other != src.suffix.lower():
                self._drop_sound(f"hype{other}")
        return self.get_state()

    @staticmethod
    def _drop_sound(name: str) -> None:
        try:
            (sound_dir() / name).unlink(missing_ok=True)
        except OSError:
            pass

    def choose_custom_sound(self, kind: Any) -> dict[str, Any]:
        if kind == "hype":
            picked = self._file_dialog(webview.OPEN_DIALOG, file_types=HYPE_FILE_TYPES)
            return self._set_hype_song(Path(picked)) if picked else self.get_state()
        if kind not in SOUND_KINDS:
            return self.get_state()
        picked = self._file_dialog(webview.OPEN_DIALOG, file_types=SOUND_FILE_TYPES)
        if not picked:
            return self.get_state()
        return self._set_custom_sound(str(kind), Path(picked))

    def _set_custom_sound(self, kind: str, src: Path) -> dict[str, Any]:
        problem = wav_problem(src)
        if problem:
            return self._refused(problem)
        try:
            sound_dir().mkdir(parents=True, exist_ok=True)
            shutil.copyfile(src, sound_dir() / f"{kind}.wav")
        except OSError as exc:
            return self._refused(f"Couldn't keep that sound: {exc.strerror or exc}")
        self._note_sound(kind, src)
        return self.get_state()

    def _note_sound(self, kind: str, src: Path) -> None:
        with self.cfg_lock:
            names = dict(self.cfg.get("custom_sounds") or {})
            names[kind] = src.stem[:80 - len(src.suffix)] + src.suffix   # (the end stays: it says what the hype song's copy is called)
            self.cfg["custom_sounds"] = names
        self._save_cfg()
        log().info("Sounds: %s now plays %s", kind, src.name)

    def clear_custom_sound(self, kind: Any) -> dict[str, Any]:
        """Back to GD Quiet's own chime."""
        if kind == "hype":
            self.hype.let_go()
        elif kind not in SOUND_KINDS:
            return self.get_state()
        with self.cfg_lock:
            names = {k: v for k, v in dict(self.cfg.get("custom_sounds") or {}).items() if k != kind}
            self.cfg["custom_sounds"] = names
        self._save_cfg()
        for suffix in hype.FILE_TYPES if kind == "hype" else (".wav",):
            self._drop_sound(f"{kind}{suffix}")
        return self.get_state()

    def test_sound(self, kind: Any) -> bool:
        if kind == "hype":   # as loud as for an extreme demon; pressed again, it stops
            if self.hype.playing:
                self.hype.stop()
                return True
            with self.cfg_lock:
                loudest = float(self.cfg.get("hype_volume", 70))
            self.hype.play(self._hype_file(), hype.loudness("extreme_demon", loudest))
            return True
        if kind not in SOUND_KINDS:
            return False
        play_chime(str(kind), self._custom_sound(str(kind)))
        return True
