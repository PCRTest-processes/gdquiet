"""Settings > Where GD Quiet reads from > Best % and attempts: where the numbers on the Levels
tab come from. "memory" (Geometry Dash's own, read from game memory as you play), "save_file"
(Geometry Dash's own, read from its save file: gd_save.py) or "screen" (counted by GD Quiet
from the % it reads).

Game memory and the save file both fill in Geometry Dash's numbers on each saved level
(gd_best, gd_attempts, gd_practice_best), so everything that shows them (the Levels tab, the
overlay, rules, the Tracker) works the same with either. Only the one picked writes them.
Like game memory, the save file only raises them: a lower number is never written over a
higher one (level sync keeps the higher one too).

Coins (Settings > Where GD Quiet reads from > Coins) are only in the save file, so it's read
for them wherever the rest comes from. They're kept in memory, never on the saved levels:
what's on those is synced online, and coins stay on this PC. With GD Quiet Watcher on, the ones you
have are also kept in coins.json, to say which are new the next time GD Quiet opens (the Watcher
itself never reads a file of Geometry Dash's: its terms say so).

Methods of GDQuietWebApp (web_ui.py), kept in their own file by feature."""

from __future__ import annotations

import json
import threading
import time
from typing import Any

import gd_save
from app_helpers import AppPart
from config import app_data_dir
from diagnostics import log
from profiles import clean_level_id, new_auto_added_profile

STATS_SOURCES = ("memory", "save_file", "screen")
COINS_FILE = "coins.json"     # {"have": {level ID: how many}, "last": {"when": [from, to], "new": {level ID: how many}}}


def level_id_of(key: str, profile: dict[str, Any]) -> int | None:
    lid = clean_level_id(profile.get("level_id")) or (clean_level_id(key[3:]) if key.startswith("id:") else None)
    return int(lid) if lid else None


