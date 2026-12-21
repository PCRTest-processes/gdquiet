"""Release GD Quiet: the stable version, the beta add-on, or both.

  python scripts/release.py stable 8.4.6               the stable version (from main)
  python scripts/release.py addon 1.0.0                the beta add-on (tagged v1.0.0-beta)
  python scripts/release.py stable 8.4.6 addon 1.0.1   both: the stable version first
  (add --dry-run to stop after the checks and the tests)

The beta add-on (addons/<id>, app/addons.py) works on every stable version, so a stable
release goes out on its own: the add-on is only released when the beta feature changes.

1. Checks the versions: no "-" in them (an add-on's tag gets "-beta" here), the middle and
   last numbers stay under 10, the stable one is what app/updater.py says and the add-on's
   what its addon.json says, neither tag exists yet, and the working tree is clean.
2. Runs the tests the way the release build does (the version written in first, from a
   copy of the committed files).
3. Tags and pushes (main too) and waits for each build: the stable version first, so a new
   add-on is tested on it.
4. Checks what came out: the stable version's files (the Setup the same as the permanent
   one), its update packs and GD Quiet's helper saying it's the latest; the add-on's zip.
"""

from __future__ import annotations

import json
import re
import shutil
import subprocess
import sys
import tarfile
import tempfile
import time
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
REPO = "PCRTest-processes/gdquiet"
HELPER = "https://gdquiet-api.plugtopower.com"
VERSION_RE = re.compile(r"^(\d+)\.(\d+)\.(\d+)$")
BUILD_WAIT_S = 45 * 60


class ReleaseError(RuntimeError):
    pass


def run(*args: str, cwd: Path = ROOT, check: bool = True) -> str:
    done = subprocess.run(args, cwd=cwd, capture_output=True, text=True, encoding="utf-8")
    if check and done.returncode != 0:
        raise ReleaseError(f"{' '.join(args)} failed:\n{done.stdout}\n{done.stderr}")
    return done.stdout


def say(text: str) -> None:
    print(text, flush=True)


# ---- the versions ----

def parse(version: str) -> tuple[int, int, int]:
    match = VERSION_RE.match(version)
    if not match:
        raise ReleaseError(f"{version!r} isn't a version like 8.4.6 or 1.0.0")
    return int(match[1]), int(match[2]), int(match[3])


def check_version(version: str) -> None:
    _major, middle, last = parse(version)
    if middle >= 10:
        raise ReleaseError(f"{version}: the middle number never reaches 10 (bump the first one instead)")
    if last >= 10:
        raise ReleaseError(f"{version}: the last number never reaches 10 (bump the middle one instead)")


def app_version() -> str:
    text = run("git", "show", "HEAD:app/updater.py")
    match = re.search(r'^APP_VERSION = "([^"]*)"', text, re.M)
    return match.group(1) if match else ""


def addon_dir() -> Path:
    found = [d for d in sorted((ROOT / "addons").glob("*")) if (d / "addon.json").is_file()]
    if len(found) != 1:
        raise ReleaseError(f"Expected exactly one beta add-on in addons/, found {len(found)}")
    return found[0]


def addon_version() -> str:
    folder = addon_dir()
    text = run("git", "show", f"HEAD:addons/{folder.name}/addon.json")
    return str(json.loads(text).get("version") or "")


def check_repo(stable: str | None, addon: str | None) -> None:
    if run("git", "status", "--porcelain").strip():
        raise ReleaseError("The working tree has changes: commit them first")
    if stable and app_version() != stable:
        raise ReleaseError(f"app/updater.py says {app_version()!r}, not {stable!r}: commit the version and notes first")
    if addon and addon_version() != addon:
        raise ReleaseError(f"The add-on's addon.json says {addon_version()!r}, not {addon!r}: commit it first")
    remote_tags = run("git", "ls-remote", "--tags", "origin")
    for tag in ([f"v{stable}"] if stable else []) + ([f"v{addon}-beta"] if addon else []):
        if run("git", "tag", "-l", tag).strip() or f"refs/tags/{tag}\n" in remote_tags + "\n":
            raise ReleaseError(f"The tag {tag} already exists")


# ---- tests, the way the release build runs them ----

def run_tests(version: str) -> None:
    folder = Path(tempfile.mkdtemp(prefix="gdq-release-"))
    try:
        archive = folder / "src.tar"
        with archive.open("wb") as out:
            subprocess.run(["git", "archive", "HEAD"], cwd=ROOT, stdout=out, check=True)
        with tarfile.open(archive) as tar:
            tar.extractall(folder / "src", filter="data")
        src = folder / "src"
        run(sys.executable, "scripts/release_tools.py", "bake-version", f"v{version}", cwd=src)
        done = subprocess.run([sys.executable, "-m", "unittest", "discover", "-s", "tests"], cwd=src,
                              capture_output=True, text=True, encoding="utf-8")
        tail = (done.stderr or "").strip().splitlines()[-3:]
        if done.returncode != 0:
            raise ReleaseError("The tests failed:\n" + "\n".join((done.stderr or "").splitlines()[-40:]))
        say(f"  {' '.join(line for line in tail if line.startswith(('Ran', 'OK')))}")
    finally:
        shutil.rmtree(folder, ignore_errors=True)


