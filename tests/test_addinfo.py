"""addinfo.md: the options for the "Additional information" at the bottom of a new version's post in Discord and of its
page on GitHub, and when each one fits (scripts/addinfo.py). Tried on a small repository of its own, with real git."""

from __future__ import annotations

import datetime
import io
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from contextlib import redirect_stdout
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "app"))
sys.path.insert(0, str(ROOT / "scripts"))

import addinfo  # noqa: E402
import release as rel  # noqa: E402
import release_tools  # noqa: E402

WHEN = 1_800_000_000   # the version before came out then (January 15, 2027)

# Options of their own, one for each check: the words in addinfo.md can be changed without touching these tests.
SAYS = {
    "New installer": ("new installer", "A new Setup."),
    "New launcher": ("value app/launcher.py LAUNCHER_VERSION", "A new launcher."),
    "Updated terms": ("new terms", "**Terms:** {names}."),
    "Setup terms": ("file installer/TERMS.txt", "Other Setup terms."),
    "Hooks": ("`value app/addons.py HOOKS`", "Other hooks."),
    "Privacy page": ("privacy page", "Another privacy page."),
    "New tab": ("new tab", "**Tab:** {names}."),
    "New sub-tab": ("new sub-tab", "**Sub-tab:** {names}."),
    "Removed tab": ("tab gone", "**Gone:** {names}."),
    "New add-on": ("new add-on", "**Add-on:** {names}."),
    "Out of beta": ("add-on out of beta", "**Tested:** {names}."),
    "New language": ("list app/languages.py LANGUAGES", "**Language:** {names}."),
    "New theme": ("choices app/ui/index.html set-theme", "**Theme:** {names}."),
    "New for rules": ("list app/rules.py TRIGGERS ACTIONS VARIABLES", "**Rules:** {names}."),
    "Console": ("list app/app_console.py COMMANDS SETTINGS", "**Console:** `{names}`."),
    "Bot command": ("new bot command", "**Bot:** `{names}`."),
    "Known problem": ("by hand", "**Known problem:** {text}"),
    "Restart": ("by hand", "**Restart your PC** once."),
}
OPTIONS = ("# About\n\n- Check: not an option\n\n## Some\n\n"
           + "\n\n".join(f"### {name}\n- When: it's so\n- Check: {check}\n- Says: {says}" for name, (check, says) in SAYS.items())
           + "\n\n## More about them\n\n- Says: not one either\n")


def page(tabs: list[tuple[str, str, str]], themes: str) -> str:
    nav = "".join(f'<button type="button" data-page="{p}" {f"data-parent={under}" if under else ""}><svg></svg>\n'
                  f"<span>{name}</span><i>3</i></button>" for p, name, under in tabs)
    choices = "".join(f'<option value="{n.lower()}">{n}</option>' for n in themes.split())
    return f'<nav>{nav}</nav><button data-page="nowhere">Not in the sidebar</button><select id="set-theme">{choices}</select>'


