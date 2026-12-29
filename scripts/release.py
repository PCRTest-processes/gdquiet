"""Release GD Quiet: the stable version, add-ons, or both.

  python scripts/release.py stable 8.4.8                     the stable version (from main)
  python scripts/release.py addon lights 1.0.1               an add-on (tagged v1.0.1-lights)
  python scripts/release.py addon lights 1.0.1 addon mic 1.0.2   several add-ons
  python scripts/release.py addon all                        every add-on whose version isn't released yet
  python scripts/release.py stable 8.4.8 addon all           both: the stable version first
  (add --dry-run to stop after the checks and the tests)

With the PC off: Actions > "Release from GitHub" > Run workflow runs this same script on
GitHub's machine (.github/workflows/release_from_github.yml, RELEASE_PUSH_TOKEN).

Each add-on (addons/<id>, app/addons.py) is its own release and works on every stable
version with the same hooks, so a stable release goes out on its own: an add-on is only
released when it changes (its addon.json version bumped).

1. Checks the versions: the middle and last numbers stay under 10, the stable one is what
   app/updater.py says and each add-on's what its addon.json says, no tag exists yet, the
   patch notes aren't still the last version's, and the working tree is clean. Shows what the
   stable version's post says under "Additional information" (addinfo.md).
2. Waits for the full test run of this commit on GitHub (every push to main starts one). If
   there is none (it isn't pushed yet, or only .md files changed), it runs them all here, the
   way the release build does: the version written in first, from a copy of the committed
   files, with the page tests' jsdom if it's installed.
3. Tags and pushes (main too) and waits for the builds: the stable version first, so new
   add-ons are tested on it. Add-on tags are pushed one at a time (GitHub starts no build
   for a push of more than three tags). Several add-ons share one Discord post and one
   ping: each tag names them all, and the bot waits until the last one is built. If one of
   the builds fails, run it again on GitHub ("Re-run failed jobs"): the post waits for it.
4. Checks what came out: the stable version's files (the Setup the same as the permanent
   one), its update packs and GD Quiet's helper saying it's the latest; each add-on's zip.
"""

from __future__ import annotations

import json
import os
import re
import shutil
import stat
import subprocess
import sys
import tarfile
import tempfile
import time
import urllib.request
from pathlib import Path

import addinfo
import full_run

ROOT = Path(__file__).resolve().parent.parent
REPO = full_run.REPO
HELPER = "https://gdquiet-api.plugtopower.com"
VERSION_RE = re.compile(r"^(\d+)\.(\d+)\.(\d+)$")
ID_RE = re.compile(r"^[a-z][a-z0-9_]*$")
BUILD_WAIT_S = 45 * 60
TESTS_WAIT_S = 35 * 60   # (tests.yml stops itself after 30 minutes)


class ReleaseError(RuntimeError):
    pass


def run(*args: str, cwd: Path = ROOT, check: bool = True) -> str:
    done = subprocess.run(args, cwd=cwd, capture_output=True, text=True, encoding="utf-8")
    if check and done.returncode != 0:
        raise ReleaseError(f"{' '.join(args)} failed:\n{done.stdout}\n{done.stderr}")
    return done.stdout


def say(text: str) -> None:
    out = sys.stdout.encoding or "utf-8"   # (a Windows console may not have every letter)
    print(text.encode(out, "replace").decode(out), flush=True)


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


def notes_at(commit: str, name: str = "PATCH_NOTES") -> str:
    """The patch notes in app/updater.py as committed there ("": none found)."""
    match = re.search(rf'^{name} = """(.*?)"""', run("git", "show", f"{commit}:app/updater.py"), re.M | re.S)
    return "\n".join(line.strip() for line in match.group(1).strip().splitlines()) if match else ""


def last_stable() -> str:
    """The newest stable version's tag ("": none yet)."""
    versions = [tuple(map(int, m.groups())) for m in map(re.compile(r"^v(\d+)\.(\d+)\.(\d+)$").match, run("git", "tag", "-l", "v*").split()) if m]
    return "v" + ".".join(map(str, max(versions))) if versions else ""


