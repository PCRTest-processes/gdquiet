"""The hype song (Settings > Trigger & muting): a sound or song of the player's own when a level is
beaten, louder the harder it is. An .mp3 or .wav, played by Windows (MCI: winsound knows neither
MP3 nor a volume) for a minute at most, with a fade at its end.

Windows only lets the thread that opened a sound play and close it: each song has its own thread.
"""

from __future__ import annotations

import os
import threading
import time
import wave
from pathlib import Path

from sounds import _write_chime

FILE_TYPES = (".mp3", ".wav")
MAX_BYTES = 20 * 1024 * 1024
LONGEST_S = 60.0
FADE_S = 1.5
ALIAS = "gdquiet_hype"

# How much of the loudness picked a level gets.
LOUDNESS = {"easy_demon": 0.5, "medium_demon": 0.6, "hard_demon": 0.75, "insane_demon": 0.9, "extreme_demon": 1.0}
NOT_A_DEMON = 0.4
UNKNOWN = 0.6         # (its difficulty couldn't be read)

# GD Quiet's own, for whoever hasn't picked one: up, and up again.
_NOTES = (523.0, 659.0, 784.0, 1047.0, 784.0, 1047.0, 1319.0)


def loudness(difficulty: str | None, loudest: float) -> int:
    """The volume (0 to 100) for a level of this difficulty (a memory_reader.DIFFICULTIES key)."""
    if not difficulty or difficulty == "unrated":
        share = UNKNOWN
    else:
        share = LOUDNESS.get(difficulty, NOT_A_DEMON)
    return round(max(0.0, min(100.0, float(loudest))) * share)


def _mci(command: str) -> tuple[int, str]:
    """(Windows' error number, its answer)."""
    import ctypes

    answer = ctypes.create_unicode_buffer(64)
    return int(ctypes.windll.winmm.mciSendStringW(command, answer, 64, None)), answer.value


def problem(path: Path) -> str:
    """Why `path` can't be the hype song, or "" if it can: Windows opens it to find out (silently)."""
    if path.suffix.lower() not in FILE_TYPES:
        return "Pick an .mp3 or .wav file."
    try:
        size = path.stat().st_size
    except OSError:
        return "That file couldn't be opened."
    if size > MAX_BYTES:
        return "That song is too big (20 MB at most)."
    name = f"{ALIAS}_check"
    if _mci(f'open "{path}" type mpegvideo alias {name}')[0]:
        return "Windows can't play that file."
    try:
        _error, length = _mci(f"status {name} length")
        return "" if length.isdigit() and int(length) > 0 else "Windows can't play that file."
    finally:
        _mci(f"close {name}")


def own_song() -> Path:
    import tempfile

    path = Path(tempfile.gettempdir()) / "gdquiet_hype.wav"
    try:
        with wave.open(str(path), "rb") as w:
            if w.getnframes() > 0:
                return path
    except (OSError, EOFError, wave.Error):
        pass
    _write_chime(path, _NOTES, amplitude=0.35, note_s=0.17)
    return path


class HypePlayer:
    """Plays one song at a time."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._stop: threading.Event | None = None   # the one that's playing
        self._count = 0
        self._threads: list[threading.Thread] = []   # (one that's fading out still has its file open)

    @property
    def playing(self) -> bool:
        with self._lock:
            return self._stop is not None

    def play(self, song: Path | None, volume: int) -> None:
        """Play it (None: GD Quiet's own) without waiting; one still playing stops."""
        self.stop()
        if os.environ.get("GDQUIET_NO_SOUNDS"):
            return   # (the tests: no sounds on the developer's PC)
        with self._lock:
            stop = self._stop = threading.Event()
            self._count += 1
            alias = f"{ALIAS}_{self._count}"
            thread = threading.Thread(target=self._run, args=(song, volume, stop, alias), daemon=True, name="GDQuiet-Hype")
            self._threads = [t for t in self._threads if t.is_alive()] + [thread]
        thread.start()

    def let_go(self) -> None:
        """Stop, and wait until no song's file is open any more (a second or two: it fades out first)."""
        self.stop()
        with self._lock:
            threads = list(self._threads)
        for thread in threads:
            if thread.is_alive():
                thread.join(FADE_S + 2.0)

    def stop(self) -> None:
        """Fade out what's playing, if anything is."""
        with self._lock:
            stop, self._stop = self._stop, None
        if stop is not None:
            stop.set()

    def _run(self, song: Path | None, volume: int, stop: threading.Event, alias: str) -> None:
        try:
            path = song if song is not None else own_song()
            if _mci(f'open "{path}" type mpegvideo alias {alias}')[0]:
                return
            try:
                _mci(f"setaudio {alias} volume to {volume * 10}")
                if _mci(f"play {alias}")[0]:
                    return
                until = time.monotonic() + LONGEST_S - FADE_S
                while time.monotonic() < until and _mci(f"status {alias} mode")[1] == "playing":
                    if stop.wait(0.1):
                        break
                steps = 15
                for i in range(steps - 1, -1, -1):
                    if _mci(f"status {alias} mode")[1] != "playing":
                        break   # (it ended by itself)
                    _mci(f"setaudio {alias} volume to {int(volume * 10 * i / steps)}")
                    time.sleep(FADE_S / steps)
            finally:
                _mci(f"close {alias}")
        except Exception:
            pass   # (a sound is never worth an error)
        finally:
            with self._lock:
                if self._stop is stop:
                    self._stop = None
