"""GD Quiet Watcher: keeps track of what you play while GD Quiet is closed (off until you turn
it on in Settings and agree to its terms).

It's a program of its own (GDQuietWatcher.exe, gdquiet_background.py), so Task Manager shows
it by name. While GD Quiet is open it stands by; while GD Quiet is closed and Geometry Dash is
open it reads the level, the % and Geometry Dash's own attempts and best from the game's memory
(memory_reader.py: read only), the way GD Quiet does, and notes when Geometry Dash was opened and
closed. It writes one file with them:

    %APPDATA%\\GDQuiet\\background\\played.jsonl      one line for each run, level and time it was open

When GD Quiet opens it takes that file and adds it to your levels, runs, deaths, goals, play time
and GD Replay (app_background.py). It never mutes, deafens, presses keys or runs rules, and never sends
what's played anywhere.

With "Messages while GD Quiet is closed" on (off until the player turns that on as well) it also shows
friends' messages and reminders: friend_watch.py (with live_line.py), the only part that goes online or
shows a window, and only loaded then.

`allowed()` is asked before anything else, each time it starts and whenever the settings change:
without the player's agreement to the terms as they are now, it closes.
"""

from __future__ import annotations

import ctypes
import json
import os
import time
from ctypes import wintypes
from pathlib import Path
from typing import Any, Callable, NamedTuple

from memory_reader import LevelInfo
from play_time import FIRST_AT, LAST_AT, LONGEST_S, Watching
from run_tracker import RunTracker

# Raised when the terms change (background-terms in app/ui/index.html): it then stays closed
# until the player has agreed to the new ones.
TERMS_VERSION = 4

_NAMES = os.environ.get("GDQUIET_TEST_NAMES", "")   # (tests run whole copies next to a real one)
MUTEX = "Local\\GDQuiet.Background" + _NAMES          # held while it runs (launcher.py has these two too)
STOP_EVENT = "Local\\GDQuiet.Background.Stop" + _NAMES
APP_MUTEX = "Local\\GDQuiet.SingleInstance" + _NAMES  # held by an open GD Quiet (single_instance.py)

PLAYED_FILE = "played.jsonl"
TAKEN_FILE = "played.taken.jsonl"   # GD Quiet is adding this one (played.taken-1.jsonl...: more than one was left)
STATUS_FILE = "status.json"
LOG_FILE = "background.log"
MAX_PLAYED_BYTES = 8 * 1024 * 1024  # (about 60,000 runs) past it only the levels' own numbers are kept
MAX_LOG_BYTES = 64 * 1024

PERCENT_EVERY_S = 0.1       # in a level
LEVEL_EVERY_S = 0.5
LEVEL_TRIES = 6             # a level that can't be read (after a game update, say): then less and less often
LEVEL_WAIT_MAX_S = 15.0
MENU_EVERY_S = 0.5
CANT_READ_EVERY_S = 2.0
LOOK_FOR_GAME_S = 4.0       # Geometry Dash closed: is it open now?
STAND_BY_S = 1.5            # GD Quiet open: has it closed?
LOOK_AROUND_S = 0.5         # while playing: was GD Quiet opened, or this turned off?
NUMBERS_EVERY_S = 60.0      # a level's own numbers, while it's being played
OPEN_EVERY_S = 120.0        # Geometry Dash still open: written now and then, for when the PC is switched off
JUST_ENTERED_S = 5.0        # (as app_screen._follow_runs)


def data_folder() -> Path:
    """GD Quiet's folder (config.app_data_dir; not asked there, so none of what the settings can
    turn on is even loaded here)."""
    return Path(os.environ.get("APPDATA") or str(Path.home())) / "GDQuiet"


def folder() -> Path:
    return data_folder() / "background"


def settings_path() -> Path:
    return data_folder() / "config.json"


def read_settings() -> dict[str, Any]:
    try:
        data = json.loads(settings_path().read_text(encoding="utf-8"))
        return data if isinstance(data, dict) else {}
    except (OSError, ValueError):
        return {}


def allowed(settings: dict[str, Any] | None = None) -> bool:
    """The player turned it on, and agreed to the terms as they are now."""
    settings = read_settings() if settings is None else settings
    return settings.get("background_on") is True and settings.get("background_terms") == TERMS_VERSION