# ---- tagging and waiting ----

def push_tag(tag: str) -> None:
    run("git", "tag", "-a", tag, "-m", f"GD Quiet {tag[1:]}", "HEAD")
    run("git", "push", "-q", "origin", "main", tag)
    say(f"  pushed {tag}")


def wait_build(tag: str) -> None:
    """Wait for the "Build and Release" run of `tag` to finish; raise if it failed.

    Only a run of the commit the tag is on counts: a tag pushed again after a failed build
    (no release was made) has the old run under the same name, and that one was taken."""
    deadline = time.monotonic() + BUILD_WAIT_S
    run_id = ""
    sha = run("git", "rev-list", "-n", "1", tag).strip()
    while time.monotonic() < deadline:
        runs = json.loads(run("gh", "run", "list", "--repo", REPO, "--workflow", "Build and Release", "--limit", "10",
                              "--json", "databaseId,headBranch,headSha,status,conclusion"))
        mine = [r for r in runs if r.get("headBranch") == tag and r.get("headSha") == sha]
        if mine:
            run_id = str(mine[0]["databaseId"])
            if mine[0].get("status") == "completed":
                if mine[0].get("conclusion") != "success":
                    raise ReleaseError(f"The {tag} build didn't succeed: gh run view {run_id} --log-failed")
                say(f"  {tag} built (run {run_id})")
                return
        time.sleep(20)
    raise ReleaseError(f"The {tag} build didn't finish in time (run {run_id or '?'})")


def assets(tag: str) -> dict[str, dict]:
    data = json.loads(run("gh", "release", "view", tag, "--repo", REPO, "--json", "assets"))
    return {a["name"]: a for a in data.get("assets") or []}


def check_stable(stable: str) -> list[str]:
    setup = assets("installer").get("GDQuiet-Setup.exe", {}).get("digest")
    got = assets(f"v{stable}")
    if got.get("GDQuiet-Setup.exe", {}).get("digest") != setup:
        raise ReleaseError(f"v{stable}'s GDQuiet-Setup.exe isn't the permanent installer")
    if "GDQuiet-App.zip" not in got:
        raise ReleaseError(f"v{stable} has no GDQuiet-App.zip")
    packs = sorted(n for n in got if n.startswith("GDQuiet-Patch-"))
    notes = [f"v{stable}: whole app + Setup" + (f" + update packs {', '.join(packs)}" if packs else " (no update packs)")]
    with urllib.request.urlopen(urllib.request.Request(f"{HELPER}/v1/releases/latest",
                                                       headers={"User-Agent": "GDQuiet-Release"}), timeout=15) as resp:
        latest = json.loads(resp.read().decode("utf-8")).get("tag_name")
    if latest != f"v{stable}":
        raise ReleaseError(f"GD Quiet's helper says the latest is {latest}, not v{stable}")
    notes.append(f"helper: latest is v{stable}")
    return notes


def check_addon(addon: str) -> list[str]:
    name = f"GDQuiet-Addon-{addon_dir().name}-{addon}.zip"
    got = assets(f"v{addon}-beta")
    if name not in got:
        raise ReleaseError(f"v{addon}-beta has no {name}")
    return [f"v{addon}-beta: beta add-on {name} ({got[name]['size'] // 1024} KB)"]


def parse_args(argv: list[str]) -> tuple[str | None, str | None, bool]:
    args = [a for a in argv if not a.startswith("--")]
    stable = addon = None
    if len(args) not in (2, 4) or len(args) % 2:
        raise ReleaseError(__doc__ or "")
    for what, version in zip(args[0::2], args[1::2]):
        version = version.lstrip("vV").removesuffix("-beta")
        if what == "stable" and stable is None:
            stable = version
        elif what == "addon" and addon is None:
            addon = version
        else:
            raise ReleaseError(__doc__ or "")
    return stable, addon, "--dry-run" in argv


def main(argv: list[str]) -> int:
    try:
        stable, addon, dry = parse_args(argv)
        say("Checking " + " and ".join(filter(None, [stable and f"stable {stable}", addon and f"beta add-on {addon}"])) + "...")
        for version in filter(None, (stable, addon)):
            check_version(version)
        check_repo(stable, addon)
        say("Running the tests the way the release build does...")
        run_tests(stable or app_version())
        if dry:
            say("Dry run: everything's ready, nothing was pushed.")
            return 0
        if stable:
            say("Releasing the stable version...")
            push_tag(f"v{stable}")
            wait_build(f"v{stable}")
        if addon:
            say("Releasing the beta add-on (tested on the newest stable)...")
            push_tag(f"v{addon}-beta")
            wait_build(f"v{addon}-beta")
        say("Checking what came out...")
        for line in (check_stable(stable) if stable else []) + (check_addon(addon) if addon else []):
            say(f"  {line}")
        say("Done.")
        return 0
    except ReleaseError as exc:
        say(f"Stopped: {exc}")
        return 1


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
