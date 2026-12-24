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

While an update downloads (or the check takes a moment), a small window shows
what's happening. Its bar is made of the steps that really happen: with no update
it's only "Opening GD Quiet" (0 to 100%); with one, downloading (by the MB),
installing, then opening. The timed steps follow how long they took on this PC
last time, and 100% is the moment GD Quiet's own window appears. Then GD Quiet's
window is brought to the front (the launcher had the focus, so closing it used to
leave GD Quiet behind whatever was open before).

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
"""

from __future__ import annotations

import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
import threading
import time
import urllib.request
import zipfile
from pathlib import Path
from typing import Any, Callable

# Raise this whenever this file changes: GD Quiet replaces an older launcher with the new one.
LAUNCHER_VERSION = 10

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
MUTEX_NAME = "Local\\GDQuiet.SingleInstance"   # held by a running GD Quiet (single_instance.py)
CHECK_TIMEOUT_S = 5.0
DOWNLOAD_TIMEOUT_S = 30.0
SHOW_WINDOW_AFTER_S = 0.7   # only show "Checking for updates" if it takes a while
MAX_APP_BYTES = 300 * 1024 * 1024
APP_WINDOW_TITLE = "GD Quiet"   # the app's main window
APP_OPEN_WAIT_S = 20.0
FAILED_NOTICE_S = 2.5
# Moving the app folder can fail for a moment right after GD Quiet closes or the
# update is unpacked (Windows Defender scanning the new exe, a process finishing):
# it's tried again for this long before giving up.
SWAP_RETRY_S = 20.0
LOG_FILE = "launcher.log"
LOG_MAX_BYTES = 64 * 1024
# The bar: each step that happens gets a share of it. With no update there's only
# opening, so it runs 0 to 100% while GD Quiet starts (it started at 88% before,
# which looked random). With an update: downloading (by the MB), installing, opening.
OPEN_ONLY_PLAN = {"open": (0.0, 1.0)}
UPDATE_PLAN = {"download": (0.0, 0.75), "install": (0.75, 0.85), "open": (0.85, 1.0)}
# A timed step (installing, opening) reaches TIMED_AT_USUAL of its share in the time it
# usually takes here, then slows down; it stops at TIMED_CAP until the step really ends.
TIMED_AT_USUAL = 0.85
TIMED_CAP = 0.97
OPEN_TIME_FILE = "open_seconds.txt"
INSTALL_TIME_FILE = "install_seconds.txt"
DEFAULT_OPEN_S = 4.0
DEFAULT_INSTALL_S = 4.0
DONE_HOLD_S = 0.25   # show 100% for a moment before the window closes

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


def _setting(key: str, default: bool) -> bool:
    try:
        data = json.loads(settings_path().read_text(encoding="utf-8"))
        return bool(data.get(key, default)) if isinstance(data, dict) else default
    except Exception:
        return default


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


def wait_for_exit(pid: int, timeout_s: float = 60.0) -> None:
    try:
        import ctypes

        handle = ctypes.windll.kernel32.OpenProcess(0x00100000, False, int(pid))   # SYNCHRONIZE
        if handle:
            ctypes.windll.kernel32.WaitForSingleObject(handle, int(timeout_s * 1000))
            ctypes.windll.kernel32.CloseHandle(handle)
    except Exception:
        pass


def start_app(live: Path, args: list[str]) -> Any:
    # A PyInstaller exe started from another one must not inherit its unpack folder.
    env = {k: v for k, v in os.environ.items() if not k.startswith(("_PYI", "_MEI"))}
    env["GDQUIET_LAUNCHER"] = str(Path(sys.executable).resolve()) if getattr(sys, "frozen", False) else ""
    return subprocess.Popen([str(live / APP_EXE), *args], cwd=str(live), env=env, close_fds=True)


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
    child) shows it, else 0.

    Only a visible window titled "GD Quiet" (the app takes that title once its page
    has loaded) from that process counts. Any window with that title used to count,
    from any program, hidden or not: something else with the title made the bar
    finish and close seconds before GD Quiet was on screen."""
    try:
        import ctypes
        from ctypes import wintypes

        user32 = ctypes.windll.user32
        ours = {int(pid)} | _child_pids(int(pid)) if pid else set()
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
            owner = wintypes.DWORD()
            user32.GetWindowThreadProcessId(hwnd, ctypes.byref(owner))
            if not ours or int(owner.value) in ours:
                found[0] = int(hwnd or 0) or 1
                return False
            return True

        user32.EnumWindows(check, 0)
        return found[0]
    except Exception:
        return 1   # can't tell: don't hold the bar up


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


