"""GD Quiet Watcher's own start-up file (GDQuietWatcher.exe): see background.py.

    --check     only make sure all its parts load (the release build), then close
"""

from __future__ import annotations

import sys
import types

# memory_reader.py asks psutil for Geometry Dash's process; here Windows is asked directly
# (background.find_process), so this program needs none of psutil, which brings the parts of
# Python that go online with it.
sys.modules.setdefault("psutil", types.ModuleType("psutil"))

# An update pack's newer files first, as in gdquiet.py (this file only follows: see follow_patch).
import beta_overlay  # noqa: E402

VERSION = beta_overlay.follow_patch() or beta_overlay.built_version()

import background  # noqa: E402
import memory_reader  # noqa: E402


def _find_game(process_name: str, strict: bool = False) -> int | None:
    return background.find_process(process_name)


memory_reader.find_game_pid = _find_game   # type: ignore[assignment]


def main() -> int:
    if "--check" in sys.argv:
        memory_reader.GameLevelReader("geometrydash.exe").close()
        return 0
    return background.Background(VERSION).run()


if __name__ == "__main__":
    sys.exit(main())
