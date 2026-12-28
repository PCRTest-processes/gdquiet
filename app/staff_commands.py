"""The Staff console's own commands (app_staff_console.py). Each is one function under @command, which
says all there is to know about it: its group in the list, the ways to type it, what it does, and

  full    runs anything: only on the developer's own PC (the admin key file)
  asks    what it asks first, for anyone but the owner (a function of what's typed after it)
  raw     the rest of the line is all its own: | & > in it are text
  when    only then is it this one, and not Windows' command of the same name

There's no other list: help, the list beside the console, what it offers as you type and the limits
all come from here. A new command is a new function."""

from __future__ import annotations

import json
import os
import re
import sys
import threading
import time
import urllib.error
import urllib.request
from copy import deepcopy
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Callable

import addons
import beta_overlay
import online_api
from config import app_data_dir
from staff_shell import Barrier
from updater import APP_VERSION

STARTED_AT = time.monotonic()
GROUPS = ("Now", "Playing", "Settings and files", "Debugging", "Add-ons and updates", "Online", "Full access", "Console")


@dataclass(frozen=True)
class Command:
    name: str
    group: str
    forms: tuple[str, ...]
    what: str
    run: Callable[[Any, str], str]
    full: bool = False
    raw: bool = False
    asks: Callable[[str], Any] | None = None
    when: Callable[[str], bool] | None = None


COMMANDS: dict[str, Command] = {}


def command(group: str, forms: tuple[str, ...], what: str, **more: Any) -> Callable[[Callable[[Any, str], str]], Callable[[Any, str], str]]:
    def add(fn: Callable[[Any, str], str]) -> Callable[[Any, str], str]:
        name = forms[0].split(" ")[0]
        COMMANDS[name] = Command(name, group, forms, what, fn, **more)
        return fn
    return add


def find_command(name: str, rest: str) -> Command | None:
    found = COMMANDS.get(name.lower())
    return found if found and (found.when is None or found.when(rest)) else None


def _json(value: Any) -> str:
    return json.dumps(value, indent=1, default=str, ensure_ascii=False)


def _settings(app: Any) -> dict[str, Any]:
    with app.cfg_lock:
        return dict(app.cfg)


def _set(app: Any, key: str, value: str) -> str:
    app.set_setting(key, value)
    return f"{key} = {_settings(app).get(key)!r}"


def _on_the_page(app: Any, code: str) -> str:
    window = getattr(app, "window", None)
    if window is None:
        return "GD Quiet's window isn't open."
    try:
        return _json(window.evaluate_js(code))
    except Exception as exc:
        return f"The page said: {exc}"


def _ask_the_helper(tries: int) -> tuple[dict[str, Any], list[float]]:
    health, times = {}, []
    for _ in range(tries):
        started = time.perf_counter()
        health = online_api.get_json(f"{online_api.API_BASE}/health", f"GDQuiet/{APP_VERSION}") or {}
        times.append((time.perf_counter() - started) * 1000)
    return health, times


# ---- the commands ----


@command("Now", ("version",),
         "the app, the stable version under it, its update pack and add-ons, Python, the launcher")
def _version(app: Any, _rest: str) -> str:
    patch = beta_overlay.state.get("patch") or {}
    return _json({
        "app": APP_VERSION, "stable_under_it": beta_overlay.state.get("running_base") or beta_overlay.built_version(),
        "built": beta_overlay.built_version(), "update_pack": patch.get("version") if patch.get("active") else "",
        "add_ons": {e["id"]: e["version"] for e in addons.loaded},
        "python": sys.version.split()[0], "frozen": bool(getattr(sys, "frozen", False)),
        "launcher": app._owner_local().get("launcher"),
    })


@command("Now", ("reading",),
         "the last reading: the %, where it came from, muted or not")
def _reading(app: Any, _rest: str) -> str:
    with app.reading_lock:
        r = app._latest_reading
    if r is None:
        return "No reading yet."
    return _json({k: getattr(r, k) for k in ("percent", "raw_text", "should_mute", "is_playing", "status_text",
                                             "stalled", "paused", "confirming_mute", "scan_ms")}
                 | {"muted_now": bool(app.current_want_mute)})


@command("Now", ("level",),
         "the level being played, and what memory and the screen read")