def wait_for_app_window(proc: Any, timeout_s: float = APP_OPEN_WAIT_S) -> bool:
    """Keep the launcher window up until GD Quiet's window exists, so there's
    no gap with nothing on screen while it starts, then put that window in front.
    True if the window appeared."""
    end = time.monotonic() + timeout_s
    pid = getattr(proc, "pid", None)
    while time.monotonic() < end:
        hwnd = app_window(pid)
        if hwnd:
            bring_to_front(hwnd)
            return True
        try:
            if proc is not None and proc.poll() is not None:
                return False   # it closed (or handed over to a copy already running)
        except Exception:
            return False
        time.sleep(0.05)
    return False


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


def read_open_time(base: Path) -> float:
    """How long GD Quiet usually takes to open on this PC (seconds)."""
    return read_seconds(base, OPEN_TIME_FILE, DEFAULT_OPEN_S)


def save_open_time(base: Path, seconds: float) -> None:
    save_seconds(base, OPEN_TIME_FILE, DEFAULT_OPEN_S, seconds)


def timed_share(elapsed: float, usual: float) -> float:
    """How far through a timed step the bar shows: TIMED_AT_USUAL at its usual time,
    then slower, never past TIMED_CAP (the step ending is what fills it)."""
    import math

    rate = -math.log(1.0 - TIMED_AT_USUAL) / max(0.5, usual)
    return min(TIMED_CAP, 1.0 - math.exp(-rate * max(0.0, elapsed)))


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


class Updater:
    """The work, on a background thread; the window just shows its state.

    `step` is what's happening ("check", "download", "install", "open", "done");
    `display_fraction()` is where the bar is (see OPEN_ONLY_PLAN and UPDATE_PLAN).
    """

    def __init__(
        self,
        base: Path,
        bundle: Path,
        target_tag: str = "",
        check: bool = True,
        launch: Callable[[], Any] | None = None,
    ) -> None:
        self.base, self.bundle, self.target_tag, self.check = base, bundle, target_tag, check
        self.launch = launch
        self.status = "Checking for updates"
        self.detail = ""
        # The step and when it started, set together (one assignment): the window reads
        # them from its own thread, and a new step with the old step's clock (or the
        # other way round) put the bar back to the start of a step for a moment.
        self.step_state: tuple[str, float] = ("check", time.monotonic())
        self.plan = OPEN_ONLY_PLAN
        self.done = 0
        self.total = 0
        self.downloading = False
        self.failed = False
        self.shown = False          # set by the window once it's on screen
        self.launched = False
        self.finished = threading.Event()
        self.problem = ""
        self.expected_open_s = read_open_time(base)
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
        self.step_state = (step, time.monotonic())

    def _progress(self, done: int, total: int) -> None:
        self.done, self.total = done, total
        if total > 0:
            self.detail = f"Downloading: {_mb(done)} of {_mb(total)}"
        else:
            self.detail = f"Downloading: {_mb(done)}"

    def _unpacking(self) -> None:
        self.detail = "Installing"
        self._go("install")

    def showing_percent(self) -> bool:
        """The % only means something once a step with a known length is under way."""
        return self.step != "check" and not self.failed

    def display_fraction(self, now: float | None = None) -> float:
        """Where the bar is: the step's place in the plan, and how far into it."""
        step, since = self.step_state
        if step == "done":
            return 1.0
        if step not in self.plan:
            return 0.0
        lo, hi = self.plan[step]
        if step == "download":
            share = min(1.0, self.done / self.total) if self.total > 0 else 0.0
        else:
            usual = self.expected_install_s if step == "install" else self.expected_open_s
            share = timed_share((time.monotonic() if now is None else now) - since, usual)
        return lo + (hi - lo) * share

    def run(self) -> None:
        try:
            live = self.base / "app"
            try:
                seed_from_bundle(self.bundle, live)
            except Exception as exc:
                self.problem = str(exc)
            installed = read_version(live)
            update = None
            if self.check or installed is None:
                try:
                    update = pick_release(fetch_releases(), installed, wants_betas(), self.target_tag)
                except Exception:
                    update = None   # offline, rate-limited or GitHub down: open what's installed
            if update is not None:
                self.status = f"Updating to {update['version']}"
                self.detail = ""
                self.plan = UPDATE_PLAN
                self.downloading = True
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
                    self.status = f"Couldn't update. Opening {version} instead"
                    self.detail = ""
                    time.sleep(FAILED_NOTICE_S)
                self.status = "Opening GD Quiet"
                self.detail = ""
                self._go("open")
                started = self.step_since
                let_app_come_forward()
                proc = self.launch()
                self.launched = True
                if self.shown:
                    opened = wait_for_app_window(proc)   # (and puts GD Quiet's window in front)
                    if opened:
                        save_open_time(self.base, time.monotonic() - started)
                    self._go("done")
                    time.sleep(DONE_HOLD_S)   # let the full bar show before the window closes
        finally:
            self.finished.set()


