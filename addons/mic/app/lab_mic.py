"""The Microphone add-on: mute your microphone too: while GD Quiet mutes, Windows' default microphone is
muted (so a call or a stream doesn't hear the hard part), and put back after the run
exactly as it was (left muted if you had muted it yourself)."""

from __future__ import annotations

import os
from typing import Any

from diagnostics import log
from addon_kit import Worker, cfg


def _microphone(device_id: str = "") -> Any:
    """Windows' default microphone, or the one with this ID."""
    from pycaw.pycaw import AudioUtilities

    if device_id:
        return AudioUtilities.CreateDevice(AudioUtilities.GetDeviceEnumerator().GetDevice(device_id))
    return AudioUtilities.CreateDevice(AudioUtilities.GetMicrophone())


class Mic:
    PAGE_METHODS = ("state", "mic_test")

    def __init__(self, app: Any, worker: Worker) -> None:
        self.app = app
        self.worker = worker
        self.muted_by_us = False
        self._device = ""         # which microphone GD Quiet muted (that one is unmuted after)
        self.want = False          # what it should be now (decided here, done by the worker)
        self.message = ""

    def on_mute(self, muted: bool) -> None:
        # Decided straight away, done on the worker in order: an unmute that comes while the
        # mute is still waiting there undoes it (it used to be lost, leaving the mic muted).
        want = bool(muted) and bool(cfg(self.app, "lab_mic_on")["lab_mic_on"])
        if want == self.want:
            return
        self.want = want
        self.worker.put(self._apply)

    def tick(self) -> None:
        """While muted, the default microphone can change (a headset plugged in): the new one is
        muted and the old one put back. And an unmute that Windows refused is tried again."""
        if self.want and not cfg(self.app, "lab_mic_on")["lab_mic_on"]:
            self.on_mute(False)
        elif self.muted_by_us or self.want:
            self.worker.put(self._follow)

    def _follow(self) -> None:
        if self.want and self.muted_by_us and self._device and self._default_id() not in ("", self._device):
            self._set(False)
        self._apply()

    @staticmethod
    def _default_id() -> str:
        if os.environ.get("GDQUIET_NO_SOUNDS"):
            return ""
        from audio_common import com_scope

        try:
            with com_scope():
                return str(_microphone().id)
        except Exception:
            return ""   # (none right now)

    def _apply(self) -> None:
        if self.want and not self.muted_by_us:
            self._set(True)
        elif not self.want and self.muted_by_us:
            self._set(False)

    def state(self) -> dict[str, Any]:
        return {"message": self.message}

    def mic_test(self) -> dict[str, Any]:
        """Is there a microphone GD Quiet can mute?"""
        try:
            from audio_common import com_scope

            with com_scope():
                mic = _microphone()
                name = str(getattr(mic, "FriendlyName", "") or "your microphone")
                muted = bool(mic.EndpointVolume.GetMute())
            self.message = f"Found {name} ({'muted' if muted else 'not muted'} now)."
        except Exception as exc:
            self.message = f"No microphone GD Quiet can mute: {exc}"
        return {"message": self.message}

    def _set(self, mute: bool) -> None:
        if os.environ.get("GDQUIET_NO_SOUNDS"):   # (the tests: never the real microphone)
            self.muted_by_us = mute
            return
        from audio_common import com_scope

        try:
            with com_scope():
                mic = _microphone("" if mute else self._device)
                vol = mic.EndpointVolume
                if mute:
                    if int(vol.GetMute()):
                        return   # (you muted it yourself: left alone, and left muted after)
                    vol.SetMute(1, None)
                    self._device = str(getattr(mic, "id", "") or "")
                    self.muted_by_us = True
                else:
                    vol.SetMute(0, None)
                    self.muted_by_us = False
                    self._device = ""
                self.message = ""
        except Exception as exc:
            self.message = f"Couldn't change the microphone: {exc}"
            log().info("Microphone: %s", exc)

    def close(self) -> None:
        self.want = False
        if self.muted_by_us:
            self._set(False)   # (never left muted when GD Quiet closes)


DEFAULTS: dict[str, Any] = {"lab_mic_on": False}
PROFILE_KEYS = ("lab_mic_on",)


def make(app: Any) -> Mic:
    return Mic(app, Worker("GDQuiet-Mic"))
