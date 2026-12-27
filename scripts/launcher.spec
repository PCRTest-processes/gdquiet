# The launcher, one small exe: dist/launcher/GDQuiet.exe
# (release.yml: pyinstaller --noconfirm --distpath dist/launcher scripts/launcher.spec)
#
# It has to stay one file: the installer installs it, and GD Quiet swaps in a newer one itself.
# tkinter is left out on purpose: its 900 files made the window take 2 seconds to appear.

import re
import sys
from pathlib import Path

ROOT = Path(SPECPATH).parent
sys.path.insert(0, str(ROOT / "scripts"))
from version_info import about  # noqa: E402

VERSION = re.search(r"^LAUNCHER_VERSION = (\d+)", (ROOT / "app" / "launcher.py").read_text(encoding="utf-8"), re.M).group(1)
ASSETS = ROOT / "app" / "assets"

a = Analysis([str(ROOT / "app" / "launcher.py")], datas=[(str(ASSETS / "gdquiet.ico"), "assets"), (str(ASSETS / "launcher_logo.png"), "assets")],
             excludes=["tkinter", "unittest", "pydoc"])
EXE(PYZ(a.pure), a.scripts, a.binaries, a.datas, name="GDQuiet", console=False, icon=str(ASSETS / "gdquiet.ico"),
    version=about("GD Quiet", "GDQuiet.exe", VERSION))
