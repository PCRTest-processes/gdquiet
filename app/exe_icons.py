"""An app's own icon for the lists (Apps to mute, the Audio mixer), as a PNG the page can show.

From its program (`from_exe`), or for a Windows Store app without one in there from its package's logo. An app
on your list that isn't open has no running program to ask, so `find_exe` looks where Windows says it's
installed, and `Kept` remembers the icons of your apps on this PC (app_icons.json): for one that was only ever
seen open, like a game or a portable app."""

from __future__ import annotations

import base64
import ctypes
import glob
import io
import json
import os
import re
import threading
import winreg
from ctypes import wintypes
from pathlib import Path

from PIL import Image

from diagnostics import log

SIZE = 48                 # (shown at 20 to 30, on screens up to 150 % and more)
MOST = 80                 # apps remembered
_PNG = re.compile(r"data:image/png;base64,[A-Za-z0-9+/=]{20,60000}")
_NAME = re.compile(r'[^\\/:*?"<>|]{1,100}\.exe', re.IGNORECASE)
_PACKAGES = r"Software\Classes\Local Settings\Software\Microsoft\Windows\CurrentVersion\AppModel\Repository\Packages"


class _ICONINFO(ctypes.Structure):
    _fields_ = [
        ("fIcon", wintypes.BOOL),
        ("xHotspot", wintypes.DWORD),
        ("yHotspot", wintypes.DWORD),
        ("hbmMask", wintypes.HBITMAP),
        ("hbmColor", wintypes.HBITMAP),
    ]


class _BITMAP(ctypes.Structure):
    _fields_ = [
        ("bmType", wintypes.LONG),
        ("bmWidth", wintypes.LONG),
        ("bmHeight", wintypes.LONG),
        ("bmWidthBytes", wintypes.LONG),
        ("bmPlanes", wintypes.WORD),
        ("bmBitsPixel", wintypes.WORD),
        ("bmBits", ctypes.c_void_p),
    ]


class _BITMAPINFOHEADER(ctypes.Structure):
    _fields_ = [
        ("biSize", wintypes.DWORD),
        ("biWidth", wintypes.LONG),
        ("biHeight", wintypes.LONG),
        ("biPlanes", wintypes.WORD),
        ("biBitCount", wintypes.WORD),
        ("biCompression", wintypes.DWORD),
        ("biSizeImage", wintypes.DWORD),
        ("biXPelsPerMeter", wintypes.LONG),
        ("biYPelsPerMeter", wintypes.LONG),
        ("biClrUsed", wintypes.DWORD),
        ("biClrImportant", wintypes.DWORD),
    ]


class _Win32:
    """Its own copies of the DLLs: the types set here are nobody else's."""

    def __init__(self) -> None:
        self.user32, self.gdi32 = ctypes.WinDLL("user32"), ctypes.WinDLL("gdi32")
        self.user32.PrivateExtractIconsW.argtypes = [
            wintypes.LPCWSTR, ctypes.c_int, ctypes.c_int, ctypes.c_int,
            ctypes.POINTER(wintypes.HICON), ctypes.POINTER(wintypes.UINT), wintypes.UINT, wintypes.UINT,
        ]
        self.user32.PrivateExtractIconsW.restype = wintypes.UINT
        self.user32.GetIconInfo.argtypes = [wintypes.HICON, ctypes.POINTER(_ICONINFO)]
        self.user32.GetIconInfo.restype = wintypes.BOOL
        self.user32.DestroyIcon.argtypes = [wintypes.HICON]
        self.user32.GetDC.argtypes = [wintypes.HWND]
        self.user32.GetDC.restype = wintypes.HDC
        self.user32.ReleaseDC.argtypes = [wintypes.HWND, wintypes.HDC]
        self.gdi32.GetObjectW.argtypes = [wintypes.HANDLE, ctypes.c_int, ctypes.c_void_p]
        self.gdi32.GetObjectW.restype = ctypes.c_int
        self.gdi32.GetDIBits.argtypes = [
            wintypes.HDC, wintypes.HBITMAP, wintypes.UINT, wintypes.UINT, ctypes.c_void_p, ctypes.c_void_p, wintypes.UINT,
        ]
        self.gdi32.GetDIBits.restype = ctypes.c_int
        self.gdi32.DeleteObject.argtypes = [wintypes.HANDLE]

    def pixels(self, bitmap: int) -> Image.Image | None:
        about = _BITMAP()
        if not self.gdi32.GetObjectW(bitmap, ctypes.sizeof(about), ctypes.byref(about)):
            return None
        w, h = int(about.bmWidth), int(about.bmHeight)
        if w <= 0 or h <= 0:
            return None
        head = _BITMAPINFOHEADER(biSize=ctypes.sizeof(_BITMAPINFOHEADER), biWidth=w, biHeight=-h, biPlanes=1, biBitCount=32)
        # (GetDIBits also writes the colours of a bitmap with few of them after the header.)
        room, buf = ctypes.create_string_buffer(ctypes.sizeof(head) + 1024), ctypes.create_string_buffer(w * h * 4)
        ctypes.memmove(room, ctypes.byref(head), ctypes.sizeof(head))
        dc = self.user32.GetDC(None)
        try:
            rows = self.gdi32.GetDIBits(dc, bitmap, 0, h, buf, room, 0)
        finally:
            self.user32.ReleaseDC(None, dc)
        return Image.frombuffer("RGBA", (w, h), buf.raw, "raw", "BGRA", 0, 1) if rows else None


