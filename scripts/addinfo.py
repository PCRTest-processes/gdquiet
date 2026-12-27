"""The "Additional information" at the bottom of a new version's post in Discord and of its page on GitHub.

What it can say, and when, is in addinfo.md: options, each with a check. The release build compares the version with
the stable one before it and adds the options that fit (release_tools.py more-info; release.py shows them first).

  python scripts/addinfo.py [BEFORE [VERSION]]
      Shows what the next version would say: the files in this folder, compared with the newest stable version
      (or with BEFORE, like v8.8.0). With VERSION: what that version would have said.
"""

from __future__ import annotations

import ast
import datetime
import json
import re
import subprocess
import sys
import urllib.request
from dataclasses import dataclass
from functools import cache, cached_property
from html.parser import HTMLParser
from pathlib import Path
from typing import Any, Callable, Iterator, NamedTuple

ROOT = Path(__file__).resolve().parent.parent
REPO = "PCRTest-processes/gdquiet"
SITE = "https://plugtopower.com/gdquiet/"
PAGE = "app/ui/index.html"
BOT_COMMANDS = "cloudflare/scripts/commands_schema.json"
MAX_NAMES = 6   # with more: the first ones "and 4 more"
STABLE_TAG = re.compile(r"v(\d+)\.(\d+)\.(\d+)")
ADDON_TAG = re.compile(r"v(\d+)\.(\d+)\.(\d+)-([a-z][a-z0-9]*)")
WITH_ADDONS = "Add-ons with it:"   # in a stable version's tag (release.py): these come out right after it
SITE_MARK = re.compile(r"<!-- gdquiet-site (\{.*?\}) -->")


class AddInfoError(ValueError):
    """Something in addinfo.md or MORE_INFO that can't be right."""


# ---- addinfo.md and MORE_INFO ----

@dataclass(frozen=True)
class Option:
    name: str
    check: str
    says: str


def options(text: str) -> list[Option]:
    """The options in addinfo.md: a "### Name", and under it a "- Check:" and a "- Says:" line."""
    found: list[Option] = []
    for part in re.split(r"(?m)^### ", text)[1:]:
        name, _, rest = part.partition("\n")
        lines = dict(re.findall(r"(?m)^- (Check|Says):[ \t]*(\S.*?)[ \t]*$", re.split(r"(?m)^## ", rest)[0]))
        if set(lines) != {"Check", "Says"}:
            raise AddInfoError(f'addinfo.md: "{name.strip()}" needs a Check line and a Says line')
        option = Option(name.strip(), lines["Check"].strip("`"), lines["Says"])
        if option.name.lower() in {o.name.lower() for o in found}:
            raise AddInfoError(f'addinfo.md: there are two options called "{option.name}"')
        check, _words = find_check(option)
        if option.check != "by hand" and "{text}" in option.says:
            raise AddInfoError(f'addinfo.md: "{option.name}" has {{text}}, which is only for the ones by hand')
        if option.check != "by hand" and "{names}" in option.says and not check.names:
            raise AddInfoError(f'addinfo.md: "{option.name}" has {{names}}, and its check finds no names')
        found.append(option)
    return found


def written(updater_text: str) -> list[str]:
    """The lines of MORE_INFO in app/updater.py."""
    match = re.search(r'^MORE_INFO = """(.*?)"""', updater_text, re.M | re.S)
    return [line.strip() for line in (match[1] if match else "").splitlines() if line.strip()]


def compose(opts: list[Option], lines: list[str], versions: "Versions | None") -> list[str]:
    """The lines to show: MORE_INFO's own first, then the options that fit, in addinfo.md's order."""
    names = {o.name.lower() for o in opts}
    own: list[str] = []
    by_hand: dict[str, str] = {}
    left_out: set[str] = set()
    for line in lines:
        name, colon, text = line.removeprefix("- ").partition(":")
        key = name.strip().lower()
        if key == "not" and colon:
            for one in (n.strip() for n in text.split(",")):
                if one.lower() not in names:
                    raise AddInfoError(f'MORE_INFO leaves out "{one}", and addinfo.md has no option called that')
                left_out.add(one.lower())
        elif key in names:
            by_hand[key] = text.strip()
        else:
            own.append(line)
    said = []
    for option in opts:
        key = option.name.lower()
        if key in by_hand:
            said.append("- " + _by_hand(option, by_hand[key]))
        elif key not in left_out and versions is not None:
            found = _fits(option, versions)
            if found:
                said.append("- " + re.sub(r"(`|\*\*|)\{names\}\1", lambda m: joined(found, m[1]), option.says))
    return own + said