# What it notes, each with a switch of its own in Settings > GD Quiet Watcher (all on, as in its terms).
KEEPS = {"run": "background_runs", "level": "background_numbers", "time": "background_time", "open": "background_open"}
FROM_MEMORY = frozenset({"run", "level", "time"})   # with none of these on, it doesn't read the game's memory at all


def wanted(settings: dict[str, Any]) -> frozenset[str]:
    return frozenset(what for what, key in KEEPS.items() if settings.get(key, True) is not False)


LONGEST_PAUSE_S = 48 * 3600   # (until tomorrow, at most: past this the PC's clock was changed, and it goes on)


def paused_until(settings: dict[str, Any], now: float | None = None) -> int:
    """When it goes on again (seconds since 1970) while it's paused; 0 when it isn't."""
    until, now = settings.get("background_paused_until"), time.time() if now is None else now
    if isinstance(until, bool) or not isinstance(until, (int, float)) or not now < until <= now + LONGEST_PAUSE_S:
        return 0
    return int(until)


# ---- the file ----


def write_line(entry: dict[str, Any], where: Path | None = None) -> None:
    """Add one line. Opened and closed each time, so GD Quiet can take the file at any moment
    and nothing is lost if the PC is switched off."""
    path = (where or folder()) / PLAYED_FILE
    try:
        if entry.get("what") == "run" and path.is_file() and path.stat().st_size > MAX_PLAYED_BYTES:
            return
        path.parent.mkdir(parents=True, exist_ok=True)
        with path.open("a", encoding="utf-8") as out:
            out.write(json.dumps(entry, ensure_ascii=False, separators=(",", ":")) + "\n")
    except OSError:
        pass


def _text(value: Any) -> str:
    return " ".join(str(value).split())[:120] if isinstance(value, str) else ""


def _number(value: Any, low: float, high: float) -> float | None:
    if isinstance(value, bool) or not isinstance(value, (int, float)) or not low <= value <= high:
        return None
    return float(value)


def clean_line(line: str) -> dict[str, Any] | None:
    """A line as GD Quiet reads it back, or None if it makes no sense (a damaged file)."""
    try:
        raw = json.loads(line)
    except ValueError:
        return None
    if not isinstance(raw, dict):
        return None
    what, at = raw.get("what"), _number(raw.get("at"), FIRST_AT, LAST_AT)
    if what == "open":
        start, end = _number(raw.get("from"), FIRST_AT, LAST_AT), _number(raw.get("to"), FIRST_AT, LAST_AT)
        if at is None or start is None or end is None or not 0 < end - start <= LONGEST_S:
            return None
        return {"what": what, "at": int(at), "from": int(start), "to": int(end)}
    level_id, name = _number(raw.get("id"), 0, 2e9), _text(raw.get("level"))
    if what not in ("run", "level", "time") or at is None or level_id is None or not (name or level_id):
        return None
    out: dict[str, Any] = {"what": what, "at": int(at), "id": int(level_id), "level": name}
    if what == "run":
        start, end = _number(raw.get("from"), 0, 100), _number(raw.get("to"), 0, 100)
        if start is None or end is None or end < start:
            return None
        return {**out, "from": start, "to": end, "done": raw.get("done") is True, "full": raw.get("full") is True}
    if what == "time":
        seconds = _number(raw.get("seconds"), 0, 7 * 86400)
        return {**out, "seconds": int(seconds)} if seconds else None
    for key, high in (("attempts", 2e9), ("best", 100), ("practice", 100), ("stars", 30)):
        value = _number(raw.get(key), 0, high)
        out[key] = None if value is None else int(value)
    out["difficulty"] = _text(raw.get("difficulty"))
    return out


def _taken_files(where: Path | None = None) -> list[Path]:
    try:
        return sorted((where or folder()).glob("played.taken*.jsonl"), key=lambda p: (len(p.name), p.name))   # (oldest first)
    except OSError:
        return []


def something_waiting(where: Path | None = None) -> bool:
    """Is there anything GD Quiet hasn't added yet?"""
    return ((where or folder()) / PLAYED_FILE).is_file() or bool(_taken_files(where))


class Batch(NamedTuple):
    """One file of what was written. `id` is what's in it: GD Quiet notes that with the runs it
    adds, so the same file found again isn't added twice."""
    path: Path
    id: str
    entries: list[dict[str, Any]]


