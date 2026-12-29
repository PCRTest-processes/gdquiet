"""Settings > Console: a console for every player, off until it's turned on there.

Type a command, or a setting's name to see what it's set to and a value after it to change it
("preload off"). It does what GD Quiet's own buttons and settings do, plus a few settings that are
only here (front and motion). What it can do is COMMANDS and SETTINGS below and nothing
else: it never runs code, never shows a key, a sign-in or where files are, and never changes what
has terms or a warning to agree to first (reading game memory, the heart rate, GD Quiet Watcher)
or what's sent online. The Staff console (app_staff_console.py) is another one.

An answer goes to the page in parts (a text, rows, a table...). Every text in it is English with
its blanks kept apart, so the page can show it in the player's language (app-console.js); T() marks
those texts, and a test checks the language tables have them all.

Methods of GDQuietWebApp (web_ui.py), kept in their own file by feature."""

from __future__ import annotations

import difflib
import os
import re
import sys
import threading
import time
from dataclasses import dataclass
from datetime import datetime
from typing import Any

import addons
from app_helpers import AppPart
from app_sidecard import SIDE_CARD_KINDS
from config import DEFAULT_CONFIG, NUMERIC_BOUNDS, app_data_dir
from diagnostics import log, scrub_paths
from updater import APP_VERSION, launcher_path

# What's made ready while GD Quiet opens (app-preload.js; Settings > Preloading has the same four).
PRELOAD = ("full", "all", "tabs", "off")
MAX_LINE = 400
MAX_ASK = 1800   # (a question after `ask`: what the help forum takes)
LEVEL_ROWS = 60
WHY_ROWS = 12
ERROR_LINES = 25
LOG_TAIL = 400_000      # how much of the log's end `errors` looks through
PERF_LOOK_S = 0.5


def T(english: str) -> str:
    """Marks a text the page shows in the player's language."""
    return english


@dataclass(frozen=True)
class Setting:
    """One setting you can type: its name, the setting it is (config.py) and what it does."""

    name: str
    key: str
    what: str
    words: tuple[tuple[str, Any], ...] = ()   # its choices: what you type -> what it's saved as
    unit: str = ""
    next_start: bool = False                  # GD Quiet reads it as it opens

    @property
    def number(self) -> bool:
        return self.key in NUMERIC_BOUNDS

    @property
    def choices(self) -> tuple[str, ...]:
        if self.number:
            return ()
        return tuple(word for word, _value in self.words) or ("on", "off")

    def word(self, value: Any) -> str:
        """A saved value, as you'd type it."""
        if self.number:
            return f"{float(value):g}" if isinstance(value, (int, float)) else str(value)
        if self.words:
            return next((word for word, saved in self.words if saved == value), str(value))
        return "on" if value else "off"


def same(*words: str) -> tuple[tuple[str, Any], ...]:
    return tuple((word, word) for word in words)