def _level(app: Any, _rest: str) -> str:
    watcher = getattr(app, "watcher", None)
    return _json({"active": app._active_level_name, "key": app._active_level_key,
                  "difficulty": app._active_level_difficulty,
                  "memory_label": getattr(watcher, "memory_level_label", None),
                  "platformer": getattr(watcher, "level_platformer", None),
                  "start_positions": getattr(watcher, "start_positions_status", None)})


@command("Now", ("mutes",),
         "Why it muted: the last mutes and unmutes")
def _mutes(app: Any, _rest: str) -> str:
    return "\n".join(app._mute_log_text())


@command("Now", ("status",),
         "the short version: watching, muted, the %, the level, Geometry Dash open")
def _status(app: Any, _rest: str) -> str:
    cfg = _settings(app)
    with app.reading_lock:
        r = app._latest_reading
    return _json({"watching": cfg.get("watch_enabled"), "muted": bool(app.current_want_mute),
                  "percent": r.percent if r else None, "level": app._active_level_name or None,
                  "in_level": app._in_level_now(), "game_open": app._game_open(),
                  "mute_at": app._current_mute_pct(), "reading_from": "game memory" if cfg.get("memory_read_percent") else "the screen",
                  "add_ons": sorted(app._addon_parts)})


@command("Now", ("perf",),
         "GD Quiet's CPU and memory, and Geometry Dash's FPS")
def _perf(app: Any, _rest: str) -> str:
    return _json(app.get_performance())


@command("Now", ("uptime",),
         "how long GD Quiet has been open")
def _uptime(app: Any, _rest: str) -> str:
    secs = int(time.monotonic() - STARTED_AT)
    return f"{secs // 3600}h {secs % 3600 // 60}m {secs % 60}s"


@command("Playing", ("levels [text]",),
         "your saved levels (name, ID, %, best, attempts), or only those with that text")
def _levels(app: Any, rest: str) -> str:
    cfg = _settings(app)
    rows = app._levels_state(cfg)
    if rest:
        rows = [r for r in rows if rest.lower() in r["name"].lower() or rest in r["level_id"]]
    lines = [f"{'on ' if r['enabled'] else 'off'} {r['name'][:40]:40} {r['level_id']:>10} "
             f"{'' if r['threshold'] is None else format(r['threshold'], 'g') + '%':>6} best {r.get('best') or 0:g}% "
             f"{r.get('attempts') or 0} att" for r in rows[:200]]
    return "\n".join(lines) + (f"\n({len(rows)} levels)" if lines else "No levels.")


@command("Playing", ("goals",),
         "your goals and how far along they are")
def _goals(app: Any, _rest: str) -> str:
    return _json(app.get_goals())


@command("Playing", ("rules", "rules run <name>"),
         "your rules (on or off, when they run), or run one now", asks=lambda rest: rest.lower().startswith("run ") and "Run that rule now?")
def _rules(app: Any, rest: str) -> str:
    cfg = _settings(app)
    rules = [r for r in cfg.get("rules") or [] if isinstance(r, dict)]
    if rest.lower().startswith("run "):
        wanted = rest[4:].strip().lower()
        rule = next((r for r in rules if str(r.get("name") or "").lower() == wanted), None)
        if rule is None:
            return f"No rule called {rest[4:].strip()}."
        app.run_rule_now(str(rule.get("id")))
        return f"Ran {rule.get('name')}."
    return "\n".join(f"{'on ' if r.get('enabled', True) else 'off'} {r.get('name')}: when {(r.get('when') or {}).get('event')}"
                     f" ({len(r.get('do') or [])} actions)" for r in rules) or "No rules."


@command("Playing", ("profiles", "profiles use <name>"),
         "setup profiles, or switch to one", asks=lambda rest: rest.lower().startswith("use ") and "Switch to that setup profile?")
def _profiles(app: Any, rest: str) -> str:
    cfg = _settings(app)
    profiles = app._setups()
    if rest.lower().startswith("use "):
        wanted = rest[4:].strip().lower()
        found = next((p for p in profiles if p["name"].lower() == wanted), None)
        if found is None:
            return f"No setup profile called {rest[4:].strip()}."
        app.use_setup_profile(found["id"])
        return f"Switched to {found['name']}."
    active = cfg.get("setup_profile_active")
    return "\n".join(f"{'*' if p['id'] == active else ' '} {p['name']} ({len(p['settings'])} settings)" for p in profiles) or "No setup profiles."