def take(where: Path | None = None) -> list[Batch]:
    """GD Quiet takes what was written: the file is moved aside (the next line starts a new one)
    and read. `taken()` once it's all been added; until then it's there again next time. A file
    that can't be read isn't in the answer: it stays for next time.

    One left from last time (GD Quiet closed before it was done) stays as it is and is read too.
    A file is only ever moved, never copied into another: a copy whose original then couldn't
    be deleted would be the same runs twice."""
    import hashlib   # (here: only GD Quiet takes the file, the program itself never needs it)

    base = where or folder()
    played = base / PLAYED_FILE
    for _ in range(20):
        if not played.is_file():
            break
        aside, n = base / TAKEN_FILE, 0
        while aside.exists():
            n += 1
            aside = base / f"played.taken-{n}.jsonl"
        try:
            played.rename(aside)
            break
        except OSError:
            time.sleep(0.05)      # (a line being written at this very moment, or an antivirus looking at it)
    batches = []
    for path in _taken_files(base):
        for _ in range(20):
            try:
                data = path.read_bytes()
            except OSError:
                time.sleep(0.05)
                continue
            lines = data.decode("utf-8", errors="replace").splitlines()
            batches.append(Batch(path, hashlib.sha256(data).hexdigest()[:24], [e for e in map(clean_line, lines) if e is not None]))
            break
    return batches


def taken(batches: list[Batch]) -> bool:
    """These have been added and saved: gone. Only these: one that couldn't be read is still to
    be added. A file something else has open for a moment is tried again, then emptied instead."""
    paths = [batch.path for batch in batches]
    for path in paths:
        for _ in range(20):
            try:
                path.unlink(missing_ok=True)
                break
            except OSError:
                time.sleep(0.05)
        else:
            try:
                path.write_text("", encoding="utf-8")
            except OSError:
                pass
    return all(path.stat().st_size == 0 for path in paths if path.exists())


def forget(where: Path | None = None) -> None:
    """Delete what it wrote about itself. (What you played goes as GD Quiet adds it: any still
    here hasn't been added yet.)"""
    base = where or folder()
    for path in [base / name for name in (STATUS_FILE, LOG_FILE)]:
        try:
            path.unlink(missing_ok=True)
        except OSError:
            pass


def waiting_runs(where: Path | None = None) -> int:
    """How many runs are waiting for GD Quiet to add them."""
    try:
        with ((where or folder()) / PLAYED_FILE).open(encoding="utf-8", errors="replace") as lines:
            return sum('"what":"run"' in line for line in lines)
    except OSError:
        return 0


# ---- what's read, into lines ----