SETTINGS: tuple[tuple[str, tuple[Setting, ...]], ...] = (
    (T("Opening GD Quiet"), (
        Setting("preload", "preload", T("What loads while GD Quiet opens: all of every tab and sub-tab (full), most of it (on), only GD Quiet's own tabs (tabs), "
                                        "or nothing (off). With nothing it opens sooner, and a tab loads when you go to it."),
                (("full", "full"), ("on", "all"), ("tabs", "tabs"), ("off", "off")), next_start=True),
        Setting("front", "front_on_open", T("GD Quiet comes in front of your other windows as it opens. Off: it opens behind them."), next_start=True),
        Setting("start-with-windows", "start_with_windows", T("Open GD Quiet when you sign in to Windows.")),
        Setting("start-minimized", "open_minimized", T("Open GD Quiet minimized."), next_start=True),
        Setting("tray", "close_to_tray", T("Closing the window keeps GD Quiet running in the system tray.")),
        Setting("update-check", "auto_check_updates", T("Look for new versions on its own.")),
    )),
    (T("Look"), (
        Setting("theme", "theme", T("Dark, light, or the same as Windows."), same("dark", "light", "system")),
        Setting("text-size", "text_size", T("How big everything in GD Quiet is."), same("100", "110", "125", "150"), unit="%"),
        Setting("language", "language", T("The language GD Quiet is in."), same("en", "es", "pt")),
        Setting("long-texts", "long_texts", T("Texts too long for their button in your language: a shorter version, or the full text on two lines."),
                same("short", "full")),
        Setting("snow", "snow", T("Snow in the window: in winter (December to February), always, or off."), same("winter", "always", "off")),
        Setting("snow-pile", "snow_pile", T("How much snow piles up on the panels."), same("none", "little", "normal", "lots")),
        Setting("motion", "page_motion", T("Things that move on their own, like the 3D heart. Off: they keep still."), next_start=True),
        Setting("on-top", "always_on_top", T("Keep GD Quiet above your other windows.")),
        Setting("level-card", "side_card_extra", T("What the level card in the sidebar adds."), same(*SIDE_CARD_KINDS)),
    )),
    (T("Muting your apps"), (
        Setting("mute-at", "mute_at_percent", T("The % your apps are muted at. In a level with its own %, this is that level's."), unit="%"),
        Setting("unmute-at", "mute_until_percent", T("The % they come back at. 0: they stay muted to the end."), unit="%"),
        Setting("action", "audio_mode", T("Mute your apps, or only turn them down."), same("mute", "duck")),
        Setting("duck-volume", "ducking_volume", T("How loud your apps are when they're turned down."), unit="%"),
        Setting("fade", "fade_in_mode", T("Turn your apps down bit by bit before the %."), same("off", "slow", "fast")),
        Setting("restore-delay", "missing_timeout_s", T("How long after a death, or leaving the level, the sound comes back."), unit="s"),
        Setting("unmute-on-death", "unmute_on_death", T("Bring the sound back as soon as you die.")),
        Setting("unmute-on-pause", "unmute_on_pause", T("Bring the sound back while the game is paused.")),
        Setting("unmute-at-100", "unmute_at_100", T("Bring the sound back at 100%.")),
        Setting("full-runs-only", "mute_only_full_runs", T("Never mute in practice mode or from a start position.")),
        Setting("demons-only", "level_demons_only", T("Never mute on levels that aren't demons.")),
        Setting("same-percent", "level_overall_mute", T("Mute every level at the same %, unless it has its own.")),
        Setting("deafen", "auto_deafen", T("Deafen you on Discord while your apps are muted.")),
        Setting("chime", "sound_feedback", T("Play a sound when your apps are muted or unmuted.")),
        Setting("best-sound", "alert_new_best_sound", T("Play a sound on a new best.")),
        Setting("hype-song", "hype_song", T("Play your hype song when you beat a level.")),
        Setting("hype-volume", "hype_volume", T("How loud the hype song is for an extreme demon. Easier levels get less."), unit="%"),
    )),
    (T("Reading the game"), (
        Setting("watch", "watch_enabled", T("Watch Geometry Dash. Off: nothing is muted.")),
        Setting("scan-playing", "scan_interval_playing_ms", T("How often the screen is read while you play. Higher uses less of your PC."), unit="ms"),
        Setting("scan-idle", "scan_interval_idle_ms", T("How often the screen is read in the menus."), unit="ms"),
        Setting("auto-add", "level_auto_add", T("Add the levels you play to the Levels tab.")),
    )),
    (T("Notifications"), (
        Setting("notify", "notify_enabled", T("Windows notifications from GD Quiet.")),
        Setting("notify-best", "notify_best", T("A notification for new bests and levels beaten.")),
        Setting("notify-goal", "notify_goal", T("A notification when you reach a goal.")),
        Setting("notify-update", "notify_update", T("A notification when a new version is ready.")),
        Setting("messages", "popup_on", T("Messages while you play in a small window: break reminders, level notes, milestones.")),
        Setting("message-sound", "popup_sound", T("The short sound of those messages: with friends' messages and your reminders, with all of them, or never."), same("friends", "all", "off")),
        Setting("dnd", "dnd_while_muted", T("Turn on Windows' Do not disturb while your apps are muted.")),
    )),
)
BY_NAME: dict[str, Setting] = {s.name: s for _group, some in SETTINGS for s in some}

# (what you type, what it does): a command is the first word of the first one.
COMMANDS: tuple[tuple[str, tuple[tuple[str, str], ...]], ...] = (
    (T("Basics"), (
        ("help", T("Everything you can type.")),
        ("help <name>", T("More about a command or a setting.")),
        ("settings", T("The settings you can change here, and what they're set to.")),
        ("settings <text>", T("Only the ones with that text.")),
        ("reset <setting>", T("Put a setting back to its default.")),
        ("open <tab>", T("Go to a tab.")),
        ("clear", T("Empty the console.")),
    )),
    (T("Muting your apps"), (
        ("status", T("What GD Quiet is doing right now.")),
        ("mute", T("Mute your apps now, until you type unmute.")),
        ("unmute", T("Unmute your apps, and undeafen you on Discord.")),
        ("pause", T("Stop watching Geometry Dash, so nothing is muted.")),
        ("resume", T("Watch it again.")),
        ("why", T("The last times your apps were muted or unmuted, and why.")),
        ("apps", T("The apps GD Quiet mutes, and the open ones you could add.")),
        ("apps add <app>", T("Mute that app too.")),
        ("apps remove <app>", T("Stop muting that app.")),
    )),
    (T("Levels and rules"), (
        ("level", T("The level you're playing.")),
        ("levels", T("Your levels.")),
        ("levels <text>", T("Only the ones with that text in their name.")),
        ("rules", T("Your rules, and whether they're on.")),
        ("rules run <rule>", T("Run a rule now.")),
        ("rules on", T("Turn all your rules on.")),
        ("rules off", T("Turn all your rules off.")),
        ("profiles", T("Your setup profiles.")),
        ("profiles use <profile>", T("Switch to a setup profile.")),
    )),
    ("GD Quiet", (
        ("version", T("Which GD Quiet this is.")),
        ("addons", T("Your add-ons, and whether they're running.")),
        ("perf", T("How much of your PC GD Quiet uses.")),
        ("ask <question>", T("Post a question in the GD Quiet Discord's help forum, with your Discord name. The answers show up in GD Quiet.")),
        ("errors", T("The last problems GD Quiet wrote down.")),
        ("update", T("Look for a new version.")),
        ("update install", T("Install the new version.")),
        ("reload", T("Load GD Quiet's window again.")),
        ("restart", T("Close GD Quiet and open it again.")),
    )),
)
NAMES: tuple[str, ...] = tuple(dict.fromkeys(use.split()[0] for _group, forms in COMMANDS for use, _what in forms))
ALIASES = {"?": "help", "commands": "help", "cls": "clear", "ver": "version", "add-ons": "addons", "find": "settings", "search": "settings",
           "go": "open", "profile": "profiles", "rule": "rules", "app": "apps", "stats": "perf", "log": "errors", "preloading": "preload",
           "lang": "language", "unpause": "resume", "watching": "watch", "updates": "update"}
