"""The one full test run on GitHub, so a release doesn't run the same tests again.

All the tests run for each commit (.github/workflows/tests.yml): on the branch "tests" before it's
pushed to main (scripts/test_on_github.py), else as it's pushed there. A commit that passed isn't
tested again. release.py waits for that run of the commit it releases, and the build (release.yml) then only runs BUILD_TESTS: the tests
that depend on what the build writes into the code (the version, the real sign-in settings).
Without a finished run of exactly that commit, all the tests run there, as they used to.

  python scripts/full_run.py passed [commit]   GitHub Actions: passed=true or false, as an output
  python scripts/full_run.py build-tests       the tests in BUILD_TESTS
"""

from __future__ import annotations

import json
import os
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
REPO = "PCRTest-processes/gdquiet"
BRANCHES = ("main", "tests")   # ("tests": the same commit, before it goes to main)

# Signing in and what's synced, Google, and the version (updates, update packs, the owner's page).
# Nearly every test that opens the app asks whether signing in is set up, but on 2026-12-28 all of
# them passed with it set up and without: these are the ones about it.
BUILD_TESTS: tuple[str, ...] = (
    "test_app", "test_auth", "test_beta_packs", "test_build", "test_community", "test_discord_link",
    "test_owner", "test_savebackup", "test_settings_cloud", "test_tracker", "test_update_packs", "test_updates",
)


def state(runs: list[dict]) -> str:
    """"passed", "running", "failed" or "" (none that says anything: cancelled, or never started).

    Only these branches' own runs count: a pull request's run has the same commit on it, but tests it
    merged into something else, without anyone here having pushed it."""
    mine = [r for r in runs if r.get("headBranch") in BRANCHES and r.get("event") in ("push", "workflow_dispatch")]
    if any(r.get("conclusion") == "success" for r in mine):
        return "passed"
    if any(r.get("status") != "completed" for r in mine):
        return "running"
    return "failed" if any(r.get("conclusion") in ("failure", "timed_out", "startup_failure") for r in mine) else ""


def look(commit: str) -> tuple[str, str]:
    """(state, the newest run's id) of the full run of `commit`. Raises OSError if GitHub can't be asked."""
    done = subprocess.run(["gh", "run", "list", "--repo", REPO, "--workflow", "tests.yml", "--commit", commit,
                           "--json", "databaseId,event,headBranch,status,conclusion"],
                          capture_output=True, text=True, encoding="utf-8")
    if done.returncode != 0:
        raise OSError((done.stderr or "gh run list failed").strip())
    runs = json.loads(done.stdout or "[]")
    return state(runs), str(runs[0]["databaseId"]) if runs else ""


def main(argv: list[str]) -> int:
    if argv[:1] == ["passed"]:
        commit = argv[1] if len(argv) > 1 else os.environ.get("GITHUB_SHA", "")
        try:
            passed = bool(commit) and look(commit)[0] == "passed"
        except (OSError, ValueError) as exc:
            print(f"Couldn't ask GitHub ({exc}): all the tests run here")
            passed = False
        print("All the tests already passed on this commit" if passed else "No finished full run of this commit: all the tests run here")
        if os.environ.get("GITHUB_OUTPUT"):
            with open(os.environ["GITHUB_OUTPUT"], "a", encoding="utf-8") as out:
                out.write(f"passed={'true' if passed else 'false'}\n")
        return 0
    if argv == ["build-tests"]:
        env = {**os.environ, "PYTHONPATH": str(ROOT / "tests")}
        return subprocess.run([sys.executable, "-m", "unittest", "-v", *BUILD_TESTS], cwd=ROOT, env=env).returncode
    print(__doc__)
    return 2


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