class Recorder:
    """Turns what's read from Geometry Dash into lines: each run, each level's own numbers, how
    long you were in it, and from when to when Geometry Dash was open. The same RunTracker as
    GD Quiet decides what a run is."""

    def __init__(self, write: Callable[[dict[str, Any]], None] = write_line, wall: Callable[[], float] = time.time,
                 clock: Callable[[], float] = time.monotonic) -> None:
        self._write, self._wall, self._clock = write, wall, clock
        self.wanted = frozenset(KEEPS)   # (`wanted()`: what the player left on)
        self.runs = RunTracker()
        self.info: LevelInfo | None = None
        self._entered_at = 0.0
        self._menu_at = -1e9
        self._numbers: tuple[Any, ...] = ()
        self._numbers_at = 0.0
        self.session = Watching()
        self._open_at = 0.0

    @staticmethod
    def _same(a: LevelInfo | None, b: LevelInfo | None) -> bool:
        return a is not None and b is not None and (a.level_id, a.name) == (b.level_id, b.name)

    def _line(self, what: str, info: LevelInfo, **more: Any) -> None:
        if what in self.wanted:
            self._write({"at": int(self._wall()), "what": what, "level": info.name, "id": int(info.level_id or 0), **more})

    def _write_numbers(self) -> None:
        """The level's own numbers, if they changed since they were last written."""
        info = self.info
        if info is None:
            return
        numbers = (info.level_id, info.name, info.attempts, info.best, info.practice_best, info.stars, info.difficulty)
        self._numbers_at = self._clock()
        if numbers != self._numbers:
            self._numbers = numbers
            self._line("level", info, attempts=info.attempts, best=info.best, practice=info.practice_best, stars=info.stars,
                       difficulty=info.difficulty or "")

    def level(self, info: LevelInfo) -> None:
        """The level being played, as just read."""
        now = self._clock()
        if not self._same(info, self.info):
            self.leave()
            self.info, self._entered_at = info, now
            self._write_numbers()
            return
        self.info = info
        if now - self._numbers_at >= NUMBERS_EVERY_S:
            self._write_numbers()

    def percent(self, pct: float | None) -> None:
        """The % on screen, as just read."""
        info = self.info
        if info is None or pct is None:
            return
        now = self._clock()
        for event in self.runs.update(f"{info.level_id}:{info.name}", pct, now, entered_level=now - self._menu_at < JUST_ENTERED_S):
            # (As app_runs._record_run: a run whose start isn't known isn't one, and a completed
            # one was counted when it was completed.)
            start, done = event.get("start"), event["type"] == "complete"
            if start is None or (event["type"] == "run_end" and event.get("completed")):
                continue
            self._line("run", info, **{"from": round(float(start), 2), "to": 100.0 if done else round(float(event["peak"]), 2)},
                       done=done, full=event.get("full") is True)

    def menu(self) -> None:
        """In Geometry Dash's menus."""
        self.leave()
        self._menu_at = self._clock()

    def leave(self) -> None:
        """Out of the level (or the game closed, or GD Quiet was opened): what's left to write."""
        info = self.info
        if info is None:
            return
        self._write_numbers()
        seconds = int(self._clock() - self._entered_at)
        if seconds >= 1:
            self._line("time", info, seconds=seconds)
        self.info = None
        # Written again next time, changed or not: GD Quiet may have taken the file by then, and
        # attempts are counted from the first number in it.
        self._numbers = ()
        self.runs = RunTracker()   # (the run cut short isn't one)

    def game(self, is_open: bool) -> None:
        """Is Geometry Dash open, as just looked at? Written as from when to when: once it isn't
        (or GD Quiet was opened, or the PC slept), and every now and then while it is."""
        now, clock = self._wall(), self._clock()
        if is_open and not self.session.going:
            self._open_at = clock
        ended = self.session.open(now) if is_open else self.session.closed()
        if ended is None and clock - self._open_at >= OPEN_EVERY_S:
            ended = self.session.so_far()
        if ended is not None:
            self._open_at = clock
            if "open" in self.wanted:
                self._write({"at": int(now), "what": "open", "from": ended[0], "to": ended[1]})


# ---- Windows ----


def _kernel32() -> Any:
    k32 = ctypes.WinDLL("kernel32", use_last_error=True)
    for name, back, takes in (
        ("CreateMutexW", wintypes.HANDLE, [ctypes.c_void_p, wintypes.BOOL, wintypes.LPCWSTR]),
        ("OpenMutexW", wintypes.HANDLE, [wintypes.DWORD, wintypes.BOOL, wintypes.LPCWSTR]),
        ("CreateEventW", wintypes.HANDLE, [ctypes.c_void_p, wintypes.BOOL, wintypes.BOOL, wintypes.LPCWSTR]),
        ("OpenEventW", wintypes.HANDLE, [wintypes.DWORD, wintypes.BOOL, wintypes.LPCWSTR]),
        ("SetEvent", wintypes.BOOL, [wintypes.HANDLE]),
        ("ResetEvent", wintypes.BOOL, [wintypes.HANDLE]),
        ("WaitForSingleObject", wintypes.DWORD, [wintypes.HANDLE, wintypes.DWORD]),
        ("ReleaseMutex", wintypes.BOOL, [wintypes.HANDLE]),
        ("CloseHandle", wintypes.BOOL, [wintypes.HANDLE]),
        ("CreateToolhelp32Snapshot", wintypes.HANDLE, [wintypes.DWORD, wintypes.DWORD]),
        ("GetCurrentProcess", wintypes.HANDLE, []),
        ("SetPriorityClass", wintypes.BOOL, [wintypes.HANDLE, wintypes.DWORD]),
    ):
        function = getattr(k32, name)
        function.restype, function.argtypes = back, takes
    return k32


def _exists(name: str) -> bool:
    """Is there a program holding that mutex? (Looked at and let go straight away: holding on to
    GD Quiet's would make the launcher think it's still open.)"""
    k32 = _kernel32()
    handle = k32.OpenMutexW(0x00100000, False, name)   # SYNCHRONIZE
    if handle:
        k32.CloseHandle(handle)
    return bool(handle)


