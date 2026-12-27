"""GD Quiet launcher: what the Start menu, desktop and startup shortcuts open.

Like Steam's: the installer only installs this launcher (plus the app as it was
when the installer was built), and the installer never changes. Every time GD
Quiet is opened, the launcher:

1. Copies the app that came with the installer into place, if it's newer than
   the one there (a fresh install, or reinstalling over an older copy).
2. Asks GitHub for the newest release. If it's newer, it downloads that
   release's GDQuiet-App.zip, checks it against GitHub's SHA-256 for the file,
   and swaps it in. A failed or tampered download is thrown away and the
   installed version is kept.
3. Opens the app. With no internet (or GitHub down) it opens the installed one.

With automatic update checks turned off in Settings, step 2 only happens when
"Install update" is clicked in the app. It runs even while Geometry Dash is
open: GD Quiet isn't running yet, so nothing is muted that an update could
bring back.

One small window shows all of it, from the moment GD Quiet is opened until its own
window is up: checking, downloading (by the MB) and installing when there's an update,
then GD Quiet loading. If you closed GD Quiet a moment ago and it's still finishing, the
window waits for that first. GD Quiet says what it's loading itself (opening.py: its settings,
each tab, each add-on), through a small piece of shared memory this launcher names to it
in OPENING_ENV, so the bar follows what really happens. How long each step took on this
PC last time decides how much of the bar it gets, and 100% is the moment GD Quiet's own
window appears. Then that window is brought to the front (the launcher had the focus, so
closing it used to leave GD Quiet behind whatever was open before). Started with Windows,
nothing pops up unless there's an update to install.

GD Quiet (6.4.2+) updates this launcher itself: each app update carries the
newest launcher, and the app swaps it in once this has closed. So a fix here
reaches everyone, not only people who run a new installer.

The app lives in %LOCALAPPDATA%\\GDQuiet\\app, which is always writable even if
GD Quiet was installed somewhere that needs admin rights.

Changing this file changes the installer, which then has to be trusted by
Windows again (and resubmitted to Microsoft), so it stays small and stable. It
deliberately imports nothing from the app.

Arguments: anything not listed is passed on to the app (e.g. --autostart).
  --relaunch-after PID   wait for that GD Quiet to close first (in-app "Install update")
  --target-tag TAG       install exactly that release, even an older one (downgrade)
  --opening NAME PID     only the loading window, for a GD Quiet that's already starting: it
                         asks for one when an older launcher, which has none, opened it
"""

from __future__ import annotations

import hashlib
import json
import math
import os
import re
import shutil
import struct
import subprocess
import sys
import threading
import time
import urllib.request
import zipfile
from pathlib import Path
from typing import Any, Callable

# Raise this whenever this file changes: GD Quiet replaces an older launcher with the new one.
LAUNCHER_VERSION = 12

GITHUB_REPO = "PCRTest-processes/gdquiet"
RELEASES_URL = f"https://api.github.com/repos/{GITHUB_REPO}/releases?per_page=100"
DOWNLOAD_PREFIX = f"https://github.com/{GITHUB_REPO}/releases/download/"
# Where people are sent to download GD Quiet again (its website, with the Setup and help).
DOWNLOAD_PAGE = "https://plugtopower.com/gdquiet"
# GD Quiet's Cloudflare helper (cloudflare/ in the repo): the release list and the app
# zip without GitHub's 60-checks-an-hour limit. GitHub is always the backup, and the
# zip must still match GitHub's SHA-256. Same address as app/online_api.py.
API_BASE = "https://gdquiet-api.plugtopower.com"
# The newest 100 (add-on releases count too: with 30, a round of add-on releases hid the
# app's), only the fields read here (~80 KB; the full list with notes is ~700 KB).
# links=2: download links under the GitHub account's current name (older launchers get
# links under its old name, which is all they install from).
API_RELEASES_URL = f"{API_BASE}/v1/releases?per_page=100&lite=1&links=2"
API_DOWNLOAD_PREFIX = f"{API_BASE}/dl/"
API_TIMEOUT_S = 2.5
# Some networks (schools, workplaces) block the helper: after it fails,
# skip it (straight to GitHub) for this long, so a blocked network costs one short wait.
API_SKIP_S = 12 * 3600
API_DOWN_FILE = "helper-down.txt"
APP_ASSET = "GDQuiet-App.zip"
APP_EXE = "GDQuietApp.exe"
VERSION_FILE = "version.txt"
# (Tests run whole copies next to a real GD Quiet: these names end differently there.)
_NAMES = os.environ.get("GDQUIET_TEST_NAMES", "")
MUTEX_NAME = "Local\\GDQuiet.SingleInstance" + _NAMES   # held by a running GD Quiet (single_instance.py)
CLOSING_EVENT = "Local\\GDQuiet.Closing" + _NAMES   # there while GD Quiet finishes closing (single_instance.py)
CLOSING_WAIT_S = 60.0
# Held by a launcher for as long as it runs: opened twice in a row, the second leaves it to the first.
LAUNCHER_MUTEX = "Local\\GDQuiet.Launcher" + _NAMES
OTHER_WAIT_S = 3.0
# GD Quiet Watcher (opt-in, background.py) runs from the app's folder: it holds this mutex
# while it runs, and closes when this event is set.
BACKGROUND_MUTEX = "Local\\GDQuiet.Background" + _NAMES
BACKGROUND_STOP = "Local\\GDQuiet.Background.Stop" + _NAMES
BACKGROUND_CLOSE_S = 10.0
CHECK_TIMEOUT_S = 5.0
DOWNLOAD_TIMEOUT_S = 30.0
MAX_APP_BYTES = 300 * 1024 * 1024
APP_WINDOW_TITLE = "GD Quiet"   # the app's main window
# How long GD Quiet may go without saying anything new before the loading window gives up on
# it (only the window goes: GD Quiet carries on).
APP_SILENT_S = 60.0
FAILED_NOTICE_S = 2.5
# Moving the app folder can fail for a moment right after GD Quiet closes or the
# update is unpacked (Windows Defender scanning the new exe, a process finishing):
# it's tried again for this long before giving up.
SWAP_RETRY_S = 20.0
START_AGAIN_S = (0.5, 1.5)   # GD Quiet didn't start: tried again after these (an antivirus may be looking at its new files)
LOG_FILE = "launcher.log"
LOG_MAX_BYTES = 64 * 1024
# The bar: each step that happens gets a share of it (make_plan). First what the launcher does
# itself, then GD Quiet opening, whose steps it says itself (opening.py), in this order, with
# how many seconds each usually takes until this PC's own times are known.
OPENING_STEPS = {"start": 4.0, "settings": 2.5, "window": 2.0, "tabs": 2.0, "addons": 0.5}
CLOSE_END, CHECK_END = 0.02, 0.04
DOWNLOAD_END, INSTALL_END = 0.56, 0.64
# A timed step (installing, GD Quiet starting) reaches TIMED_AT_USUAL of its share in the time
# it usually takes here, then slows down; it stops at TIMED_CAP until the step really ends.
TIMED_AT_USUAL = 0.85
TIMED_CAP = 0.97
OPENING_TIMES_FILE = "opening_times.json"
INSTALL_TIME_FILE = "install_seconds.txt"
DEFAULT_INSTALL_S = 4.0
DONE_HOLD_S = 0.3   # show 100% for a moment before the window closes
# What GD Quiet says while it opens (opening.py has the same): shared memory with a marker, a
# number that's odd while it's being written, the length, and the news as JSON. Its last byte
# is this launcher's: 1 once the loading window is on screen.
OPENING_ENV = "GDQUIET_OPENING"
OPENING_SIZE = 2048
OPENING_MAGIC = b"GDQ1"

_VERSION_RE = re.compile(r"^[vV]?(\d+(?:\.\d+)*)(?:-([0-9A-Za-z.-]+))?$")


class LaunchError(Exception):
    pass


# ---------------------------------------------------------------------------
# Versions
# ---------------------------------------------------------------------------


def parse_version(text: str) -> tuple[tuple[int, ...], tuple[str, ...] | None] | None:
    match = _VERSION_RE.fullmatch((text or "").strip())
    if not match:
        return None
    release = tuple(int(p) for p in match.group(1).split("."))
    release += (0,) * (3 - len(release)) if len(release) < 3 else ()
    pre = tuple(p.lower() for p in match.group(2).split(".")) if match.group(2) else None
    return release, pre


def compare_versions(left: str, right: str) -> int:
    """>0 if left is newer, <0 if older, 0 if equal. Unparsable counts as oldest."""
    a, b = parse_version(left), parse_version(right)
    if a is None or b is None:
        return (a is not None) - (b is not None)
    if a[0] != b[0]:
        return 1 if a[0] > b[0] else -1
    if a[1] is None or b[1] is None:
        return 0 if a[1] is b[1] else (1 if a[1] is None else -1)   # a release beats its betas
    for x, y in zip(a[1], b[1]):
        if x == y:
            continue
        if x.isdigit() and y.isdigit():
            return 1 if int(x) > int(y) else -1
        if x.isdigit() != y.isdigit():
            return -1 if x.isdigit() else 1
        return 1 if x > y else -1
    return (len(a[1]) > len(b[1])) - (len(a[1]) < len(b[1]))


