"""Settings > Trigger & muting > Sounds: the player's own .wav for a new best, for muting and
for unmuting, instead of GD Quiet's chimes. The file picked is checked (Windows plays plain
WAV only) and copied into GD Quiet's folder (sounds\\<kind>.wav), so moving or deleting the
original doesn't break it. Kept on this PC (backups and online backup leave it out).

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

SOUND_FILE_TYPES = ("Sounds (*.wav)", "All files (*.*)")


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
        return {kind: str(names.get(kind) or "") for kind in SOUND_KINDS}

    def choose_custom_sound(self, kind: Any) -> dict[str, Any]:
        if kind not in SOUND_KINDS:
            return self.get_state()
        picked = self._file_dialog(webview.OPEN_DIALOG, file_types=SOUND_FILE_TYPES)
        if not picked:
            return self.get_state()
        return self._set_custom_sound(str(kind), Path(picked))

    def _set_custom_sound(self, kind: str, src: Path) -> dict[str, Any]:
        problem = wav_problem(src)
        if problem:
            self._footer_message = problem
            return self.get_state()
        try:
            sound_dir().mkdir(parents=True, exist_ok=True)
            shutil.copyfile(src, sound_dir() / f"{kind}.wav")
        except OSError as exc:
            self._footer_message = f"Couldn't keep that sound: {exc.strerror or exc}"
            return self.get_state()
        with self.cfg_lock:
            names = dict(self.cfg.get("custom_sounds") or {})
            names[kind] = src.name[:80]
            self.cfg["custom_sounds"] = names
        self._save_cfg()
        log().info("Sounds: %s now plays %s", kind, src.name)
        return self.get_state()

    def clear_custom_sound(self, kind: Any) -> dict[str, Any]:
        """Back to GD Quiet's own chime."""
        if kind not in SOUND_KINDS:
            return self.get_state()
        with self.cfg_lock:
            names = {k: v for k, v in dict(self.cfg.get("custom_sounds") or {}).items() if k != kind}
            self.cfg["custom_sounds"] = names
        self._save_cfg()
        try:
            (sound_dir() / f"{kind}.wav").unlink(missing_ok=True)
        except OSError:
            pass
        return self.get_state()

    def test_sound(self, kind: Any) -> bool:
        if kind not in SOUND_KINDS:
            return False
        play_chime(str(kind), self._custom_sound(str(kind)))
        return True
