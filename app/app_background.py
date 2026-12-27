"""GD Quiet Watcher (Settings, opt-in): GD Quiet's side of it.

The program itself (background.py, GDQuietWatcher.exe) keeps track of what you play while GD
Quiet is closed and writes it to one file. Here: the agreement to its terms, starting and
stopping it, its entry in Windows' startup list, and adding what it wrote to your levels, runs,
deaths, goals and play time when GD Quiet opens.
"""

from __future__ import annotations

import os
import subprocess
import threading
import time
from pathlib import Path
from typing import Any

import autostart
import background
import play_time
from app_helpers import AppPart, _memory_level_on
from diagnostics import log
from profiles import new_auto_added_profile
from run_tracker import ADDED_KEPT, COMPLETE
from updater import APP_VERSION, current_executable_path, is_packaged_executable

EXE_NAME = "GDQuietWatcher.exe"
STAND_BY_WAIT_S = 2.5     # how long it gets to notice GD Quiet is open and write its last lines
SHOWN_LEVELS = 5


def _whole(value: Any) -> int:
    return int(value) if isinstance(value, (int, float)) and not isinstance(value, bool) else 0


class BackgroundMixin(AppPart):
    """GD Quiet Watcher. Part of GDQuietWebApp (web_ui.py)."""

    _background_note = ""                 # a problem with it, for the Settings page
    _background_view: tuple[float, Any] = (float("-inf"), None)
    _background_updating = False          # closing for an update: it has to be closed, and stay closed
    _background_adding = threading.RLock()   # (at start and when it's turned off: never both at once, it'd be added twice)

    def _background_on(self) -> bool:
        with self.cfg_lock:
            return background.allowed(self.cfg)

    @staticmethod
    def _background_exe() -> Path | None:
        """The program, next to the installed app (None when GD Quiet runs from its code)."""
        if not is_packaged_executable():
            return None
        exe = current_executable_path().parent / EXE_NAME
        return exe if exe.is_file() else None

    # ---- starting and stopping it ----

    def _background_begin(self) -> None:
        """As GD Quiet opens: add what it kept track of, and make sure it's running (stood by
        while GD Quiet is open). On a thread of its own: nothing waits for it. Also when it isn't
        on any more (its terms changed): what it noted is still added, and it's gone from
        Windows' startup list."""
        if self._background_on() or background.something_waiting() or autostart.current_command(autostart.BACKGROUND_NAME) is not None:
            threading.Thread(target=self._background_opened, daemon=True, name="GDQuiet-Background").start()

    def _background_opened(self) -> None:
        try:
            end = time.monotonic() + STAND_BY_WAIT_S
            while background.running() and background.read_status().get("state") != "standby" and time.monotonic() < end:
                time.sleep(0.1)
            self._background_take_in()
        except Exception:
            log().exception("GD Quiet Watcher: couldn't add what it kept track of")
        self._background_follow_settings()

    def _background_follow_settings(self) -> None:
        """Running and in Windows' startup list if it's on, neither if it isn't."""
        if self._background_on():
            self._background_ensure()
        else:
            self._background_stop()
        self._background_forget_view()

    def _background_ensure(self) -> None:
        """Running, and the same version as this GD Quiet (an update pack changes both)."""
        exe = self._background_exe()
        if exe is None or self._background_updating or not self._background_on():
            return
        try:
            if background.running():
                if background.read_status().get("version") == APP_VERSION:
                    self._background_startup_entry(exe)
                    return
                background.ask_to_close()
            env = {k: v for k, v in os.environ.items() if not k.startswith(("_PYI", "_MEI", "GDQUIET_LAUNCHER", "GDQUIET_OPENING"))}
            # On its own from here on: it goes on after GD Quiet closes.
            subprocess.Popen([str(exe)], cwd=str(background.data_folder()), env=env, close_fds=True, stdin=subprocess.DEVNULL,
                             stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                             creationflags=getattr(subprocess, "DETACHED_PROCESS", 0) | getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0))
            self._background_note = ""
            log().info("GD Quiet Watcher started")
        except OSError as exc:
            self._background_note = "Windows didn't let GD Quiet Watcher start."
            log().warning("GD Quiet Watcher couldn't start: %s", exc)
        self._background_startup_entry(exe)

    def _background_at_close(self) -> None:
        """GD Quiet is closing: it takes over from here (ended by hand meanwhile, it's started
        again). For an update it closes too: it runs from the folder that's being replaced, and a
        launcher from before version 11 doesn't ask it to."""
        if not self._background_updating:
            self._background_ensure()
        elif background.running() and not background.ask_to_close():
            log().warning("GD Quiet Watcher didn't close for the update")

    def _background_startup_entry(self, exe: Path | None) -> None:
        """Its entry in Windows' startup list, while it's on and "Start it with Windows" is."""
        with self.cfg_lock:
            wanted = background.allowed(self.cfg) and bool(self.cfg.get("background_autostart", True))
        name = autostart.BACKGROUND_NAME
        have = autostart.current_command(name)
        if wanted and exe is not None:
            if have != autostart.command_for(exe, name) and not autostart.set_autostart(True, exe, name):
                self._background_note = "Windows didn't allow adding it to the startup list."
        elif not wanted and have is not None:
            autostart.set_autostart(False, None, name)

    def _background_stop(self) -> None:
        if not background.ask_to_close():
            log().warning("GD Quiet Watcher didn't close when asked")
        self._background_startup_entry(None)

    # ---- the agreement ----

    def accept_background(self, terms: Any = None) -> dict[str, Any]:
        """The player read the terms and agreed to them: turn it on. Only here, and only for the
        terms as they are now (`terms`: the version the page showed)."""
        if terms != background.TERMS_VERSION or isinstance(terms, bool):
            return self._refused("The terms have changed since. Read them again to turn this on.")
        if self._background_exe() is None:
            return self._refused("GD Quiet Watcher only works in the installed GD Quiet.")
        with self.cfg_lock:
            self.cfg.update(background_on=True, background_terms=background.TERMS_VERSION, background_agreed_at=int(time.time()))
        self._save_cfg()
        log().info("GD Quiet Watcher: terms %s agreed to, turned on", background.TERMS_VERSION)
        self._footer_message = "GD Quiet Watcher is on. It starts keeping track when you close GD Quiet."
        self._background_forget_view()
        self._background_ensure()   # (after the settings are saved: it reads them itself)
        return self.get_state()

    def turn_off_background(self) -> dict[str, Any]:
        """Turn it off: it closes, leaves Windows' startup list, and the agreement is withdrawn."""
        with self.cfg_lock:
            self.cfg.update(background_on=False, background_terms=0, background_agreed_at=0)
        self._save_cfg()
        self._background_stop()   # (first of all: nothing below can leave it running)
        try:
            self._background_take_in()
            background.forget()
        except Exception:   # (what it noted stays, and is added the next time GD Quiet opens)
            log().exception("GD Quiet Watcher: couldn't add what it kept track of as it was turned off")
        self._background_note = ""
        self._background_forget_view()
        log().info("GD Quiet Watcher turned off")
        self._footer_message = "GD Quiet Watcher is off. It won't run until you turn it on again."
        return self.get_state()

    def set_background_autostart(self, on: Any) -> dict[str, Any]:
        with self.cfg_lock:
            self.cfg["background_autostart"] = bool(on)
        self._save_cfg()
        self._background_note = ""
        self._background_startup_entry(self._background_exe())
        self._background_forget_view()
        return self.get_state()

    def _background_forget_view(self) -> None:
        self._background_view = (float("-inf"), None)

    def get_background(self) -> dict[str, Any]:
        """Settings > GD Quiet Watcher (asked every few seconds while it's on screen)."""
        at, view = self._background_view
        if view is not None and time.monotonic() - at < 1.0:
            return view
        with self.cfg_lock:
            on = background.allowed(self.cfg)
            asked_again = bool(self.cfg.get("background_on")) and not on   # (the terms changed)
            starts = bool(self.cfg.get("background_autostart", True))
            agreed_at, last = _whole(self.cfg.get("background_agreed_at")), dict(self.cfg.get("background_last") or {})
        installed = self._background_exe() is not None
        note = self._background_note
        if on and starts and installed and not note and autostart.disabled_in_windows(autostart.BACKGROUND_NAME):
            note = "It's switched off in Windows' own startup list, so Windows skips it. Turn it on in Task Manager > Startup apps."
        view = {"on": on, "installed": installed, "running": on and background.running(), "terms": background.TERMS_VERSION,
                "terms_changed": asked_again, "agreed_at": agreed_at if on else 0, "autostart": starts, "note": note, "last": last or None}
        self._background_view = (time.monotonic(), view)
        return view

    def seen_background_summary(self) -> dict[str, Any]:
        """The Overview's "While GD Quiet was closed" was closed."""
        with self.cfg_lock:
            last = self.cfg.get("background_last")
            if isinstance(last, dict) and last:
                self.cfg["background_last"] = {**last, "seen": True}
        self._save_cfg()
        return self.get_state()

    def _background_summary(self, cfg: dict[str, Any]) -> dict[str, Any] | None:
        """For the Overview, until it's closed there."""
        last = cfg.get("background_last")
        return last if isinstance(last, dict) and last.get("runs") and not last.get("seen") else None

    # ---- adding what it kept track of ----

    def _background_take_in(self) -> dict[str, Any] | None:
        """Add everything it wrote to GD Quiet's own records, then delete that file. What was
        added, for the page (None if there was nothing)."""
        with self._background_adding:
            return self._background_add()

    def _background_add(self) -> dict[str, Any] | None:
        found = background.take()
        batches = [b for b in found if b.entries]
        if not batches:
            background.taken(found)   # (nothing in them that makes sense)
            return None
        with self.cfg_lock:
            profiles = dict(self.cfg.get("level_profiles") or {})
            done = list(self.cfg.get("background_added") or [])
        # When Geometry Dash was open: kept as times that don't overlap, so one added again changes nothing.
        opened: list[play_time.Span] = []
        for batch, e in [(b, e) for b in batches for e in b.entries if e["what"] == "open"]:
            self.play_time.add(e["from"], e["to"])
            if batch.id not in done:
                play_time.join(opened, e["from"], e["to"])
        batches = [b._replace(entries=[e for e in b.entries if e["what"] != "open"]) for b in batches]
        keys = {id(e): self._level_key_for(e["level"], e["id"], profiles) for b in batches for e in b.entries}
        # The runs, the deaths and the levels are three files, each saved with the ids of what's
        # in it: added again after being cut short (or not saved), each only takes what it lacks.
        fresh = [b for b in batches if b.id not in done]
        entries = sorted((e for b in fresh for e in b.entries), key=lambda e: e["at"])
        before = {key: self._background_best(key) for key in {keys[id(e)] for e in entries} if key}   # (before anything's added)
        for batch in batches:
            runs = sorted((e for e in batch.entries if e["what"] == "run" and keys[id(e)]), key=lambda e: e["at"])
            self.run_stats.add_file(batch.id, [{"key": keys[id(e)], "name": e["level"], "start": e["from"], "end": e["to"],
                                                "completed": e["done"], "at": e["at"]} for e in runs])
            self.deaths.add_file(batch.id, [{"key": keys[id(e)], "name": e["level"], "pct": e["to"]} for e in runs if e["full"] and not e["done"]])
        summary = self._background_add_levels(fresh, entries, keys, before, play_time.seconds(opened))
        saved = [self.run_stats.save(), self.deaths.save(), self.play_time.save(), self._save_cfg()]
        if not all(saved):
            log().warning("GD Quiet Watcher: what it kept track of couldn't all be saved, so its file stays for next time")
        elif not background.taken(found):
            log().warning("GD Quiet Watcher: what was added couldn't be deleted")
        self._goals_add_days({time.strftime("%Y-%m-%d", time.localtime(e["at"])) for b in batches for e in b.entries if e["what"] == "run"})
        for key in {k for k in keys.values() if k}:
            self._goals_check(key)
        self._background_forget_view()
        return summary

    def _background_best(self, key: str) -> float:
        """The level's best so far. One that isn't in the Levels list still has its runs."""
        with self.cfg_lock:
            listed = isinstance((self.cfg.get("level_profiles") or {}).get(key), dict)
        return self._saved_best(key) if listed else float(self.run_stats.best_from_0(key) or 0.0)

    def _background_add_levels(self, fresh: list[background.Batch], entries: list[dict[str, Any]], keys: dict[int, str],
                               before: dict[str, float], open_for: int = 0) -> dict[str, Any] | None:
        """The Levels list's part of it, and what there is to say about it on the Overview
        (`open_for`: how long Geometry Dash was open, in seconds)."""
        levels: dict[str, dict[str, Any]] = {}
        for e in entries:
            key = keys[id(e)]
            if not key:
                continue
            lv = levels.setdefault(key, {"name": e["level"], "id": e["id"], "runs": 0, "best": 0.0, "seconds": 0, "last": 0, "numbers": []})
            lv["last"] = max(lv["last"], e["at"])
            if e["what"] == "run":
                lv["runs"] += 1
                if e["full"]:
                    lv["best"] = max(lv["best"], e["to"])
            elif e["what"] == "time":
                lv["seconds"] += e["seconds"]
            else:
                lv["numbers"].append(e)
        added = 0
        with self.cfg_lock:   # (all of it in one go: a save in between never has half of it)
            auto_add = bool(self.cfg.get("level_auto_add", False))
            add_local = bool(self.cfg.get("memory_auto_add_local", True))
            # Geometry Dash's own numbers are kept only where GD Quiet keeps them up to date itself:
            # from memory, with level reading on there. Otherwise they'd be shown long after.
            game_numbers = (bool(self.cfg.get("memory_read_stats", True)) and self._stats_source() == "memory"
                            and bool(self.cfg.get("memory_reading_accepted", False)) and _memory_level_on(self.cfg))
            old = self.cfg.get("level_profiles")
            profiles = dict(old or {})
            for key, lv in levels.items():
                profile = profiles.get(key)
                if not isinstance(profile, dict):
                    if not auto_add or not (lv["id"] or add_local):
                        continue   # (its runs are kept anyway, as while GD Quiet is open)
                    profile = new_auto_added_profile(lv["name"] or f"Level {lv['id']}", lv["id"] or None)
                    added += 1
                profiles[key] = self._background_level(profile, lv, game_numbers)
            summary = None
            if entries:
                self.cfg["level_profiles"] = profiles
                try:
                    summary = {**self._background_sum_up(entries, levels, before), "open": open_for}
                except Exception:
                    self.cfg["level_profiles"] = old
                    raise
                last = self.cfg.get("background_last")
                # A look at a level with no run in it doesn't take the place of what there was to say.
                if summary["runs"] or not (isinstance(last, dict) and last.get("runs")):
                    self.cfg["background_last"] = summary
            if fresh:
                self.cfg["background_added"] = [*(self.cfg.get("background_added") or []), *(b.id for b in fresh)][-ADDED_KEPT:]
        if summary is not None:
            log().info("GD Quiet Watcher: added what it kept track of (runs: %d, levels: %d, new ones: %d)", summary["runs"], summary["levels_played"], added)
        return summary

    @staticmethod
    def _background_level(profile: dict[str, Any], lv: dict[str, Any], game_numbers: bool) -> dict[str, Any]:
        """A saved level with what was played of it added. Numbers only ever go up."""
        out = {**profile, "last_played": max(_whole(profile.get("last_played")), lv["last"])}
        counted = [n["attempts"] for n in lv["numbers"] if n["attempts"] is not None]
        attempts = max(lv["runs"], counted[-1] - counted[0] if counted else 0)   # (Geometry Dash's count has the runs cut short too)
        if attempts > 0:
            out["attempts"] = _whole(profile.get("attempts")) + attempts
        if lv["best"] > float(profile.get("best_percent") or 0.0):
            out["best_percent"] = round(lv["best"], 2)
        for n in lv["numbers"]:
            if n["stars"] is not None:
                out["stars"] = n["stars"]
            if n["difficulty"]:
                out["difficulty"] = n["difficulty"]
            if game_numbers:
                for ours, theirs in (("gd_attempts", "attempts"), ("gd_best", "best"), ("gd_practice_best", "practice")):
                    if n[theirs] is not None and n[theirs] > (_whole(out.get(ours)) if out.get(ours) is not None else -1):
                        out[ours] = n[theirs]
        return out

    def _background_sum_up(self, entries: list[dict[str, Any]], levels: dict[str, dict[str, Any]], before: dict[str, float]) -> dict[str, Any]:
        rows = []
        for key, lv in levels.items():
            best = max(self._saved_best(key), before[key], lv["best"])
            rows.append({"key": key, "name": lv["name"], "runs": lv["runs"], "seconds": lv["seconds"], "best": round(best, 2),
                         "new_best": lv["best"] > 0 and best > before[key] + 0.005, "before": round(before[key], 2),
                         "beaten": best >= COMPLETE and before[key] < COMPLETE})
        played = [r for r in rows if r["runs"] or r["seconds"] >= 60]
        # What happened first: levels beaten, new bests, then the most played.
        played.sort(key=lambda r: (not r["beaten"], not r["new_best"], -r["runs"]))
        return {"from": entries[0]["at"], "to": entries[-1]["at"], "runs": sum(r["runs"] for r in rows), "seconds": sum(r["seconds"] for r in rows),
                "levels_played": len(played), "levels": played[:SHOWN_LEVELS], "seen": False}