_win32: _Win32 | None = None


def _data_url(image: Image.Image) -> str:
    image = image.convert("RGBA")
    if image.size != (SIZE, SIZE):
        image.thumbnail((SIZE, SIZE), Image.Resampling.LANCZOS)
    out = io.BytesIO()
    image.save(out, format="PNG", optimize=True)
    return "data:image/png;base64," + base64.b64encode(out.getvalue()).decode("ascii")


def from_exe(path: str) -> str | None:
    """The icon of the program at `path` (None: it has none)."""
    global _win32
    if not path or not os.path.isfile(path):
        return None
    try:
        _win32 = _win32 or _Win32()
        return _own_icon(_win32, path) or _package_logo(Path(path))
    except Exception:
        log().debug("An app's icon couldn't be read", exc_info=True)
        return None


def _own_icon(win32: _Win32, path: str) -> str | None:
    icon, which = wintypes.HICON(), wintypes.UINT()
    if win32.user32.PrivateExtractIconsW(path, 0, SIZE, SIZE, ctypes.byref(icon), ctypes.byref(which), 1, 0) in (0, 0xFFFFFFFF) or not icon.value:
        return None
    about = _ICONINFO()
    try:
        if not win32.user32.GetIconInfo(icon, ctypes.byref(about)):
            return None
        image = win32.pixels(about.hbmColor) if about.hbmColor else None
        if image is None:
            return None
        if image.getchannel("A").getextrema()[1] == 0:   # (an old icon: what's see-through is in its mask, white)
            mask = win32.pixels(about.hbmMask)
            image.putalpha(mask.convert("L").point(lambda v: 0 if v else 255) if mask is not None and mask.size == image.size else 255)
        return _data_url(image)
    finally:
        for bitmap in (about.hbmColor, about.hbmMask):
            if bitmap:
                win32.gdi32.DeleteObject(bitmap)
        win32.user32.DestroyIcon(icon)


def _package_logo(exe: Path) -> str | None:
    """A Store app's logo, from what its package says about it."""
    root = next((folder for folder in list(exe.parents)[:4] if (folder / "AppxManifest.xml").is_file()), None)
    if root is None:
        return None
    text = (root / "AppxManifest.xml").read_text(encoding="utf-8", errors="replace")
    apps = re.findall(r"<Application\b.*?</Application>", text, re.S)
    own = [a for a in apps if re.search(r'Executable="(?:[^"]*[\\/])?' + re.escape(exe.name) + '"', a, re.I)]
    logo = next((m.group(1) for a in own + apps if (m := re.search(r'Square44x44Logo="([^"]+)"', a))), "")
    if not logo or ".." in logo:
        return None
    file = root / logo
    found = [f for f in glob.glob(glob.escape(str(file.with_suffix(""))) + "*" + file.suffix) if "contrast" not in f.lower()]

    def worth(name: str) -> tuple[bool, bool, int]:   # (big enough, without a plate behind it, and then the smallest)
        size, scale = re.search(r"targetsize-(\d+)", name), re.search(r"scale-(\d+)", name)
        px = int(size.group(1)) if size else 44 * int(scale.group(1)) // 100 if scale else 44
        return px < SIZE, "altform-unplated" not in name.lower(), px if px >= SIZE else -px

    if found:
        with Image.open(min(found, key=worth)) as image:
            return _data_url(image)
    return None