def gd_quiet_open() -> bool:
    return _exists(APP_MUTEX)


def running() -> bool:
    """Is GD Quiet Watcher running?"""
    return _exists(MUTEX)


def ask_to_close(timeout_s: float = 6.0) -> bool:
    """Close GD Quiet Watcher, and wait until it has. True once it isn't running."""
    k32 = _kernel32()
    event = k32.OpenEventW(0x0002, False, STOP_EVENT)   # EVENT_MODIFY_STATE
    if event:
        k32.SetEvent(event)
        k32.CloseHandle(event)
    end = time.monotonic() + timeout_s
    while running():
        if time.monotonic() > end:
            return False
        time.sleep(0.05)
    return True


class _ProcessEntry(ctypes.Structure):
    _fields_ = [("dwSize", wintypes.DWORD), ("cntUsage", wintypes.DWORD), ("th32ProcessID", wintypes.DWORD),
                ("th32DefaultHeapID", ctypes.c_size_t), ("th32ModuleID", wintypes.DWORD), ("cntThreads", wintypes.DWORD),
                ("th32ParentProcessID", wintypes.DWORD), ("pcPriClassBase", ctypes.c_long), ("dwFlags", wintypes.DWORD),
                ("szExeFile", ctypes.c_wchar * 260)]


def find_process(name: str) -> int | None:
    """A running program's process id by its exe's name (a list of names from Windows: about a
    millisecond, where going through every process takes thirty)."""
    k32, wanted = _kernel32(), name.lower()
    snap = k32.CreateToolhelp32Snapshot(0x00000002, 0)   # TH32CS_SNAPPROCESS
    if not snap or snap == wintypes.HANDLE(-1).value:
        return None
    try:
        entry = _ProcessEntry()
        entry.dwSize = ctypes.sizeof(entry)
        more = k32.Process32FirstW(wintypes.HANDLE(snap), ctypes.byref(entry))
        while more:
            if entry.szExeFile.lower() == wanted:
                return int(entry.th32ProcessID)
            more = k32.Process32NextW(wintypes.HANDLE(snap), ctypes.byref(entry))
    finally:
        k32.CloseHandle(snap)
    return None


def _step_back(k32: Any) -> None:
    """Never in the game's way: below normal priority, and Windows' efficiency mode."""
    class Throttling(ctypes.Structure):
        _fields_ = [("Version", wintypes.ULONG), ("ControlMask", wintypes.ULONG), ("StateMask", wintypes.ULONG)]

    me = k32.GetCurrentProcess()
    k32.SetPriorityClass(me, 0x00004000)   # BELOW_NORMAL_PRIORITY_CLASS
    try:
        state = Throttling(1, 1, 1)        # PROCESS_POWER_THROTTLING_EXECUTION_SPEED
        k32.SetProcessInformation(me, 4, ctypes.byref(state), ctypes.sizeof(state))
    except Exception:
        pass   # (Windows 10 before it had it)