# (A setting can also be typed the way config.json has it: always_on_top.)
ALIASES |= {key: s.name for s in BY_NAME.values() if (key := s.key.replace("_", "-")) not in NAMES and key not in BY_NAME}

ON = ("on", "1", "true", "yes", "enable", "enabled")
OFF = ("off", "0", "false", "no", "disable", "disabled")
_NUMBER = re.compile(r"([-+]?\d+(?:[.,]\d+)?)\s*(?:%|ms|s|sec|secs|seconds)?")


# ---- the parts of an answer ----

def cmd(line: str) -> dict[str, str]:
    """A command to click."""
    return {"cmd": line}


def tab(page: str) -> dict[str, str]:
    """A tab to click."""
    return {"page": page}


def tr(text: str, *args: Any) -> dict[str, Any]:
    """A value that's a text of GD Quiet's own (so it's translated), not a name or a number."""
    return {"t": text, "a": list(args)}


def when(at: float, day: bool = False) -> dict[str, Any]:
    """A time, which the page writes the way the player's language does (`day`: its date too)."""
    return {"at": at, "day": day}


def lamp(on: bool, text: str = "") -> dict[str, Any]:
    return {"on": bool(on), "t": text or (T("On") if on else T("Off"))}


def say(text: str, *args: Any, tone: str = "") -> dict[str, Any]:
    """A sentence. `tone`: "good" (something changed), "bad" (it couldn't be done) or "hint"."""
    return {"kind": "text", "t": text, "a": list(args), "tone": tone}


def rows(*pairs: tuple[str, Any]) -> dict[str, Any]:
    return {"kind": "rows", "rows": [[label, value] for label, value in pairs]}


def table(columns: tuple[str, ...], lines: list[list[Any]], right: tuple[int, ...] = ()) -> dict[str, Any]:
    """`right`: the columns with numbers."""
    return {"kind": "table", "columns": list(columns), "rows": lines, "right": list(right)}


class ConsoleError(Exception):
    """The command can't be done, and what to say."""

    def __init__(self, *parts: dict[str, Any]) -> None:
        super().__init__(parts[0].get("t", "") if parts else "")
        self.parts = list(parts)


ASK = re.compile(r"[\s/>›]*ask\s", re.I)


def read_line(line: Any) -> tuple[str, str]:
    """(the command or setting, what's after it) in what was typed. "preload = off", "set preload
    off", "turn off preload" and "/preload off" are all "preload off"."""
    text = str(line or "")
    text = " ".join(text[:8000 if ASK.match(text) else MAX_LINE].split()).lstrip("/>› ")
    name, _, rest = re.sub(r"^([\w-]+) ?= ?", r"\1 ", text).partition(" ")
    name, rest = name.lower(), rest.strip()
    if name in ("set", "get", "show", "change") and rest:
        return read_line(rest)
    if name == "toggle" and rest:
        return read_line(f"{rest} toggle")
    if name in ("enable", "disable") and rest:
        return read_line(f"{rest} {'on' if name == 'enable' else 'off'}")
    turned = re.fullmatch(r"turn (?:(on|off) (.+)|(.+) (on|off))", text, re.IGNORECASE)
    if turned:
        return read_line(f"{turned[2] or turned[3]} {(turned[1] or turned[4]).lower()}")
    name = name.replace("_", "-")
    return ALIASES.get(name, name), rest


def close_to(name: str, names: Any) -> list[str]:
    """What was probably meant."""
    names = list(names)
    starts = [n for n in names if len(name) >= 2 and n.startswith(name)]
    near = difflib.get_close_matches(name, names, n=3, cutoff=0.7)
    inside = [n for n in names if len(name) >= 3 and name in n]
    return list(dict.fromkeys(starts + near + inside))[:3]