def files(new: bool) -> dict[str, str]:
    """A tiny GD Quiet; `new`: with something changed for every check."""
    tabs = [("overview", "Overview", ""), ("settings", "Settings", ""), ("backup", "Backup", "settings"), ("staff", "Staff", "")]
    tabs += [("rules2" if new else "rules", "Rules", "")]   # (another name in the code: not a new tab)
    tabs += [("replay", "GD Replay", ""), ("preload", "Preloading", "settings"), ("secret", "Secret", "staff")] if new else [("tracker", "Tracker", "")]
    commands = [{"name": "status"}, {"name": "setup", "default_member_permissions": "32"}]
    if new:
        commands += [{"name": "profile"}, {"name": "sweep", "default_member_permissions": "8"}]
    more = lambda text: text if new else ""   # noqa: E731
    return {
        "addinfo.md": OPTIONS,
        "app/ui/index.html": page(tabs, "Dark Light" + more(" Booster")),
        "app/launcher.py": f"LAUNCHER_VERSION = {12 + new}\n",
        "app/addons.py": f"HOOKS: int = {3 + new}   # (a note)\n",
        "app/languages.py": 'LANGUAGES: dict[str, tuple[str, str]] = {"en": ("English", "en"),' + more(' "es": ("Español", "es"),') + "}\n",
        "app/rules.py": 'TRIGGERS = {"died": ("I die", ""),' + more(' "paused": ("I pause", ""),') + "}\n"
                        'ACTIONS = {"mute": ("Mute my apps", []),' + more(' "notify": ("Show a notification", [("text", "text", "")]),') + "}\n"
                        'VARIABLES = {"percent": ("The % right now", "number")}\n',
        "app/app_console.py": 'SETTINGS = ((T("Look"), (Setting("theme", "theme", T("Dark or light.")),'
                              + more(' Setting("preload", "preload", T("What loads."), next_start=True),') + ")),)\n"
                              'COMMANDS = ((T("Basics"), (("help", T("Everything.")),' + more(' ("open <tab>", T("Go to a tab.")),') + ")),)\n",
        "app/updater.py": f'APP_VERSION = "8.8.{4 if new else 3}"\nMORE_INFO = """\n""".strip()\n',
        "installer/TERMS.txt": "The terms." + more(" And one more."),
        "cloudflare/scripts/commands_schema.json": json.dumps(commands),
    }


class RealFileTests(unittest.TestCase):
    def test_every_option_can_be_checked(self) -> None:
        """What each one looks at is really there: moved or renamed, it would never fit again, without a word."""
        text = (ROOT / "addinfo.md").read_text(encoding="utf-8")
        self.assertNotIn("github.com", text, "it's in the Discord post: no links to the code there")
        for option in addinfo.options(text):
            check, words = addinfo.find_check(option)
            if not words:
                continue
            with self.subTest(option.name):
                self.assertTrue((ROOT / words[0]).is_file(), words[0])
                if check.run is addinfo._file:
                    continue
                source = (ROOT / words[0]).read_text(encoding="utf-8")
                look = {addinfo._value: addinfo._assigned, addinfo._list: addinfo.listed,
                        addinfo._choices: lambda text, name: addinfo.read_page(text).choices.get(name)}[check.run]
                for name in words[1:]:
                    self.assertTrue(look(source, name), name)

    def test_it_reads_the_real_app(self) -> None:
        def read(path: str) -> str:
            return (ROOT / path).read_text(encoding="utf-8")
        tabs = addinfo.read_page(read(addinfo.PAGE)).tabs
        self.assertEqual([tabs["overview"], tabs["preload"]], [["Overview", ""], ["Preloading", "settings"]])
        self.assertTrue(all(name for name, _under in tabs.values()), tabs)
        self.assertEqual(addinfo.listed(read("app/rules.py"), "TRIGGERS")["died"], "I die")
        console = addinfo.listed(read("app/app_console.py"), "COMMANDS") | addinfo.listed(read("app/app_console.py"), "SETTINGS")
        self.assertLessEqual({"help", "open <tab>", "preload", "mute-at"}, set(console))
        self.assertIn("status", [c["name"] for c in json.loads(read(addinfo.BOT_COMMANDS))])