def _by_hand(option: Option, text: str) -> str:
    if not re.search(r"\{(?:text|names)\}", option.says):
        if text:
            raise AddInfoError(f'MORE_INFO: "{option.name}" has no place for your own words (write only its name)')
        return option.says
    if not text:
        raise AddInfoError(f'MORE_INFO: say something after "{option.name}:"')
    return re.sub(r"\{(?:text|names)\}(\.?)", lambda m: text.removesuffix(".") + "." if m[1] else text, option.says)


def joined(names: list[str], around: str = "") -> str:
    """"A, B and C" (each in `around`, like the ` for a command)."""
    shown = [f"{around}{n}{around}" for n in names]
    if len(shown) > MAX_NAMES:
        shown[MAX_NAMES - 1:] = [f"{len(shown) - MAX_NAMES + 1} more"]
    return " and ".join(filter(None, [", ".join(shown[:-1]), shown[-1]]))


# ---- the two versions ----

@cache
def _shown(root: Path, tag: str, path: str) -> str:
    return git("show", f"{tag}:{path}")


def git(*args: str) -> str:
    """What git says ("": it can't, like for a file that isn't in that version)."""
    done = subprocess.run(["git", *args], cwd=ROOT, capture_output=True, text=True, encoding="utf-8")
    return done.stdout if done.returncode == 0 else ""


def stable_before(version: str = "") -> str:
    """The tag of the newest stable version (older than `version`, when it's given; "": there's none)."""
    limit = tuple(map(int, re.findall(r"\d+", version)[:3])) or (float("inf"),)
    found = [tuple(map(int, m.groups())) for m in map(STABLE_TAG.fullmatch, git("tag", "-l", "v*").split()) if m]
    older = [v for v in found if v < limit]
    return "v" + ".".join(map(str, max(older))) if older else ""


def with_addons(message: str) -> dict[str, str]:
    """{add-on: its tag} of those that come out right after a stable version (from its tag's message)."""
    line = re.search(rf"(?m)^{WITH_ADDONS}(.*)$", message)
    return {m[4]: m[0] for m in map(ADDON_TAG.fullmatch, line[1].split() if line else []) if m}