@command("Playing", ("pct <0-100>",),
         "set the mute % (the level's own, when it has one)")
def _pct(app: Any, rest: str) -> str:
    try:
        value = float(rest)
    except ValueError:
        return "pct needs a number, like pct 60"
    app.set_threshold(value)
    return f"Mute % now {app._current_mute_pct():g}."


@command("Playing", ("watch on", "watch off"),
         "turn watching on or off")
def _watch(app: Any, rest: str) -> str:
    want = rest.lower() in ("on", "1", "true", "yes")
    if rest.lower() not in ("on", "off", "1", "0", "true", "false", "yes", "no"):
        return "watch on or watch off"
    app.set_setting("watch_enabled", want)
    return f"Watching {'on' if want else 'off'}."


@command("Playing", ("mute",),
         "mute the apps now")
def _mute(app: Any, _rest: str) -> str:
    app._apply_mute_state(True, force_reapply=True, why="The Staff console")
    return "Muted (until the next reading decides otherwise)."


@command("Playing", ("unmute",),
         "unmute the apps now (like Unmute all)")
def _unmute(app: Any, _rest: str) -> str:
    app.force_restore_all()
    return "Unmuted everything."


@command("Playing", ("heart",),
         "heart rate: connected, the BPM now")
def _heart(app: Any, _rest: str) -> str:
    return _json(app.get_heart())


@command("Playing", ("obs",),
         "OBS: connected, clips, GD Quiet's recording")
def _obs(app: Any, _rest: str) -> str:
    cfg = _settings(app)
    return _json(app._obs_clip_state(cfg))


@command("Playing", ("discord",),
         "Discord deafen: the mode, deafened now or not")
def _discord(app: Any, _rest: str) -> str:
    cfg = _settings(app)
    ctrl = app.discord_ctrl
    return _json({"auto_deafen": cfg.get("auto_deafen"), "mode": cfg.get("discord_deafen_mode"),
                  "deafened_by_gd_quiet": bool(getattr(ctrl, "deafened_by_us", False))})


@command("Settings and files", ("cfg [key]", "cfg <key> = <value>"),
         "settings (secrets hidden); with = sets one, checked like the page's", asks=lambda rest: "=" in rest and f"Change {rest.split('=')[0].strip()}?")
def _cfg(app: Any, rest: str) -> str:
    return app._console_cfg(rest)


@command("Settings and files", ("search <text>",),
         "settings whose name or value has that text (secrets hidden)")
def _search(app: Any, rest: str) -> str:
    text = rest.lower()
    if not text:
        return "Type what to look for, like: search obs"
    from app_dev import dev_settings_text

    with app.cfg_lock:
        shown = json.loads(dev_settings_text(dict(app.cfg)))
    hits = {k: v for k, v in shown.items() if text in k.lower() or text in json.dumps(v, default=str).lower()}
    return _json(hits) if hits else f"No settings with {rest!r} in them."


@command("Settings and files", ("state [part.of.it]",),
         "the page's state (all of it, or one part, like state remote or state cfg.theme)")
def _state(app: Any, rest: str) -> str:
    value: Any = app.get_state(False, True)
    part = ""
    for part in [p for p in rest.split(".") if p] if rest else []:
        value = value.get(part) if isinstance(value, dict) else None
    return _without_secrets(app, value, part)


def _without_secrets(app: Any, value: Any, name: str = "") -> str:
    """`value` as text, with the settings that hold secrets hidden, and what they hold wherever else it's in it
    (a link with its key). The owner asking for one by its name gets it, as from cfg."""
    from app_dev import _is_secret

    if _is_secret(name) and not isinstance(value, (dict, list)):
        return _json(value if app._console_full_access() or not value else "(hidden)")

    def hide(v: Any) -> Any:
        if isinstance(v, dict):
            return {k: "(hidden)" if x and _is_secret(str(k)) else hide(x) for k, x in v.items()}
        return [hide(x) for x in v] if isinstance(v, (list, tuple)) else v

    text = _json(hide(value))
    with app.cfg_lock:
        secrets = [str(v) for k, v in app.cfg.items() if _is_secret(k) and v]
    for secret in secrets:
        if len(secret) >= 8:
            text = text.replace(secret, "(hidden)")
    return text


