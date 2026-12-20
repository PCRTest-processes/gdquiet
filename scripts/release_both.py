"""Release a stable version and its beta together, in the right order.

  python scripts/release_both.py STABLE BETA [--stable-branch stable] [--dry-run]

Each branch's app/updater.py must already say its version and patch notes (committed).
Then this:

1. Checks the versions: stable has no "-", the beta does, the beta is newer than the
   stable (or launchers would move beta users onto the stable), the middle and last
   numbers and the beta's count stay under 10, neither tag exists yet, and the working
   tree is clean.
2. Runs each branch's tests the way the release build does (the version written in
   first, from a copy of the committed files).
3. Tags and pushes the stable version, and waits until its release is out with the
   whole app (the beta build makes its beta pack on top of it).
4. Tags and pushes the beta (and main), and waits for its build.
5. Checks what came out: the right files (the Setup the same as the permanent one), the
   update packs and beta pack, and GD Quiet's helper saying the new stable is the latest.

--dry-run stops after step 2.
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
VERSION_RE = re.compile(r"^(\d+)\.(\d+)\.(\d+)(?:-([0-9A-Za-z.-]+))?$")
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

def parse(version: str) -> tuple[tuple[int, int, int], str | None]:
    match = VERSION_RE.match(version)
    if not match:
        raise ReleaseError(f"{version!r} isn't a version like 8.3.5 or 8.4.0-beta.4")
    return (int(match[1]), int(match[2]), int(match[3])), match[4]


def _pre_key(pre: str) -> list[tuple[int, object]]:
    return [(0, int(p)) if p.isdigit() else (1, p) for p in pre.split(".")]


def newer(a: str, b: str) -> bool:
    """a is newer than b (a stable is newer than its own pre-releases)."""
    (na, pa), (nb, pb) = parse(a), parse(b)
    if na != nb:
        return na > nb
    if pa == pb:
        return False
    if pa is None:
        return True
    if pb is None:
        return False
    return _pre_key(pa) > _pre_key(pb)


def check_versions(stable: str, beta: str) -> None:
    (ns, ps), (nb, pb) = parse(stable), parse(beta)
    if ps is not None:
        raise ReleaseError(f"The stable version {stable} can't have a '-' part")
    if pb is None:
        raise ReleaseError(f"The beta version {beta} needs a '-' part (like -beta.4)")
    for version, (_major, middle, last) in ((stable, ns), (beta, nb)):
        if middle >= 10:
            raise ReleaseError(f"{version}: the middle number never reaches 10 (bump the first one instead)")
        if last >= 10:
            raise ReleaseError(f"{version}: the last number never reaches 10 (bump the middle one instead)")
    count = re.search(r"(\d+)$", pb)
    if count and int(count[1]) >= 10:
        raise ReleaseError(f"{beta}: a beta's count never reaches 10 (after -beta.9, move the middle number up and "
                           "start again at beta.1: 8.4.0-beta.9 is followed by 8.5.0-beta.1)")
    if not newer(beta, stable):
        raise ReleaseError(f"The beta {beta} has to be newer than the stable {stable}, "
                           "or launchers move beta users onto the stable version")


def app_version_on(branch: str) -> str:
    text = run("git", "show", f"{branch}:app/updater.py")
    match = re.search(r'^APP_VERSION = "([^"]*)"', text, re.M)
    return match.group(1) if match else ""


def check_repo(stable: str, beta: str, stable_branch: str) -> None:
    if run("git", "status", "--porcelain").strip():
        raise ReleaseError("The working tree has changes: commit them first")
    for branch, version in ((stable_branch, stable), ("main", beta)):
        found = app_version_on(branch)
        if found != version:
            raise ReleaseError(f"{branch}'s app/updater.py says {found!r}, not {version!r}: commit the version and notes first")
    remote_tags = run("git", "ls-remote", "--tags", "origin")
    for version in (stable, beta):
        tag = f"v{version}"
        if run("git", "tag", "-l", tag).strip() or f"refs/tags/{tag}\n" in remote_tags + "\n":
            raise ReleaseError(f"The tag {tag} already exists")


# ---- tests, the way the release build runs them ----

def test_branch(branch: str, version: str) -> None:
    folder = Path(tempfile.mkdtemp(prefix="gdq-release-"))
    try:
        archive = folder / "src.tar"
        with archive.open("wb") as out:
            subprocess.run(["git", "archive", branch], cwd=ROOT, stdout=out, check=True)
        with tarfile.open(archive) as tar:
            tar.extractall(folder / "src", filter="data")
        src = folder / "src"
        run(sys.executable, "scripts/release_tools.py", "bake-version", f"v{version}", cwd=src)
        done = subprocess.run([sys.executable, "-m", "unittest", "discover", "-s", "tests"], cwd=src,
                              capture_output=True, text=True, encoding="utf-8")
        tail = (done.stderr or "").strip().splitlines()[-3:]
        if done.returncode != 0:
            raise ReleaseError(f"{branch}'s tests failed:\n" + "\n".join((done.stderr or "").splitlines()[-40:]))
        say(f"  {branch}: {' '.join(line for line in tail if line.startswith(('Ran', 'OK')))}")
    finally:
        shutil.rmtree(folder, ignore_errors=True)


# ---- tagging and waiting ----

def push_tag(tag: str, ref: str, also_main: bool = False) -> None:
    run("git", "tag", "-a", tag, "-m", f"GD Quiet {tag[1:]}", ref)
    run("git", "push", "-q", "origin", *(["main"] if also_main else []), tag)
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


def check_release(stable: str, beta: str) -> list[str]:
    notes = []
    setup = assets("installer").get("GDQuiet-Setup.exe", {}).get("digest")
    got_stable, got_beta = assets(f"v{stable}"), assets(f"v{beta}")
    for tag, got in ((stable, got_stable), (beta, got_beta)):
        if got.get("GDQuiet-Setup.exe", {}).get("digest") != setup:
            raise ReleaseError(f"v{tag}'s GDQuiet-Setup.exe isn't the permanent installer")
    if "GDQuiet-App.zip" not in got_stable:
        raise ReleaseError(f"v{stable} has no GDQuiet-App.zip")
    packs = sorted(n for n in got_stable if n.startswith("GDQuiet-Patch-"))
    notes.append(f"v{stable}: whole app + Setup" + (f" + update packs {', '.join(packs)}" if packs else " (no update packs)"))
    beta_pack = [n for n in got_beta if n.startswith("GDQuiet-Beta-")]
    if beta_pack:
        if beta_pack != [f"GDQuiet-Beta-{stable}.zip"]:
            raise ReleaseError(f"v{beta}'s beta pack is {beta_pack}, not for {stable}")
        notes.append(f"v{beta}: beta pack {beta_pack[0]} ({got_beta[beta_pack[0]]['size'] // 1024} KB) + Setup")
    elif "GDQuiet-App.zip" in got_beta:
        notes.append(f"v{beta}: whole app (no beta pack could be made) + Setup")
    else:
        raise ReleaseError(f"v{beta} has neither a beta pack nor the whole app")
    with urllib.request.urlopen(urllib.request.Request(f"{HELPER}/v1/releases/latest",
                                                       headers={"User-Agent": "GDQuiet-Release"}), timeout=15) as resp:
        latest = json.loads(resp.read().decode("utf-8")).get("tag_name")
    if latest != f"v{stable}":
        raise ReleaseError(f"GD Quiet's helper says the latest is {latest}, not v{stable}")
    notes.append(f"helper: latest is v{stable}")
    return notes


def main(argv: list[str]) -> int:
    args = [a for a in argv if not a.startswith("--")]
    dry = "--dry-run" in argv
    stable_branch = "stable"
    if "--stable-branch" in argv:
        stable_branch = argv[argv.index("--stable-branch") + 1]
        args = [a for a in args if a != stable_branch]
    if len(args) != 2:
        print(__doc__)
        return 2
    stable, beta = (a.lstrip("vV") for a in args)
    try:
        say(f"Checking {stable} (from {stable_branch}) and {beta} (from main)...")
        check_versions(stable, beta)
        check_repo(stable, beta, stable_branch)
        say("Running the tests the way the release build does...")
        test_branch(stable_branch, stable)
        test_branch("main", beta)
        if dry:
            say("Dry run: everything's ready, nothing was pushed.")
            return 0
        say("Releasing the stable version first...")
        push_tag(f"v{stable}", stable_branch)
        wait_build(f"v{stable}")
        say("Then the beta (made on top of it)...")
        push_tag(f"v{beta}", "main", also_main=True)
        wait_build(f"v{beta}")
        say("Checking what came out...")
        for line in check_release(stable, beta):
            say(f"  {line}")
        say("Done.")
        return 0
    except ReleaseError as exc:
        say(f"Stopped: {exc}")
        return 1


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