class OptionTests(unittest.TestCase):
    """The options, and what's written for one version (MORE_INFO in app/updater.py)."""

    def said(self, *lines: str) -> list[str]:
        return addinfo.compose(addinfo.options(OPTIONS), list(lines), None)

    def test_reading_the_file(self) -> None:
        self.assertEqual([(o.name, o.check, o.says) for o in addinfo.options(OPTIONS)],
                         [(name, check.strip("`"), says) for name, (check, says) in SAYS.items()])

    def test_something_wrong_in_it_is_said(self) -> None:
        for text, why in (("### A\n- Check: by hand\n", "needs a Check line and a Says line"),
                          ("### A\n- Check: by hand\n- Says: x\n### a\n- Check: by hand\n- Says: y\n", "two options"),
                          ("### A\n- Check: full moon\n- Says: x\n", "doesn't exist: full moon"),
                          ("### A\n- Check: value app/addons.py\n- Says: x\n", "doesn't exist"),
                          ("### A\n- Check: new tabs\n- Says: x\n", "doesn't exist"),
                          ("### A\n- Check: new tab\n- Says: {text}\n", "only for the ones by hand"),
                          ("### A\n- Check: file README.md\n- Says: {names}\n", "finds no names")):
            with self.assertRaisesRegex(addinfo.AddInfoError, why):
                addinfo.options(text)

    def test_the_options_by_name_and_anything_else_as_written(self) -> None:
        self.assertEqual(self.said(), [])
        self.assertEqual(self.said("- **Hello:** everyone.", "known problem: the bars stay empty.", "- Restart", "New add-on: Notes."),
                         ["- **Hello:** everyone.", "- **Add-on:** Notes.", "- **Known problem:** the bars stay empty.", "- **Restart your PC** once."])

    def test_a_mistake_in_it_is_said(self) -> None:
        for line, why in (("Known problem:", "say something after"), ("Restart: now", "no place for your own words"),
                          ("Not: New tab, New tabb", 'leaves out "New tabb"')):
            with self.assertRaisesRegex(addinfo.AddInfoError, why):
                self.said(line)

    def test_names_in_a_row(self) -> None:
        self.assertEqual(addinfo.joined(["A"]), "A")
        self.assertEqual(addinfo.joined(["A", "B"], "`"), "`A` and `B`")
        self.assertEqual(addinfo.joined(list("ABCDEF")), "A, B, C, D, E and F")
        self.assertEqual(addinfo.joined(list("ABCDEFG")), "A, B, C, D, E and 2 more")


