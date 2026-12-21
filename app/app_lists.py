"""Levels tab: where each level is on Pointercrate's and AREDL's demon lists (off until
turned on in Level settings). See demon_lists.py.

Methods of GDQuietWebApp (web_ui.py), kept in their own file by feature."""

from __future__ import annotations

from typing import Any

import demon_lists
from app_helpers import AppPart
from config import app_data_dir


class ListsMixin(AppPart):
    _demon_lists_obj: demon_lists.DemonLists | None = None

    def _demon_lists(self) -> demon_lists.DemonLists:
        if self._demon_lists_obj is None:
            self._demon_lists_obj = demon_lists.DemonLists(app_data_dir() / "demon_lists.json")
        return self._demon_lists_obj

    def _lists_state(self, cfg: dict[str, Any]) -> dict[str, Any]:
        on = bool(cfg.get("demon_lists_enabled", False))
        return {"enabled": on, **(self._demon_lists().state() if on else {})}