def check_notes() -> None:
    """The notes are this version's own: 8.7.3 went out saying what was new in 8.7.2, in the
    app, on GitHub and in the Discord server."""
    notes, last = notes_at("HEAD"), last_stable()
    if not notes:
        raise ReleaseError("app/updater.py has no patch notes: write this version's (PATCH_NOTES) and commit them")
    if last and notes == notes_at(last):
        raise ReleaseError(f"app/updater.py still has {last}'s patch notes: write this version's (PATCH_NOTES) and commit them")
    more = notes_at("HEAD", "MORE_INFO")   # (its "Additional information": "" is fine, most versions have none)
    if last and more and more == notes_at(last, "MORE_INFO"):
        raise ReleaseError(f"app/updater.py still has {last}'s additional information: write this version's (MORE_INFO, empty for none) and commit it")


def show_more_info(stable: str, addons: list[tuple[str, str]]) -> None:
    """What this version's post in Discord says at the bottom, while it can still be changed."""
    before = addinfo.stable_before(stable)
    try:
        lines = addinfo.additional_information(addinfo.Versions(before, message=with_line(addons)) if before else None)
    except addinfo.AddInfoError as exc:
        raise ReleaseError(str(exc)) from None
    say("Additional information (addinfo.md):")
    for line in lines or ["None"]:
        say(f"  {line}")


def with_line(addons: list[tuple[str, str]]) -> str:
    """The line in the stable version's tag about the add-ons that come out right after it (addinfo.with_addons)."""
    return " ".join([addinfo.WITH_ADDONS, *(addon_tag(i, v) for i, v in addons)]) if addons else ""


def addon_ids() -> list[str]:
    """The add-ons in addons/ (each a folder named its id, with an addon.json)."""
    return [d.name for d in sorted((ROOT / "addons").glob("*")) if (d / "addon.json").is_file() and ID_RE.match(d.name)]


def addon_version(addon_id: str) -> str:
    """Its version as committed (what the release build packs)."""
    try:
        text = run("git", "show", f"HEAD:addons/{addon_id}/addon.json")
    except ReleaseError:
        raise ReleaseError(f"There's no add-on called {addon_id!r} in addons/ (committed)")
    return str(json.loads(text).get("version") or "")


def addon_tag(addon_id: str, version: str) -> str:
    return f"v{version}-{addon_id}"


def tag_exists(tag: str, remote_tags: str) -> bool:
    return bool(run("git", "tag", "-l", tag).strip()) or f"refs/tags/{tag}\n" in remote_tags + "\n"


def check_repo(stable: str | None, addons: list[tuple[str, str]]) -> None:
    if run("git", "status", "--porcelain").strip():
        raise ReleaseError("The working tree has changes: commit them first")
    if stable and app_version() != stable:
        raise ReleaseError(f"app/updater.py says {app_version()!r}, not {stable!r}: commit the version and notes first")
    if stable:
        check_notes()
    for addon_id, version in addons:
        if addon_version(addon_id) != version:
            raise ReleaseError(f"addons/{addon_id}/addon.json says {addon_version(addon_id)!r}, not {version!r}: commit it first")
    remote_tags = run("git", "ls-remote", "--tags", "origin")
    for tag in ([f"v{stable}"] if stable else []) + [addon_tag(i, v) for i, v in addons]:
        if tag_exists(tag, remote_tags):
            raise ReleaseError(f"The tag {tag} already exists")


def unreleased_addons() -> list[tuple[str, str]]:
    """`addon all`: every add-on whose committed version has no tag yet."""
    remote_tags = run("git", "ls-remote", "--tags", "origin")
    out = []
    for addon_id in addon_ids():
        version = addon_version(addon_id)
        if not tag_exists(addon_tag(addon_id, version), remote_tags):
            out.append((addon_id, version))
    return out


# ---- the tests: GitHub's full run of this commit, or all of them here ----