def log_line(text: str) -> None:
    try:
        path = folder() / LOG_FILE
        path.parent.mkdir(parents=True, exist_ok=True)
        old = path.read_text(encoding="utf-8", errors="replace") if path.is_file() else ""
        path.write_text(old[-MAX_LOG_BYTES // 2:] if len(old) > MAX_LOG_BYTES else old, encoding="utf-8")
        with path.open("a", encoding="utf-8") as out:
            out.write(f"{time.strftime('%Y-%m-%d %H:%M:%S')} {text}\n")
    except OSError:
        pass


def read_status() -> dict[str, Any]:
    """What it last said about itself: {"version", "state", "message", "at"}."""
    try:
        data = json.loads((folder() / STATUS_FILE).read_text(encoding="utf-8"))
        return data if isinstance(data, dict) else {}
    except (OSError, ValueError):
        return {}


# ---- the program ----


class Background:
    """The program: stands by while GD Quiet is open, looks for Geometry Dash now and then, and
    keeps track while it's played."""

    def __init__(self, version: str = "") -> None:
        self.version = version
        self.k32 = _kernel32()
        self.mutex: Any = None
        self.stop: Any = None
        self.recorder = Recorder()
        self.reader: Any = None
        self.said = ("", "")   # what status.json says
        self._settings_seen: Any = None
        self._settings: dict[str, Any] = {}
        self._level_read_at = 0.0
        self._level_misses = 0   # reads in a row that didn't give the level
        self._game_seen_at = 0.0
        self._game_open = False
        self.messages: Any = None   # (friend_watch.FriendMessages, once they're turned on)
        self._launcher_noted = Path(os.environ.get("LOCALAPPDATA") or str(Path.home() / "AppData" / "Local")) / "GDQuiet" / "launcher.txt"
        self._launcher_seen = self._launcher_started_at()

    # ---- starting and closing ----

    def claim(self) -> bool:
        """True if this is the only one."""
        handle = self.k32.CreateMutexW(None, True, MUTEX)
        if not handle or ctypes.get_last_error() == 183:   # ERROR_ALREADY_EXISTS
            if handle:
                self.k32.CloseHandle(handle)
            return False
        self.mutex = handle
        self.stop = self.k32.CreateEventW(None, True, False, STOP_EVENT)
        self.k32.ResetEvent(self.stop)   # (one left set by asking the last one to close)
        return True

    def release(self) -> None:
        for handle in (self.stop, self.mutex):
            if handle is self.mutex and handle:
                self.k32.ReleaseMutex(handle)
            if handle:
                self.k32.CloseHandle(handle)
        self.stop = self.mutex = None

    def wait(self, seconds: float) -> bool:
        """Sleep, unless it's asked to close: then True, straight away."""
        return self.k32.WaitForSingleObject(self.stop, max(0, int(seconds * 1000))) == 0

    def still_allowed(self) -> bool:
        """The settings are read again whenever they change: turned off means closed."""
        try:
            stat = settings_path().stat()
            seen: Any = (stat.st_mtime_ns, stat.st_size)
        except OSError:
            seen = None
        if seen != self._settings_seen:
            for _ in range(5):   # (being saved at this very moment)
                self._settings = read_settings()
                if self._settings:
                    break
                time.sleep(0.05)
            self._settings_seen = seen
        return allowed(self._settings)

    def _launcher_started_at(self) -> int:
        """When the launcher was last started: every launcher notes where it is as it starts."""
        try:
            return self._launcher_noted.stat().st_mtime_ns
        except OSError:
            return 0

    def make_way(self) -> bool:
        """A launcher from before version 11 was started (GD Quiet is opening): close. Those don't
        ask this program to, and couldn't replace the app's folder (an update) while it runs from
        there. GD Quiet starts it again."""
        started_at = self._launcher_started_at()
        if started_at == self._launcher_seen:
            return False
        self._launcher_seen = started_at
        try:
            launcher = Path(self._launcher_noted.read_text(encoding="utf-8").strip())
            return int((launcher.parent / "launcher_version.txt").read_text(encoding="utf-8").strip()) < 11
        except (OSError, ValueError):
            return True   # (as old as they get: they had no version yet)

    def say(self, state: str, message: str = "") -> None:
        if (state, message) == self.said:
            return
        self.said = (state, message)
        try:
            path = folder() / STATUS_FILE
            path.parent.mkdir(parents=True, exist_ok=True)
            fresh = path.with_name(path.name + ".new")
            fresh.write_text(json.dumps({"version": self.version, "state": state, "message": message, "at": int(time.time())}), encoding="utf-8")
            fresh.replace(path)
        except OSError:
            pass

    # ---- friends' messages (only with their own switch on) ----

    def _follow_messages(self, now: bool = True) -> None:
        """`now`: it's its turn (GD Quiet is closed, and it isn't paused)."""
        on = now and self._settings.get("background_messages") is True
        stored = str(self._settings.get("background_messages_key_enc") or "") if on else ""
        if self.messages is None:
            if not stored:
                return
            from friend_watch import FriendMessages

            self.messages = FriendMessages(self.version, note=log_line)
            self.messages.settings = lambda: self._settings
            self.messages.game = lambda: find_process(str(self._settings.get("target_process") or "geometrydash.exe"))
        free = not self._game_open or (self.reader is not None and self.reader.in_level is False)
        self.messages.follow(stored, self._game_open, free)

    # ---- the three things it does ----

    def _stop_reading(self) -> None:
        self.recorder.leave()
        self.recorder.game(False)
        if self.reader is not None:
            self.reader.close()
            self.reader = None

    def _read(self) -> float:
        """One look at Geometry Dash. How long until the next one."""
        reader, recorder = self.reader, self.recorder
        now = time.monotonic()
        pct = reader.read_percent()
        # (Looking for a level's fields searches a lot of memory: never ten times a second.)
        wait = min(LEVEL_WAIT_MAX_S, LEVEL_EVERY_S * 2 ** max(0, self._level_misses - LEVEL_TRIES))
        if now - self._level_read_at >= wait:
            self._level_read_at = now
            info = reader.read()
            self._level_misses = 0 if info is not None else min(self._level_misses + 1, 60)
            if info is not None:
                recorder.level(info)
        if reader.in_level is False:
            self._level_misses, self._level_read_at = 0, -1e9   # (the next level is read as soon as it's there)
            recorder.menu()
            self.say("watching")
            return MENU_EVERY_S
        if reader.in_level is None:
            self.say("watching", str(reader.message))
            return CANT_READ_EVERY_S
        recorder.percent(pct)
        self.say("playing")
        return PERCENT_EVERY_S

    def look(self) -> float:
        """What there is to do right now. How long until the next look, or -1 to close."""
        if not self.still_allowed() or self.make_way():
            return -1.0
        if gd_quiet_open():
            self._stop_reading()   # GD Quiet keeps track itself
            self._follow_messages(False)
            self.say("standby")
            return STAND_BY_S
        until = paused_until(self._settings)
        if until:
            self._stop_reading()   # nothing at all: it doesn't even look whether Geometry Dash is open
            self._follow_messages(False)
            self.say("paused")
            return min(LOOK_FOR_GAME_S, max(0.5, until - time.time()))
        game = str(self._settings.get("target_process") or "geometrydash.exe")
        self.recorder.wanted = wanted(self._settings)
        if not self.recorder.wanted & FROM_MEMORY:
            if self.reader is not None:
                self._stop_reading()
            looks = "open" in self.recorder.wanted or self._settings.get("background_messages") is True
            self._game_open = looks and find_process(game) is not None
            is_open = "open" in self.recorder.wanted and self._game_open
            self.recorder.game(is_open)
            self._follow_messages()
            self.say("watching" if is_open else "waiting")
            return STAND_BY_S if is_open else LOOK_FOR_GAME_S
        other = self.reader is None or self.reader.process_name != game.lower()
        now = time.monotonic()
        if other or now - self._game_seen_at >= LOOK_FOR_GAME_S:
            is_open = self._game_open = find_process(game) is not None
            if other or not is_open:
                self._stop_reading()
            if not is_open:
                self._follow_messages()
                self.say("waiting")
                return LOOK_FOR_GAME_S
            self._game_seen_at = now
            self.recorder.game(True)
        if other:
            from memory_reader import GameLevelReader

            self.reader = GameLevelReader(game, version=str(self._settings.get("memory_gd_version") or "auto"))
            self._level_read_at, self._level_misses = -1e9, 0
        self._follow_messages()
        return 0.0

    def run(self) -> int:
        """The program, until it's asked to close (or turned off)."""
        if not self.still_allowed() or not self.claim():
            return 0
        _step_back(self.k32)
        log_line(f"GD Quiet Watcher {self.version} started")
        try:
            troubles, looked_at = 0, -1e9
            while True:
                try:
                    now = time.monotonic()
                    pause = 0.0
                    if self.reader is None or now - looked_at >= LOOK_AROUND_S:
                        looked_at = now
                        pause = self.look()
                        if pause < 0:
                            break
                    if self.reader is not None and not pause:
                        pause = self._read()
                        if self.reader.status == "unavailable" and find_process(self.reader.process_name) is None:
                            self._stop_reading()   # Geometry Dash was closed
                    troubles = 0
                except Exception as exc:   # (never two programs fighting over a broken read: slower each time, then closed)
                    troubles += 1
                    log_line(f"trouble: {exc.__class__.__name__}: {exc}")
                    if troubles >= 10:
                        break
                    pause = min(60.0, 2.0 ** troubles)
                if self.wait(pause):
                    break
        finally:
            try:
                if self.messages is not None:
                    self.messages.close()
                self._stop_reading()
            finally:
                self.say("closed")
                log_line("closed")
                self.release()
        return 0