class Versions:
    """A version, and the stable one before it (`before`, its tag). It's the files in this folder, or those of the
    tag `now`. `message`: its tag's. `new_installer`: whether its Setup is built again (None: looked up here)."""

    def __init__(self, before: str, now: str = "", new_installer: bool | None = None, message: str = "") -> None:
        for tag in filter(None, (before, now)):
            if not git("rev-parse", "--verify", "-q", f"refs/tags/{tag}^{{commit}}"):
                raise AddInfoError(f"There's no version {tag} here")
        self.before, self.tag, self.new_installer = before, now, new_installer
        self.message = message or (now and git("for-each-ref", f"refs/tags/{now}", "--format=%(contents)"))

    def was(self, path: str) -> str:
        return _shown(ROOT, self.before, path)

    def now(self, path: str) -> str:
        if self.tag:
            return _shown(ROOT, self.tag, path)
        file = ROOT / path
        return file.read_text(encoding="utf-8") if file.is_file() else ""

    def changed(self, *paths: str) -> bool:
        return bool(git("diff", "--name-only", self.before, *filter(None, [self.tag]), "--", *paths).strip())

    @cached_property
    def tabs(self) -> tuple[dict[str, tuple[str, str]], dict[str, tuple[str, str]]]:
        """The sidebar before and now: {page: (what it's called, the one it's under)}, without the staff's."""
        return tuple({page: tuple(tab) for page, tab in read_page(text).tabs.items() if "staff" not in (page, tab[1])}   # type: ignore[return-value]
                     for text in (self.was(PAGE), self.now(PAGE)))

    def addons(self) -> Iterator[tuple[dict[str, Any], dict[str, Any]]]:
        """Each add-on that has another version than it had with the version before: (its addon.json then, or {} if it
        wasn't out; its addon.json now)."""
        tags: dict[str, list[tuple[tuple[int, ...], int, str]]] = {}
        when = {}
        for line in git("for-each-ref", "refs/tags", "--format=%(refname:short) %(creatordate:unix)").splitlines():
            tag, at = line.split()
            when[tag] = int(at)
            match = ADDON_TAG.fullmatch(tag)
            if match:
                tags.setdefault(match[4], []).append((tuple(map(int, match.groups()[:3])), int(at), tag))
        until = when.get(self.tag, float("inf"))
        came_with = with_addons(git("for-each-ref", f"refs/tags/{self.before}", "--format=%(contents)")).values()
        coming = with_addons(self.message)
        for addon in sorted({*tags, *coming}):
            path = f"addons/{addon}/addon.json"
            out = [t for t in tags.get(addon, []) if t[1] <= until]
            then = max((t for t in out if t[1] <= when[self.before] or t[2] in came_with), default=None)
            last = max(out, default=None)
            if not self.now(path) or (addon not in coming and last == then):
                continue
            text = self.now(path) if addon in coming else git("show", f"{last[2]}:{path}") if last else ""
            yield json.loads(git("show", f"{then[2]}:{path}") or "{}") if then else {}, json.loads(text or "{}")

    # What the website says is only known now, so each release writes it down at the bottom of its page (an HTML
    # comment, not shown) for the next one to compare with.

    @cached_property
    def site(self) -> dict[str, Any]:
        """The website now: {"terms": [each one's day and title], "privacy": the day it was last updated}. Without
        what didn't answer."""
        if self.tag:
            return {}   # (what it said back then isn't known)
        out: dict[str, Any] = {}
        terms, privacy = _site_file("terms.txt"), _site_file("privacy")
        if terms:
            sys.path.insert(0, str(ROOT / "app"))
            from app_terms import parse_terms   # (GD Quiet's own reading of it)
            out["terms"] = [t["id"] for t in parse_terms(terms)]
        day = re.search(r"Last updated ([A-Z][a-z]+ \d{1,2}, 20\d\d)", privacy)
        if day:
            out["privacy"] = day[1]
        return out

    @cached_property
    def site_then(self) -> dict[str, Any] | None:
        """The same, as the version before wrote it down (None: it didn't)."""
        mark = SITE_MARK.search(_release_text(self.before))
        return json.loads(mark[1]) if mark else None

    @cached_property
    def day(self) -> datetime.date:
        """The day the version before came out."""
        return datetime.date.fromisoformat(git("for-each-ref", f"refs/tags/{self.before}", "--format=%(creatordate:short)").strip())

    def site_mark(self) -> str:
        """What the next version compares with ("": nothing known)."""
        known = {**(self.site_then or {}), **self.site} if not self.tag else {}
        text = json.dumps(known, ensure_ascii=False).replace(">", "\\u003e")   # (a "-->" in it would end the comment)
        return f"<!-- gdquiet-site {text} -->" if known else ""


def _release_text(tag: str) -> str:
    """A version's page on GitHub ("": it can't be read)."""
    try:
        return subprocess.run(["gh", "release", "view", tag, "--repo", REPO, "--json", "body", "--jq", ".body"],
                              capture_output=True, text=True, encoding="utf-8", timeout=60).stdout or ""
    except (OSError, subprocess.SubprocessError):
        return ""


def _site_file(name: str) -> str:
    """A page of GD Quiet's website ("": it didn't answer)."""
    try:
        request = urllib.request.Request(SITE + name, headers={"User-Agent": "GDQuiet-Release"})
        with urllib.request.urlopen(request, timeout=15) as resp:
            return resp.read(2 * 1024 * 1024).decode("utf-8").replace("\r\n", "\n")
    except (OSError, ValueError) as exc:
        warn(f"{SITE}{name} didn't answer: {exc}")
        return ""


def warn(text: str) -> None:
    """(::warning:: shows it on the build's page on GitHub.)"""
    print(f"::warning::Additional information: {text}".encode("ascii", "backslashreplace").decode(), flush=True)


# ---- reading GD Quiet's files ----