@command("Settings and files", ("theme dark", "theme light", "theme system"),
         "switch the look")
def _theme(app: Any, rest: str) -> str:
    return _set(app, "theme", rest)


@command("Settings and files", ("lang en", "lang es", "lang pt"),
         "switch the language")
def _lang(app: Any, rest: str) -> str:
    return _set(app, "language", "" if rest == "en" else rest)


@command("Settings and files", ("paths",),
         "where GD Quiet keeps its settings, log and app")
def _paths(app: Any, _rest: str) -> str:
    local = Path(os.environ.get("LOCALAPPDATA") or str(Path.home())) / "GDQuiet"
    return _json({"settings": str(app_data_dir()), "log": str(app_data_dir() / "gdquiet.log"), "app_and_packs": str(local),
                  "launcher_log": str(local / "launcher.log"), "beta_folder": str(beta_overlay.pack_dir()),
                  "running_from": sys.executable})


@command("Settings and files", ("open data", "open local", "open log", "open launcher_log"),
         "open one of those folders or files")
def _open(app: Any, rest: str) -> str:
    what = {"log": "app_log"}.get(rest, rest)
    return "Opened." if app.owner_open(what) else "open data, local, log or launcher_log"


@command("Settings and files", ("snapshot",),
         "save a daily snapshot now")
def _snapshot(app: Any, _rest: str) -> str:
    app.snapshot_now()
    return "Saving a snapshot now."


@command("Settings and files", ("snapshots",),
         "the daily snapshots there are")
def _snapshots(app: Any, _rest: str) -> str:
    return _json(app.get_snapshots())


@command("Debugging", ("errors [lines]",),
         "the warnings and errors from the log (30)")
def _errors(app: Any, rest: str) -> str:
    count = int(rest) if rest.isdigit() else 30
    lines = [ln for ln in app._console_log("2000").splitlines()
             if any(mark in ln for mark in (" WARNING", " ERROR", " CRITICAL", "Traceback"))]
    return "\n".join(lines[-count:]) or "No warnings or errors."


@command("Debugging", ("log [lines] [text]",),
         "the end of GD Quiet's log (40 lines), or only the lines with that text")
def _log(app: Any, rest: str) -> str:
    return app._console_log(rest)


@command("Debugging", ("diag",),
         "the diagnostic info (Troubleshooting > Copy diagnostic info)")
def _diag(app: Any, _rest: str) -> str:
    return app.get_diagnostics()


@command("Debugging", ("memory",),
         "the game memory reader's report")
def _memory(app: Any, _rest: str) -> str:
    return app.get_memory_report()


@command("Debugging", ("audio",),
         "the audio side: outputs, the recording output, what's muted")
def _audio(app: Any, _rest: str) -> str:
    try:
        return "\n".join(app.audio_ctrl.report())
    except Exception as exc:
        return f"Couldn't read it: {exc}"


@command("Debugging", ("apps",),
         "the apps GD Quiet mutes, and the apps making sound now")
def _apps(app: Any, _rest: str) -> str:
    cfg = _settings(app)
    sessions = []
    try:
        from audio_apps import list_mute_targets

        sessions = sorted({str(getattr(t, "process_name", t)) for t in list_mute_targets(include_background_audio=True)})[:60]
    except Exception as exc:
        sessions = [f"(couldn't list them: {exc})"]
    return _json({"muted_by_gd_quiet": sorted(cfg.get("selected_apps") or []), "making_sound_now": sessions})


@command("Debugging", ("threads",),
         "GD Quiet's threads")
def _threads(app: Any, _rest: str) -> str:
    return "\n".join(sorted(f"{t.name}{' (daemon)' if t.daemon else ''}" for t in threading.enumerate()))


@command("Debugging", ("gc",),
         "free memory now, and how much GD Quiet uses")
def _gc(app: Any, _rest: str) -> str:
    import gc

    freed = gc.collect()
    try:
        import psutil

        rss = psutil.Process().memory_info().rss // (1024 * 1024)
    except Exception:
        rss = -1
    return f"Freed {freed} objects. GD Quiet uses {rss} MB."