class ConsoleMixin(AppPart):
    _con_lock = threading.RLock()   # one command at a time

    def _console_on(self) -> bool:
        with self.cfg_lock:
            return bool(self.cfg.get("console_on", False))

    def get_console(self) -> dict[str, Any]:
        """What the page lists beside the console, and finishes for you as you type."""
        if not self._console_on():
            return {"on": False}
        return {
            "on": True,
            "commands": [{"group": group, "forms": [[use, what] for use, what in forms]} for group, forms in COMMANDS],
            "settings": [{"group": group, "rows": [self._con_card(s) for s in some]} for group, some in SETTINGS],
            "names": self._con_names(),
        }

    def console_run(self, line: Any) -> dict[str, Any]:
        """One line typed in the console: {"ok", "parts", and "do" for the page itself}."""
        if not self._console_on():
            return {"ok": False, "on": False, "parts": [say(T("The console is off. Turn it on in Settings."), tone="bad")]}
        name, rest = read_line(line)
        if not name:
            return {"ok": True, "parts": []}
        extra: dict[str, Any] = {}
        ok = True
        with self._con_lock:
            try:
                if name in BY_NAME:
                    parts = self._con_setting(BY_NAME[name], rest)
                elif name in NAMES:
                    done = getattr(self, f"_con_{name}")(rest)
                    parts, extra = done if isinstance(done, tuple) else (done, {})
                else:
                    raise ConsoleError(*self._con_unknown(name, rest))
            except ConsoleError as exc:
                ok, parts = False, exc.parts
            except Exception:
                log().exception("Console: %s failed", name)
                ok, parts = False, [say(T("That didn't work. It's in GD Quiet's log: {0}"), cmd("errors"), tone="bad")]
        if name in NAMES or name in BY_NAME:
            log().info("Console: %s", name)
        return {"ok": ok, "parts": parts, "names": self._con_names(),
                "values": {s.name: self._con_value(s) for s in BY_NAME.values()}, **extra}

    def _con_names(self) -> dict[str, list[str]]:
        """What can come after a command, for the ones that take a name."""
        with self.cfg_lock:
            mine = sorted(str(a) for a in self.cfg.get("selected_apps") or [])
            rules = [str(r.get("name") or "") for r in self.cfg.get("rules") or [] if isinstance(r, dict)]
        open_now = [t.process_name for t in self._all_targets if t.process_name.lower() not in mine]
        return {
            "help": [*NAMES, *BY_NAME], "reset": list(BY_NAME), "apps add": open_now, "apps remove": mine,
            "rules run": [r for r in rules if r], "profiles use": [p["name"] for p in self._setups()] if self._setups_on() else [],
        }

    def _con_unknown(self, name: str, rest: str = "") -> list[dict[str, Any]]:
        parts = [say(T("There's no command or setting called {0}."), name[:60], tone="bad")]
        meant = close_to(name, [*NAMES, *BY_NAME])
        if meant:
            # (With what was typed after it, for a setting: "prelod off" is "preload off".)
            parts.append({"kind": "try", "t": T("Did you mean:"), "cmds": [f"{m} {rest[:60]}" if rest and m in BY_NAME else m for m in meant]})
        else:
            parts.append(say(T("Everything you can type: {0}"), cmd("help"), tone="hint"))
        return parts

    # ---- settings ----

    def _con_value(self, s: Setting) -> str:
        """What a setting is set to now, as you'd type it."""
        if s.key == "mute_at_percent":
            return s.word(self._set_mute_pct())   # (in a level with its own %, that one; never a rule's for now)
        with self.cfg_lock:
            value = self.cfg.get(s.key, DEFAULT_CONFIG[s.key])
        return s.word(value or "en") if s.key == "language" else s.word(value)

    def _con_start(self, s: Setting) -> str:
        """What it is when GD Quiet is new."""
        return "en" if s.key == "language" else s.word(DEFAULT_CONFIG[s.key])

    def _con_card(self, s: Setting) -> dict[str, Any]:
        low, high, _whole = NUMERIC_BOUNDS.get(s.key, (None, None, False))
        return {"kind": "setting", "name": s.name, "what": s.what, "value": self._con_value(s), "start": self._con_start(s),
                "choices": list(s.choices), "unit": s.unit, "low": low, "high": high}

    def _con_setting(self, s: Setting, typed: str) -> list[dict[str, Any]]:
        by_rule = self._rule_threshold_override if s.key == "mute_at_percent" else None
        for_now = [] if by_rule is None else [say(T("A rule is muting at {0} in this attempt. Yours counts again from the next one."),
                                                 s.word(by_rule) + s.unit, tone="hint")]
        if not typed:
            return [self._con_card(s), *for_now]
        before = self._con_value(s)
        value = self._con_read(s, typed, before)
        if s.word(value) == before:
            return [say(T("{0} is {1} already: nothing changed."), s.name, before + s.unit), *for_now]
        said, refusals = self._footer_message, self._refusals
        self.set_setting(s.key, value)
        now = self._con_value(s)
        note = self._footer_message if self._footer_message != said or self._refusals > refusals else ""
        if now == before:
            raise ConsoleError(say(note or T("GD Quiet didn't change it."), tone="bad"))
        parts = [say(T("{0} is now {1}. It was {2}."), s.name, now + s.unit, before + s.unit, tone="good")]
        if note:
            parts.append(say(note, tone="hint"))
        if s.next_start:
            parts.append(say(T("It counts from the next time GD Quiet opens: {0}"), cmd("restart"), tone="hint"))
        parts += for_now
        if s.name == "deafen" and now == "on" and not self._con_can_deafen():
            parts.append(say(T("GD Quiet still needs to know how: set it up on {0}."), tab("deafen"), tone="hint"))
        return parts

    def _con_can_deafen(self) -> bool:
        with self.cfg_lock:
            return self.cfg.get("discord_deafen_mode") == "app" or isinstance(self.cfg.get("deafen_hotkey"), dict)

    def _con_read(self, s: Setting, typed: str, now: str) -> Any:
        """What was typed after a setting, as the value to save."""
        word = typed.lower().removesuffix("%").strip() if not s.number else typed.lower()
        if s.number:
            found = _NUMBER.fullmatch(word)
            low, high, whole = NUMERIC_BOUNDS[s.key]
            value = float(found[1].replace(",", ".")) if found else None
            if value is None:
                raise ConsoleError(say(T("{0} needs a number, like {1}."), s.name, cmd(f"{s.name} {self._con_start(s)}"), tone="bad"))
            if not low <= value <= high:
                raise ConsoleError(say(T("{0} takes a number from {1} to {2}."), s.name, f"{low:g}", f"{high:g}{s.unit}", tone="bad"))
            return int(round(value)) if whole else round(value, 3)
        choices = dict(s.words) or {"on": True, "off": False}
        if word not in choices and "on" in choices and word in ON:
            word = "on"
        elif word not in choices and "off" in choices and word in OFF:
            word = "off"
        elif word == "toggle" and "on" in choices and "off" in choices:
            word = "off" if now != "off" else "on"
        if word not in choices:
            raise ConsoleError(say(T("{0} can't be {1}. Pick one of these:"), s.name, typed, tone="bad"),
                               {"kind": "try", "t": "", "cmds": [f"{s.name} {c}" for c in choices]})
        return choices[word]

    # ---- basics ----

    def _con_help(self, rest: str) -> list[dict[str, Any]]:
        if not rest:
            return [{"kind": "commands", "groups": [{"group": group, "forms": [[use, what] for use, what in forms]} for group, forms in COMMANDS]},
                    say(T("Settings are typed by their name: {0} shows what it's set to, {1} changes it. All of them: {2}"),
                        cmd("preload"), cmd("preload off"), cmd("settings"), tone="hint")]
        name, _ = read_line(rest)
        if name in BY_NAME:
            return [self._con_card(BY_NAME[name])]
        forms = [[use, what] for _group, some in COMMANDS for use, what in some if use.split()[0] == name]
        if not forms:
            raise ConsoleError(*self._con_unknown(name))
        return [{"kind": "commands", "groups": [{"group": "", "forms": forms}]}]

    def _con_settings(self, rest: str) -> list[dict[str, Any]]:
        # (The page does the looking: a description can be in the player's language.)
        return [{"kind": "settings", "find": rest, "groups": [{"group": group, "rows": [self._con_card(s) for s in some]} for group, some in SETTINGS]}]

    def _con_reset(self, rest: str) -> list[dict[str, Any]]:
        name, _ = read_line(rest)
        if not name:
            raise ConsoleError(say(T("Type which setting, like {0}. To put everything back, use Reset all settings in {1}."),
                                   cmd("reset preload"), tab("settings"), tone="bad"))
        if name not in BY_NAME:
            meant = close_to(name, BY_NAME)
            raise ConsoleError(say(T("There's no setting called {0}."), name, tone="bad"),
                               *([{"kind": "try", "t": T("Did you mean:"), "cmds": [f"reset {m}" for m in meant]}] if meant else []))
        return self._con_setting(BY_NAME[name], self._con_start(BY_NAME[name]))

    def _con_open(self, rest: str) -> tuple[list[dict[str, Any]], dict[str, Any]]:
        return [], {"do": "open", "arg": rest}   # (the page knows its tabs, and what they're called in your language)

    def _con_clear(self, _rest: str) -> tuple[list[dict[str, Any]], dict[str, Any]]:
        return [], {"do": "clear"}

    def _con_reload(self, _rest: str) -> tuple[list[dict[str, Any]], dict[str, Any]]:
        return [say(T("Loading the window again."))], {"do": "reload"}

    # ---- muting ----

    def _con_status(self, _rest: str) -> list[dict[str, Any]]:
        values = self._rule_values()
        cfg = self._snapshot_cfg()
        percent = values["percent"]
        zone = self._mute_zone_state(cfg)
        name = str(values["level.name"] or "")
        muted = bool(self.current_want_mute)
        now = (T("Ducked") if cfg.get("audio_mode") == "duck" else T("Muted")) if muted else T("Not muted")
        game = self._game_open()
        in_level = self._in_level_now()
        minutes = int(values["session.minutes"] or 0)
        pairs: list[tuple[str, Any]] = [
            (T("Watching"), lamp(bool(cfg.get("watch_enabled", True)))),
            (T("Your apps"), lamp(muted, now)),
        ]
        if cfg.get("auto_deafen"):
            deafened = bool(values["deafened"])
            pairs.append((T("Discord"), lamp(deafened, T("Deafened") if deafened else T("Not deafened"))))
        pairs += [
            (T("Geometry Dash"), lamp(bool(game), T("It's open") if game else T("It's closed"))),
            (T("Level"), name if name and in_level else tr(T("Not in a level right now"))),
            (T("Percent"), f"{percent:.2f}%" if isinstance(percent, (int, float)) else tr(T("Nothing to read right now"))),
        ]
        if zone or in_level:
            pairs.append((T("Mutes at"), f"{zone['from']:g}%" if zone else tr(T("This level doesn't mute"))))
        pairs.append((T("This session"), tr(T("{0} attempts in {1} min"), str(values["session.attempts"] or 0), str(minutes))))
        return [rows(*pairs)]

    def _con_mute(self, rest: str) -> list[dict[str, Any]]:
        if rest:   # ("mute 60": the % was meant, not muting now)
            raise ConsoleError(say(T("{0} is typed on its own. The % your apps are muted at is another one: {1}"),
                                   "mute", cmd(f"mute-at {rest}" if _NUMBER.fullmatch(rest.lower()) else "mute-at"), tone="bad"))
        with self.cfg_lock:
            apps = list(self.cfg.get("selected_apps") or [])
            deafens = bool(self.cfg.get("auto_deafen", False))
        if not apps and not deafens:
            raise ConsoleError(say(T("There are no apps to mute yet. Add one: {0}"), cmd("apps"), tone="bad"))
        self._override_by = T("From the console")
        self._tray_audio_override = True
        self._apply_mute_state(True, force_reapply=True, why=self._override_by)
        return [say(T("Your apps are muted. They stay muted until you type {0}."), cmd("unmute"), tone="good")]

    def _con_unmute(self, _rest: str) -> list[dict[str, Any]]:
        self.force_restore_all()
        return [say(T("Your apps are unmuted."), tone="good")]

    def _con_pause(self, _rest: str) -> list[dict[str, Any]]:
        self.set_setting("watch_enabled", False)
        return [say(T("GD Quiet stopped watching. Nothing is muted until you type {0}."), cmd("resume"), tone="good")]

    def _con_resume(self, _rest: str) -> list[dict[str, Any]]:
        self.set_setting("watch_enabled", True)
        return [say(T("GD Quiet is watching."), tone="good")]

    def _con_why(self, _rest: str) -> list[dict[str, Any]]:
        entries = self.get_mute_log()["entries"][:WHY_ROWS]
        if not entries:
            return [say(T("Nothing has been muted since GD Quiet opened."))]
        return [table((T("When"), T("What"), "%", T("Why"), T("Level")), [[
            when(e["at"]), lamp(e["muted"], e["what"]),
            f"{e['percent']:g}" if e.get("percent") is not None else "", tr(e["why"]), e.get("level") or "",
        ] for e in entries], right=(2,))]

    def _con_apps(self, rest: str) -> list[dict[str, Any]]:
        what, _, name = rest.partition(" ")
        what, name = what.lower(), name.strip()
        if what in ("add", "remove") and name:
            return self._con_app(what, name)
        if rest:
            raise ConsoleError(say(T("Type {0} or {1} and the app's name."), cmd("apps add "), cmd("apps remove "), tone="bad"))
        self._refresh_windows()
        called = {t.process_name.lower(): t.display_name for t in self._all_targets}
        with self.cfg_lock:
            mine = sorted({str(a).lower() for a in self.cfg.get("selected_apps") or []})
        lines = [[lamp(True, T("Yes")), app, called.get(app, ""), {"cmd": f"apps remove {app}", "t": T("Remove")}] for app in mine]
        lines += [[lamp(False, T("No")), t.process_name, t.display_name, {"cmd": f"apps add {t.process_name}", "t": T("Add")}]
                  for t in self._all_targets if t.process_name.lower() not in mine and not self._con_is_game(t.process_name)]
        if not lines:
            return [say(T("No apps yet. Open the one you want to mute, then type {0} again."), cmd("apps"))]
        return [table((T("Muted"), T("App"), T("Name"), ""), lines)]

    def _con_is_game(self, app: str) -> bool:
        with self.cfg_lock:
            return app.lower() in ("geometrydash.exe", str(self.cfg.get("target_process") or "").lower())

    def _con_app(self, what: str, name: str) -> list[dict[str, Any]]:
        wanted = name.lower().strip("\"'")
        self._refresh_windows()
        with self.cfg_lock:
            mine = {str(a).lower() for a in self.cfg.get("selected_apps") or []}
        known = {t.process_name.lower(): t.display_name.lower() for t in self._all_targets}
        among = mine if what == "remove" else set(known)
        exact = [a for a in among if wanted in (a, a.removesuffix(".exe"), known.get(a, ""))]
        found = exact or sorted(a for a in among if wanted in a or wanted in known.get(a, ""))
        if not found and what == "add" and re.fullmatch(r"[\w .+()&-]{1,80}\.exe", wanted):
            found = [wanted]   # (not open now: muted once it is)
        if not found:
            if what == "remove":
                raise ConsoleError(say(T("GD Quiet isn't muting an app called {0}. The ones it mutes: {1}"), name, cmd("apps"), tone="bad"))
            raise ConsoleError(say(T("No open app is called {0}. Open it first, or type its file's name, like {1}."), name, "spotify.exe", tone="bad"))
        if len(found) > 1:
            raise ConsoleError(say(T("More than one app has {0} in its name. Which one?"), name, tone="bad"),
                               {"kind": "try", "t": "", "cmds": [f"apps {what} {a}" for a in found[:6]]})
        app = found[0]
        if what == "add" and self._con_is_game(app):
            raise ConsoleError(say(T("That's Geometry Dash itself: GD Quiet only mutes other apps."), tone="bad"))
        if (what == "add") == (app in mine):
            return [say(T("{0} is already muted by GD Quiet."), app)]
        self.toggle_app(app)
        return [say(T("GD Quiet now mutes {0} too.") if what == "add" else T("GD Quiet doesn't mute {0} any more."), app, tone="good")]

    # ---- levels and rules ----

    def _con_level(self, _rest: str) -> list[dict[str, Any]]:
        key = self._active_level_key
        level = next((r for r in self._levels_state(self._snapshot_cfg()) if key and r["key"] == key), None)
        values = self._rule_values()
        name = str((level or {}).get("name") or values["level.name"] or "")
        if not name:
            return [say(T("GD Quiet hasn't seen you in a level yet."))]
        difficulty = str((level or {}).get("difficulty_name") or values["level.difficulty_name"] or "")
        pairs: list[tuple[str, Any]] = [(T("Playing now") if self._in_level_now() else T("Last played"), name)]
        if values["level.id"]:
            pairs.append((T("Level ID"), str(values["level.id"])))
        if difficulty:
            pairs.append((T("Difficulty"), tr(difficulty)))
        if level is None:
            return [rows(*pairs), say(T("It isn't on your Levels tab yet."), tone="hint")]
        pairs += [(T("Best"), f"{level['best']:g}%"), (T("Attempts"), int(level["attempts"])),
                  (T("Mutes at"), self._con_level_pct(level) or tr(T("No % of its own"))), (T("Its settings"), lamp(level["enabled"]))]
        return [rows(*pairs)]

    @staticmethod
    def _con_level_pct(level: dict[str, Any]) -> str:
        pct = level["threshold"] if level["threshold"] is not None else level["cat_threshold"]
        return "" if pct is None else f"{pct:g}%"

    def _con_levels(self, rest: str) -> list[dict[str, Any]]:
        every = self._levels_state(self._snapshot_cfg())
        text = rest.casefold()
        found = [r for r in every if text in r["name"].casefold() or (text and text == r["level_id"])]
        if not every:
            return [say(T("No levels yet. They're added as you play them."))]
        if not found:
            raise ConsoleError(say(T("None of your levels has {0} in its name."), rest, tone="bad"))
        parts = [table((T("On"), T("Level"), T("Mutes at"), T("Best"), T("Attempts")), [[
            lamp(r["enabled"], " "), r["name"], self._con_level_pct(r), f"{r['best']:g}%", int(r["attempts"]),
        ] for r in found[:LEVEL_ROWS]], right=(2, 3, 4))]
        if len(found) > LEVEL_ROWS:
            parts.append(say(T("And {0} more. Type part of a name to find one: {1}"), str(len(found) - LEVEL_ROWS), cmd("levels "), tone="hint"))
        return parts

    def _con_rules(self, rest: str) -> list[dict[str, Any]]:
        what, _, name = rest.partition(" ")
        what, name = what.lower(), name.strip()
        with self.cfg_lock:
            mine = [r for r in self.cfg.get("rules") or [] if isinstance(r, dict)]
            on = bool(self.cfg.get("rules_enabled", True))
        if what in ("on", "off") and not name:
            self.set_setting("rules_enabled", what == "on")
            return [say(T("Your rules are on.") if what == "on" else T("Your rules are off."), tone="good")]
        if what == "run" and name:
            rule = next((r for r in mine if str(r.get("name") or "").lower() == name.lower()), None)
            if rule is None:
                raise ConsoleError(say(T("There's no rule called {0}. Yours: {1}"), name, cmd("rules"), tone="bad"))
            if not self._rule_fire(rule, self._rule_values(), by_hand=True):
                return [say(T("{0} had nothing to do: what it checks for isn't true right now."), str(rule.get("name")))]
            return [say(T("Ran {0}."), str(rule.get("name")), tone="good")]
        if rest:
            raise ConsoleError(say(T("Type {0} and a rule's name, {1} or {2}."), cmd("rules run "), cmd("rules on"), cmd("rules off"), tone="bad"))
        if not mine:
            return [say(T("No rules yet. Make one on {0}."), tab("rules"))]
        parts = [table((T("On"), T("Rule"), ""), [[lamp(r.get("enabled", True), " "), str(r.get("name") or ""),
                                                   {"cmd": f"rules run {r.get('name')}", "t": T("Run now")}] for r in mine])]
        if not on:
            parts.append(say(T("They're all turned off: {0}"), cmd("rules on"), tone="hint"))
        return parts

    def _con_profiles(self, rest: str) -> list[dict[str, Any]]:
        what, _, name = rest.partition(" ")
        if not self._setups_on():
            return [say(T("Setup profiles are off. Turn them on in {0}."), tab("settings"))]
        mine = self._setups()
        if what.lower() == "use" and name.strip():
            found = next((p for p in mine if p["name"].lower() == name.strip().lower()), None)
            if found is None:
                raise ConsoleError(say(T("There's no setup profile called {0}. Yours: {1}"), name.strip(), cmd("profiles"), tone="bad"))
            self.use_setup_profile(found["id"])
            return [say(T("Switched to {0}."), found["name"], tone="good")]
        if rest:
            raise ConsoleError(say(T("Type {0} and a profile's name."), cmd("profiles use "), tone="bad"))
        if not mine:
            return [say(T("No setup profiles yet. Save one in {0}."), tab("settings"))]
        with self.cfg_lock:
            active = self.cfg.get("setup_profile_active")
        return [table((T("In use"), T("Profile"), ""), [[lamp(p["id"] == active, " "), p["name"],
                                                         {"cmd": f"profiles use {p['name']}", "t": T("Switch to it")}] for p in mine])]

    # ---- GD Quiet ----

    def _con_version(self, _rest: str) -> list[dict[str, Any]]:
        launcher = ""
        exe = launcher_path()
        if exe is not None:
            try:
                launcher = (exe.parent / "launcher_version.txt").read_text(encoding="utf-8").strip()[:20]
            except OSError:
                pass
        build = sys.getwindowsversion().build
        pairs: list[tuple[str, Any]] = [("GD Quiet", APP_VERSION)]
        if launcher:
            pairs.append((T("Launcher"), launcher))
        pairs += [(T("Add-ons running"), str(len(self._addon_parts))), ("Windows", f"{'11' if build >= 22000 else '10'} ({build})")]
        return [rows(*pairs)]

    def _con_ask(self, rest: str) -> list[dict[str, Any]]:
        if len(rest) > MAX_ASK:   # (never cut: half a question helps nobody)
            raise ConsoleError(say(T("That's too long: {0} characters at most, and it has {1}."), str(MAX_ASK), str(len(rest)), tone="bad"))
        if len(rest) < 10:
            return [say(T("Write your question after it, in a few words more: {0}"), "ask why doesn't it mute my browser?", tone="hint")]
        if not self.auth.user_id():
            raise ConsoleError(say(T("Sign in with Discord first (Settings › Discord account)."), tone="bad"))
        done = self.help_ask(rest if len(rest) <= 90 else f"{rest[:87]}...", rest, False)
        if not done["ok"]:
            raise ConsoleError(say(done["message"], tone="bad"))
        return [say(T("Asked! Answers show up here, and in the GD Quiet Discord."), tone="good"), say(T("Your questions: {0}"), tab("report"), tone="hint")]

    def _con_addons(self, _rest: str) -> list[dict[str, Any]]:
        running = {str(e["id"]): e for e in addons.loaded}
        have = {**{i: str(e["version"]) for i, e in running.items()}, **self._installed_addons()}
        if not have:
            return [say(T("No add-ons yet. They're on {0}."), tab("addons"))]
        lines = []
        for addon_id, version in sorted(have.items()):
            on = addon_id in self._addon_parts and addon_id not in addons.problems
            entry = running.get(addon_id) or {}
            name = str((entry.get("manifest") or {}).get("name") or addon_id)
            why = tr(addons.problems[addon_id]) if addon_id in addons.problems else tr(T("Running") if on else T("After a restart"))
            lines.append([lamp(on, " "), name, str(entry.get("version") or version), why])
        return [table((T("On"), T("Add-on"), T("Version"), ""), lines)]

    def _con_perf(self, _rest: str) -> list[dict[str, Any]]:
        import psutil

        me = psutil.Process()
        try:
            window = [p for p in me.children(recursive=True) if "webview" in p.name().lower()]
        except psutil.Error:
            window = []
        for p in (me, *window):
            try:
                p.cpu_percent(None)
            except psutil.Error:
                pass
        time.sleep(PERF_LOOK_S)

        def used(some: list[Any]) -> tuple[str, str]:
            cpu = memory = 0.0
            for p in some:
                try:
                    cpu += p.cpu_percent(None)
                    memory += p.memory_full_info().uss
                except (psutil.Error, OSError):
                    pass
            return f"{cpu / (os.cpu_count() or 1):.1f}%", f"{memory / 1048576:,.0f} MB"

        with self.reading_lock:
            reading = self._latest_reading
        speed = self.get_performance()
        fps = speed.get("current_fps")
        parts = [table(("", T("Processor"), T("Memory")), [["GD Quiet", *used([me])], [tr(T("Its window")), *used(window)]], right=(1, 2))]
        pairs: list[tuple[str, Any]] = []
        if reading is not None and reading.scan_ms:
            pairs.append((T("Reading the % takes"), f"{reading.scan_ms:.1f} ms"))
        pairs.append(("Geometry Dash", f"{fps:g} FPS" if fps is not None else tr(T("Its FPS shows while you play, with game memory on"))))
        return [*parts, rows(*pairs)]

    def _con_errors(self, _rest: str) -> list[dict[str, Any]]:
        try:
            with (app_data_dir() / "gdquiet.log").open("rb") as file:
                file.seek(0, os.SEEK_END)
                file.seek(max(0, file.tell() - LOG_TAIL))
                text = file.read().decode("utf-8", errors="replace")
        except OSError:
            text = ""
        found = re.findall(r"^(\d{4}-\d\d-\d\d \d\d:\d\d:\d\d) (?:WARNING|ERROR|CRITICAL) *(.*)$", text, re.MULTILINE)[-ERROR_LINES:]
        if not found:
            return [say(T("No problems written down lately."))]
        # (What it says is for a bug report: English, as in the log, without your folders.)
        return [table((T("When"), T("What happened")), [[when(datetime.fromisoformat(at).timestamp(), day=True), scrub_paths(what.rstrip())[:300]]
                                                        for at, what in reversed(found)]),
                say(T("Something not working? Send a report from {0}."), tab("report"), tone="hint")]

    def _con_update(self, rest: str) -> list[dict[str, Any]]:
        if rest and rest.lower() != "install":
            raise ConsoleError(say(T("Type {0} to look for a new version, or {1} to install it."), cmd("update"), cmd("update install"), tone="bad"))
        if self._updating:
            return [say(T("An update is being installed right now."))]
        if rest:
            info = self._pending_update
            if info is None or not info.update_available:
                raise ConsoleError(say(T("There's no new version to install. Look for one: {0}"), cmd("update"), tone="bad"))
            self.install_pending_update()
            return [say(T("Downloading GD Quiet {0}. It closes and opens again when it's ready."), info.latest_version, tone="good")]
        self._check_updates_sync(silent=False)
        info = self._pending_update
        if info is not None and info.update_available:
            return [say(T("GD Quiet {0} is out. You have {1}."), info.latest_version, APP_VERSION, tone="good"),
                    say(T("Install it: {0}"), cmd("update install"), tone="hint")]
        if self._footer_message.startswith(("Update check failed", "Couldn't check")):
            raise ConsoleError(say(self._footer_message, tone="bad"))
        return [say(T("You have the newest version: {0}."), APP_VERSION, tone="good")]

    def _con_restart(self, _rest: str) -> list[dict[str, Any]]:
        problem = self.restart_app()
        if problem:
            raise ConsoleError(say(problem, tone="bad"))
        return [say(T("GD Quiet is closing, and opens again in a moment."), tone="good")]