class _Page(HTMLParser):
    """From GD Quiet's page: the sidebar's tabs, and the choices of each drop-down."""

    def __init__(self, text: str) -> None:
        super().__init__()
        self.tabs: dict[str, list[str]] = {}               # page -> [what it's called, the one it's under]
        self.choices: dict[str, dict[str, str]] = {}       # the drop-down's id -> {value: what it's called}
        self._in_nav = False
        self._tab: list[str] | None = None
        self._select: dict[str, str] | None = None
        self._option = ""
        self.feed(text)

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        got = dict(attrs)
        if tag == "nav":
            self._in_nav = True
        elif tag == "button" and self._in_nav and got.get("data-page"):
            self._tab = self.tabs[str(got["data-page"])] = ["", got.get("data-parent") or ""]
        elif tag == "select":
            self._select = self.choices[got.get("id") or ""] = {}
        elif tag == "option" and self._select is not None:
            self._option = got.get("value") or ""
            self._select[self._option] = self._option

    def handle_endtag(self, tag: str) -> None:
        if tag == "nav":
            self._in_nav = False
        elif tag == "button":
            self._tab = None
        elif tag == "select":
            self._select = None

    def handle_data(self, data: str) -> None:
        text = data.strip()
        if text and self._tab is not None and not self._tab[0]:
            self._tab[0] = text
        elif text and self._select is not None:
            self._select[self._option] = text


read_page = cache(_Page)


def _assigned(source: str, name: str) -> ast.expr | None:
    """What `name` is set to at the top of a Python file (None: it isn't)."""
    for node in ast.parse(source).body:
        target = node.targets[0] if isinstance(node, ast.Assign) else node.target if isinstance(node, ast.AnnAssign) else None
        if isinstance(target, ast.Name) and target.id == name:
            return node.value   # type: ignore[union-attr]
    return None


def _text(node: ast.expr | None) -> str:
    """A text in the code, also the first one of a call: T("...") and Setting("name", ...)."""
    if isinstance(node, ast.Call):
        return _text(node.args[0]) if node.args else ""
    return node.value if isinstance(node, ast.Constant) and isinstance(node.value, str) else ""


def listed(source: str, name: str) -> dict[str, str]:
    """{item: what it's called} of a dict ({"died": ("I die", ...)}), a list, or a list of groups (("Group", (items)))
    in a Python file."""
    found: dict[str, str] = {}

    def read(node: ast.expr | None) -> None:
        if isinstance(node, ast.Dict):
            for key, value in zip(node.keys, node.values):
                first = value.elts[0] if isinstance(value, (ast.Tuple, ast.List)) and value.elts else value
                if _text(key):
                    found[_text(key)] = _text(first) or _text(key)
        elif isinstance(node, (ast.Tuple, ast.List, ast.Set)):
            for item in node.elts:
                if isinstance(item, (ast.Tuple, ast.List)) and item.elts:
                    if len(item.elts) > 1 and isinstance(item.elts[1], (ast.Tuple, ast.List)):
                        read(item.elts[1])
                        continue
                    item = item.elts[0]
                if _text(item):
                    found[_text(item)] = _text(item)

    read(_assigned(source, name))
    return found


def _added(was: dict[str, str], now: dict[str, str]) -> list[str]:
    """What's new in `now` (nothing if one of them is empty: a list that's new or moved isn't compared)."""
    return [name for key, name in now.items() if key not in was] if was and now else []


# ---- the checks: what they found, or [""] if it fits with nothing to name ----

def _file(v: Versions, path: str) -> list[str]:
    return [""] if v.changed(path) else []


def _value(v: Versions, path: str, name: str) -> list[str]:
    was, now = _assigned(v.was(path), name), _assigned(v.now(path), name)
    return [""] if was and now and ast.dump(was) != ast.dump(now) else []


def _list(v: Versions, path: str, *names: str) -> list[str]:
    was, now = v.was(path), v.now(path)
    return [item for name in names for item in _added(listed(was, name), listed(now, name))]


def _choices(v: Versions, path: str, select: str) -> list[str]:
    was, now = (read_page(text).choices.get(select, {}) for text in (v.was(path), v.now(path)))
    return _added(was, now)


def _new_installer(v: Versions) -> list[str]:
    if v.new_installer is None:   # (the release build knows; here: something that goes into it changed)
        from release_tools import INSTALLER_INPUTS
        return [""] if v.changed(*INSTALLER_INPUTS) else []
    return [""] if v.new_installer else []


def _new_terms(v: Versions) -> list[str]:
    new = [t for t in v.site.get("terms", [])
           if (t not in v.site_then.get("terms", []) if v.site_then is not None else t[:10] > v.day.isoformat())]
    return [f"{t[11:]} (from {_long_day(datetime.date.fromisoformat(t[:10]))})" for t in new]


def _long_day(day: datetime.date) -> str:
    return f"{day:%B} {day.day}, {day.year}"


