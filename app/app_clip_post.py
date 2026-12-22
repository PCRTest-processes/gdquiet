"""OBS tab > Auto-clips > Post clips in Discord (off until turned on): each clip GD Quiet
saves is posted, as a video, to the Discord channel of the webhook link saved on the Rules
tab (the one rules post with). Nothing else is sent, and posts can't ping anyone.

Discord only takes files up to CLIP_POST_MAX_BYTES from a webhook (on a server without
boosts): a bigger clip is posted as a line saying so, and stays on this PC as always. The
untouched replay or recording (raw footage for list submissions) is never posted.

Methods of GDQuietWebApp (web_ui.py), kept in their own file by feature."""

from __future__ import annotations

import json
import secrets
import threading
import time
import urllib.error
import urllib.request
from pathlib import Path
from typing import Any

from app_helpers import AppPart
from diagnostics import log

CLIP_POST_MAX_BYTES = 10 * 1024 * 1024
CLIP_POST_TIMEOUT_S = 120.0
CLIP_TYPES = {".mp4": "video/mp4", ".mkv": "video/x-matroska", ".mov": "video/quicktime", ".flv": "video/x-flv",
              ".webm": "video/webm", ".ts": "video/mp2t", ".m4v": "video/mp4"}


def multipart(payload: dict[str, Any], file_name: str, data: bytes, content_type: str) -> tuple[bytes, str]:
    """A Discord webhook body with a message and one file: (body, its Content-Type)."""
    boundary = "GDQuiet" + secrets.token_hex(12)
    safe_name = "".join(ch for ch in file_name if ch not in '"\r\n\\') or "clip.mp4"
    parts = [
        f'--{boundary}\r\nContent-Disposition: form-data; name="payload_json"\r\n'
        f"Content-Type: application/json\r\n\r\n{json.dumps(payload)}\r\n".encode("utf-8"),
        f'--{boundary}\r\nContent-Disposition: form-data; name="files[0]"; filename="{safe_name}"\r\n'
        f"Content-Type: {content_type}\r\n\r\n".encode("utf-8"),
        data,
        f"\r\n--{boundary}--\r\n".encode("utf-8"),
    ]
    return b"".join(parts), f"multipart/form-data; boundary={boundary}"


class ClipPostMixin(AppPart):
    _clip_post_lock = threading.Lock()
    _clip_post_status: dict[str, Any] = {"ok": None, "message": "", "at": 0.0}

    def _clip_saved(self, path: Path, reason: str) -> None:
        """The clipper finished a clip (its own thread): post it if that's turned on."""
        self._addons_event("clip_saved", {"path": str(path), "reason": reason, "level": self._active_level_name})
        with self.cfg_lock:
            wanted = bool(self.cfg.get("obs_clip_discord", False)) and bool(self.cfg.get("obs_clip_enabled", False))
        if wanted and not self._closing:
            threading.Thread(target=self._post_clip, args=(path, reason), daemon=True, name="GDQuiet-ClipPost").start()

    def _post_clip(self, path: Path, reason: str) -> str:
        with self._clip_post_lock:   # one at a time: a quick new best and completion post in order
            result = self._post_clip_now(path, reason)
        ok = result.startswith("Posted")
        self._clip_post_status = {"ok": ok, "message": result, "at": time.time()}
        log().info("Clips to Discord: %s", result)
        return result

    def _post_clip_now(self, path: Path, reason: str) -> str:
        url = self._secret("rules_webhook_enc")
        if not url:
            return "Not posted: save a Discord webhook link on the Rules tab first."
        try:
            size = path.stat().st_size
        except OSError:
            return f"Not posted: the clip {path.name} wasn't found."
        message = {"content": reason[:1900], "username": "GD Quiet", "allowed_mentions": {"parse": []}}
        if size > CLIP_POST_MAX_BYTES:
            mb = size / (1024 * 1024)
            message["content"] = (f"{reason[:1500]} (the clip is {mb:.0f} MB, more than Discord takes from a webhook, "
                                  f"{CLIP_POST_MAX_BYTES // (1024 * 1024)} MB; it's saved on the PC it was played on)")
            body, ctype = json.dumps(message).encode("utf-8"), "application/json"
            posted = f"Posted a note for {path.name}: at {mb:.0f} MB it's too big for Discord."
        else:
            data = b""
            for _ in range(10):   # (OBS or the cut may still hold the file for a moment)
                try:
                    data = path.read_bytes()
                    break
                except OSError:
                    time.sleep(0.5)
            else:
                return f"Not posted: couldn't open {path.name}."
            body, ctype = multipart(message, path.name, data, CLIP_TYPES.get(path.suffix.lower(), "application/octet-stream"))
            posted = f"Posted {path.name} in Discord."
        request = urllib.request.Request(url, data=body, method="POST", headers={
            "Content-Type": ctype, "User-Agent": "GDQuiet (clips)"})
        try:
            with urllib.request.urlopen(request, timeout=CLIP_POST_TIMEOUT_S) as response:
                response.read(1024)
            return posted
        except urllib.error.HTTPError as exc:
            if exc.code in (401, 403, 404):
                return "Not posted: the webhook link doesn't work any more (deleted?). Save a new one on the Rules tab."
            if exc.code == 413:
                return f"Not posted: Discord said {path.name} is too big for this channel."
            if exc.code == 429:
                return "Not posted: Discord asked to slow down. The next clip tries again."
            return f"Not posted: Discord answered HTTP {exc.code}."
        except Exception:
            return "Not posted: couldn't reach Discord."

    def _clip_post_state(self, cfg: dict[str, Any]) -> dict[str, Any]:
        status = dict(self._clip_post_status)
        return {
            "enabled": bool(cfg.get("obs_clip_discord", False)),
            "webhook_set": bool(cfg.get("rules_webhook_enc")),   # (saved: whether it still works shows when posting)
            "ok": status.get("ok"),
            "message": status.get("message") or "",
            "at": status.get("at") or 0.0,
        }