def passed_on_github() -> bool:
    """Did all the tests pass on GitHub for exactly this commit? Waits for a run that's still
    going. False: there's no such run, so they run here. A failed one stops the release."""
    commit = run("git", "rev-parse", "HEAD").strip()
    if not run("git", "branch", "-r", "--contains", commit).strip():
        return False   # not pushed yet
    deadline, none_until = time.monotonic() + TESTS_WAIT_S, time.monotonic() + 60   # (just pushed: it can take a moment to start)
    told = False
    while time.monotonic() < deadline:
        try:
            state, run_id = full_run.look(commit)
        except (OSError, ValueError) as exc:
            state, run_id = "", ""
            if time.monotonic() >= none_until:
                say(f"  couldn't ask GitHub about its test run: {exc}")
        if state == "passed":
            say(f"  all the tests passed on GitHub for this commit (run {run_id})")
            return True
        if state == "failed":
            raise ReleaseError(f"The tests failed on GitHub for this commit: gh run view {run_id} --log-failed")
        if not state and time.monotonic() >= none_until:
            return False
        if state == "running" and not told:
            say(f"  waiting for GitHub's test run of this commit (run {run_id})")
            told = True
        time.sleep(15)
    return False



def run_tests(version: str) -> None:
    folder = Path(tempfile.mkdtemp(prefix="gdq-release-"))
    try:
        archive = folder / "src.tar"
        with archive.open("wb") as out:
            subprocess.run(["git", "archive", "HEAD"], cwd=ROOT, stdout=out, check=True)
        with tarfile.open(archive) as tar:
            tar.extractall(folder / "src", filter="data")
        src = folder / "src"
        # The page tests' jsdom isn't committed: without it they're skipped on a PC, and on
        # GitHub (Release from GitHub) they'd fail. Copied in, they run as in the build.
        modules = ROOT / "tests" / "page" / "node_modules"
        if modules.is_dir():
            shutil.copytree(modules, src / "tests" / "page" / "node_modules", symlinks=True)
        run(sys.executable, "scripts/release_tools.py", "bake-version", f"v{version}", cwd=src)
        done = subprocess.run([sys.executable, "-m", "unittest", "discover", "-s", "tests"], cwd=src,
                              capture_output=True, text=True, encoding="utf-8")
        tail = (done.stderr or "").strip().splitlines()[-3:]
        if done.returncode != 0:
            raise ReleaseError("The tests failed:\n" + "\n".join((done.stderr or "").splitlines()[-40:]))
        say(f"  {' '.join(line for line in tail if line.startswith(('Ran', 'OK')))}")
    finally:
        shutil.rmtree(folder, onexc=_remove_read_only)


def _remove_read_only(remove, path: str, _exc: BaseException) -> None:
    """OneDrive marks its folders read-only, so the copies of them are, and those stayed behind."""
    try:
        os.chmod(path, stat.S_IWRITE)
        remove(path)
    except OSError:
        pass


# ---- tagging and waiting ----