def _privacy(v: Versions) -> list[str]:
    now = v.site.get("privacy")
    if not now:
        return []
    if v.site_then is not None:
        return [""] if now != v.site_then.get("privacy", now) else []
    return [""] if datetime.datetime.strptime(now, "%B %d, %Y").date() > v.day else []


def _only_in(some: dict[str, tuple[str, str]], other: dict[str, tuple[str, str]]) -> list[tuple[str, str]]:
    """The tabs that aren't in the other sidebar (one that only has another name in the code is)."""
    names = {name for name, _parent in other.values()}
    return [tab for page, tab in some.items() if other and page not in other and tab[0] not in names]


def _new_tabs(v: Versions) -> list[str]:
    was, now = v.tabs
    return [name for name, parent in _only_in(now, was) if not parent]


def _new_subtabs(v: Versions) -> list[str]:
    was, now = v.tabs
    return [f"{name} (under {now[parent][0]})" if parent in now else name for name, parent in _only_in(now, was) if parent]


def _tabs_gone(v: Versions) -> list[str]:
    was, now = v.tabs
    return [name for name, _parent in _only_in(was, now)]


def _new_addons(v: Versions) -> list[str]:
    return [f"{now.get('name')}{' (beta: turn on Beta add-ons to see it)' if now.get('beta') is True else ''}"
            for was, now in v.addons() if now and not was]


def _out_of_beta(v: Versions) -> list[str]:
    return [str(now.get("name")) for was, now in v.addons() if was.get("beta") is True and now and now.get("beta") is not True]


def _bot_commands(v: Versions) -> list[str]:
    was, now = ({c["name"]: "/" + c["name"] for c in json.loads(text or "[]") if not c.get("default_member_permissions")}
                for text in (v.was(BOT_COMMANDS), v.now(BOT_COMMANDS)))
    return _added(was, now)


class Check(NamedTuple):
    run: Callable[..., list[str]]
    fewest: int = 0       # words after it (a file, a list...)
    most: int = 0
    names: bool = False   # it finds names, for {names}


CHECKS = {   # (they're explained at the bottom of addinfo.md)
    "by hand": Check(lambda _v: []),
    "new installer": Check(_new_installer),
    "new terms": Check(_new_terms, names=True),
    "privacy page": Check(_privacy),
    "new tab": Check(_new_tabs, names=True),
    "new sub-tab": Check(_new_subtabs, names=True),
    "tab gone": Check(_tabs_gone, names=True),
    "new add-on": Check(_new_addons, names=True),
    "add-on out of beta": Check(_out_of_beta, names=True),
    "new bot command": Check(_bot_commands, names=True),
    "file": Check(_file, 1, 1),
    "value": Check(_value, 2, 2),
    "list": Check(_list, 2, 9, names=True),
    "choices": Check(_choices, 2, 2, names=True),
}


def find_check(option: Option) -> tuple[Check, list[str]]:
    """An option's check, and the words after it."""
    for name, check in CHECKS.items():
        after = option.check[len(name):]
        if option.check.startswith(name) and (not after or after[0] == " ") and check.fewest <= len(after.split()) <= check.most:
            return check, after.split()
    raise AddInfoError(f'addinfo.md: "{option.name}" has a check that doesn\'t exist: {option.check}')


def _fits(option: Option, versions: Versions) -> list[str]:
    check, words = find_check(option)
    try:
        return check.run(versions, *words)
    except Exception as exc:   # noqa: BLE001 (one that can't be checked never stops a release)
        warn(f'"{option.name}" couldn\'t be checked: {exc!r}')
        return []


# ---- for a release ----

def additional_information(versions: Versions | None) -> list[str]:
    """The lines for a version ([]: nothing to say)."""
    lines = written(versions.now("app/updater.py") if versions else (ROOT / "app" / "updater.py").read_text(encoding="utf-8"))
    if versions and lines == written(versions.was("app/updater.py")):
        lines = []   # (still the last version's: this one's isn't written yet, and release.py asks for it)
    return compose(options((ROOT / "addinfo.md").read_text(encoding="utf-8")), lines, versions)


def main(argv: list[str]) -> int:
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")   # type: ignore[union-attr]
    try:
        versions = Versions(argv[0] if argv else stable_before(), argv[1] if len(argv) > 1 else "")
        lines = additional_information(versions)
    except AddInfoError as exc:
        print(f"Stopped: {exc}")
        return 1
    print(f"{versions.tag or 'The next version'}, compared with {versions.before}:\n")
    print("\n".join(lines) or "None")
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