def _mb(n: int) -> str:
    return f"{n / (1024 * 1024):.1f} MB"


def _asset(name: str) -> Path:
    return Path(getattr(sys, "_MEIPASS", launcher_dir())) / "assets" / name


def _show_window(updater: Updater) -> None:
    """A small window in GD Quiet's own colors: logo, what's happening, and a
    progress bar with the size and %. Only shown when the check takes a moment
    or an update is downloading."""
    import tkinter as tk

    try:   # sharp text and bar on scaled (125%, 150%...) screens
        import ctypes

        ctypes.windll.shcore.SetProcessDpiAwareness(1)
    except Exception:
        pass

    bg, ink, muted, faint = "#1a1b1e", "#eceff4", "#a5abb8", "#767c8a"
    track, accent, warn = "#2a2d33", "#2d7e8f", "#d9a441"

    root = tk.Tk()
    root.withdraw()
    root.title("GD Quiet Updater")   # not "GD Quiet": that title is how the app's own window is found
    root.configure(bg=bg)
    root.resizable(False, False)
    scale = max(1.0, root.winfo_fpixels("1i") / 96.0)

    def px(v: float) -> int:
        return int(round(v * scale))

    try:
        icon = _asset("gdquiet.ico")
        if icon.is_file():
            root.iconbitmap(str(icon))
    except Exception:
        pass
    w, h = px(400), px(128)
    root.geometry(f"{w}x{h}+{(root.winfo_screenwidth() - w) // 2}+{(root.winfo_screenheight() - h) // 2}")
    try:   # dark title bar, like GD Quiet
        import ctypes

        root.update_idletasks()
        hwnd = ctypes.windll.user32.GetParent(root.winfo_id())
        ctypes.windll.dwmapi.DwmSetWindowAttribute(hwnd, 20, ctypes.byref(ctypes.c_int(1)), 4)
    except Exception:
        pass

    logo_img = None
    try:
        logo_img = tk.PhotoImage(file=str(_asset("launcher_logo.png")))   # 80 px
        if scale < 1.5:
            logo_img = logo_img.subsample(2)                                 # 40 px
    except Exception:
        logo_img = None
    text_x = px(20)
    if logo_img is not None:
        tk.Label(root, image=logo_img, bg=bg, bd=0).place(x=px(20), y=px(18))
        text_x = px(20) + logo_img.width() + px(14)

    tk.Label(root, text="GD Quiet", bg=bg, fg=ink, font=("Segoe UI Semibold", 12), bd=0).place(x=text_x, y=px(18))
    status = tk.Label(root, text=updater.status, bg=bg, fg=muted, font=("Segoe UI", 9), bd=0)
    status.place(x=text_x, y=px(42))

    bar_w, bar_h = w - px(40), max(2, px(4))
    bar = tk.Canvas(root, width=bar_w, height=bar_h, bg=track, highlightthickness=0, bd=0)
    bar.place(x=px(20), y=px(82))
    fill = bar.create_rectangle(0, 0, 0, bar_h, fill=accent, width=0)
    detail = tk.Label(root, text="", bg=bg, fg=faint, font=("Segoe UI", 8), bd=0)
    detail.place(x=px(20), y=px(94))
    percent = tk.Label(root, text="", bg=bg, fg=muted, font=("Segoe UI", 8), bd=0)
    percent.place(x=w - px(20), y=px(94), anchor="ne")

    started = time.monotonic()
    shown_fraction = [0.0]

    def tick() -> None:
        if updater.finished.is_set():
            root.destroy()
            return
        if root.state() == "withdrawn" and (updater.downloading or time.monotonic() - started >= SHOW_WINDOW_AFTER_S):
            root.deiconify()
            updater.shown = True
        status.config(text=updater.status, fg=warn if updater.failed else muted)
        detail.config(text=updater.detail)
        # Ease toward the real progress so the bar fills smoothly (fast enough
        # that it's at 100% when GD Quiet opens, not catching up afterwards).
        # Never backwards (a step starts where the last one ended).
        target = max(shown_fraction[0], updater.display_fraction())
        shown_fraction[0] += (target - shown_fraction[0]) * 0.5
        if target - shown_fraction[0] < 0.004:
            shown_fraction[0] = target
        bar.coords(fill, 0, 0, bar_w * shown_fraction[0], bar_h)
        percent.config(text=f"{int(shown_fraction[0] * 100)}%" if updater.showing_percent() else "")
        root.after(30, tick)

    root.after(30, tick)
    root.protocol("WM_DELETE_WINDOW", lambda: None)   # closing it mid-update would leave a half install
    root.mainloop()