@command("Debugging", ("notifications [count]",),
         "the latest notifications, shown or held back, and why")
def _notifications(app: Any, rest: str) -> str:
    count = max(1, min(50, int(rest) if rest.isdigit() else 10))
    rows = (app.get_notifications().get("rows") or [])[:count]
    return _json(rows) if rows else "No notifications yet."


@command("Debugging", ("alert <text>",),
         "show an alert in GD Quiet, like a new best does", raw=True)
def _alert(app: Any, rest: str) -> str:
    app._raise_alert(rest or "Hello from the console")
    return "Shown."


@command("Debugging", ("notify",),
         "send a test Windows notification")
def _notify(app: Any, _rest: str) -> str:
    app.test_notification()
    return "Sent a test notification."


@command("Debugging", ("sound best", "sound mute", "sound unmute"),
         "play one of the chimes")
def _sound(app: Any, rest: str) -> str:
    return "Played." if app.test_sound(rest or "best") else "sound best, mute or unmute"


@command("Add-ons and updates", ("addons",),
         "the add-ons: on this PC, loaded or not and why, wanted, waiting for a restart")
def _addons(app: Any, _rest: str) -> str:
    return _json({"loaded": [{k: e[k] for k in ("id", "version")} | {"folder": str(e["folder"])} for e in addons.loaded],
                  "running": sorted(app._addon_parts), "problems": addons.problems,
                  "on_this_pc": [{k: e.get(k) for k in ("id", "version", "active", "reason")} for e in beta_overlay.state.get("addons") or []],
                  "wanted": app._wanted_addons(), "removing": sorted(beta_overlay.removing()),
                  "busy": app._addon_busy, "message": app._addon_message, "hooks": addons.HOOKS})


@command("Add-ons and updates", ("addon <id> <method> [json args]",),
         "call an add-on's own page methods", asks=lambda rest: rest and "Call that on the add-on?")
def _addon(app: Any, rest: str) -> str:
    addon_id, _, more = rest.partition(" ")
    if addon_id not in app._addon_parts:
        return f"No add-on called {addon_id or '(none)'} is running. Running: {', '.join(sorted(app._addon_parts)) or 'none'}."
    method, args = app._console_args(more.strip())
    return _json(app.addon_call(addon_id, method, args))


@command("Add-ons and updates", ("packs",),
         "the update pack and add-on folders, as the loader saw them at start")
def _packs(app: Any, _rest: str) -> str:
    return _json({k: v for k, v in beta_overlay.state.items() if k != "files"}
                 | {"failed": {k: sorted(beta_overlay.failed_versions(k)) for k in ["patch"] + [f"addon:{e['id']}" for e in beta_overlay.state.get("addons") or []]},
                    "pack_busy": app._pack_busy, "pack_error": app._pack_error})


@command("Add-ons and updates", ("check",),
         "check for updates now (and download add-on updates)")
def _check(app: Any, _rest: str) -> str:
    threading.Thread(target=lambda: app._check_updates_sync(silent=False), daemon=True).start()
    return "Checking for updates (the result shows at the bottom of the sidebar)."


@command("Online", ("staff",),
         "you in the GD Quiet Discord: roles, Staff tab parts, booster, perks")
def _staff(app: Any, _rest: str) -> str:
    status = app._discord_status()
    return _json({"signed_in": bool(app.auth.user_id()), "in_the_server": status.get("member"),
                  "roles": status.get("roles") or [], "staff_tab": app._staff_access(),
                  "booster": bool(status.get("booster")), "gifted": bool(status.get("gifted")),
                  "admin": bool(status.get("admin")), "perks": status.get("perks") or []})


@command("Online", ("perks",),
         "the supporter perks, and which you have")
def _perks(app: Any, _rest: str) -> str:
    have = set(app._discord_status().get("perks") or [])
    what = {"online_saves": "Save backup's online copies (10, within 150 MB)", "history": "levels and settings history (Settings > Backup)",
            "accent": "your own accent colour (Settings > Look)", "overlay_styles": "the OBS overlay's Glass, Neon and Minimal looks",
            "profile_color": "the /profile card's colour", "big_races": "Friend races of 20, and 10 at once",
            "save_insights": "Save backup's What's in your save"}
    return "\n".join(f"{'✓' if k in have else ' '} {k.ljust(15)} {v}" for k, v in what.items())


