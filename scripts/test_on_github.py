"""All the tests on GitHub for the commit you're on, before it's pushed to main: nothing runs on this PC.

  python scripts/test_on_github.py

It pushes the commit to the branch "tests" (nothing else looks at that one: no release, no server
update), waits for both ways to pass (.github/workflows/tests.yml) and takes the branch away again.
Then `git push origin main`: main doesn't test the same commit again, and a release doesn't either.
"""

from __future__ import annotations

import subprocess
import sys
import time

import full_run
from release import ReleaseError, run, say

BRANCH = "tests"
WAIT_S = 40 * 60


def wait(commit: str) -> str:
    """"passed", "failed", or "" (it never started or never ended), and says which run."""
    deadline, none_until, told = time.monotonic() + WAIT_S, time.monotonic() + 120, False
    while time.monotonic() < deadline:
        try:
            state, run_id = full_run.look(commit)
        except (OSError, ValueError) as exc:
            state, run_id = "running", ""   # (no internet for a moment)
            say(f"  couldn't ask GitHub: {exc}")
        if state in ("passed", "failed"):
            say(f"  {state} on GitHub (run {run_id})" + ("" if state == "passed" else f": gh run view {run_id} --log-failed"))
            return state
        if not state and time.monotonic() >= none_until:
            return ""
        if state == "running" and run_id and not told:
            say(f"  GitHub is testing it (run {run_id})")
            told = True
        time.sleep(15)
    return ""


def main() -> int:
    if run("git", "status", "--porcelain", "--untracked-files=no").strip():
        say("Commit first: only what's committed gets tested.")
        return 2
    commit = run("git", "rev-parse", "HEAD").strip()
    run("git", "push", "--force", "origin", f"{commit}:refs/heads/{BRANCH}")
    try:
        state = wait(commit)
    finally:
        subprocess.run(["git", "push", "origin", "--delete", BRANCH], cwd=full_run.ROOT, capture_output=True)
    if not state:
        say("  no finished run of it")
    return 0 if state == "passed" else 1


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except ReleaseError as exc:
        raise SystemExit(f"{exc}")