# ---------------------------------------------------------------------------
# Where things are
# ---------------------------------------------------------------------------


def launcher_dir() -> Path:
    return Path(sys.executable if getattr(sys, "frozen", False) else __file__).resolve().parent


def data_dir() -> Path:
    base = os.environ.get("LOCALAPPDATA") or str(Path.home() / "AppData" / "Local")
    return Path(base) / "GDQuiet"


def settings_path() -> Path:
    return Path(os.environ.get("APPDATA") or str(Path.home())) / "GDQuiet" / "config.json"


def read_version(folder: Path) -> str | None:
    try:
        text = (folder / VERSION_FILE).read_text(encoding="utf-8").strip()
    except OSError:
        return None
    return text if parse_version(text) and (folder / APP_EXE).is_file() else None


def _settings() -> dict[str, Any]:
    try:
        data = json.loads(settings_path().read_text(encoding="utf-8"))
        return data if isinstance(data, dict) else {}
    except Exception:
        return {}


def _setting(key: str, default: bool) -> bool:
    return bool(_settings().get(key, default))


def wants_betas() -> bool:
    return _setting("beta_updates", False)


def wants_update_checks() -> bool:
    """Settings > "Check for updates automatically" (on by default)."""
    return _setting("auto_check_updates", True)


# ---------------------------------------------------------------------------
# Picking and checking the download
# ---------------------------------------------------------------------------


def pick_release(releases: Any, installed: str | None, betas: bool, target_tag: str = "") -> dict[str, Any] | None:
    """The release to install, or None to keep what's installed.

    Normally the newest release (betas only if they're switched on) that has
    the app file and is newer than `installed`. With `target_tag`, exactly that
    release, even if it's older (going back from a beta to the latest stable).
    """
    best: tuple[str, dict[str, Any], dict[str, Any]] | None = None
    for release in releases if isinstance(releases, list) else []:
        if not isinstance(release, dict) or release.get("draft"):
            continue
        tag = str(release.get("tag_name") or "").strip()
        if parse_version(tag) is None:
            continue   # not a version (e.g. the permanent "installer" release)
        if target_tag:
            if tag != target_tag:
                continue
        elif release.get("prerelease") and not betas:
            continue
        asset = next(
            (a for a in release.get("assets") or [] if isinstance(a, dict) and a.get("name") == APP_ASSET), None
        )
        if asset is None:
            continue
        if best is None or compare_versions(tag, best[0]) > 0:
            best = (tag, release, asset)
    if best is None:
        return None
    tag, release, asset = best
    if not target_tag and installed and compare_versions(tag, installed) <= 0:
        return None
    digest = str(asset.get("digest") or "")
    url = str(asset.get("browser_download_url") or "")
    if not digest.lower().startswith("sha256:") or not url.startswith(DOWNLOAD_PREFIX):
        return None   # nothing to check it against, or not from this project: don't install
    mirror = str(asset.get("mirror_url") or "")
    return {
        "version": tag.lstrip("vV"),
        "url": url,
        "mirror": mirror if mirror.startswith(API_DOWNLOAD_PREFIX) else "",
        "sha256": digest[7:].strip().lower(),
        "size": int(asset.get("size") or 0),
    }


def _api_down_path() -> Path:
    return data_dir() / API_DOWN_FILE


def _api_enabled() -> bool:
    if os.environ.get("GDQUIET_NO_ONLINE_API"):
        return False
    try:
        down_at = float(_api_down_path().read_text(encoding="utf-8").strip())
    except (OSError, ValueError):
        return True
    return not 0 <= time.time() - down_at < API_SKIP_S


def _note_api(ok: bool) -> None:
    try:
        if ok:
            _api_down_path().unlink(missing_ok=True)
        else:
            _api_down_path().parent.mkdir(parents=True, exist_ok=True)
            _api_down_path().write_text(str(time.time()), encoding="utf-8")
    except OSError:
        pass


def fetch_releases(timeout_s: float = CHECK_TIMEOUT_S) -> list[Any]:
    """The release list: from GD Quiet's Cloudflare helper, else from GitHub."""
    if _api_enabled():
        try:
            req = urllib.request.Request(API_RELEASES_URL, headers={"Accept": "application/json", "User-Agent": "GDQuiet-Launcher"})
            with urllib.request.urlopen(req, timeout=min(timeout_s, API_TIMEOUT_S)) as resp:
                data = json.loads(resp.read().decode("utf-8"))
            if isinstance(data, list) and data:
                _note_api(True)
                return data
            _note_api(False)
        except Exception:
            _note_api(False)   # GitHub below
    req = urllib.request.Request(
        RELEASES_URL, headers={"Accept": "application/vnd.github+json", "User-Agent": "GDQuiet-Launcher"}
    )
    with urllib.request.urlopen(req, timeout=timeout_s) as resp:
        data = json.loads(resp.read().decode("utf-8"))
    return data if isinstance(data, list) else []


def download(update: dict[str, Any], dest: Path, progress: Callable[[int, int], None] | None = None) -> Path:
    """Download the app zip (from the Cloudflare helper if it has it, else GitHub)
    and check its size and SHA-256. Raises LaunchError."""
    mirror = str(update.get("mirror") or "")
    if mirror.startswith(API_DOWNLOAD_PREFIX) and _api_enabled():
        try:
            return _download_from(mirror, update, dest, progress)
        except LaunchError:
            _note_api(False)   # GitHub below
    return _download_from(str(update["url"]), update, dest, progress)


def _download_from(
    url: str, update: dict[str, Any], dest: Path, progress: Callable[[int, int], None] | None
) -> Path:
    dest.parent.mkdir(parents=True, exist_ok=True)
    part = dest.with_suffix(".part")
    hasher, done = hashlib.sha256(), 0
    total = int(update.get("size") or 0)
    req = urllib.request.Request(url, headers={"User-Agent": "GDQuiet-Launcher"})
    try:
        with urllib.request.urlopen(req, timeout=DOWNLOAD_TIMEOUT_S) as resp, part.open("wb") as out:
            total = total or int(resp.headers.get("Content-Length") or 0)
            while True:
                chunk = resp.read(65536)
                if not chunk:
                    break
                done += len(chunk)
                if done > MAX_APP_BYTES:
                    raise LaunchError("The download is far bigger than GD Quiet should be.")
                out.write(chunk)
                hasher.update(chunk)
                if progress:
                    progress(done, total)
        if update.get("size") and done != int(update["size"]):
            raise LaunchError("The download didn't finish.")
        if hasher.hexdigest().lower() != str(update["sha256"]).lower():
            raise LaunchError("The download didn't match GitHub's checksum, so it wasn't used.")
        part.replace(dest)
        return dest
    except LaunchError:
        part.unlink(missing_ok=True)
        raise
    except Exception as exc:
        part.unlink(missing_ok=True)
        raise LaunchError(f"Download failed: {exc}") from exc


# ---------------------------------------------------------------------------
# Installing into %LOCALAPPDATA%\GDQuiet\app
# ---------------------------------------------------------------------------


def _check_app_folder(folder: Path, version: str | None = None) -> None:
    exe = folder / APP_EXE
    try:
        head = exe.read_bytes()[:2] if exe.is_file() else b""
    except OSError:
        head = b""
    if head != b"MZ":
        raise LaunchError("The update doesn't contain GD Quiet.")
    found = read_version(folder)
    if found is None or (version and compare_versions(found, version) != 0):
        raise LaunchError("The update's version doesn't match its release.")


def extract_zip(zip_path: Path, dest: Path, version: str) -> Path:
    shutil.rmtree(dest, ignore_errors=True)
    dest.mkdir(parents=True)
    with zipfile.ZipFile(zip_path) as zf:
        for member in zf.infolist():
            name = member.filename.replace("\\", "/")
            if name.startswith("/") or ".." in name.split("/") or ":" in name:
                raise LaunchError("The update contains an unsafe file path.")
        zf.extractall(dest)
    _check_app_folder(dest, version)
    return dest