@command("Online", ("account",),
         "the Discord sign-in and level sync (never a token)")
def _account(app: Any, _rest: str) -> str:
    return _json({"account": app.auth.to_state(), "level_sync": app.level_sync.to_state()})


@command("Online", ("sync",),
         "sync your levels now")
def _sync(app: Any, _rest: str) -> str:
    app.sync_levels_now()
    return "Syncing your levels (see Settings > Discord account)."


def _server_line(rest: str) -> tuple[str, str, Any]:
    """(method, path, body) of `server [method] <path> [json]`: "admin/status" is /v1/admin/status,
    and with something to send it's a POST."""
    word, _, more = rest.partition(" ")
    method = word.upper() if word.upper() in ("GET", "POST", "PUT", "DELETE") else ""
    if method:
        word, _, more = more.strip().partition(" ")
    path, more = word.strip('"'), more.strip()
    if not path.startswith("/"):
        path = "/v1/" + path
    if not re.fullmatch(r"/[\w./?=&%,:@+-]*", path):
        raise Barrier("server needs a path, like: server admin/status")
    try:
        body = json.loads(more) if more else None
    except ValueError as exc:
        raise Barrier(f"What's sent has to be JSON, like {{\"job\": \"cron\"}}: {exc}") from exc
    return method or ("POST" if body is not None else "GET"), path, body


def _server_asks(rest: str) -> str:
    if not rest or rest == "list" or rest.startswith("run "):
        return ""
    method, path, _body = _server_line(rest)
    return "" if method == "GET" else f"Send that to {path}?"


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *_args: Any, **_more: Any) -> None:
        return None   # (a key or a sign-in never follows a link somewhere else)


@command("Online", ("server", "server list", "server run <job>", "server <path> [json]", "server <method> <path> [json]"),
         "GD Quiet's server: is it up; what it takes; one of its jobs now; or anything sent to it", asks=_server_asks)
def _server(app: Any, rest: str) -> str:
    if not rest:
        health, times = _ask_the_helper(1)
        return _json({"answered_in_ms": round(times[0]), "online_helper_on": online_api.allowed(), **health})
    if rest == "list":
        got = json.loads(_ask_server(app, "GET", "/v1/admin", None))
        rows = [(f"server {m.lower() + ' ' if m != 'GET' else ''}{p.removeprefix('/v1/')}", what) for m, p, what in got["endpoints"]]
        rows += [(f"server run {name}", what) for name, what in got["jobs"]]
        width = max(len(use) for use, _what in rows)
        return "\n".join(f"{use.ljust(width)}  {what}" for use, what in rows)
    if rest.startswith("run "):
        return _ask_server(app, "POST", "/v1/admin/run", {"job": rest[4:].strip()})
    return _ask_server(app, *_server_line(rest))


def _ask_server(app: Any, method: str, path: str, body: Any) -> str:
    """What the server answered. The admin key goes with /v1/admin (the owner's PC only), the Discord
    sign-in with the rest; neither ever goes anywhere but GD Quiet's own server."""
    import app_owner

    key = app_owner.read_admin_key()
    parts = path.partition("?")[0].split("/")
    if ".." in parts or (not key and parts[1:3] != ["v1", "staff"]):
        raise Barrier("Staff can only ask for what the Staff tab does: server staff/me, server staff/bugs, server staff/applications.")
    if not online_api.allowed():
        raise Barrier("GD Quiet's online helper is switched off (Settings).")
    token = key if parts[1:3] == ["v1", "admin"] else app.auth.access_token() if app.auth.user_id() else ""
    headers = {"User-Agent": f"GDQuiet/{APP_VERSION}", "Accept": "application/json"} | ({"Authorization": f"Bearer {token}"} if token else {})
    data = None
    if body is not None:
        data, headers["Content-Type"] = json.dumps(body).encode("utf-8"), "application/json"
    request = urllib.request.Request(online_api.API_BASE + path, data=data, method=method, headers=headers)
    try:
        with urllib.request.build_opener(_NoRedirect).open(request, timeout=30) as resp:
            raw, said = resp.read(), ""
    except urllib.error.HTTPError as exc:
        raw, said = exc.read(), f"HTTP {exc.code}: "
    try:
        text = _json(json.loads(raw.decode("utf-8")))
    except ValueError:
        text = raw.decode("utf-8", errors="replace")
    if said:
        raise Barrier(said + text)
    return text


