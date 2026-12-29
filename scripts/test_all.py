"""All the tests, two ways at the same time. GitHub does both for each commit (tests.yml, a machine for
each way), so nothing has to run on this PC: scripts/test_on_github.py does it before a push to main.

  python scripts/test_all.py            both, on this PC
  python scripts/test_all.py together   only one of the two, with the Python it's started with (GitHub)
  python scripts/test_all.py apart
  python scripts/test_all.py -j 6       more test files side by side (default 3: light enough to play next to)

1. Together: Python 3.14, every test in one process, on a copy with this version and made-up sign-in
   settings written in, as in a release's build. What one test leaves behind for another shows up here.
2. Apart: Python 3.12, each test file in a process of its own, a few side by side, on a copy as it is
   in the repo.

Both test the files as they are now (committed or not, without what .gitignore leaves out), so
working on while it runs changes nothing in it.
"""

from __future__ import annotations

import concurrent.futures
import os
import re
import shutil
import stat
import subprocess
import sys
import tempfile
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
TOGETHER, APART = ("py", "-3.14"), ("py", "-3.12")
LOW = getattr(subprocess, "BELOW_NORMAL_PRIORITY_CLASS", 0)
MADE_UP = {   # (.invalid: an address that never exists)
    "app/supabase_config.py": {"SUPABASE_URL": "https://made-up.invalid", "SUPABASE_KEY": "made-up"},
    "app/google_config.py": {"GOOGLE_CLIENT_ID": "made-up.apps.googleusercontent.invalid", "GOOGLE_CLIENT_SECRET": "made-up"},
}


def _remove_read_only(remove, path: str, _exc: BaseException) -> None:
    """OneDrive marks its folders read-only, so the copies of them are, and those stayed behind."""
    try:
        os.chmod(path, stat.S_IWRITE)
        remove(path)
    except OSError:
        pass


def copy_to(folder: Path) -> Path:
    """The files as they are now, with the page tests' jsdom."""
    names = subprocess.run(["git", "ls-files", "-z", "--cached", "--others", "--exclude-standard"], cwd=ROOT,
                           capture_output=True, check=True).stdout.decode("utf-8").split("\0")
    for name in filter(None, names):
        if (ROOT / name).is_file():   # (one that's deleted but not committed yet is still listed)
            (folder / name).parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(ROOT / name, folder / name)
    modules = ROOT / "tests" / "page" / "node_modules"
    if modules.is_dir():
        shutil.copytree(modules, folder / "tests" / "page" / "node_modules", symlinks=True)
    return folder


def write_in(folder: Path) -> None:
    """What the release build writes in: the version, and the sign-in settings (made up here)."""
    version = re.search(r'^APP_VERSION = "([^"]*)"', (folder / "app" / "updater.py").read_text(encoding="utf-8"), re.M).group(1)
    subprocess.run([sys.executable, "scripts/release_tools.py", "bake-version", f"v{version}"], cwd=folder, check=True, stdout=subprocess.DEVNULL)
    for name, values in MADE_UP.items():
        text = (folder / name).read_text(encoding="utf-8")
        for key, value in values.items():
            text, found = re.subn(rf"^{key} = .*$", f'{key} = "{value}"', text, flags=re.M)
            if found != 1:
                raise SystemExit(f"{name}: no {key} line")
        (folder / name).write_text(text, encoding="utf-8")


def unittest(python: tuple[str, ...], folder: Path, *more: str) -> tuple[bool, int, int, str]:
    """(passed, tests run, skipped, what it said)."""
    done = subprocess.run([*python, "-m", "unittest", "discover", "-s", "tests", *more], cwd=folder, capture_output=True,
                          text=True, encoding="utf-8", errors="replace", creationflags=LOW)
    ran, skipped = re.search(r"^Ran (\d+) test", done.stderr, re.M), re.search(r"skipped=(\d+)", done.stderr)
    return done.returncode == 0 and bool(ran), int(ran[1]) if ran else 0, int(skipped[1]) if skipped else 0, done.stderr


def together(folder: Path, python: tuple[str, ...] = TOGETHER) -> tuple[bool, int, int, str]:
    return unittest(python, folder)


def apart(folder: Path, side_by_side: int, python: tuple[str, ...] = APART) -> tuple[bool, int, int, str]:
    files = sorted((folder / "tests").glob("test_*.py"), key=lambda f: -f.stat().st_size)   # (the long ones first)
    with concurrent.futures.ThreadPoolExecutor(side_by_side) as pool:
        got = list(pool.map(lambda f: unittest(python, folder, "-p", f.name), files))
    return all(g[0] for g in got), sum(g[1] for g in got), sum(g[2] for g in got), "\n".join(g[3] for g in got if not g[0])


def main(argv: list[str]) -> int:
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    side_by_side = int(argv[argv.index("-j") + 1]) if "-j" in argv else 3
    folder = Path(tempfile.mkdtemp(prefix="gdq-tests-"))
    start = time.monotonic()
    only = next((way for way in ("together", "apart") if way in argv), "")
    here = (sys.executable,)
    try:
        if only:
            copy_to(folder)
            if only == "together":
                write_in(folder)
            passed, ran, skipped, said = together(folder, here) if only == "together" else apart(folder, side_by_side, here)
            print(f"{'OK    ' if passed else 'FAILED'} {only}: {ran} tests, {skipped} skipped, {time.monotonic() - start:.0f} s", flush=True)
            if not passed:
                print(said[max(said.find("=" * 70), 0):][-30000:], flush=True)
            return 0 if passed else 1
        built, plain = copy_to(folder / "built"), copy_to(folder / "plain")
        write_in(built)
        with concurrent.futures.ThreadPoolExecutor(2) as pool:
            ways = {pool.submit(together, built): "Together (Python 3.14, like GitHub)",
                    pool.submit(apart, plain, side_by_side): "Apart (Python 3.12, each file on its own)"}
            counts, good = [], True
            for way in concurrent.futures.as_completed(ways):
                passed, ran, skipped, said = way.result()
                good, counts = good and passed, [*counts, ran]
                print(f"{'OK    ' if passed else 'FAILED'} {ways[way]}: {ran} tests, {skipped} skipped, {time.monotonic() - start:.0f} s", flush=True)
                if not passed:
                    at = said.find("=" * 70)
                    print(said[max(at, 0):][-8000:], flush=True)
        if len(set(counts)) != 1:
            print(f"FAILED they didn't run the same tests: {counts}")
            good = False
        return 0 if good else 1
    finally:
        shutil.rmtree(folder, onexc=_remove_read_only)


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