def log_line(text: str) -> None:
    """One line in launcher.log (in %LOCALAPPDATA%, GDQuiet folder; kept small), so a
    failed update says why. Copy diagnostics in GD Quiet includes it."""
    try:
        path = data_dir() / LOG_FILE
        path.parent.mkdir(parents=True, exist_ok=True)
        old = path.read_text(encoding="utf-8", errors="replace") if path.is_file() else ""
        if len(old) > LOG_MAX_BYTES:
            old = old[-LOG_MAX_BYTES // 2:]
        stamp = time.strftime("%Y-%m-%d %H:%M:%S")
        path.write_text(old + f"{stamp} launcher {LAUNCHER_VERSION}: {text}\n", encoding="utf-8")
    except Exception:
        pass


def _rename_retrying(src: Path, dst: Path, timeout_s: float | None = None) -> None:
    """Rename, trying again for a while if Windows says something's using it."""
    deadline = time.monotonic() + (SWAP_RETRY_S if timeout_s is None else timeout_s)
    delay = 0.25
    while True:
        try:
            src.rename(dst)
            return
        except OSError as exc:
            if time.monotonic() + delay > deadline:
                raise
            log_line(f"{src.name} is busy ({exc.__class__.__name__}), trying again")
            time.sleep(delay)
            delay = min(2.0, delay * 2)


def swap_in(new_folder: Path, live: Path) -> None:
    """Replace the live app folder with `new_folder`; the old one is restored on failure."""
    old = live.with_name(live.name + ".old")
    shutil.rmtree(old, ignore_errors=True)
    had_live = live.exists()
    if had_live:
        stop_background()
        try:
            _rename_retrying(live, old)
        except OSError as exc:
            raise LaunchError(f"GD Quiet's folder was still in use, so it couldn't be updated ({exc}).") from exc
    try:
        _rename_retrying(new_folder, live)
    except OSError as exc:
        if had_live:
            _rename_retrying(old, live, timeout_s=60.0)
        raise LaunchError(f"Couldn't put the update in place: {exc}") from exc
    shutil.rmtree(old, ignore_errors=True)


def seed_from_bundle(bundle: Path, live: Path) -> bool:
    """Install the app that came with the installer if it's newer than the live one."""
    bundled, current = read_version(bundle), read_version(live)
    if bundled is None or (current is not None and compare_versions(bundled, current) <= 0):
        return False
    staging = live.with_name(live.name + ".new")
    shutil.rmtree(staging, ignore_errors=True)
    shutil.copytree(bundle, staging)
    _check_app_folder(staging, bundled)
    swap_in(staging, live)
    return True


def install_update(
    update: dict[str, Any],
    base: Path,
    progress: Callable[[int, int], None] | None = None,
    unpacking: Callable[[], None] | None = None,
) -> None:
    zip_path = download(update, base / "download" / APP_ASSET, progress)
    if unpacking:
        unpacking()
    try:
        staging = extract_zip(zip_path, base / "app.new", update["version"])
        swap_in(staging, base / "app")
    finally:
        zip_path.unlink(missing_ok=True)
        shutil.rmtree(base / "app.new", ignore_errors=True)


# ---------------------------------------------------------------------------
# Running the app
# ---------------------------------------------------------------------------


def stop_background(timeout_s: float = BACKGROUND_CLOSE_S) -> bool:
    """Close GD Quiet Watcher, if it's running, and wait until it has: it runs from the
    app's folder, which can't be replaced meanwhile. (GD Quiet starts it again itself.)"""
    try:
        import ctypes

        k32 = ctypes.WinDLL("kernel32", use_last_error=True)
        for name in ("OpenMutexW", "OpenEventW"):
            getattr(k32, name).restype = ctypes.c_void_p
        mutex = k32.OpenMutexW(0x00100000, False, BACKGROUND_MUTEX)   # SYNCHRONIZE
        if not mutex:
            return True   # not running
        event = k32.OpenEventW(0x0002, False, BACKGROUND_STOP)   # EVENT_MODIFY_STATE
        if event:
            k32.SetEvent(ctypes.c_void_p(event))
            k32.CloseHandle(ctypes.c_void_p(event))
        # It holds the mutex until it ends: getting it (or finding it abandoned) means it has.
        closed = k32.WaitForSingleObject(ctypes.c_void_p(mutex), int(timeout_s * 1000)) in (0, 0x80)
        if closed:
            k32.ReleaseMutex(ctypes.c_void_p(mutex))
        k32.CloseHandle(ctypes.c_void_p(mutex))
        log_line("closed GD Quiet Watcher for the update" if closed else "GD Quiet Watcher didn't close in time")
        return closed
    except Exception:
        return False


def app_is_running() -> bool:
    try:
        import ctypes

        handle = ctypes.windll.kernel32.OpenMutexW(0x00100000, False, MUTEX_NAME)   # SYNCHRONIZE
        if handle:
            ctypes.windll.kernel32.CloseHandle(handle)
            return True
    except Exception:
        pass
    return False


def app_is_closing() -> bool:
    """Its window is gone, but it's still finishing: putting your sound back, saving, cutting clips."""
    try:
        import ctypes

        handle = ctypes.windll.kernel32.OpenEventW(0x00100000, False, CLOSING_EVENT)   # SYNCHRONIZE
        if handle:
            ctypes.windll.kernel32.CloseHandle(handle)
            return True
    except Exception:
        pass
    return False


def wait_until_closed(timeout_s: float = CLOSING_WAIT_S) -> None:
    end = time.monotonic() + timeout_s
    while app_is_running() and time.monotonic() < end:
        time.sleep(0.05)


def wait_for_exit(pid: int, timeout_s: float = 60.0) -> None:
    try:
        import ctypes

        handle = ctypes.windll.kernel32.OpenProcess(0x00100000, False, int(pid))   # SYNCHRONIZE
        if handle:
            ctypes.windll.kernel32.WaitForSingleObject(handle, int(timeout_s * 1000))
            ctypes.windll.kernel32.CloseHandle(handle)
    except Exception:
        pass


def start_app(live: Path, args: list[str], opening: str = "") -> Any:
    """Start GD Quiet. `opening`: where it says how far it's got (OpeningNews.name)."""
    # A PyInstaller exe started from another one must not inherit its unpack folder.
    # (Nor where the last launcher was told: GD Quiet restarting passes its own on.)
    env = {k: v for k, v in os.environ.items() if not k.startswith(("_PYI", "_MEI")) and k != OPENING_ENV}
    env["GDQUIET_LAUNCHER"] = str(Path(sys.executable).resolve()) if getattr(sys, "frozen", False) else ""
    env["GDQUIET_LAUNCHER_VERSION"] = str(LAUNCHER_VERSION)
    if opening:
        env[OPENING_ENV] = opening
    for wait in (*START_AGAIN_S, None):
        try:
            return subprocess.Popen([str(live / APP_EXE), *args], cwd=str(live), env=env, close_fds=True)
        except OSError:
            if wait is None:
                raise
            time.sleep(wait)


def _child_pids(parent: int) -> set[int]:
    """Processes started by `parent` (the packaged app runs as a parent and a child)."""
    import ctypes
    from ctypes import wintypes

    class PROCESSENTRY32W(ctypes.Structure):
        _fields_ = [("dwSize", wintypes.DWORD), ("cntUsage", wintypes.DWORD), ("th32ProcessID", wintypes.DWORD),
                    ("th32DefaultHeapID", ctypes.c_size_t), ("th32ModuleID", wintypes.DWORD),
                    ("cntThreads", wintypes.DWORD), ("th32ParentProcessID", wintypes.DWORD),
                    ("pcPriClassBase", ctypes.c_long), ("dwFlags", wintypes.DWORD), ("szExeFile", ctypes.c_wchar * 260)]

    k32 = ctypes.windll.kernel32
    k32.CreateToolhelp32Snapshot.restype = wintypes.HANDLE
    snap = k32.CreateToolhelp32Snapshot(0x00000002, 0)   # TH32CS_SNAPPROCESS
    if not snap or snap == wintypes.HANDLE(-1).value:
        return set()
    found: set[int] = set()
    try:
        entry = PROCESSENTRY32W()
        entry.dwSize = ctypes.sizeof(PROCESSENTRY32W)
        ok = k32.Process32FirstW(snap, ctypes.byref(entry))
        while ok:
            if entry.th32ParentProcessID == parent:
                found.add(int(entry.th32ProcessID))
            ok = k32.Process32NextW(snap, ctypes.byref(entry))
    finally:
        k32.CloseHandle(snap)
    return found


def app_window_open(pid: int | None = None) -> bool:
    """Has the GD Quiet we started (process `pid`, or its child) shown its window yet?"""
    return app_window(pid) != 0


def app_window(pid: int | None = None) -> int:
    """GD Quiet's window (its handle) once the GD Quiet we started (process `pid`, or its
    child) shows it, else 0 (also without a `pid`: never another GD Quiet's).

    Only a visible window titled "GD Quiet" (the app takes that title once its page
    has loaded) from that process counts. Any window with that title used to count,
    from any program, hidden or not: something else with the title made the bar
    finish and close seconds before GD Quiet was on screen."""
    if not pid:
        return 0
    try:
        import ctypes
        from ctypes import wintypes

        user32 = ctypes.windll.user32
        ours = {int(pid)} | _child_pids(int(pid))
        found = [0]

        @ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)
        def check(hwnd: int, _lparam: int) -> bool:
            if not user32.IsWindowVisible(hwnd):
                return True
            length = user32.GetWindowTextLengthW(hwnd)
            if length != len(APP_WINDOW_TITLE):
                return True
            title = ctypes.create_unicode_buffer(length + 1)
            user32.GetWindowTextW(hwnd, title, length + 1)
            if title.value != APP_WINDOW_TITLE:
                return True
            # (A real one: opening.py shows older launchers a single dot with that title.)
            room = wintypes.RECT()
            user32.GetWindowRect(hwnd, ctypes.byref(room))
            if room.right - room.left < 50 and not user32.IsIconic(hwnd):
                return True
            owner = wintypes.DWORD()
            user32.GetWindowThreadProcessId(hwnd, ctypes.byref(owner))
            if int(owner.value) in ours:
                found[0] = int(hwnd or 0) or 1
                return False
            return True

        user32.EnumWindows(check, 0)
        return found[0]
    except Exception:
        return 1   # can't tell: don't hold the bar up


