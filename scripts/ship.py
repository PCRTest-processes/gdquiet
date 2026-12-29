"""A whole release with the PC off: tests, push to main, the server, the website, the release.

  python scripts/ship.py start stable 9.0.3 [addon all]    on the PC, with everything committed: hands it to GitHub

It pushes GD Quiet's commit to the branch "tests" (tests.yml tests it there), the website's to its branch
"next" (if there's something new in it), and starts "Ship from GitHub" (.github/workflows/ship.yml). That does
the rest with the commands below, and stops at the first thing that isn't right: before the push nothing is
out at all, and after it a version is only released once the server answers as it should.

  python scripts/ship.py check COMMIT              it's a step ahead of main, and only that
  python scripts/ship.py tests COMMIT              waits for all the tests of it
  python scripts/ship.py server BEFORE COMMIT      waits for its server update (if it has one), and asks the server
  python scripts/ship.py website COMMIT            the website's commit to its main (WEBSITE_TOKEN)
  python scripts/ship.py release COMMIT ARGS...    starts "Release from GitHub"

The token (the RELEASE_PUSH_TOKEN secret) can't push a commit that changes something in .github/workflows,
unless it's allowed to: `start` says so before anything is handed over.
"""

from __future__ import annotations

import json
import os
import subprocess
import sys
import tempfile
import time
import urllib.error
import urllib.request
from pathlib import Path

import full_run
from release import HELPER, REPO, ROOT, ReleaseError, app_version, check_notes, check_version, parse_args, run, say

WEBSITE = ROOT.parent / "plugtopower.com"
WEBSITE_REPO = "PCRTest-processes/plugtopower.com"
NEXT = "next"
SERVER_FILES = ("cloudflare/src/", "cloudflare/wrangler.toml", "cloudflare/schema.sql", ".github/workflows/deploy_server.yml")   # (as in deploy_server.yml)
TESTS_WAIT_S, SERVER_WAIT_S = 45 * 60, 20 * 60


def changed(before: str, commit: str) -> list[str]:
    return run("git", "diff", "--name-only", before, commit).split()


def follows(before: str, commit: str) -> bool:
    """Only adds to what's there: a push never takes anything off main."""
    return subprocess.run(["git", "merge-base", "--is-ancestor", before, commit], cwd=ROOT, capture_output=True).returncode == 0


# ---- on the PC ----

def start(argv: list[str]) -> int:
    stable, addons, _dry = parse_args(argv)
    if run("git", "status", "--porcelain").strip():
        raise ReleaseError("Commit first: only what's committed is shipped")
    if stable:
        check_version(stable)
        if app_version() != stable:
            raise ReleaseError(f"app/updater.py says {app_version()!r}, not {stable!r}")
        check_notes()
    run("git", "fetch", "--quiet", "origin", "main")
    commit = run("git", "rev-parse", "HEAD").strip()
    check(commit)
    flows = [f for f in changed("origin/main", commit) if f.startswith(".github/workflows/")]
    if flows:
        raise ReleaseError(f"This changes {', '.join(flows)}, which GitHub's token can't push: use scripts/test_on_github.py, then push main from here")
    site = website_ahead()
    run("git", "push", "--force", "origin", f"{commit}:refs/heads/tests")
    if site:
        run("git", "push", "--force", "origin", f"{site}:refs/heads/{NEXT}", cwd=WEBSITE)
    run("gh", "workflow", "run", "ship.yml", "--repo", REPO, "--ref", "main", "-f", f"commit={commit}",
        "-f", f"what={' '.join(argv)}", "-f", f"website={site}")
    say(f"GitHub has it now ({' '.join(argv)}{', with the website' if site else ''}): this PC can be turned off.")
    return 0


def website_ahead() -> str:
    """The website's commit that isn't online yet ("": nothing new)."""
    if not WEBSITE.is_dir():
        return ""
    if run("git", "status", "--porcelain", "--untracked-files=no", cwd=WEBSITE).strip():
        raise ReleaseError("The website has changes that aren't committed")
    run("git", "fetch", "--quiet", "origin", "main", cwd=WEBSITE)
    ahead = run("git", "rev-list", "origin/main..HEAD", cwd=WEBSITE).strip()
    return run("git", "rev-parse", "HEAD", cwd=WEBSITE).strip() if ahead else ""


# ---- on GitHub ----

def check(commit: str) -> int:
    if not follows("origin/main", commit):
        raise ReleaseError("main has something this commit doesn't: bring it in first")
    return 0