@command("Online", ("ping [times]",),
         "how long GD Quiet's helper takes to answer (5 tries); with an address, Windows' own ping", when=lambda rest: not rest or rest.isdigit())
def _ping(app: Any, rest: str) -> str:
    _health, times = _ask_the_helper(max(1, min(20, int(rest) if rest else 5)))
    return f"{len(times)} answers: fastest {min(times):.0f} ms, slowest {max(times):.0f} ms, average {sum(times) / len(times):.0f} ms"


@command("Online", ("challenge",),
         "the weekly challenge as GD Quiet sees it, and your numbers on it")
def _challenge(app: Any, _rest: str) -> str:
    return _json({"challenge": app._challenge, "shown": app._challenge_state()})


@command("Online", ("history",),
         "the levels and settings history snapshots: what was sent, what's kept")
def _history(app: Any, _rest: str) -> str:
    with app.cfg_lock:
        sent = dict(app.cfg.get("history_sent") or {})
    return _json({"perk": app._history_on(), "sent": sent, "kept": app.history_list()})


@command("Online", ("remote",),
         "the phone remote: on, its links")
def _remote(app: Any, _rest: str) -> str:
    return _without_secrets(app, app._remote_state(_settings(app)))   # (its links have its key in them)


@command("Full access", ("py <python>",),
         "run Python inside GD Quiet (app, cfg, config, log... are there)", raw=True, full=True)
def _py(app: Any, rest: str) -> str:
    return app._console_py(rest)


@command("Full access", ("js <javascript>",),
         "run JavaScript in GD Quiet's page and show the result", raw=True, full=True)
def _js(app: Any, rest: str) -> str:
    return _on_the_page(app, rest) if rest else "Type JavaScript after js, like: js document.title"


@command("Full access", ("api <method> [json args]",),
         "call any of the page's methods, like the page does (its name alone works too)", full=True)
def _api(app: Any, rest: str) -> str:
    import web_api

    method, args = app._console_args(rest)
    api = web_api.WebApi(app)
    fn = getattr(api, method, None)
    if method.startswith(("staff_console", "console_run")):
        return "Type the command itself instead."
    if not method or method.startswith("_") or not callable(fn):
        return f"No page method called {method or '(none)'}."
    # Most of the page's buttons answer with the whole state, for the page to draw again. Here it's what
    # GD Quiet says at the bottom of its window that counts. Many turn a change down without a word, so
    # a method that said nothing never counts as done.
    before = deepcopy(_settings(app)) if method == "set_setting" else {}
    with app._what_it_says() as heard:
        result = fn(*args)
    said = heard[-1] if heard else ""
    whole_state = isinstance(result, dict) and "cfg" in result and "app_version" in result
    if method == "get_state" and whole_state:
        return _without_secrets(app, {k: v for k, v in result.items() if k != "cfg"} | {"cfg": "(left out: use cfg)"})
    if whole_state or (result is None and not method.startswith("get_")):
        if not said and method == "set_setting" and args:
            return _setting_now(app, before, *args[:2])
        return said or "It ran, and said nothing. (state and cfg show how things are now.)"
    return _json(result)


def _setting_now(app: Any, before: dict[str, Any], key: Any, wanted: Any = None) -> str:
    """What became of a setting after set_setting, which doesn't say when it turns one down."""
    now = _settings(app)
    if key not in now:
        return f"No setting called {key}."
    value = _without_secrets(app, now[key], str(key))
    if now[key] == before.get(key) != wanted:
        return f"{key} is still {value}: nothing was changed."
    return f"{key} = {value}"


@command("Full access", ("restart",),
         "close and open GD Quiet again (through the launcher)", full=True)
def _restart(app: Any, _rest: str) -> str:
    return app.restart_app() or "Restarting..."


@command("Console", ("reload",),
         "reload GD Quiet's page (the app keeps running)")
def _reload(app: Any, _rest: str) -> str:
    return _on_the_page(app, "location.reload(), 'reloading'")