@unittest.skipUnless(shutil.which("git"), "needs git")
class VersionTests(unittest.TestCase):
    """Two versions of a tiny GD Quiet, in a repository of their own."""

    @classmethod
    def setUpClass(cls) -> None:
        cls.root = Path(tempfile.mkdtemp(prefix="gdq-addinfo-"))
        cls.enterClassContext(patch.object(addinfo, "ROOT", cls.root))
        cls.git("init", "-q", "-b", "main")
        addon = lambda name, beta: json.dumps({"id": name.lower(), "name": name, "beta": beta})   # noqa: E731
        cls.write({**files(False), "addons/mic/addon.json": addon("Mic", True), "addons/lights/addon.json": addon("Lights", True)})
        cls.commit("before")
        # Mic was out before 8.8.3. Lights came out right after it, and was named with it: not new later.
        cls.tag("v1.0.0-mic", -5000)
        cls.tag("v8.8.2", -4000)
        cls.tag("v8.8.3", 0, "Add-ons with it: v1.0.0-lights")
        cls.tag("v1.0.0-lights", 600)
        # Since then: Notes (a beta), and Mic isn't a beta any more. Reel isn't out yet.
        cls.write({**files(True), "addons/mic/addon.json": addon("Mic", False), "addons/notes/addon.json": addon("Notes", True),
                   "addons/reel/addon.json": addon("Reel", False)})
        cls.commit("after")
        cls.tag("v1.0.1-mic", 7000)
        cls.tag("v1.0.0-notes", 7000)
        cls.tag("v1.0.0-gone", 7000)   # (an add-on that isn't there any more)

    @classmethod
    def tearDownClass(cls) -> None:
        def writable(remove, path, _exc) -> None:
            os.chmod(path, 0o700)
            remove(path)
        shutil.rmtree(cls.root, onexc=writable)

    @classmethod
    def git(cls, *args: str, at: int = 0) -> None:
        day = f"{WHEN + at} +0000"
        own = [x for setting in ("user.name=Test", "user.email=test@example.com", "commit.gpgsign=false", "tag.gpgsign=false", "core.autocrlf=false")
               for x in ("-c", setting)]
        subprocess.run(["git", *own, *args], cwd=cls.root, check=True, capture_output=True,
                       env={**os.environ, "GIT_COMMITTER_DATE": day, "GIT_AUTHOR_DATE": day})

    @classmethod
    def write(cls, texts: dict[str, str]) -> None:
        for path, text in texts.items():
            (cls.root / path).parent.mkdir(parents=True, exist_ok=True)
            (cls.root / path).write_text(text, encoding="utf-8")

    @classmethod
    def commit(cls, name: str) -> None:
        cls.git("add", "-A")
        cls.git("commit", "-q", "-m", name)

    @classmethod
    def tag(cls, name: str, at: int, line: str = "") -> None:
        cls.git("tag", "-a", name, "-m", name, *(["-m", line] if line else []), at=at)

    def versions(self, before: str = "v8.8.3", now: str = "", site: dict | None = None, then: dict | None = None, **more) -> addinfo.Versions:
        v = addinfo.Versions(before, now, **more)
        v.__dict__.update(site=site or {}, site_then=then)   # (the website and GitHub are never asked from here)
        return v

    def said(self, versions: addinfo.Versions, *lines: str) -> list[str]:
        return addinfo.compose(addinfo.options(OPTIONS), list(lines), versions)

    def test_every_check_fits_when_its_thing_changed(self) -> None:
        self.assertEqual({next(words for words in addinfo.CHECKS if check.strip("`").startswith(words)) for check, _says in SAYS.values()},
                         set(addinfo.CHECKS), "one option for each")
        site = {"terms": ["2027-01-01 Old ones", "2027-02-03 Online saves"], "privacy": "January 20, 2027"}
        v = self.versions(site=site, then={"terms": ["2027-01-01 Old ones"], "privacy": "January 2, 2027"},
                          new_installer=True, message="GD Quiet 8.8.4\n\nAdd-ons with it: v1.0.0-reel\n")
        # (Staff tabs and staff commands are never named.)
        self.assertEqual(self.said(v), [
            "- A new Setup.", "- A new launcher.", "- **Terms:** Online saves (from February 3, 2027).", "- Other Setup terms.",
            "- Other hooks.", "- Another privacy page.", "- **Tab:** GD Replay.", "- **Sub-tab:** Preloading (under Settings).",
            "- **Gone:** Tracker.", "- **Add-on:** Notes (beta: turn on Beta add-ons to see it) and Reel.", "- **Tested:** Mic.",
            "- **Language:** Español.", "- **Theme:** Booster.", "- **Rules:** I pause and Show a notification.",
            "- **Console:** `open <tab>` and `preload`.", "- **Bot:** `/profile`."])

    def test_two_versions_from_before(self) -> None:
        """The same files: only the add-on that came out with 8.8.3."""
        v = self.versions("v8.8.2", "v8.8.3")
        self.assertEqual(self.said(v), ["- **Add-on:** Lights (beta: turn on Beta add-ons to see it)."])
        self.assertEqual(self.said(v, "Not: New add-on"), [])

    def test_left_out_and_in_your_own_words(self) -> None:
        said = self.said(self.versions(new_installer=False), "Not: New theme, new launcher", "New tab: GD Replay, only until January 7")
        self.assertIn("- **Tab:** GD Replay, only until January 7.", said)
        self.assertEqual([], [line for line in said if "Theme" in line or "launcher" in line or "Setup." in line])

    def test_an_add_on_is_new_only_once(self) -> None:
        """Lights was named with 8.8.3 (its tag says so), Reel isn't out and doesn't come with this one."""
        self.assertIn("- **Add-on:** Notes (beta: turn on Beta add-ons to see it).", self.said(self.versions()))
        self.assertEqual(addinfo.with_addons(rel.with_line([("reel", "1.0.0"), ("mic", "1.0.2")])), {"reel": "v1.0.0-reel", "mic": "v1.0.2-mic"})
        self.assertEqual(addinfo.with_addons("GD Quiet 8.8.4"), {})

    def test_the_website_without_the_last_versions_note(self) -> None:
        """8.8.3 didn't write down what the website said: by the day, then."""
        v = self.versions(site={"terms": ["2027-01-15 That day", "2027-01-16 Later"], "privacy": "January 15, 2027"})
        self.assertEqual(v.day, datetime.date(2027, 1, 15))
        self.assertEqual(addinfo._new_terms(v), ["Later (from January 16, 2027)"])
        self.assertEqual(addinfo._privacy(v), [])
        self.assertEqual(addinfo._privacy(self.versions(site={"privacy": "January 16, 2027"})), [""])

    def test_the_website_doesnt_answer(self) -> None:
        then = {"terms": ["2027-01-01 Old ones"], "privacy": "January 2, 2027"}
        v = self.versions(then=then)
        self.assertEqual([addinfo._new_terms(v), addinfo._privacy(v)], [[], []])
        self.assertEqual(json.loads(addinfo.SITE_MARK.search(v.site_mark())[1]), then, "the next version compares with the same")

    def test_the_note_for_the_next_version_stays_a_comment(self) -> None:
        site = {"terms": ["2027-02-03 Before --> after"], "privacy": "January 2, 2027"}
        mark = self.versions(site=site).site_mark()
        self.assertEqual(mark.count("-->"), 1)
        self.assertEqual(json.loads(addinfo.SITE_MARK.search(f"None\n\n{mark}\n")[1]), site)

    def test_a_check_that_fails_never_stops_a_release(self) -> None:
        out = io.StringIO()
        with patch.object(addinfo, "listed", side_effect=SyntaxError("broken é")), redirect_stdout(out):
            said = self.said(self.versions(new_installer=True))
        self.assertIn("- **Tab:** GD Replay.", said)
        self.assertNotIn("Language", "".join(said))
        self.assertIn('::warning::Additional information: "New language" couldn\'t be checked', out.getvalue())
        self.assertTrue(out.getvalue().isascii())

    def test_what_the_release_build_writes(self) -> None:
        texts = {"terms.txt": "--- 2027-02-03 | Online saves\nThey're kept online.\n", "privacy": "<p>Last updated January 2, 2027. Applies to all.</p>"}
        with patch.object(release_tools, "ROOT", self.root), patch.object(addinfo, "_site_file", texts.get), \
                patch.object(addinfo, "_release_text", return_value='- x\n\n<!-- gdquiet-site {"terms": [], "privacy": "January 2, 2027"} -->\n') as asked:
            self.assertEqual(addinfo.stable_before("8.8.3"), "v8.8.2")
            text = release_tools.more_info(True)
            asked.assert_called_once_with("v8.8.3")
        self.assertTrue(text.startswith("- A new Setup.\n- A new launcher.\n- **Terms:** Online saves (from February 3, 2027).\n"), text)
        self.assertNotIn("privacy page", text)
        self.assertTrue(text.endswith('.\n\n<!-- gdquiet-site {"terms": ["2027-02-03 Online saves"], "privacy": "January 2, 2027"} -->'), text)

    def test_release_shows_it_first(self) -> None:
        out = io.StringIO()
        with patch.object(addinfo, "_site_file", return_value=""), patch.object(addinfo, "_release_text", return_value=""), redirect_stdout(out):
            rel.show_more_info("8.8.4", [("reel", "1.0.0")])
        self.assertIn("Additional information (addinfo.md):\n  - A new Setup.\n", out.getvalue())
        self.assertIn("Notes (beta: turn on Beta add-ons to see it) and Reel.", out.getvalue())

    def test_a_version_that_isnt_there(self) -> None:
        with self.assertRaisesRegex(addinfo.AddInfoError, "no version v8.0.0"):
            addinfo.Versions("v8.0.0")


if __name__ == "__main__":
    unittest.main()
