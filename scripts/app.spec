# GD Quiet, built as a folder: dist/GDQuietApp/ (release.yml: pyinstaller --noconfirm scripts/app.spec)
#
#   GDQuietApp.exe          GD Quiet itself
#   GDQuietWatcher.exe      GD Quiet Watcher (Settings, opt-in: app/background.py)
#   _internal/              what both of them use
#
# A folder, not one exe: a single exe unpacks all of itself (over 1,000 files) into a temporary
# folder at every start, and Windows checks each of them again, which was several seconds of
# every start. The launcher unpacks the folder once, when it installs the update.

import re
import sys
from pathlib import Path

from PyInstaller.utils.hooks import collect_all, collect_data_files, collect_dynamic_libs, collect_submodules

ROOT = Path(SPECPATH).parent
sys.path.insert(0, str(ROOT / "scripts"))
from version_info import about  # noqa: E402

VERSION = re.search(r'^APP_VERSION = "([^"]*)"', (ROOT / "app" / "updater.py").read_text(encoding="utf-8"), re.M).group(1)
ICON = str(ROOT / "app" / "assets" / "gdquiet.ico")

datas = [(str(ROOT / "logo.png"), "."), (ICON, "assets"), (str(ROOT / "app" / "ui"), "ui")]
binaries = []
hidden = ["web_ui", "av", "PIL._tkinter_finder"]
for package in ("bleak", "winrt", "pystray"):
    hidden += collect_submodules(package)
binaries += collect_dynamic_libs("winrt")
datas += collect_data_files("winrt")
for package in ("webview", "pythonnet", "clr_loader"):
    more_datas, more_binaries, more_hidden = collect_all(package)
    datas += more_datas
    binaries += more_binaries
    hidden += more_hidden

app = Analysis([str(ROOT / "app" / "gdquiet.py")], pathex=[str(ROOT / "app")], binaries=binaries, datas=datas, hiddenimports=hidden)
app_exe = EXE(PYZ(app.pure), app.scripts, [], exclude_binaries=True, name="GDQuietApp", console=False, icon=ICON,
              version=about("GD Quiet", "GDQuietApp.exe", VERSION))

# GD Quiet Watcher only reads Geometry Dash and writes what you played: it starts from a file
# of its own and has nothing in it that could mute or press keys. (friend_watch.py, off until it's turned on, asks through
# Windows' own WinHTTP: Python's parts that go online stay out.)
back = Analysis([str(ROOT / "app" / "gdquiet_background.py")], pathex=[str(ROOT / "app")],
                excludes=["tkinter", "PIL", "webview", "clr", "av", "winrt", "bleak", "pystray", "pycaw", "comtypes", "mss", "numpy",
                          "urllib.request", "http", "ssl", "_ssl", "socket", "_socket", "sqlite3", "unittest", "pydoc"])
back_exe = EXE(PYZ(back.pure), back.scripts, [], exclude_binaries=True, name="GDQuietWatcher", console=False, icon=ICON,
               version=about("GD Quiet Watcher", "GDQuietWatcher.exe", VERSION))

COLLECT(app_exe, app.binaries, app.datas, back_exe, back.binaries, back.datas, name="GDQuietApp")
