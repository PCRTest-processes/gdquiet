"""GD Quiet: the Developer tab (Staff > Developer), for the Developer role in the GD Quiet Discord and
the creator's account (app_staff.py): there's no setting for it on this PC.

Read-only views for finding problems: GD Quiet's recent log and its settings file with
sign-ins, keys and passwords left out. Nothing here changes how muting works.
"""

from __future__ import annotations

import json
import os
from typing import Any

from app_helpers import AppPart
from config import app_data_dir
from diagnostics import log, recent_lines

LOG_LINES = 250
# Settings that are (or unlock) a sign-in, key or password: never shown, even here.
_SECRET_KEYS = ("deck_token", "remote_token", "stats_install_id", "heart_online_id")


def _is_secret(key: str) -> bool:
    return key.endswith("_enc") or key in _SECRET_KEYS


def dev_settings_text(cfg: dict[str, Any]) -> str:
    """The settings file as GD Quiet holds it, secrets shown as "(hidden)"."""
    shown = {k: ("(hidden)" if _is_secret(k) and v else v) for k, v in sorted(cfg.items())}
    return json.dumps(shown, indent=2, ensure_ascii=False, default=str)


def dev_inspect_on(cfg: dict[str, Any], account: str) -> bool:
    """Right-click > Inspect on the page, read as GD Quiet opens (before the Discord roles can be
    asked): only for the account the Developer role was last seen on, signed in on this PC."""
    return bool(account) and str(cfg.get("dev_role_for") or "") == account and bool(cfg.get("dev_inspect"))


class DevMixin(AppPart):
    _dev_inspect_at_start = False   # what this GD Quiet opened with (Inspect is read at start)

    def get_dev_info(self) -> dict[str, Any]:
        if not self._staff_access()["developer"]:
            return {"ok": False, "log": [], "settings": ""}
        with self.cfg_lock:
            cfg_copy = dict(self.cfg)
        return {"ok": True, "log": recent_lines(LOG_LINES), "settings": dev_settings_text(cfg_copy),
                "inspect_now": self._dev_inspect_at_start}

    def open_log_file(self) -> dict[str, Any]:
        path = app_data_dir() / "gdquiet.log"
        if not path.is_file():
            return {"ok": False, "message": "No log file yet."}
        try:
            os.startfile(str(path))  # type: ignore[attr-defined]
        except Exception as exc:
            log().warning("Couldn't open the log file: %s", exc)
            return {"ok": False, "message": "Couldn't open the log file."}
        return {"ok": True, "message": ""}
