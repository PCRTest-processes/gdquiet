"""Staff > Staff console: commands to look inside the running app and debug it. (Settings > Console,
the one every player can turn on, is app_console.py: it shares nothing with this but its look.)

For the Developer role in the GD Quiet Discord and the developer's own account (the Staff tab's
check, app_staff._staff_access "developer"); everything it shows is this PC's own GD Quiet.
`py` (full access: Python run inside GD Quiet, with the app in reach) also needs the
helper's admin key file on this PC (%USERPROFILE%\\.gdquiet-admin-key), so it only ever
works on the developer's own PC, whatever account is signed in elsewhere. Settings that
hold secrets are shown as "(hidden)" by `cfg`; nothing here is ever sent anywhere.

Methods of GDQuietWebApp (web_ui.py), kept in their own file by feature."""

from __future__ import annotations

import contextlib
import io
import json
import shlex
import sys
import threading
import time
import traceback
from typing import Any

import addons
import beta_overlay
from app_helpers import AppPart
from config import app_data_dir
from diagnostics import log
from updater import APP_VERSION

MAX_OUT = 60_000
COMMANDS: dict[str, tuple[str, str]] = {
    "help": ("help", "this list"),
    "version": ("version", "the app, the stable version under it, its update pack and add-ons, Python, the launcher"),
    "state": ("state [part.of.it]", "the page's state (all of it, or one part, like state remote or state cfg.theme)"),
    "cfg": ("cfg [key] | cfg <key> = <value>", "settings (secrets hidden); with = sets one, checked like the page's"),
    "log": ("log [lines] [text]", "the end of GD Quiet's log (40 lines), or only the lines with that text"),
    "diag": ("diag", "the diagnostic info (Troubleshooting > Copy diagnostic info)"),
    "reading": ("reading", "the last reading: the %, where it came from, muted or not"),
    "mutes": ("mutes", "Why it muted: the last mutes and unmutes"),
    "level": ("level", "the level being played, and what memory and the screen read"),
    "memory": ("memory", "the game memory reader's report"),
    "addons": ("addons", "the add-ons: on this PC, loaded or not and why, wanted, waiting for a restart"),
    "packs": ("packs", "the update pack and add-on folders, as the loader saw them at start"),
    "threads": ("threads", "GD Quiet's threads"),
    "check": ("check", "check for updates now (and download add-on updates)"),
    "mute": ("mute | unmute", "mute or unmute the apps now (like Unmute all)"),
    "status": ("status", "the short version: watching, muted, the %, the level, Geometry Dash open"),
    "watch": ("watch on | off", "turn watching on or off"),
    "pct": ("pct <0-100>", "set the mute % (the level's own, when it has one)"),
    "levels": ("levels [text]", "your saved levels (name, ID, %, best, attempts), or only those with that text"),
    "rules": ("rules | rules run <name>", "your rules (on or off, when they run), or run one now"),
    "profiles": ("profiles | profiles use <name>", "setup profiles, or switch to one"),
    "goals": ("goals", "your goals and how far along they are"),
    "apps": ("apps", "the apps GD Quiet mutes, and the apps making sound now"),
    "audio": ("audio", "the audio side: outputs, the recording output, what's muted"),
    "discord": ("discord", "Discord deafen: the mode, deafened now or not"),
    "obs": ("obs", "OBS: connected, clips, GD Quiet's recording"),
    "heart": ("heart", "heart rate: connected, the BPM now"),
    "remote": ("remote", "the phone remote: on, its links"),
    "account": ("account", "the Discord sign-in and level sync (never a token)"),
    "sync": ("sync", "sync your levels now"),
    "snapshot": ("snapshot | snapshots", "save a daily snapshot now, or list them"),
    "perf": ("perf", "GD Quiet's CPU and memory, and Geometry Dash's FPS"),
    "paths": ("paths", "where GD Quiet keeps its settings, log and app"),
    "open": ("open data | local | log | launcher_log", "open one of those folders or files"),
    "errors": ("errors [lines]", "the warnings and errors from the log (30)"),
    "uptime": ("uptime", "how long GD Quiet has been open"),
    "gc": ("gc", "free memory now, and how much GD Quiet uses"),
    "alert": ("alert <text>", "show an alert in GD Quiet, like a new best does"),
    "notify": ("notify", "send a test Windows notification"),
    "sound": ("sound best | mute | unmute", "play one of the chimes"),
    "theme": ("theme dark | light | system", "switch the look"),
    "lang": ("lang en | es | pt", "switch the language"),
    "copy": ("copy <text> | copy diag", "put text (or the diagnostic info) on the clipboard"),
    "time": ("time <command>", "run a command and say how long it took"),
    "addon": ("addon <id> <method> [json args]", "call an add-on's own page methods"),
    "py": ("py <python>", "full access: run Python inside GD Quiet (app, cfg, config, log... are there; needs the admin key file)"),
    "js": ("js <javascript>", "full access: run JavaScript in GD Quiet's page and show the result (needs the admin key file)"),
    "api": ("api <method> [json args]", "full access: call any of the page's methods, like the page does (needs the admin key file)"),
    "reload": ("reload", "reload GD Quiet's page (the app keeps running)"),
    "restart": ("restart", "close and open GD Quiet again (through the launcher; needs the admin key file)"),
    "staff": ("staff", "you in the GD Quiet Discord: roles, Staff tab parts, booster, perks"),
    "perks": ("perks", "the supporter perks, and which you have"),
    "server": ("server", "GD Quiet's online helper: is it up, how fast, the newest version it knows"),
    "ping": ("ping [times]", "how long GD Quiet's helper takes to answer (5 tries)"),
    "challenge": ("challenge", "the weekly challenge as GD Quiet sees it, and your numbers on it"),
    "history": ("history", "the levels and settings history snapshots: what was sent, what's kept"),
    "find": ("find <text>", "settings whose name or value has that text (secrets hidden)"),
    "notifications": ("notifications [count]", "the latest notifications, shown or held back, and why"),
    "clear": ("clear", "empty this console (Ctrl+L)"),
}
# Commands that can run anything: only on the developer's own PC (the admin key file).
FULL_ACCESS = ("py", "js", "api", "restart")
# The list beside the console: each command in one group (a test checks).
GROUPS: tuple[tuple[str, tuple[str, ...]], ...] = (
    ("Now", ("status", "reading", "level", "mutes", "perf", "uptime", "version")),
    ("Playing", ("levels", "goals", "rules", "profiles", "pct", "watch", "mute", "heart", "obs", "discord")),
    ("Settings and files", ("cfg", "find", "state", "theme", "lang", "paths", "open", "snapshot", "copy")),
    ("Debugging", ("errors", "log", "diag", "memory", "audio", "apps", "threads", "gc", "time", "notifications", "alert", "notify", "sound")),
    ("Add-ons and updates", ("addons", "addon", "packs", "check")),
    ("Online", ("staff", "perks", "account", "sync", "server", "ping", "challenge", "history", "remote")),
    ("Full access", FULL_ACCESS),
    ("Console", ("help", "reload", "clear")),
)
STARTED_AT = time.monotonic()