def push_tag(tag: str, name: str = "", together: list[str] | None = None, line: str = "") -> None:
    """`together`: the tags of every add-on in this release (release_tools.released_together
    reads the line, for the bot's one post). `line`: one more line in the tag's message."""
    more = ["-m", "Released together: " + " ".join(together)] if together and len(together) > 1 else ["-m", line] if line else []
    run("git", "tag", "-a", tag, "-m", f"GD Quiet {name or tag[1:]}", *more, "HEAD")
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
        runs = json.loads(run("gh", "run", "list", "--repo", REPO, "--workflow", "Build and Release", "--limit", "30",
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


def helper_latest() -> str:
    """The newest version, as GD Quiet's helper says it."""
    with urllib.request.urlopen(urllib.request.Request(f"{HELPER}/v1/releases/latest",
                                                       headers={"User-Agent": "GDQuiet-Release"}), timeout=15) as resp:
        return str(json.loads(resp.read().decode("utf-8")).get("tag_name"))


def check_stable(stable: str) -> list[str]:
    setup = assets("installer").get("GDQuiet-Setup.exe", {}).get("digest")
    got = assets(f"v{stable}")
    if got.get("GDQuiet-Setup.exe", {}).get("digest") != setup:
        raise ReleaseError(f"v{stable}'s GDQuiet-Setup.exe isn't the permanent installer")
    if "GDQuiet-App.zip" not in got:
        raise ReleaseError(f"v{stable} has no GDQuiet-App.zip")
    packs = sorted(n for n in got if n.startswith("GDQuiet-Patch-"))
    notes = [f"v{stable}: whole app + Setup" + (f" + update packs {', '.join(packs)}" if packs else " (no update packs)")]
    # (It keeps its answer for a minute, so right after a build it can still say the version before.)
    for wait in (*[15] * 8, 0):
        latest = helper_latest()
        if latest == f"v{stable}":
            break
        time.sleep(wait)
    else:
        raise ReleaseError(f"GD Quiet's helper says the latest is {latest}, not v{stable}")
    notes.append(f"helper: latest is v{stable}")
    return notes


def check_addon(addon_id: str, version: str) -> list[str]:
    tag, name = addon_tag(addon_id, version), f"GDQuiet-Addon-{addon_id}-{version}.zip"
    got = assets(tag)
    if name not in got:
        raise ReleaseError(f"{tag} has no {name}")
    return [f"{tag}: add-on {name} ({got[name]['size'] // 1024} KB)"]


def parse_args(argv: list[str]) -> tuple[str | None, list[tuple[str, str]], bool]:
    """(stable version or None, [(add-on id, version)], dry run)."""
    args = [a for a in argv if not a.startswith("--")]
    stable: str | None = None
    addons: list[tuple[str, str]] = []
    i = 0
    while i < len(args):
        what = args[i]
        if what == "stable" and stable is None and i + 1 < len(args):
            stable = args[i + 1].lstrip("vV")
            i += 2
        elif what == "addon" and i + 1 < len(args) and args[i + 1] == "all":
            addons += [a for a in unreleased_addons() if a not in addons]
            i += 2
        elif what == "addon" and i + 2 < len(args) and ID_RE.match(args[i + 1]):
            addon_id = args[i + 1]
            if any(a == addon_id for a, _ in addons):
                raise ReleaseError(f"The {addon_id} add-on is named twice")
            addons.append((addon_id, args[i + 2].lstrip("vV")))
            i += 3
        else:
            raise ReleaseError(__doc__ or "")
    if stable is None and not addons:
        raise ReleaseError("Every add-on's version is already released" if "all" in args else (__doc__ or ""))
    return stable, addons, "--dry-run" in argv


def main(argv: list[str]) -> int:
    try:
        stable, addons, dry = parse_args(argv)
        say("Checking " + " and ".join(filter(None, [stable and f"stable {stable}"] + [f"add-on {i} {v}" for i, v in addons])) + "...")
        for version in [stable] if stable else []:
            check_version(version)
        for _id, version in addons:
            check_version(version)
        check_repo(stable, addons)
        if stable:
            show_more_info(stable, addons)
        say("Checking the tests...")
        if not passed_on_github():
            say("No full test run of this commit on GitHub: running them all here, the way the release build does...")
            run_tests(stable or app_version())
        if dry:
            say("Dry run: everything's ready, nothing was pushed.")
            return 0
        if stable:
            say("Releasing the stable version...")
            push_tag(f"v{stable}", line=with_line(addons))
            wait_build(f"v{stable}")
        if addons:
            say("Releasing the add-ons (each tested on the newest stable)...")
            tags = [addon_tag(i, v) for i, v in addons]
            for addon_id, version in addons:
                push_tag(addon_tag(addon_id, version), f"add-on {addon_id} {version}", tags)
            for addon_id, version in addons:
                wait_build(addon_tag(addon_id, version))
        say("Checking what came out...")
        lines = check_stable(stable) if stable else []
        for addon_id, version in addons:
            lines += check_addon(addon_id, version)
        for line in lines:
            say(f"  {line}")
        say("Done.")
        return 0
    except ReleaseError as exc:
        say(f"Stopped: {exc}")
        return 1


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