_ours: Any = None   # LAUNCHER_MUTEX, while it's this launcher's


def another_is_opening_it() -> bool:
    """Opened twice in a row (a double-click on its pin): the first launcher goes on, with its window
    in front, and this one has nothing left to do. (Both used to go on, and got in each other's
    way installing an update.) One that never shows a window (started with Windows) isn't left
    to it: that would look like nothing happened."""
    global _ours
    try:
        import ctypes

        k32, u32 = ctypes.WinDLL("kernel32", use_last_error=True), ctypes.WinDLL("user32")
        k32.CreateMutexW.restype = u32.FindWindowExW.restype = ctypes.c_void_p
        u32.FindWindowExW.argtypes = [ctypes.c_void_p, ctypes.c_void_p, ctypes.c_wchar_p, ctypes.c_wchar_p]
        end = time.monotonic() + OTHER_WAIT_S
        while True:
            handle = k32.CreateMutexW(None, False, LAUNCHER_MUTEX)
            if ctypes.get_last_error() != 183:   # ERROR_ALREADY_EXISTS
                _ours = handle
                return False
            k32.CloseHandle(ctypes.c_void_p(handle))   # (or it would stay after the other one ends)
            hwnd = u32.FindWindowExW(None, None, None, WINDOW_TITLE)
            while hwnd and not u32.IsWindowVisible(ctypes.c_void_p(hwnd)):
                hwnd = u32.FindWindowExW(None, hwnd, None, WINDOW_TITLE)
            if hwnd:
                if u32.IsIconic(ctypes.c_void_p(hwnd)):
                    u32.ShowWindow(ctypes.c_void_p(hwnd), 9)   # SW_RESTORE
                u32.SetForegroundWindow(ctypes.c_void_p(hwnd))
                return True
            if time.monotonic() >= end:
                return False
            time.sleep(0.05)
    except Exception:
        return False


def let_go() -> None:
    """This launcher is done."""
    global _ours
    if _ours:
        try:
            import ctypes

            ctypes.WinDLL("kernel32").CloseHandle(ctypes.c_void_p(_ours))
        except Exception:
            pass
        _ours = None


def let_app_come_forward() -> None:
    """Let the GD Quiet we start take the front (Windows only lets the program you're
    using bring a window forward: the launcher is that program, GD Quiet isn't yet)."""
    try:
        import ctypes

        ctypes.windll.user32.AllowSetForegroundWindow(-1)   # ASFW_ANY: the app runs as a child of its own exe
    except Exception:
        pass


def bring_to_front(hwnd: int) -> bool:
    """Put GD Quiet's window in front, unless it's minimized on purpose ("Start
    minimized", or started with Windows). True if it was brought forward."""
    if hwnd <= 1:
        return False
    try:
        import ctypes

        user32 = ctypes.windll.user32
        if user32.IsIconic(hwnd):
            return False
        return bool(user32.SetForegroundWindow(hwnd))
    except Exception:
        return False


class Running:
    """A process that's already running, by its id (what `poll` says, like Popen's)."""

    def __init__(self, pid: int) -> None:
        self.pid = int(pid)

    def poll(self) -> int | None:
        try:
            import ctypes

            k32 = ctypes.WinDLL("kernel32")
            k32.OpenProcess.restype = ctypes.c_void_p
            handle = k32.OpenProcess(0x00100000, False, self.pid)   # SYNCHRONIZE
            if not handle:
                return 0
            ended = k32.WaitForSingleObject(ctypes.c_void_p(handle), 0) == 0
            k32.CloseHandle(ctypes.c_void_p(handle))
            return 0 if ended else None
        except Exception:
            return None


class OpeningNews:
    """What GD Quiet says while it opens (opening.py writes it): a small piece of shared
    memory. GD Quiet finds it by `name`."""

    HEAD = struct.Struct("<4sII")   # the marker, a number (odd while it's being written), the length

    def __init__(self, name: str = "") -> None:
        import mmap

        self.name = name or f"Local\\GDQuiet.Opening.{os.getpid()}"
        self._mem = mmap.mmap(-1, OPENING_SIZE, tagname=self.name)

    def read(self) -> dict[str, Any] | None:
        """The newest news ({"step", "done", "total", "label"}), or None: nothing yet, or it's
        being written at this very moment."""
        try:
            magic, number, length = self.HEAD.unpack_from(self._mem, 0)
            if magic != OPENING_MAGIC or number % 2 or not 0 < length < OPENING_SIZE - self.HEAD.size:
                return None
            raw = bytes(self._mem[self.HEAD.size:self.HEAD.size + length])
            if self.HEAD.unpack_from(self._mem, 0)[1] != number:
                return None
            data = json.loads(raw.decode("utf-8"))
        except Exception:
            return None
        return data if isinstance(data, dict) else None

    def window_up(self) -> None:
        """The loading window is on screen (GD Quiet may be waiting to know)."""
        try:
            self._mem[OPENING_SIZE - 1] = 1
        except Exception:
            pass


def read_seconds(base: Path, name: str, default: float) -> float:
    """How long a step usually takes on this PC (seconds), for the progress bar."""
    try:
        value = float((base / name).read_text(encoding="utf-8").strip())
    except (OSError, ValueError):
        return default
    return max(0.5, min(30.0, value)) if value == value else default


def save_seconds(base: Path, name: str, default: float, seconds: float) -> None:
    """Remember how long a step took (averaged with before, so one slow time doesn't skew it)."""
    if not 0.2 <= seconds <= 60.0:
        return
    blended = 0.6 * read_seconds(base, name, default) + 0.4 * seconds if (base / name).is_file() else seconds
    try:
        base.mkdir(parents=True, exist_ok=True)
        (base / name).write_text(f"{blended:.2f}", encoding="utf-8")
    except OSError:
        pass