class UnknownCommand(Exception):
    pass


def _json(value: Any) -> str:
    return json.dumps(value, indent=1, default=str, ensure_ascii=False)


class StaffConsoleMixin(AppPart):
    _console_scope: dict[str, Any] | None = None
    _console_lock = threading.RLock()   # (re-entrant: time runs another command inside one)

    def get_staff_console(self) -> dict[str, Any]:
        """What the page lists beside the console ({"on": False} for anyone it isn't for)."""
        if not self._staff_access()["developer"]:
            return {"on": False}
        full = self._console_full_access()
        return {"on": True, "commands": [
            {"group": group if group != "Full access" or full else "Full access (the developer's own PC only)",
             "forms": [[use, COMMANDS[name][1]] for name in names for use in self._console_forms(COMMANDS[name][0])]}
            for group, names in GROUPS]}

    @staticmethod
    def _console_forms(usage: str) -> list[str]:
        """Each way to type a command: "watch on | off" is "watch on" and "watch off"."""
        first, *others = usage.split(" | ")
        name, _, more = first.partition(" ")
        return [first, *(f"{name} {o}" if more and " " not in o else o for o in others)]

    def staff_console(self, line: Any) -> dict[str, Any]:
        """One console command: {"ok", "out"} (the page shows "out")."""
        if not self._staff_access()["developer"]:
            return {"ok": False, "out": "The Staff console is for the Developer role in the GD Quiet Discord."}
        text = str(line or "").strip()
        if not text:
            return {"ok": True, "out": ""}
        name, _, rest = text.partition(" ")
        name = name.lower()
        if name in (">>>", "python"):
            name = "py"
        if name in FULL_ACCESS and not self._console_full_access():
            return {"ok": False, "out": f"{name} needs the helper's admin key file on this PC (%USERPROFILE%\\.gdquiet-admin-key): "
                                        "it only works on the developer's own PC."}
        try:
            with self._console_lock:
                out = self._console_run(name, rest.strip())
        except UnknownCommand as exc:
            return {"ok": False, "out": f"Unknown command: {exc}. Type help for the list."}
        except Exception:
            out = "That failed:\n" + traceback.format_exc(limit=6)
            log().info("Console: %s failed", name)
            return {"ok": False, "out": out[-MAX_OUT:]}
        if name == "py":
            log().info("Console: py (%d characters)", len(rest))
        return {"ok": True, "out": out if len(out) <= MAX_OUT else out[:MAX_OUT] + f"\n… ({len(out) - MAX_OUT} more characters)"}

    # ---- the commands ----

    def _console_run(self, name: str, rest: str) -> str:
        # Checked here, so no command can run one of these for you (like "time py ...").
        if name in FULL_ACCESS and not self._console_full_access():
            return f"{name} needs the helper's admin key file on this PC: it only works on the developer's own PC."
        if name == "help":
            width = max(len(u) for u, _h in COMMANDS.values())
            return "\n".join(f"{u.ljust(width)}  {h}" for u, h in COMMANDS.values())
        if name == "version":
            patch = beta_overlay.state.get("patch") or {}
            return _json({
                "app": APP_VERSION, "stable_under_it": beta_overlay.state.get("running_base") or beta_overlay.built_version(),
                "built": beta_overlay.built_version(), "update_pack": patch.get("version") if patch.get("active") else "",
                "add_ons": {e["id"]: e["version"] for e in addons.loaded},
                "python": sys.version.split()[0], "frozen": bool(getattr(sys, "frozen", False)),
                "launcher": self._owner_local().get("launcher"),
            })
        if name == "state":
            value: Any = self.get_state(False, True)
            for part in [p for p in rest.split(".") if p] if rest else []:
                value = value.get(part) if isinstance(value, dict) else None
            return _json(value)
        if name == "cfg":
            return self._console_cfg(rest)
        if name == "log":
            return self._console_log(rest)
        if name == "diag":
            return self.get_diagnostics()
        if name == "reading":
            with self.reading_lock:
                r = self._latest_reading
            if r is None:
                return "No reading yet."
            return _json({k: getattr(r, k) for k in ("percent", "raw_text", "should_mute", "is_playing", "status_text",
                                                     "stalled", "paused", "confirming_mute", "scan_ms")}
                         | {"muted_now": bool(self.current_want_mute)})
        if name == "mutes":
            return "\n".join(self._mute_log_text())
        if name == "level":
            watcher = getattr(self, "watcher", None)
            return _json({"active": self._active_level_name, "key": self._active_level_key,
                          "difficulty": self._active_level_difficulty,
                          "memory_label": getattr(watcher, "memory_level_label", None),
                          "platformer": getattr(watcher, "level_platformer", None),
                          "start_positions": getattr(watcher, "start_positions_status", None)})
        if name == "memory":
            return self.get_memory_report()
        if name == "addons":
            return _json({"loaded": [{k: e[k] for k in ("id", "version")} | {"folder": str(e["folder"])} for e in addons.loaded],
                          "running": sorted(self._addon_parts), "problems": addons.problems,
                          "on_this_pc": [{k: e.get(k) for k in ("id", "version", "active", "reason")} for e in beta_overlay.state.get("addons") or []],
                          "wanted": self._wanted_addons(), "removing": sorted(beta_overlay.removing()),
                          "busy": self._addon_busy, "message": self._addon_message, "hooks": addons.HOOKS})
        if name == "packs":
            return _json({k: v for k, v in beta_overlay.state.items() if k != "files"}
                         | {"failed": {k: sorted(beta_overlay.failed_versions(k)) for k in ["patch"] + [f"addon:{e['id']}" for e in beta_overlay.state.get("addons") or []]},
                            "pack_busy": self._pack_busy, "pack_error": self._pack_error})
        if name == "threads":
            return "\n".join(sorted(f"{t.name}{' (daemon)' if t.daemon else ''}" for t in threading.enumerate()))
        if name == "check":
            threading.Thread(target=lambda: self._check_updates_sync(silent=False), daemon=True).start()
            return "Checking for updates (the result shows at the bottom of the sidebar)."
        if name in ("mute", "unmute"):
            if name == "unmute":
                self.force_restore_all()
                return "Unmuted everything."
            self._apply_mute_state(True, force_reapply=True, why="The Staff console")
            return "Muted (until the next reading decides otherwise)."
        if name == "py":
            return self._console_py(rest)
        more = self._console_more(name, rest)
        if more is None:
            more = self._console_staff(name, rest)
        if more is not None:
            return more
        raise UnknownCommand(name)

    def _console_staff(self, name: str, rest: str) -> str | None:
        """The Staff tab's own commands: the GD Quiet Discord, perks, the online helper."""
        if name == "staff":
            status = self._discord_status()
            return _json({"signed_in": bool(self.auth.user_id()), "in_the_server": status.get("member"),
                          "roles": status.get("roles") or [], "staff_tab": self._staff_access(),
                          "booster": bool(status.get("booster")), "gifted": bool(status.get("gifted")),
                          "admin": bool(status.get("admin")), "perks": status.get("perks") or []})
        if name == "perks":
            have = set(self._discord_status().get("perks") or [])
            what = {"online_saves": "Save backup's online copies (10, within 150 MB)", "history": "levels and settings history (Settings > Backup)",
                    "accent": "your own accent colour (Settings > Look)", "overlay_styles": "the OBS overlay's Glass, Neon and Minimal looks",
                    "profile_color": "the /profile card's colour", "big_races": "Friend races of 20, and 10 at once",
                    "save_insights": "Save backup's What's in your save"}
            return "\n".join(f"{'✓' if k in have else ' '} {k.ljust(15)} {v}" for k, v in what.items())
        if name in ("server", "ping"):
            import online_api

            times = []
            tries = 1 if name == "server" else max(1, min(20, int(rest) if rest.isdigit() else 5))
            health: dict[str, Any] = {}
            for _ in range(tries):
                started = time.perf_counter()
                try:
                    health = online_api.get_json(f"{online_api.API_BASE}/health", f"GDQuiet/{APP_VERSION}") or {}
                except Exception as exc:
                    return f"GD Quiet's helper didn't answer: {exc}"
                times.append((time.perf_counter() - started) * 1000)
            if name == "ping":
                return f"{len(times)} answers: fastest {min(times):.0f} ms, slowest {max(times):.0f} ms, average {sum(times) / len(times):.0f} ms"
            return _json({"answered_in_ms": round(times[0]), "online_helper_on": online_api.allowed(), **health})
        if name == "challenge":
            return _json({"challenge": self._challenge, "shown": self._challenge_state()})
        if name == "history":
            with self.cfg_lock:
                sent = dict(self.cfg.get("history_sent") or {})
            return _json({"perk": self._history_on(), "sent": sent, "kept": self.history_list()})
        if name == "find":
            text = rest.lower()
            if not text:
                return "Type what to look for, like: find obs"
            from app_dev import dev_settings_text

            with self.cfg_lock:
                shown = json.loads(dev_settings_text(dict(self.cfg)))
            hits = {k: v for k, v in shown.items() if text in k.lower() or text in json.dumps(v, default=str).lower()}
            return _json(hits) if hits else f"No settings with {rest!r} in them."
        if name == "notifications":
            count = max(1, min(50, int(rest) if rest.isdigit() else 10))
            rows = (self.get_notifications().get("rows") or [])[:count]
            return _json(rows) if rows else "No notifications yet."
        return None

    @staticmethod
    def _console_full_access() -> bool:
        import app_owner

        return bool(app_owner.read_admin_key())

    @staticmethod
    def _console_args(rest: str) -> tuple[str, list[Any]]:
        """"method [json args]": the method and its arguments (a JSON list, or one JSON value)."""
        method, _, raw = rest.partition(" ")
        raw = raw.strip()
        if not raw:
            return method, []
        try:
            value = json.loads(raw)
        except ValueError:
            value = raw
        return method, value if isinstance(value, list) else [value]

    def _console_more(self, name: str, rest: str) -> str | None:
        """The rest of the commands (None: not one of them)."""
        with self.cfg_lock:
            cfg = dict(self.cfg)
        if name == "status":
            with self.reading_lock:
                r = self._latest_reading
            return _json({"watching": cfg.get("watch_enabled"), "muted": bool(self.current_want_mute),
                          "percent": r.percent if r else None, "level": self._active_level_name or None,
                          "in_level": self._in_level_now(), "game_open": self._game_open(),
                          "mute_at": self._current_mute_pct(), "reading_from": "game memory" if cfg.get("memory_read_percent") else "the screen",
                          "add_ons": sorted(self._addon_parts)})
        if name == "watch":
            want = rest.lower() in ("on", "1", "true", "yes")
            if rest.lower() not in ("on", "off", "1", "0", "true", "false", "yes", "no"):
                return "watch on or watch off"
            self.set_setting("watch_enabled", want)
            return f"Watching {'on' if want else 'off'}."
        if name == "pct":
            try:
                value = float(rest)
            except ValueError:
                return "pct needs a number, like pct 60"
            self.set_threshold(value)
            return f"Mute % now {self._current_mute_pct():g}."
        if name == "levels":
            rows = self._levels_state(cfg)
            if rest:
                rows = [r for r in rows if rest.lower() in r["name"].lower() or rest in r["level_id"]]
            lines = [f"{'on ' if r['enabled'] else 'off'} {r['name'][:40]:40} {r['level_id']:>10} "
                     f"{'' if r['threshold'] is None else format(r['threshold'], 'g') + '%':>6} best {r.get('best') or 0:g}% "
                     f"{r.get('attempts') or 0} att" for r in rows[:200]]
            return "\n".join(lines) + (f"\n({len(rows)} levels)" if lines else "No levels.")
        if name == "rules":
            rules = [r for r in cfg.get("rules") or [] if isinstance(r, dict)]
            if rest.lower().startswith("run "):
                wanted = rest[4:].strip().lower()
                rule = next((r for r in rules if str(r.get("name") or "").lower() == wanted), None)
                if rule is None:
                    return f"No rule called {rest[4:].strip()}."
                self.run_rule_now(str(rule.get("id")))
                return f"Ran {rule.get('name')}."
            return "\n".join(f"{'on ' if r.get('enabled', True) else 'off'} {r.get('name')}: when {(r.get('when') or {}).get('event')}"
                             f" ({len(r.get('do') or [])} actions)" for r in rules) or "No rules."
        if name == "profiles":
            profiles = self._setups()
            if rest.lower().startswith("use "):
                wanted = rest[4:].strip().lower()
                found = next((p for p in profiles if p["name"].lower() == wanted), None)
                if found is None:
                    return f"No setup profile called {rest[4:].strip()}."
                self.use_setup_profile(found["id"])
                return f"Switched to {found['name']}."
            active = cfg.get("setup_profile_active")
            return "\n".join(f"{'*' if p['id'] == active else ' '} {p['name']} ({len(p['settings'])} settings)" for p in profiles) or "No setup profiles."
        if name == "goals":
            return _json(self.get_goals())
        if name == "apps":
            sessions = []
            try:
                from audio_apps import list_mute_targets

                sessions = sorted({str(getattr(t, "process_name", t)) for t in list_mute_targets(include_background_audio=True)})[:60]
            except Exception as exc:
                sessions = [f"(couldn't list them: {exc})"]
            return _json({"muted_by_gd_quiet": sorted(cfg.get("selected_apps") or []), "making_sound_now": sessions})
        if name == "audio":
            try:
                return "\n".join(self.audio_ctrl.report())
            except Exception as exc:
                return f"Couldn't read it: {exc}"
        if name == "discord":
            ctrl = self.discord_ctrl
            return _json({"auto_deafen": cfg.get("auto_deafen"), "mode": cfg.get("discord_deafen_mode"),
                          "deafened_by_gd_quiet": bool(getattr(ctrl, "deafened_by_us", False))})
        if name == "obs":
            return _json(self._obs_clip_state(cfg))
        if name == "heart":
            return _json(self.get_heart())
        if name == "remote":
            return _json(self._remote_state(cfg))
        if name == "account":
            return _json({"account": self.auth.to_state(), "level_sync": self.level_sync.to_state()})
        if name == "sync":
            self.sync_levels_now()
            return "Syncing your levels (see Settings > Discord account)."
        if name == "snapshot":
            self.snapshot_now()
            return "Saving a snapshot now."
        if name == "snapshots":
            return _json(self.get_snapshots())
        if name == "perf":
            return _json(self.get_performance())
        if name == "paths":
            from pathlib import Path as _P
            import os as _os

            local = _P(_os.environ.get("LOCALAPPDATA") or str(_P.home())) / "GDQuiet"
            return _json({"settings": str(app_data_dir()), "log": str(app_data_dir() / "gdquiet.log"), "app_and_packs": str(local),
                          "launcher_log": str(local / "launcher.log"), "beta_folder": str(beta_overlay.pack_dir()),
                          "running_from": sys.executable})
        if name == "open":
            what = {"log": "app_log"}.get(rest, rest)
            return "Opened." if self.owner_open(what) else "open data, local, log or launcher_log"
        if name == "errors":
            count = int(rest) if rest.isdigit() else 30
            lines = [ln for ln in self._console_log("2000").splitlines()
                     if any(mark in ln for mark in (" WARNING", " ERROR", " CRITICAL", "Traceback"))]
            return "\n".join(lines[-count:]) or "No warnings or errors."
        if name == "uptime":
            secs = int(time.monotonic() - STARTED_AT)
            return f"{secs // 3600}h {secs % 3600 // 60}m {secs % 60}s"
        if name == "gc":
            import gc

            freed = gc.collect()
            try:
                import psutil

                rss = psutil.Process().memory_info().rss // (1024 * 1024)
            except Exception:
                rss = -1
            return f"Freed {freed} objects. GD Quiet uses {rss} MB."
        if name == "alert":
            self._raise_alert(rest or "Hello from the console")
            return "Shown."
        if name == "notify":
            self.test_notification()
            return "Sent a test notification."
        if name == "sound":
            return "Played." if self.test_sound(rest or "best") else "sound best, mute or unmute"
        if name in ("theme", "lang"):
            key = "theme" if name == "theme" else "language"
            self.set_setting(key, "" if (key == "language" and rest == "en") else rest)
            with self.cfg_lock:
                return f"{key} = {self.cfg.get(key)!r}"
        if name == "copy":
            text = self.get_diagnostics() if rest == "diag" else rest
            return "Copied." if text and self.copy_text(text) else "copy <text> or copy diag"
        if name == "time":
            sub, _, more = rest.partition(" ")
            t0 = time.perf_counter()
            out = self._console_run(sub.lower(), more.strip()) if sub else ""
            return f"{out}\n({(time.perf_counter() - t0) * 1000:.1f} ms)"
        if name == "addon":
            addon_id, _, more = rest.partition(" ")
            if addon_id not in self._addon_parts:
                return f"No add-on called {addon_id or '(none)'} is running. Running: {', '.join(sorted(self._addon_parts)) or 'none'}."
            method, args = self._console_args(more.strip())
            return _json(self.addon_call(addon_id, method, args))
        if name == "api":
            import web_api

            method, args = self._console_args(rest)
            api = web_api.WebApi(self)
            fn = getattr(api, method, None)
            if method in ("staff_console", "console_run"):
                return "Type the command itself instead."
            if not method or method.startswith("_") or not callable(fn):
                return f"No page method called {method or '(none)'}."
            result = fn(*args)
            if isinstance(result, dict) and "cfg" in result and method == "get_state":
                result = {k: v for k, v in result.items() if k != "cfg"} | {"cfg": "(left out: use cfg)"}
            return _json(result)
        if name in ("js", "reload"):
            window = getattr(self, "window", None)
            if window is None:
                return "GD Quiet's window isn't open."
            code = "location.reload(), 'reloading'" if name == "reload" else rest
            if not code:
                return "Type JavaScript after js, like: js document.title"
            try:
                return _json(window.evaluate_js(code))
            except Exception as exc:
                return f"The page said: {exc}"
        if name == "restart":
            return self.restart_app() or "Restarting..."
        return None

    def _console_cfg(self, rest: str) -> str:
        import app_dev

        secret = set(getattr(app_dev, "_SECRET_KEYS", ()))
        with self.cfg_lock:
            cfg = dict(self.cfg)
        show = lambda k: "(hidden)" if k in secret or k.endswith("_enc") else cfg.get(k)   # noqa: E731
        if "=" in rest:
            key, _, raw = rest.partition("=")
            key = key.strip()
            try:
                value = json.loads(raw.strip())
            except ValueError:
                value = raw.strip()
            if key not in cfg:
                return f"No setting called {key}."
            self.set_setting(key, value)   # (checked like the page's: a wrong value is turned down)
            with self.cfg_lock:
                now = self.cfg.get(key)
            return f"{key} = {'(hidden)' if key in secret or key.endswith('_enc') else _json(now)}"
        if rest:
            keys = [k for k in cfg if rest.lower() in k.lower()]
            if rest in cfg:
                return _json(show(rest))
            return _json({k: show(k) for k in sorted(keys)}) if keys else f"No setting has {rest!r} in its name."
        return _json({k: show(k) for k in sorted(cfg)})

    def _console_log(self, rest: str) -> str:
        try:
            parts = shlex.split(rest)
        except ValueError:
            parts = rest.split()
        count = 40
        if parts and parts[0].isdigit():
            count = max(1, min(2000, int(parts.pop(0))))
        needle = " ".join(parts).lower()
        try:
            lines = (app_data_dir() / "gdquiet.log").read_text(encoding="utf-8", errors="replace").splitlines()
        except OSError:
            return "No log file (it's off while testing, or GD Quiet couldn't write it)."
        if needle:
            lines = [ln for ln in lines if needle in ln.lower()]
        return "\n".join(lines[-count:]) or "Nothing."

    def _console_py(self, code: str) -> str:
        """Full access: `code` run inside GD Quiet. Only on the developer's own PC (the admin
        key file there), as the console's docstring says."""
        if not code:
            return "Type Python after py, like: py app.current_want_mute"
        if self._console_scope is None:
            import config

            self._console_scope = {"app": self, "config": config, "beta_overlay": beta_overlay, "addons": addons,
                                   "log": log, "time": time, "json": json, "__name__": "gdquiet_console"}
        scope = self._console_scope
        with self.cfg_lock:
            scope["cfg"] = self.cfg
        out = io.StringIO()
        result = None
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(out):
            try:
                try:   # an expression shows its value; statements just run
                    compiled, is_expr = compile(code, "<console>", "eval"), True
                except SyntaxError:
                    compiled, is_expr = compile(code, "<console>", "exec"), False
                if is_expr:
                    result = eval(compiled, scope)   # noqa: S307 (the developer's own console, on their own PC)
                else:
                    exec(compiled, scope)   # noqa: S102
            except Exception:
                traceback.print_exc(limit=8)
        if result is not None:
            scope["_"] = result
            print(repr(result), file=out)
        return out.getvalue().rstrip("\n") or "(done)"
