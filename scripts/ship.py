"""A whole release with the PC off: everything happens on GitHub.

  python scripts/ship.py start stable 9.0.4 [addon all]    on the PC, with everything committed: hands it to GitHub

It pushes GD Quiet's commit to the branch "next", the website's to one called that too (if there's something new
in it), and starts "Release" (.github/workflows/release.yml). That one run does all the rest: the tests first, then
partly with the commands below, and it stops at the first thing that isn't right. Before the push nothing is
out at all, and after it a version is only released once the server answers as it should.

  python scripts/ship.py plan COMMIT stable 9.0.4   checks the commit and the versions, and says what there is to do
  python scripts/ship.py server                     asks the server until it answers as it should
  python scripts/ship.py website COMMIT             the website's commit to its main (WEBSITE_TOKEN)

GitHub's token can't push a commit that changes something in .github/workflows: `start` says so before anything is
handed over. Then scripts/test_on_github.py, `git push origin main` from the PC, and `start` works.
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

from release import HELPER, REPO, ROOT, ReleaseError, addon_tag, check_all, run, say

WEBSITE = ROOT.parent / "plugtopower.com"
WEBSITE_REPO = "PCRTest-processes/plugtopower.com"
NEXT = "next"
# (As in deploy_server.yml and register_commands.yml, which also run by themselves for a push by hand.)
SERVER_FILES = ("cloudflare/src/", "cloudflare/wrangler.toml", "cloudflare/schema.sql", ".github/workflows/deploy_server.yml")
COMMAND_FILES = ("cloudflare/scripts/commands_schema.json", "cloudflare/scripts/register_commands.mjs", ".github/workflows/register_commands.yml")


def changed(before: str, commit: str) -> list[str]:
    return run("git", "diff", "--name-only", before, commit).split()


def follows(before: str, commit: str) -> bool:
    """Only adds to what's there: a push never takes anything off main."""
    return subprocess.run(["git", "merge-base", "--is-ancestor", before, commit], cwd=ROOT, capture_output=True).returncode == 0


# ---- on the PC ----

def start(argv: list[str]) -> int:
    check_all(argv)
    run("git", "fetch", "--quiet", "origin", "main")
    commit = run("git", "rev-parse", "HEAD").strip()
    check(commit)
    flows = [f for f in changed("origin/main", commit) if f.startswith(".github/workflows/")]
    if flows:
        raise ReleaseError(f"This changes {', '.join(flows)}, which GitHub's token can't push: use scripts/test_on_github.py, then push main from here")
    site = website_ahead()
    run("git", "push", "--force", "origin", f"{commit}:refs/heads/{NEXT}")
    if site:
        run("git", "push", "--force", "origin", f"{site}:refs/heads/{NEXT}", cwd=WEBSITE)
    run("gh", "workflow", "run", "release.yml", "--repo", REPO, "--ref", "main", "-f", f"commit={commit}",
        "-f", f"what={' '.join(argv)}", "-f", f"website={site}")
    say(f"GitHub has it now ({' '.join(argv)}{', with the website' if site else ''}): this PC can be turned off.")
    say(f"  Actions > Release: https://github.com/{REPO}/actions/workflows/release.yml")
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


def plan(commit: str, argv: list[str]) -> int:
    """Everything that can be checked before anything is pushed, and what the jobs of release.yml need to know."""
    check(commit)
    stable, addons = check_all(argv, info=False)
    new = changed("origin/main", commit)
    says = {
        "commit": commit, "stable": stable or "", "tag": f"v{stable}" if stable else "",
        "what": " ".join([*(["stable", stable] if stable else []), *(w for i, v in addons for w in ("addon", i, v))]),
        "addons": json.dumps([{"id": i, "version": v, "tag": addon_tag(i, v)} for i, v in addons]),
        "server": str(any(f.startswith(SERVER_FILES) for f in new)).lower(),
        "commands": str(any(f.startswith(COMMAND_FILES) for f in new)).lower(),
    }
    for name, value in says.items():
        say(f"  {name}: {value}")
    if os.environ.get("GITHUB_OUTPUT"):
        with open(os.environ["GITHUB_OUTPUT"], "a", encoding="utf-8") as out:
            out.writelines(f"{name}={value}\n" for name, value in says.items())
    return 0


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


def server() -> int:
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


def main(argv: list[str]) -> int:
    what, rest = (argv[0], argv[1:]) if argv else ("", [])
    steps = {"start": lambda: start(rest), "plan": lambda: plan(rest[0], rest[1:]),
             "server": server, "website": lambda: website(*rest)}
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