def tests(commit: str) -> int:
    from test_on_github import wait

    if wait(commit) != "passed":
        raise ReleaseError("The tests didn't pass: nothing was pushed")
    return 0


def deployed(commit: str) -> str:
    """How its server update went: "success", another word for a failed one, or "" (not yet)."""
    runs = json.loads(run("gh", "run", "list", "--repo", REPO, "--workflow", "deploy_server.yml", "--commit", commit, "--json", "status,conclusion") or "[]")
    done = [r for r in runs if r.get("status") == "completed"]
    return str(done[0].get("conclusion") or "failure") if done else ""


def ask(path: str) -> tuple[int, str]:
    request = urllib.request.Request(HELPER + path, headers={"User-Agent": "GDQuiet-ship"})
    try:
        with urllib.request.urlopen(request, timeout=20) as answer:
            return answer.status, answer.read(20000).decode("utf-8", "replace")
    except urllib.error.HTTPError as exc:
        return exc.code, ""
    except OSError as exc:
        return 0, str(exc)


def healthy() -> str:
    """What's wrong with the server ("": nothing). A line for messages without a sign-in is refused, never missing."""
    code, text = ask("/health")
    try:
        ok = code == 200 and json.loads(text).get("ok") is True
    except ValueError:
        ok = False
    if not ok:
        return f"/health answered {code}: {text[:300]}"
    code, _text = ask("/v1/inbox/live")
    return "" if code in (401, 403, 426) else f"/v1/inbox/live answered {code}"


def server(before: str, commit: str) -> int:
    if any(f.startswith(SERVER_FILES) for f in changed(before, commit)):
        until, went = time.monotonic() + SERVER_WAIT_S, ""
        while not went and time.monotonic() < until:
            went = deployed(commit)
            if not went:
                time.sleep(10)
        if went != "success":
            raise ReleaseError(f"The server update didn't work ({went or 'it never finished'}): nothing was released")
    # A new version takes a minute or two to be everywhere, and until then some answers are the old one's
    # (2026-12-29: one in three): it has to be right many times in a row.
    wrong, right = "", 0
    for _ in range(90):
        wrong = healthy()
        right = 0 if wrong else right + 1
        if right == 15:
            say("  the server is fine")
            return 0
        time.sleep(3)
    raise ReleaseError(f"The server isn't right, so nothing was released: {wrong}")


def website(commit: str) -> int:
    token = os.environ.get("WEBSITE_TOKEN", "")
    folder = tempfile.mkdtemp(prefix="gdq-site-")
    # (Through git's own settings in the environment: the token is never in a command, an address or a log.)
    import base64
    env = {**os.environ, "GIT_CONFIG_COUNT": "1", "GIT_CONFIG_KEY_0": "http.https://github.com/.extraheader",
           "GIT_CONFIG_VALUE_0": "AUTHORIZATION: basic " + base64.b64encode(f"x-access-token:{token}".encode()).decode()}

    def git(*args: str) -> None:
        done = subprocess.run(["git", *args], cwd=folder, env=env, capture_output=True, text=True, encoding="utf-8")
        if done.returncode != 0:
            raise ReleaseError(f"The website wasn't updated (git {args[0]}): {done.stderr.strip()[-500:]}")

    git("clone", "--quiet", "--branch", NEXT, f"https://github.com/{WEBSITE_REPO}.git", ".")
    git("merge-base", "--is-ancestor", "origin/main", commit)
    git("push", "--quiet", "origin", f"{commit}:refs/heads/main")
    git("push", "--quiet", "origin", "--delete", NEXT)
    say("  the website is updated")
    return 0


def release(commit: str, argv: list[str]) -> int:
    parse_args(argv)
    if run("git", "ls-remote", "origin", "refs/heads/main").split()[0] != commit:
        raise ReleaseError("main moved on in the meantime: nothing was released")
    run("gh", "workflow", "run", "release_from_github.yml", "--repo", REPO, "--ref", "main", "-f", f"what={' '.join(argv)}")
    say(f"  releasing {' '.join(argv)}")
    return 0


def main(argv: list[str]) -> int:
    what, rest = (argv[0], argv[1:]) if argv else ("", [])
    steps = {"start": lambda: start(rest), "check": lambda: check(*rest), "tests": lambda: tests(*rest), "server": lambda: server(*rest),
             "website": lambda: website(*rest), "release": lambda: release(rest[0], rest[1:])}
    if what not in steps:
        print(__doc__)
        return 2
    try:
        return steps[what]()
    except ReleaseError as exc:
        say(f"Stopped: {exc}")
        return 1


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