def _opening_times(base: Path) -> dict[str, float]:
    try:
        data = json.loads((base / OPENING_TIMES_FILE).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    found = {}
    for step in OPENING_STEPS:
        value = data.get(step) if isinstance(data, dict) else None
        if isinstance(value, (int, float)) and not isinstance(value, bool) and value == value:
            found[step] = max(0.1, min(60.0, float(value)))
    return found


def read_opening_times(base: Path) -> dict[str, float]:
    """How long each step of GD Quiet opening usually takes here (seconds)."""
    return {**OPENING_STEPS, **_opening_times(base)}


def save_opening_times(base: Path, took: dict[str, float]) -> None:
    """Remember how long each step took (averaged with before)."""
    known = _opening_times(base)
    new = {step: 0.6 * known[step] + 0.4 * took[step] if step in known else took[step] for step in OPENING_STEPS if step in took}
    try:
        base.mkdir(parents=True, exist_ok=True)
        (base / OPENING_TIMES_FILE).write_text(json.dumps({k: round(v, 2) for k, v in {**known, **new}.items()}), encoding="utf-8")
    except OSError:
        pass


def timed_share(elapsed: float, usual: float) -> float:
    """How far through a timed step the bar shows: TIMED_AT_USUAL at its usual time,
    then slower, never past TIMED_CAP (the step ending is what fills it)."""
    rate = -math.log(1.0 - TIMED_AT_USUAL) / max(0.1, usual)
    return min(TIMED_CAP, 1.0 - math.exp(-rate * max(0.0, elapsed)))


def make_plan(times: dict[str, float], update: bool) -> dict[str, tuple[float, float]]:
    """Where each step sits on the bar (0 to 1). GD Quiet's own steps share what's left after
    the launcher's, each by how long it usually takes, so the bar moves at an even pace."""
    plan = {"close": (0.0, CLOSE_END), "check": (CLOSE_END, CHECK_END)}
    at = CHECK_END
    if update:
        plan["download"], plan["install"] = (CHECK_END, DOWNLOAD_END), (DOWNLOAD_END, INSTALL_END)
        at = INSTALL_END
    left, total = 1.0 - at, sum(times[step] for step in OPENING_STEPS)
    for step in OPENING_STEPS:
        share = left * times[step] / total
        plan[step] = (at, at + share)
        at += share
    return plan


def remember_launcher(base: Path) -> None:
    """So the app can find the launcher when it wasn't started through it."""
    if not getattr(sys, "frozen", False):
        return
    try:
        base.mkdir(parents=True, exist_ok=True)
        (base / "launcher.txt").write_text(str(Path(sys.executable).resolve()), encoding="utf-8")
    except OSError:
        pass


def parse_args(argv: list[str]) -> tuple[int, str, list[str]]:
    relaunch_after, target_tag, passthrough = 0, "", []
    it = iter(argv)
    for arg in it:
        if arg == "--relaunch-after":
            try:
                relaunch_after = int(next(it, "0"))
            except ValueError:
                relaunch_after = 0
        elif arg == "--target-tag":
            target_tag = str(next(it, "")).strip()
        else:
            passthrough.append(arg)
    return relaunch_after, target_tag, passthrough


# ---------------------------------------------------------------------------
# What the window says
# ---------------------------------------------------------------------------

STEP_TEXT = {
    "settings": "Loading your settings",
    "window": "Opening the window",
    "tabs": "Getting your tabs ready",
    "addons": "Getting your add-ons ready",
}
# In the language picked in GD Quiet's Settings. (What GD Quiet's page says comes translated.)
WORDS = {
    "es": {
        "Opening GD Quiet": "Abriendo GD Quiet",
        "Updating to {0}": "Actualizando a la {0}",
        "Setting up GD Quiet": "Preparando GD Quiet",
        "Closing GD Quiet": "Cerrando GD Quiet",
        "Checking for updates": "Buscando actualizaciones",
        "Downloading: {0} of {1}": "Descargando: {0} de {1}",
        "Downloading: {0}": "Descargando: {0}",
        "Installing": "Instalando",
        "Couldn't update. Opening {0} instead": "No se pudo actualizar. Se abrirá {0}",
        "The first start after an update takes a little longer": "El primer inicio después de actualizar tarda un poco más",
        "Loading your settings": "Cargando tus ajustes",
        "Opening the window": "Abriendo la ventana",
        "Getting your tabs ready": "Preparando tus pestañas",
        "Getting your add-ons ready": "Preparando tus complementos",
        "Settings": "Ajustes",
        "Sound": "Sonido",
        "Your levels": "Tus niveles",
        "Runs and deaths": "Partidas y muertes",
        "Your apps": "Tus apps",
        "GD Quiet couldn't be set up. Check your internet connection and open it again, or download it again from {0}":
            "No se pudo preparar GD Quiet. Comprueba tu conexión a internet y ábrelo de nuevo, o descárgalo otra vez desde {0}",
        "Windows or your antivirus didn't let GD Quiet open. Allow GD Quiet in your antivirus, then open it again.":
            "Windows o tu antivirus no dejó que GD Quiet se abriera. Permite GD Quiet en tu antivirus y vuelve a abrirlo.",
        "If that doesn't help, uninstall GD Quiet and install it again from {0}. Your levels and settings stay.":
            "Si eso no ayuda, desinstala GD Quiet e instálalo de nuevo desde {0}. Tus niveles y ajustes se conservan.",
    },
    "pt": {
        "Opening GD Quiet": "Abrindo o GD Quiet",
        "Updating to {0}": "Atualizando para a {0}",
        "Setting up GD Quiet": "Preparando o GD Quiet",
        "Closing GD Quiet": "Fechando o GD Quiet",
        "Checking for updates": "Procurando atualizações",
        "Downloading: {0} of {1}": "Baixando: {0} de {1}",
        "Downloading: {0}": "Baixando: {0}",
        "Installing": "Instalando",
        "Couldn't update. Opening {0} instead": "Não foi possível atualizar. Abrindo a {0}",
        "The first start after an update takes a little longer": "O primeiro início depois de atualizar demora um pouco mais",
        "Loading your settings": "Carregando suas configurações",
        "Opening the window": "Abrindo a janela",
        "Getting your tabs ready": "Preparando suas abas",
        "Getting your add-ons ready": "Preparando seus complementos",
        "Settings": "Configurações",
        "Sound": "Som",
        "Your levels": "Suas fases",
        "Runs and deaths": "Runs e mortes",
        "Your apps": "Seus apps",
        "GD Quiet couldn't be set up. Check your internet connection and open it again, or download it again from {0}":
            "Não foi possível preparar o GD Quiet. Verifique sua conexão com a internet e abra de novo, ou baixe novamente em {0}",
        "Windows or your antivirus didn't let GD Quiet open. Allow GD Quiet in your antivirus, then open it again.":
            "O Windows ou seu antivírus não deixou o GD Quiet abrir. Permita o GD Quiet no seu antivírus e abra de novo.",
        "If that doesn't help, uninstall GD Quiet and install it again from {0}. Your levels and settings stay.":
            "Se isso não ajudar, desinstale o GD Quiet e instale de novo em {0}. Suas fases e configurações ficam.",
    },
}
_language = ""


def say(text: str, *parts: Any) -> str:
    """`text` in the language picked in Settings, with {0}, {1} filled in."""
    out = WORDS.get(_language, {}).get(text, text)
    for i, part in enumerate(parts):
        out = out.replace("{%d}" % i, str(part))
    return out


def use_language() -> None:
    global _language
    _language = str(_settings().get("language") or "")


def opens_quietly(args: list[str]) -> bool:
    """Started with Windows: no loading window pops up. (With "Start minimized" on it does when
    you open GD Quiet yourself: it's how you see that it's opening.)"""
    return "--autostart" in args


class Updater:
    """The work, on a background thread; the window just shows its state.

    `step` is what's happening: "close", "check", "download", "install", then GD Quiet's own
    steps while it opens (OPENING_STEPS), then "done". `display_fraction()` is where the bar
    is (see make_plan).
    """

    def __init__(
        self,
        base: Path,
        bundle: Path,
        target_tag: str = "",
        check: bool = True,
        launch: Callable[[], Any] | None = None,
        relaunch_after: int = 0,
        news: OpeningNews | None = None,
        quiet: bool = False,
        closing: bool = False,
    ) -> None:
        self.base, self.bundle, self.target_tag, self.check = base, bundle, target_tag, check
        self.launch, self.relaunch_after, self.news, self.quiet = launch, relaunch_after, news, quiet
        self.closing = closing      # the last GD Quiet is still finishing: wait for it first
        self.status = say("Checking for updates")
        self.detail = ""
        # The step and when it started, set together (one assignment): the window reads
        # them from its own thread, and a new step with the old step's clock (or the
        # other way round) put the bar back to the start of a step for a moment.
        self.step_state: tuple[str, float] = ("check", time.monotonic())
        # GD Quiet's count within its step (3 of 12 tabs) and when that came in, together too.
        self.count: tuple[int, int, float] = (0, 0, 0.0)
        self.times = read_opening_times(base)
        self.plan = make_plan(self.times, update=False)
        self.began: dict[str, float] = {}   # when each of GD Quiet's steps began
        self.done = 0
        self.total = 0
        self.updating = False       # an update is being downloaded or installed right now
        self.failed = False
        self.shown = False          # set by the window once it's on screen
        self.launched = False
        self.blocked = ""           # why Windows didn't start GD Quiet
        self.finished = threading.Event()
        self.problem = ""
        self.expected_install_s = read_seconds(base, INSTALL_TIME_FILE, DEFAULT_INSTALL_S)

    @property
    def step(self) -> str:
        return self.step_state[0]

    @property
    def step_since(self) -> float:
        return self.step_state[1]

    @step_since.setter
    def step_since(self, value: float) -> None:
        self.step_state = (self.step_state[0], value)

    def _go(self, step: str) -> None:
        now = time.monotonic()
        if step in OPENING_STEPS or step == "done":
            self.began.setdefault(step, now)
        self.count = (0, 0, now)
        self.step_state = (step, now)

    def _progress(self, done: int, total: int) -> None:
        self.done, self.total = done, total
        self.detail = say("Downloading: {0} of {1}", _mb(done), _mb(total)) if total > 0 else say("Downloading: {0}", _mb(done))

    def _unpacking(self) -> None:
        self.detail = say("Installing")
        self._go("install")

    def showing_percent(self) -> bool:
        """The % only means something once a step with a known length is under way."""
        return self.step not in ("close", "check") and not self.failed

    def display_fraction(self, now: float | None = None) -> float:
        """Where the bar is: the step's place in the plan, and how far into it."""
        step, since = self.step_state
        if step == "done":
            return 1.0
        if step not in self.plan:
            return 0.0
        now = time.monotonic() if now is None else now
        lo, hi = self.plan[step]
        done, total, counted_at = self.count
        if step == "download":
            share = min(1.0, self.done / self.total) if self.total > 0 else 0.0
        elif step in OPENING_STEPS and total > 0:
            # Counted (3 of 12 tabs): there, and a little on toward the next while it's on that one.
            on = timed_share(now - counted_at, self.times[step] / total) if done < total else 0.0
            share = min(1.0, (min(done, total) + 0.9 * on) / total)
        else:
            usual = {"install": self.expected_install_s, "close": 1.0, "check": 1.0}.get(step) or self.times[step]
            share = timed_share(now - since, usual)
        return lo + (hi - lo) * share

    def wants_window(self) -> bool:
        """Is there anything to show? Opened minimized, only an update being installed."""
        return (not self.quiet or self.updating) and not self.finished.is_set()

    # ---- GD Quiet opening ----

    def heard(self, news: dict[str, Any]) -> None:
        """GD Quiet said how far it's got (opening.py). Steps only ever go forward."""
        step, order = str(news.get("step") or ""), list(OPENING_STEPS)
        if step not in order or (self.step in order and order.index(step) < order.index(self.step)):
            return
        if step != self.step:
            self._go(step)
        try:
            done, total = max(0, int(news.get("done") or 0)), max(0, int(news.get("total") or 0))
        except (TypeError, ValueError):
            done = total = 0
        self.count = (done, total, time.monotonic())
        what, label = say(STEP_TEXT[step]) if step in STEP_TEXT else "", say(str(news.get("label") or "")[:80])
        self.detail = f"{what}: {label}" if what and label else what or label

    def follow(self, proc: Any) -> bool:
        """Keep the loading window up while GD Quiet opens, showing what it says it's doing,
        until its own window is up: then put that in front (unless GD Quiet says it's staying
        behind the game). True once it is; False if it closed (or handed over to a copy already
        running), or has said nothing for too long."""
        if proc is None:
            return False
        pid = getattr(proc, "pid", None)
        last: dict[str, Any] | None = None
        heard_at = time.monotonic()
        while True:
            hwnd = app_window(pid)
            if hwnd:
                said = (self.news.read() if self.news is not None else None) or last or {}
                if not said.get("behind"):   # (past your mute % in a level: it stays behind the game)
                    bring_to_front(hwnd)
                return True
            try:
                if proc.poll() is not None:
                    return False
            except Exception:
                return False
            news = self.news.read() if self.news is not None else None
            if news is not None and news != last:
                last, heard_at = news, time.monotonic()
                self.heard(news)
            if time.monotonic() - heard_at > APP_SILENT_S:
                return False
            time.sleep(0.04)

    def _open(self, launch: Callable[[], Any], after_update: bool = False) -> None:
        self.status = say("Opening GD Quiet")
        self.detail = say("The first start after an update takes a little longer") if after_update else ""
        self._go("start")
        let_app_come_forward()
        try:
            proc = launch()
        except OSError as exc:
            self.blocked = str(exc.strerror or exc)
            return
        self.launched = True
        if self.quiet:
            return   # (nothing on screen to keep up to date)
        if self.follow(proc):   # (and puts GD Quiet's window in front)
            self._go("done")
            self._remember_times(keep=not after_update)
        else:
            self._go("done")
        self.detail = ""
        time.sleep(DONE_HOLD_S)   # let the full bar show before the window closes

    def _remember_times(self, keep: bool) -> None:
        """How long each step took, for the bar next time. Not after an update: Windows checks
        a new version's files the first time, so that start is slower than they usually are.
        Nothing's known about a GD Quiet that never said how far it was."""
        order = [step for step in OPENING_STEPS if step in self.began]
        ends = [self.began[step] for step in order[1:]] + [self.began["done"]]
        took = {step: max(0.0, end - self.began[step]) for step, end in zip(order, ends)}
        log_line("opened in %.1f s (%s)" % (sum(took.values()), ", ".join(f"{k} {v:.1f}" for k, v in took.items())))
        if keep and len(order) > 1:
            save_opening_times(self.base, {step: took.get(step, 0.1) for step in OPENING_STEPS})

    # ---- all of it ----

    def run(self) -> None:
        try:
            live = self.base / "app"
            if self.relaunch_after or self.closing:
                self.status = say("Closing GD Quiet")
                self._go("close")
                if self.relaunch_after:
                    wait_for_exit(self.relaunch_after)
                else:
                    wait_until_closed()
                if app_is_running() and read_version(live):
                    # Still open: it can't be replaced while it runs, so just bring it forward.
                    self.quiet = True
                    if self.launch is not None:
                        self._open(self.launch)
                    return
            try:
                seed_from_bundle(self.bundle, live)
            except Exception as exc:
                self.problem = str(exc)
            installed = read_version(live)
            update = None
            if self.check or installed is None:
                self.status = say("Checking for updates")
                self._go("check")
                try:
                    update = pick_release(fetch_releases(), installed, wants_betas(), self.target_tag)
                except Exception:
                    update = None   # offline, rate-limited or GitHub down: open what's installed
            if update is not None:
                self.status = say("Updating to {0}", update["version"]) if installed else say("Setting up GD Quiet")
                self.detail = ""
                self.plan = make_plan(self.times, update=True)
                self.updating = True
                self._go("download")
                log_line(f"updating {installed or 'nothing'} -> {update['version']}")
                try:
                    install_update(update, self.base, self._progress, self._unpacking)
                    if self.step == "install":
                        save_seconds(self.base, INSTALL_TIME_FILE, DEFAULT_INSTALL_S, time.monotonic() - self.step_since)
                    log_line(f"updated to {update['version']}")
                except Exception as exc:
                    self.problem = str(exc)
                    self.failed = True
                    log_line(f"update to {update['version']} failed: {exc}")
            version = read_version(live)
            if self.launch is not None and version is not None:
                if self.failed and self.shown:
                    self.status = say("Couldn't update. Opening {0} instead", version)
                    self.detail = ""
                    time.sleep(FAILED_NOTICE_S)
                self.failed, after = False, self.updating and not self.failed
                self.updating = False
                self._open(self.launch, after_update=after)
        finally:
            self.finished.set()

    def run_opening(self, pid: int) -> None:
        """Only the loading window, for a GD Quiet that's already starting (--opening)."""
        try:
            self._open(lambda: Running(pid))
        finally:
            self.finished.set()


def _mb(n: int) -> str:
    return f"{n / (1024 * 1024):.1f} MB"


def _asset(name: str) -> Path:
    return Path(getattr(sys, "_MEIPASS", launcher_dir())) / "assets" / name


# ---------------------------------------------------------------------------
# The window
# ---------------------------------------------------------------------------

# The updater's window as it's always been (up to launcher 10 tkinter drew it): Windows' own dark
# title bar with minimize and X, the logo, what's happening, the bar, how far along and the %.
# Since launcher 11 it also shows GD Quiet loading; its look doesn't change for that.
COLORS = {"bg": "#1a1b1e", "ink": "#eceff4", "muted": "#a5abb8", "faint": "#767c8a", "track": "#2a2d33", "fill": "#2d7e8f", "warn": "#d9a441"}
WINDOW_TITLE = "GD Quiet Updater"   # not "GD Quiet": that title is how the app's own window is found
WINDOW_W, WINDOW_H = 400, 128       # inside its frame
WINDOW_STYLE = 0x00CA0000           # WS_CAPTION | WS_SYSMENU | WS_MINIMIZEBOX: its size is fixed
FRONT_S = 0.8   # kept in front this long as it appears, then it behaves like any window


class LoadingWindow:
    """The one small window for all of it: see COLORS above.

    Drawn with Windows' own functions, not tkinter: that's 900 more files for the launcher to
    unpack each time, and the window took 2 seconds to appear instead of half a second."""

    def __init__(self, updater: Updater) -> None:
        import ctypes
        from ctypes import wintypes

        self.updater, self.ct = updater, ctypes
        self.u32, self.gdi, self.gdip = ctypes.WinDLL("user32"), ctypes.WinDLL("gdi32"), ctypes.WinDLL("gdiplus")
        self._declare(ctypes, wintypes)
        try:   # sharp text on scaled (125%, 150%...) screens
            ctypes.WinDLL("shcore").SetProcessDpiAwareness(1)
        except Exception:
            pass
        screen = self.u32.GetDC(None)
        self.scale = max(1.0, self.gdi.GetDeviceCaps(screen, 88) / 96.0)   # LOGPIXELSX
        self.u32.ReleaseDC(None, screen)
        self.w, self.h = self.px(WINDOW_W), self.px(WINDOW_H)
        self.bar = 0.0              # where the bar is drawn (it eases toward where it really is)
        self.shown_at = 0.0
        self.settled = False        # (no longer kept in front)
        self.closed_by_player = False
        self.last = time.monotonic()
        self.drawn: tuple[Any, ...] = ()
        self._fonts = {name: self.gdi.CreateFontW(-self.px(points * 96 / 72), 0, 0, 0, 400, 0, 0, 0, 1, 0, 0, 0, 0, face)
                       for name, points, face in (("big", 12, "Segoe UI Semibold"), ("plain", 9, "Segoe UI"), ("small", 8, "Segoe UI"))}
        self._start_gdiplus(ctypes)
        self.logo = ctypes.c_void_p()
        self.gdip.GdipLoadImageFromFile(str(_asset("launcher_logo.png")), ctypes.byref(self.logo))
        self.hwnd = self._create(ctypes)

    def px(self, v: float) -> int:
        return int(round(v * self.scale))

    # ---- Windows' side of it ----

    def _declare(self, ct: Any, wt: Any) -> None:
        """What the functions take and give back (handles are 64-bit: ctypes assumes 32)."""
        p, i, u = ct.c_void_p, ct.c_int, wt.UINT
        self.WNDPROC = ct.WINFUNCTYPE(ct.c_ssize_t, p, u, ct.c_size_t, ct.c_ssize_t)

        class WNDCLASSEX(ct.Structure):
            _fields_ = [("cbSize", u), ("style", u), ("lpfnWndProc", self.WNDPROC), ("cbClsExtra", i), ("cbWndExtra", i), ("hInstance", p),
                        ("hIcon", p), ("hCursor", p), ("hbrBackground", p), ("lpszMenuName", wt.LPCWSTR), ("lpszClassName", wt.LPCWSTR), ("hIconSm", p)]

        class PAINTSTRUCT(ct.Structure):
            _fields_ = [("hdc", p), ("fErase", wt.BOOL), ("rcPaint", wt.RECT), ("fRestore", wt.BOOL), ("fIncUpdate", wt.BOOL), ("rgbReserved", ct.c_byte * 32)]

        self.WNDCLASSEX, self.PAINTSTRUCT, self.RECT, self.MSG = WNDCLASSEX, PAINTSTRUCT, wt.RECT, wt.MSG
        for lib, name, back, takes in (
            (self.u32, "GetDC", p, [p]), (self.u32, "ReleaseDC", i, [p, p]), (self.u32, "RegisterClassExW", wt.ATOM, [p]),
            (self.u32, "CreateWindowExW", p, [wt.DWORD, wt.LPCWSTR, wt.LPCWSTR, wt.DWORD, i, i, i, i, p, p, p, p]),
            (self.u32, "DefWindowProcW", ct.c_ssize_t, [p, u, ct.c_size_t, ct.c_ssize_t]), (self.u32, "DestroyWindow", wt.BOOL, [p]),
            (self.u32, "BeginPaint", p, [p, p]), (self.u32, "EndPaint", wt.BOOL, [p, p]), (self.u32, "InvalidateRect", wt.BOOL, [p, p, wt.BOOL]),
            (self.u32, "SetTimer", ct.c_size_t, [p, ct.c_size_t, u, p]), (self.u32, "ShowWindow", wt.BOOL, [p, i]),
            (self.u32, "SetWindowPos", wt.BOOL, [p, p, i, i, i, i, u]), (self.u32, "SetForegroundWindow", wt.BOOL, [p]),
            (self.u32, "DrawTextW", i, [p, wt.LPCWSTR, i, p, u]), (self.u32, "FillRect", i, [p, p, p]), (self.u32, "GetClientRect", wt.BOOL, [p, p]),
            (self.u32, "LoadCursorW", p, [p, p]), (self.u32, "LoadImageW", p, [p, wt.LPCWSTR, u, i, i, u]),
            (self.u32, "GetMessageW", i, [p, p, u, u]), (self.u32, "DispatchMessageW", ct.c_ssize_t, [p]),
            (self.gdi, "GetDeviceCaps", i, [p, i]), (self.gdi, "CreateCompatibleDC", p, [p]), (self.gdi, "CreateCompatibleBitmap", p, [p, i, i]),
            (self.gdi, "SelectObject", p, [p, p]), (self.gdi, "DeleteObject", wt.BOOL, [p]), (self.gdi, "DeleteDC", wt.BOOL, [p]),
            (self.gdi, "BitBlt", wt.BOOL, [p, i, i, i, i, p, i, i, wt.DWORD]), (self.gdi, "CreateSolidBrush", p, [wt.DWORD]),
            (self.gdi, "SetTextColor", wt.DWORD, [p, wt.DWORD]), (self.gdi, "SetBkMode", i, [p, i]),
            (self.gdi, "CreateFontW", p, [i] * 5 + [wt.DWORD] * 8 + [wt.LPCWSTR]),
            (self.gdip, "GdiplusStartup", i, [p, p, p]), (self.gdip, "GdipLoadImageFromFile", i, [wt.LPCWSTR, p]), (self.gdip, "GdipCreateFromHDC", i, [p, p]),
            (self.gdip, "GdipSetInterpolationMode", i, [p, i]), (self.gdip, "GdipSetPixelOffsetMode", i, [p, i]), (self.gdip, "GdipSetSmoothingMode", i, [p, i]),
            (self.gdip, "GdipDrawImageRectI", i, [p, p, i, i, i, i]), (self.gdip, "GdipCreateSolidFill", i, [wt.DWORD, p]), (self.gdip, "GdipDeleteBrush", i, [p]),
            (self.gdip, "GdipFillRectangle", i, [p, p] + [ct.c_float] * 4), (self.gdip, "GdipDeleteGraphics", i, [p]),
        ):
            function = getattr(lib, name)
            function.restype, function.argtypes = back, takes

    def _start_gdiplus(self, ct: Any) -> None:
        class Input(ct.Structure):
            _fields_ = [("version", ct.c_uint32), ("callback", ct.c_void_p), ("no_thread", ct.c_int), ("no_codecs", ct.c_int)]

        self._token = ct.c_size_t()
        if self.gdip.GdiplusStartup(ct.byref(self._token), ct.byref(Input(1, None, 0, 0)), None) != 0:
            raise OSError("GDI+ didn't start")

    def _create(self, ct: Any) -> int:
        self._proc = self.WNDPROC(self._message)   # (kept: Windows calls it for as long as the window lives)
        name = f"GDQuietLoading{id(self):x}"        # (its own kind of window: Windows keeps the function with the name)
        icon = str(_asset("gdquiet.ico"))
        big, little = (self.u32.LoadImageW(None, icon, 1, self.u32.GetSystemMetrics(m), self.u32.GetSystemMetrics(m), 0x10) for m in (11, 49))
        kind = self.WNDCLASSEX(ct.sizeof(self.WNDCLASSEX), 0, self._proc, 0, 0, None, big, self.u32.LoadCursorW(None, ct.c_void_p(32512)),
                               self.gdi.CreateSolidBrush(self._color("bg")), None, name, little)
        self.u32.RegisterClassExW(ct.byref(kind))
        x, y = (self.u32.GetSystemMetrics(0) - self.w) // 2, (self.u32.GetSystemMetrics(1) - self.h) // 2
        hwnd = self.u32.CreateWindowExW(0, name, WINDOW_TITLE, WINDOW_STYLE, x, y, self.w, self.h, None, None, None, None)
        if not hwnd:
            raise OSError("no window")
        try:   # dark title bar, like GD Quiet
            dwm = ct.WinDLL("dwmapi").DwmSetWindowAttribute
            dwm.argtypes = [ct.c_void_p, ct.c_uint, ct.c_void_p, ct.c_uint]
            dwm(hwnd, 20, ct.byref(ct.c_int(1)), 4)
        except Exception:
            pass
        # As big as it has to be for that much room inside its frame.
        inside = self.RECT()
        self.u32.GetClientRect(hwnd, ct.byref(inside))
        self.u32.SetWindowPos(hwnd, None, 0, 0, 2 * self.w - inside.right, 2 * self.h - inside.bottom, 0x16)   # (where it is, as it is)
        return int(hwnd)

    def _color(self, name: str) -> int:
        """A color as Windows has them: blue, green, red."""
        r, g, b = (int(COLORS[name][i:i + 2], 16) for i in (1, 3, 5))
        return r | g << 8 | b << 16

    def run(self) -> None:
        self.u32.SetTimer(self.hwnd, 1, 15, None)
        self._tick()
        message = self.MSG()
        while self.u32.GetMessageW(self.ct.byref(message), None, 0, 0) > 0:
            self.u32.DispatchMessageW(self.ct.byref(message))

    def _message(self, hwnd: int, what: int, wide: int, long: int) -> int:
        try:
            if what == 0x113:                   # WM_TIMER
                self._tick()
                return 0
            if what == 0x0F:                    # WM_PAINT
                paint = self.PAINTSTRUCT()
                self._paint(self.u32.BeginPaint(hwnd, self.ct.byref(paint)))
                self.u32.EndPaint(hwnd, self.ct.byref(paint))
                return 0
            if what == 0x14:                    # WM_ERASEBKGND: drawn whole right then, never empty first
                self._paint(wide)
                return 1
            if what == 0x10:                    # WM_CLOSE: mid-update it would leave a half install
                self.closed_by_player = self.updater.step in OPENING_STEPS   # (GD Quiet carries on opening)
                return 0
            if what == 0x02:                    # WM_DESTROY
                self.u32.PostQuitMessage(0)
                return 0
        except Exception:
            pass
        return int(self.u32.DefWindowProcW(hwnd, what, wide, long))

    # ---- what it shows ----

    def _appear(self, now: float) -> None:
        self.shown_at = now
        self.u32.ShowWindow(self.hwnd, 5)
        self.u32.SetWindowPos(self.hwnd, self.ct.c_void_p(-1), 0, 0, 0, 0, 0x13)   # on top as it appears
        # (The launcher is then the program in front, which may pass that on to GD Quiet.)
        self.u32.SetForegroundWindow(self.hwnd)
        self.updater.shown = True
        if self.updater.news is not None:
            self.updater.news.window_up()

    def _tick(self) -> None:
        up, now = self.updater, time.monotonic()
        dt, self.last = min(0.1, now - self.last), now
        if up.wants_window() and not self.closed_by_player:
            if not self.shown_at:
                self._appear(now)
            elif not self.settled and now - self.shown_at > FRONT_S:
                self.settled = True
                self.u32.SetWindowPos(self.hwnd, self.ct.c_void_p(-2), 0, 0, 0, 0, 0x13)   # then like any window
        elif self.shown_at:
            self.shown_at, up.shown = 0.0, False
            self.u32.ShowWindow(self.hwnd, 0)
        if up.finished.is_set() and not self.shown_at:
            self.u32.DestroyWindow(self.hwnd)
            return
        # The bar eases toward where it really is, so it moves smoothly (and is full when GD
        # Quiet opens, not catching up afterwards). Never backwards: a step starts where the
        # last one ended.
        target = max(self.bar, up.display_fraction(now))
        self.bar += (target - self.bar) * (1.0 - math.exp(-(16.0 if up.step == "done" else 5.0) * dt))
        if target - self.bar < 0.002:
            self.bar = target
        shows = (up.status, up.detail, up.failed, up.showing_percent(), round(self.bar * self.w * 4))
        if shows != self.drawn:
            self.drawn = shows
            self.u32.InvalidateRect(self.hwnd, None, False)

    def _text(self, dc: int, text: str, font: str, color: str, x: int, y: int, right: int, to_the_right: bool = False) -> None:
        """One line from `x` to `right`, cut short with "…" if it doesn't fit."""
        if not text:
            return
        self.gdi.SelectObject(dc, self._fonts[font])
        self.gdi.SetTextColor(dc, self._color(color))
        room = self.RECT(x, y, right, y + self.px(26))
        self.u32.DrawTextW(dc, text, -1, self.ct.byref(room), 0x8820 | (2 if to_the_right else 0))   # one line, "…", & as it is

    def _paint(self, screen: int) -> None:
        up, px, ct = self.updater, self.px, self.ct
        dc = self.gdi.CreateCompatibleDC(screen)
        sheet = self.gdi.CreateCompatibleBitmap(screen, self.w, self.h)
        old = self.gdi.SelectObject(dc, sheet)
        brush = self.gdi.CreateSolidBrush(self._color("bg"))
        self.u32.FillRect(dc, ct.byref(self.RECT(0, 0, self.w, self.h)), brush)
        self.gdi.DeleteObject(brush)
        left, right = px(20), self.w - px(20)
        logo, under = px(40), px(94) + 1
        art = ct.c_void_p()
        self.gdip.GdipCreateFromHDC(dc, ct.byref(art))
        self.gdip.GdipSetInterpolationMode(art, 7)   # the best scaling
        self.gdip.GdipSetPixelOffsetMode(art, 4)
        self.gdip.GdipSetSmoothingMode(art, 4)       # (the end of the bar between two pixels)
        if self.logo:
            self.gdip.GdipDrawImageRectI(art, self.logo, left, px(18), logo, logo)
        for name, width in (("track", float(right - left)), ("fill", (right - left) * self.bar)):
            paint = ct.c_void_p()
            self.gdip.GdipCreateSolidFill(0xFF000000 | int(COLORS[name][1:], 16), ct.byref(paint))
            self.gdip.GdipFillRectangle(art, paint, float(left), float(px(82)), width, float(max(2, px(4))))
            self.gdip.GdipDeleteBrush(paint)
        self.gdip.GdipDeleteGraphics(art)
        self.gdi.SetBkMode(dc, 1)
        x = left + logo + px(14) + 1
        self._text(dc, "GD Quiet", "big", "ink", x, px(18) + 1, right)
        self._text(dc, up.status, "plain", "warn" if up.failed else "muted", x, px(42) + 1, right)
        self._text(dc, up.detail, "small", "faint", left + 1, under, right - px(40))
        self._text(dc, f"{int(self.bar * 100)}%" if up.showing_percent() else "", "small", "muted", right - px(40), under, right - 1, True)
        self.gdi.BitBlt(screen, 0, 0, self.w, self.h, dc, 0, 0, 0xCC0020)
        self.gdi.SelectObject(dc, old)
        self.gdi.DeleteObject(sheet)
        self.gdi.DeleteDC(dc)


def _show_window(updater: Updater) -> None:
    LoadingWindow(updater).run()


def _tell(text: str) -> None:
    try:
        import ctypes

        ctypes.windll.user32.MessageBoxW(None, text, "GD Quiet", 0x10030)   # MB_ICONWARNING, MB_SETFOREGROUND
    except Exception:
        pass


def _say_blocked(why: str) -> int:
    """Windows didn't start GD Quiet: say what to do about it."""
    log_line(f"Windows didn't start GD Quiet: {why}")
    _tell("\n\n".join((
        say("Windows or your antivirus didn't let GD Quiet open. Allow GD Quiet in your antivirus, then open it again."),
        say("If that doesn't help, uninstall GD Quiet and install it again from {0}. Your levels and settings stay.", DOWNLOAD_PAGE),
        f"({why})")))
    return 1


def _start(live: Path, args: list[str]) -> int:
    """Open GD Quiet with no loading window."""
    let_app_come_forward()
    try:
        start_app(live, args)
    except OSError as exc:
        return _say_blocked(str(exc.strerror or exc))
    return 0


def _news(name: str = "") -> OpeningNews | None:
    try:
        return OpeningNews(name)
    except Exception:
        return None   # (the bar goes by the clock)


def show_opening(name: str, pid: int) -> int:
    """--opening: the loading window for a GD Quiet that's already starting."""
    updater = Updater(data_dir(), launcher_dir() / "bundled", check=False, news=_news(name))
    worker = threading.Thread(target=updater.run_opening, args=(pid,), daemon=True)
    worker.start()
    try:
        _show_window(updater)
    except Exception:
        pass
    return 0


def main(argv: list[str] | None = None) -> int:
    args = list(sys.argv[1:] if argv is None else argv)
    use_language()
    if len(args) >= 3 and args[0] == "--opening" and args[2].isdigit():
        return show_opening(args[1], int(args[2]))
    relaunch_after, target_tag, passthrough = parse_args(args)
    # (GD Quiet's own restart is always gone on with: it's closing, and counts on this launcher.)
    if another_is_opening_it() and not relaunch_after:
        return 0
    try:
        return _open_it(relaunch_after, target_tag, passthrough)
    finally:
        let_go()


def _open_it(relaunch_after: int, target_tag: str, passthrough: list[str]) -> int:
    base = data_dir()
    live = base / "app"
    remember_launcher(base)
    running = not relaunch_after and app_is_running() and read_version(live) is not None
    closing = running and app_is_closing()   # (closed a moment ago: it opens again as usual, once that's done)
    if running and not closing:
        # It can't be replaced while it runs: just open it (it brings its window forward).
        return _start(live, passthrough)

    # "Install update" in the app always updates; otherwise only with automatic checks on.
    check = bool(relaunch_after or target_tag) or wants_update_checks()
    quiet = opens_quietly(passthrough)
    news = None if quiet else _news()
    updater = Updater(
        base, launcher_dir() / "bundled", target_tag, check=check, relaunch_after=relaunch_after, news=news, quiet=quiet, closing=closing,
        launch=lambda: start_app(live, passthrough, news.name if news is not None else ""),
    )
    worker = threading.Thread(target=updater.run, daemon=True)
    worker.start()
    try:
        _show_window(updater)
    except Exception:
        pass   # no window: just wait
    worker.join()

    if updater.launched:
        return 0
    if updater.blocked:
        return _say_blocked(updater.blocked)
    if read_version(live) is None:
        _tell(
            say("GD Quiet couldn't be set up. Check your internet connection and open it again, or download it again from {0}", DOWNLOAD_PAGE)
            + (f"\n\n({updater.problem})" if updater.problem else "")
        )
        return 1
    return _start(live, passthrough)


if __name__ == "__main__":
    sys.exit(main())
