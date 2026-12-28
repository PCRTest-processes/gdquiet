"""GD Replay: your year in Geometry Dash (the Replay tab, December to the first week of January).

Methods of GDQuietWebApp (web_ui.py), kept in their own file by feature. The numbers are worked out
in replay.py from what GD Quiet keeps on this PC; nothing is sent anywhere. "Save as a picture" at its end
(drawn by app-replay.js) saves one where the player picks."""

from __future__ import annotations

import base64
import datetime as _dt
import time
from pathlib import Path
from typing import Any

import webview

import goals as goals_mod
import replay
from app_helpers import AppPart
from diagnostics import log
from profiles import NOT_GROUPED, startpos_base, startpos_parents


class ReplayMixin(AppPart):
    """GD Replay. Part of GDQuietWebApp (web_ui.py)."""

    REPLAY_CACHE_S = 60.0
    _replay_cache: tuple[float, int, dict[str, Any]] | None = None

    def _replay_year(self) -> int | None:
        return replay.replay_year(_dt.date.today())

    PICTURE_MAX = 24 * 1024 * 1024
    _PNG = "data:image/png;base64,"

    def save_replay_picture(self, picture: Any = "") -> dict[str, Any]:
        """The page's picture of the year, saved where the player says: {ok, name} or {cancelled}."""
        if not isinstance(picture, str) or not picture.startswith(self._PNG) or len(picture) > self.PICTURE_MAX:
            return {"ok": False}
        try:
            png = base64.b64decode(picture[len(self._PNG):], validate=True)
        except ValueError:
            return {"ok": False}
        if not png.startswith(b"\x89PNG\r\n\x1a\n"):
            return {"ok": False}
        year = self._replay_year() or _dt.date.today().year
        dest = self._file_dialog(webview.SAVE_DIALOG, file_types=("PNG picture (*.png)",), save_filename=f"GD Replay {year}.png")
        if not dest:
            return {"ok": False, "cancelled": True}
        path = Path(dest)
        if path.suffix.lower() != ".png":
            path = path.with_name(path.name + ".png")
        try:
            path.write_bytes(png)
        except OSError as exc:
            log().warning("Couldn't save the Replay's picture: %s", exc)
            return {"ok": False}
        return {"ok": True, "name": path.name}

    def get_replay(self) -> dict[str, Any]:
        """The Replay: {available, year, stats} (stats only in its weeks)."""
        year = self._replay_year()
        if year is None:
            return {"available": False}
        cached = self._replay_cache
        if cached and cached[1] == year and time.monotonic() - cached[0] < self.REPLAY_CACHE_S:
            return cached[2]
        with self.cfg_lock:
            profiles = {k: dict(p) for k, p in (self.cfg.get("level_profiles") or {}).items() if isinstance(p, dict)}
            goal_list = [dict(g) for g in (self.cfg.get("goals") or []) if isinstance(g, dict)]
            heart_ok = bool(self.cfg.get("heart_rate_accepted", False))
            use_game = bool(self.cfg.get("memory_read_stats", True))   # (Settings > Best % and attempts, as the Levels tab)
        for g in goal_list:
            try:
                g["text"] = goals_mod.describe(g)
            except Exception:
                g["text"] = ""
        # The heart rate only with its terms accepted (like everywhere else it's read), and only if
        # there's a store already (reading it mustn't make one for someone who never used it).
        heart: dict[str, Any] = {}
        if heart_ok and self.heart_store.exists():
            try:
                t0 = time.mktime((year, 1, 1, 0, 0, 0, 0, 0, -1))
                heart = self.heart_store.replay_summary(t0, time.mktime((year + 1, 1, 1, 0, 0, 0, 0, 0, -1)))
            except Exception as exc:
                log().info("Replay: no heart rate: %s", exc)
        # Start position copies ("Bloodbath Startpos"): their runs count for their level.
        startpos: dict[str, str] = {}
        try:
            parents = startpos_parents(profiles)
            for key, p in profiles.items():
                if key in parents or (startpos_base(str(p.get("name") or "")) and p.get("startpos_parent") != NOT_GROUPED):
                    startpos[key] = parents.get(key) or ""
        except Exception as exc:
            log().info("Replay: start position copies not found: %s", exc)
        try:
            stats = replay.build_replay(year, self.run_stats.export(), profiles, goal_list, heart, startpos, use_game,
                                        self.play_time.spans(*replay.year_bounds(year)))
        except Exception as exc:
            log().exception("Replay: couldn't work out the year: %s", exc)
            stats = {"year": year, "empty": True}
        out = {"available": True, "year": year, "stats": stats}
        self._replay_cache = (time.monotonic(), year, out)
        return out