# ---- where an app that isn't open is ----

def _registry(root: int, key: str, value: str = "") -> str:
    try:
        with winreg.OpenKey(root, key) as handle:
            return os.path.expandvars(str(winreg.QueryValueEx(handle, value)[0])).strip().strip('"')
    except OSError:
        return ""


def _known(name: str) -> list[str]:
    """Those that Windows' own list of programs doesn't have."""
    if name in ("obs64.exe", "obs32.exe"):
        folder = _registry(winreg.HKEY_LOCAL_MACHINE, r"SOFTWARE\OBS Studio") or os.path.expandvars(r"%ProgramFiles%\obs-studio")
        return [os.path.join(folder, "bin", "64bit" if name == "obs64.exe" else "32bit", name)]
    if name in ("steam.exe", "steamwebhelper.exe"):
        return [_registry(winreg.HKEY_CURRENT_USER, r"Software\Valve\Steam", "SteamExe")]
    if name == "spotify.exe":
        return [os.path.expandvars(r"%APPDATA%\Spotify\Spotify.exe")]
    if name in ("discord.exe", "discordptb.exe", "discordcanary.exe"):
        folder = os.path.expandvars("%LOCALAPPDATA%\\" + name[:-4])
        return sorted(glob.glob(os.path.join(glob.escape(folder), "app-*", name)), key=os.path.getmtime, reverse=True)
    return []


def _packages() -> list[str]:
    folders = []
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, _PACKAGES) as key:
            for i in range(winreg.QueryInfoKey(key)[0]):
                folder = _registry(winreg.HKEY_CURRENT_USER, _PACKAGES + "\\" + winreg.EnumKey(key, i), "PackageRootFolder")
                if folder:
                    folders.append(folder)
    except OSError:
        pass
    return folders


def find_exe(name: str) -> str:
    """Where the app `name` ("obs64.exe") is installed ("": not found)."""
    name = name.lower()
    if not _NAME.fullmatch(name):
        return ""
    listed = "SOFTWARE\\Microsoft\\Windows\\CurrentVersion\\App Paths\\" + name
    windows = os.environ.get("SystemRoot") or r"C:\Windows"
    for path in (_registry(winreg.HKEY_CURRENT_USER, listed), _registry(winreg.HKEY_LOCAL_MACHINE, listed), *_known(name),
                 os.path.join(windows, name), os.path.join(windows, "System32", name)):
        if path and os.path.isfile(path):
            return path
    return next((path for folder in _packages() if os.path.isfile(path := os.path.join(folder, name))), "")


# ---- remembered ----

class Kept:
    """The icons of the apps on your list, for when they aren't open (only on this PC)."""

    def __init__(self, path: Path) -> None:
        self.path = path
        self._lock = threading.Lock()
        self._icons: dict[str, str] | None = None

    def _load(self) -> dict[str, str]:
        if self._icons is None:
            try:
                raw = json.loads(self.path.read_text(encoding="utf-8")) if self.path.stat().st_size < 8 * 1024 * 1024 else {}
            except (OSError, ValueError):
                raw = {}
            self._icons = {str(k): v for k, v in raw.items() if isinstance(v, str) and _PNG.fullmatch(v)} if isinstance(raw, dict) else {}
        return self._icons

    def get(self, name: str) -> str | None:
        with self._lock:
            return self._load().get(name)

    def keep(self, icons: dict[str, str]) -> None:
        with self._lock:
            had = self._load()
            now = {**{k: v for k, v in had.items() if k not in icons}, **icons}
            now = dict(list(now.items())[-MOST:])
            if now == had:
                return
            self._icons = now
            part = self.path.with_suffix(".tmp")
            try:
                part.write_text(json.dumps(now), encoding="utf-8")
                os.replace(part, self.path)
            except OSError:
                log().debug("The apps' icons couldn't be saved", exc_info=True)