class SaveFileMixin(AppPart):
    SAVE_FILE_CHECK_S = 20.0      # how often the save file's time is looked at (reading it only when it changed)

    _savefile_lock = threading.Lock()
    _savefile_busy = False
    _savefile_mtime = 0.0
    _savefile_levels: dict[int, gd_save.SavedLevel] = {}
    _savefile_status: dict[str, Any] = {"ok": None, "message": "", "at": 0.0, "levels": 0, "matched": 0}

    _coins: dict[str, list[Any]] = {}   # level ID -> [coins you have, coins it has, "gold" / "silver" / "bronze"]
    _coins_total: dict[str, int] | None = None   # {"gold", "silver", "bronze"}: how many you have in all (None: not read)
    _coins_rev = 0                      # goes up when they change (the page's level rows are kept until then)

    _coins_tried = False                # the save file has been read, or couldn't be, since GD Quiet opened
    _coins_new: dict[str, int] | None = None     # level ID -> coins got since GD Quiet last read it (None: not looked at yet)
    _coins_last: dict[str, Any] | None = None    # the new ones that go with what the Watcher noted last time

    def _coins_wanted(self) -> bool:
        return bool(self.cfg.get("read_coins", True))

    def _set_coins(self, levels: dict[int, gd_save.SavedLevel]) -> None:
        coins: dict[str, list[Any]] = {
            str(lid): [lv.coins_got, lv.coins, lv.coin_kind] for lid, lv in levels.items() if lv.coins
        } if self._coins_wanted() else {}
        self._coins_total = dict(levels.coins) if self._coins_wanted() and isinstance(levels, gd_save.SavedLevels) else None
        if coins != self._coins:
            self._coins = coins
            self._coins_rev += 1

    def coins_of(self, level_id: Any) -> list[Any] | None:
        """[coins you have, coins it has, kind] of a level; None if it has none (or they aren't read)."""
        return self._coins.get(str(level_id or ""))

    # ---- new ones since last time (for "While GD Quiet was closed") ----

    def _coins_followed(self) -> bool:
        with self.cfg_lock:
            return self._coins_wanted() and self._background_on() and bool(self.cfg.get("background_coins", True))

    @staticmethod
    def _coin_counts(value: Any) -> dict[str, int]:
        return {k: v for k, v in value.items() if type(v) is int and 0 < v < 10} if isinstance(value, dict) else {}

    def _coins_kept(self) -> dict[str, Any] | None:
        try:
            data = json.loads((app_data_dir() / COINS_FILE).read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return None
        return data if isinstance(data, dict) and isinstance(data.get("have"), dict) else None

    def _coins_note(self) -> None:
        """The save file was just read: which coins are new since GD Quiet was last open (the first time),
        and the ones you have kept for next time. With any of it switched off, nothing is kept."""
        path = app_data_dir() / COINS_FILE
        if not self._coins_followed():
            self._coins_new, self._coins_last = {}, None
            try:
                path.unlink(missing_ok=True)
            except OSError:
                pass
            return
        kept = self._coins_kept()
        have = {lid: c[0] for lid, c in self._coins.items() if c[0]}
        if self._coins_new is None:
            had = self._coin_counts(kept["have"]) if kept else have   # (never kept before: none of them is news)
            self._coins_new = {lid: n - had.get(lid, 0) for lid, n in have.items() if n > had.get(lid, 0)}
        self._coins_keep({**(kept or {}), "have": have}, kept)

    def _coins_keep(self, data: dict[str, Any], kept: dict[str, Any] | None) -> None:
        if data == kept:
            return
        path = app_data_dir() / COINS_FILE
        try:
            fresh = path.with_name(f"{path.name}.{threading.get_ident()}.tmp")
            fresh.write_text(json.dumps(data, separators=(",", ":")), encoding="utf-8")
            fresh.replace(path)
        except OSError as exc:
            log().warning("Couldn't keep which coins you have: %s", exc)

    def _coins_go_with(self, summary: dict[str, Any]) -> None:
        """What the Watcher noted was just added: the new coins belong to that, until there's something newer."""
        new, self._coins_new = self._coins_new or {}, {}
        self._coins_last = {"when": [summary["from"], summary["to"]], "new": new}
        kept = self._coins_kept()
        if kept is not None:
            self._coins_keep({**kept, "last": self._coins_last}, kept)

    def _new_coins(self, summary: dict[str, Any]) -> dict[str, int]:
        """Level ID -> how many of its coins are new, for what the Watcher noted then."""
        if self._coins_last is None:
            last = (self._coins_kept() or {}).get("last") if self._coins_followed() else None
            self._coins_last = last if isinstance(last, dict) else {}
        return self._coin_counts(self._coins_last.get("new")) if self._coins_last.get("when") == [summary.get("from"), summary.get("to")] else {}

    def _coins_changed(self) -> None:
        """Settings > Coins was switched: read them right away, or forget them."""
        if self._coins_wanted():
            self._savefile_mtime = 0.0
            threading.Thread(target=self._read_save_file, daemon=True, name="GDQuiet-SaveFile").start()
        else:
            self._set_coins({})
            self._coins_note()   # (switched off: what was kept of them goes too)

    def _stats_source(self, cfg: dict[str, Any] | None = None) -> str:
        cfg = self.cfg if cfg is None else cfg
        source = cfg.get("level_stats_source")
        return source if source in STATS_SOURCES else ("memory" if cfg.get("memory_read_stats", True) else "screen")

    def _savefile_loop(self) -> None:
        """While the save file is picked, or coins are read: read it whenever Geometry Dash has saved it."""
        while not self._closing:
            for _ in range(int(self.SAVE_FILE_CHECK_S)):
                if self._closing:
                    return
                time.sleep(1.0)
            with self.cfg_lock:
                wanted = self._stats_source() == "save_file" or self._coins_wanted()
            if not wanted:
                continue
            try:
                mtime = gd_save.save_path().stat().st_mtime
            except OSError:
                continue
            if mtime != self._savefile_mtime:
                self._read_save_file()

    def _read_save_file(self) -> bool:
        """Read the save file and put Geometry Dash's numbers on the saved levels. True if read."""
        with self._savefile_lock:
            if self._savefile_busy:
                return False
            self._savefile_busy = True
        try:
            try:
                mtime = gd_save.save_path().stat().st_mtime
                levels = gd_save.read_levels()
            except gd_save.SaveFileError as exc:
                self._savefile_status = {**self._savefile_status, "ok": False, "message": str(exc), "at": time.time()}
                return False
            except Exception as exc:   # never let a bad file stop GD Quiet
                log().warning("Couldn't read Geometry Dash's save file: %s", exc)
                self._savefile_status = {**self._savefile_status, "ok": False, "at": time.time(),
                                         "message": "Geometry Dash's save file couldn't be read."}
                return False
            self._savefile_mtime = mtime
            self._savefile_levels = levels
            self._set_coins(levels)
            self._coins_note()
            matched, changed = self._apply_save_file_stats(levels)
            self._savefile_status = {
                "ok": True, "at": time.time(), "levels": len(levels), "matched": matched,
                "message": "",
            }
            if changed:
                log().info("Save file: Geometry Dash's numbers updated on %d levels", changed)
            return True
        finally:
            self._coins_tried = True
            with self._savefile_lock:
                self._savefile_busy = False

    def _apply_save_file_stats(self, levels: dict[int, gd_save.SavedLevel]) -> tuple[int, int]:
        """Put the save file's numbers on the saved levels (only higher ones). Returns
        (levels found in the save, levels changed)."""
        matched = changed = 0
        with self.cfg_lock:
            if self._stats_source() != "save_file":
                return 0, 0   # (switched away while it was being read)
            ratings = bool(self.cfg.get("memory_read_difficulty", True))   # (Stars and difficulty: Off)
            profiles = dict(self.cfg.get("level_profiles") or {})
            for key, profile in list(profiles.items()):
                if not isinstance(profile, dict):
                    continue
                lid = level_id_of(key, profile)
                saved = levels.get(lid) if lid else None
                if saved is None:
                    continue
                matched += 1
                values: dict[str, Any] = {"gd_attempts": saved.attempts, "gd_best": saved.best,
                                          "gd_practice_best": saved.practice_best}
                values = {k: v for k, v in values.items()
                          if not isinstance(profile.get(k), (int, float)) or isinstance(profile.get(k), bool) or v > profile[k]}
                if ratings and saved.stars is not None and profile.get("stars") is None:
                    values["stars"] = saved.stars
                if ratings and saved.difficulty and not profile.get("difficulty"):
                    values["difficulty"] = saved.difficulty
                if values:
                    profiles[key] = {**profile, **values}
                    changed += 1
            if changed:
                self.cfg["level_profiles"] = profiles
        if changed:
            self._save_cfg()
        return matched, changed

    def _save_file_state(self, cfg: dict[str, Any]) -> dict[str, Any]:
        status = dict(self._savefile_status)
        profiles = cfg.get("level_profiles") or {}
        known = {level_id_of(k, p) for k, p in profiles.items() if isinstance(p, dict)}
        return {
            "source": self._stats_source(cfg),
            "busy": self._savefile_busy,
            "ok": status.get("ok"),
            "message": status.get("message") or "",
            "levels": status.get("levels") or 0,
            "matched": status.get("matched") or 0,
            "at": status.get("at") or 0.0,
            # Played levels (with a name) that aren't on the Levels tab: "Add my levels from it".
            "can_add": sum(1 for lid, lv in self._savefile_levels.items() if lv.attempts > 0 and lv.name and lid not in known),
        }

    def _stats_source_changed(self, source: str) -> None:
        """Settings > Best % and attempts was changed: the save file is read right away."""
        if source == "save_file":
            self._savefile_mtime = 0.0
            threading.Thread(target=self._read_save_file, daemon=True, name="GDQuiet-SaveFile").start()

    def read_save_file_now(self) -> dict[str, Any]:
        with self.cfg_lock:
            wanted = self._stats_source() == "save_file"
        if wanted:
            self._read_save_file()
        return self.get_state()

    def add_levels_from_save_file(self) -> dict[str, Any]:
        """Add every level you've played (in the save file) that isn't on the Levels tab yet,
        like levels added as you play them: switched off, with no % until you set one."""
        with self.cfg_lock:
            wanted = self._stats_source() == "save_file"
        if not wanted:
            return self.get_state()
        if not self._savefile_levels and not self._read_save_file():
            return self.get_state()
        levels = dict(self._savefile_levels)
        added: list[str] = []
        with self.cfg_lock:
            ratings = bool(self.cfg.get("memory_read_difficulty", True))   # (Stars and difficulty: Off)
            profiles = dict(self.cfg.get("level_profiles") or {})
            known = {level_id_of(k, p) for k, p in profiles.items() if isinstance(p, dict)}
            for lid, saved in sorted(levels.items()):
                if saved.attempts <= 0 or lid in known or not saved.name:
                    continue
                key = f"id:{lid}"
                profile = new_auto_added_profile(saved.name, lid)
                profile.update({"gd_attempts": saved.attempts, "gd_best": saved.best,
                                "gd_practice_best": saved.practice_best})
                if ratings and saved.stars is not None:
                    profile["stars"] = saved.stars
                if ratings and saved.difficulty:
                    profile["difficulty"] = saved.difficulty
                profiles[key] = profile
                added.append(key)
            if added:
                self.cfg["level_profiles"] = profiles
        if not added:
            self._footer_message = "Every level you've played is on the Levels tab already."
            return self.get_state()
        self._save_cfg()
        log().info("Save file: added %d levels to the Levels tab", len(added))

        def put_back() -> bool:
            current = dict(self.cfg.get("level_profiles") or {})
            gone = [k for k in added if k in current]
            for k in gone:
                current.pop(k, None)
            self.cfg["level_profiles"] = current
            return bool(gone)

        self._remember_undo(f"added {len(added)} levels from the save file", put_back)
        self._footer_message = f"Added {len(added)} levels from Geometry Dash's save file (switched off, with no % yet)."
        return self.get_state()