def _tell(text: str) -> None:
    try:
        import ctypes

        ctypes.windll.user32.MessageBoxW(None, text, "GD Quiet", 0x30)
    except Exception:
        pass


def main(argv: list[str] | None = None) -> int:
    relaunch_after, target_tag, passthrough = parse_args(list(sys.argv[1:] if argv is None else argv))
    base = data_dir()
    live = base / "app"
    remember_launcher(base)
    if relaunch_after:
        wait_for_exit(relaunch_after)
    if app_is_running() and read_version(live):
        # It can't be replaced while it runs: just open it (it brings its window forward).
        let_app_come_forward()
        start_app(live, passthrough)
        return 0

    # "Install update" in the app always updates; otherwise only with automatic checks on.
    check = bool(relaunch_after or target_tag) or wants_update_checks()
    updater = Updater(
        base, launcher_dir() / "bundled", target_tag, check=check, launch=lambda: start_app(live, passthrough)
    )
    worker = threading.Thread(target=updater.run, daemon=True)
    worker.start()
    try:
        _show_window(updater)
    except Exception:
        pass   # no window (tkinter missing): just wait
    worker.join()

    if updater.launched:
        return 0
    if read_version(live) is None:
        _tell(
            "GD Quiet couldn't be set up. Check your internet connection and open it again, "
            f"or download it again from {DOWNLOAD_PAGE}" + (f"\n\n({updater.problem})" if updater.problem else "")
        )
        return 1
    let_app_come_forward()
    start_app(live, passthrough)
    return 0


if __name__ == "__main__":
    sys.exit(main())
