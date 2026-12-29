"""The Save backup add-on (addons/savebackup): Geometry Dash's save file read and changed safely,
backups, restoring, filling in what the game forgot, and online copies. The save folder is a temp
folder, Geometry Dash is a stand-in, and nothing is sent anywhere."""

from __future__ import annotations

import io
import json
import os
import sys
import tempfile
import unittest
import zipfile
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parent.parent
FOLDER = ROOT / "addons" / "savebackup"
sys.path.insert(0, str(ROOT / "app"))
sys.path.insert(0, str(FOLDER / "app"))
sys.path.insert(0, str(Path(__file__).resolve().parent))
import _isolation  # noqa: E402,F401
from _helpers import make_app  # noqa: E402

import addons  # noqa: E402
import svb_backup  # noqa: E402
import svb_drive  # noqa: E402
import svb_save  # noqa: E402


def level(lid: int, name: str, attempts: int | None, best: int | None, practice: int | None = None, extra: str = "", key: int | None = None) -> str:
    parts = [f"<k>k1</k><i>{lid}</i>", f"<k>k2</k><s>{name}</s>"]
    if attempts is not None:
        parts.append(f"<k>k18</k><i>{attempts}</i>")
    if best is not None:
        parts.append(f"<k>k19</k><i>{best}</i>")
    if practice is not None:
        parts.append(f"<k>k20</k><i>{practice}</i>")
    return f"<k>{key if key is not None else lid}</k><d>{''.join(parts)}{extra}<k>kCEK</k><i>4</i></d>"


def save_xml() -> bytes:
    online = level(10565740, "Bloodbath", 4128, 43) + level(14, "Clubstep", 600, None, extra="<k>k34</k><d><k>a</k><t /></d>") \
        + level(26681070, "Sonic Wave", 2210, 12, 40)
    # Dailies are kept under their daily number, not their ID: Sonic Wave as daily #501, and daily #1
    # a different level from Stereo Madness (ID 1, an official level).
    daily = level(26681070, "Sonic Wave", 100, 55, key=501) + level(99887766, "Some Daily", 9, 20, key=1)
    official = level(1, "Stereo Madness", 50, 70)
    return ("<?xml version=\"1.0\"?><plist version=\"1.0\" gjver=\"2.0\"><dict>"
            "<k>valueKeeper</k><d><k>gv_0001</k><s>1</s></d>"
            "<k>GJA_001</k><s>Kody</s><k>GJA_002</k><s>hunter2</s><k>GJA_003</k><i>12345</i><k>GJA_005</k><s>token</s>"
            f"<k>GLM_01</k><d>{official}</d><k>GLM_03</k><d>{online}</d><k>GLM_10</k><d>{daily}</d>"
            "<k>GS_value</k><d><k>1</k><s>4521</s></d></dict></plist>").encode()


def save_with_level_data() -> bytes:
    """The save with whole levels inside (k4): an online one, a daily, and an official one (never cleaned)."""
    def data(name: bytes, n: int) -> bytes:
        return b"<k>k2</k><s>" + name + b"</s><k>k4</k><s>" + b"H4sI" + b"A" * n + b"</s>"
    return (save_xml().replace(b"<k>k2</k><s>Bloodbath</s>", data(b"Bloodbath", 5000))
            .replace(b"<k>k2</k><s>Some Daily</s>", data(b"Some Daily", 9000))
            .replace(b"<k>k2</k><s>Stereo Madness</s>", data(b"Stereo Madness", 100)))


class FormatTests(unittest.TestCase):
    def test_reads_the_levels(self) -> None:
        got = svb_save.levels(save_xml())
        self.assertEqual(got["10565740"], {"name": "Bloodbath", "attempts": 4128, "best": 43, "practice": 0})
        self.assertEqual(got["26681070"]["best"], 55, "the higher of its two lists")
        self.assertEqual((got["1"]["name"], got["99887766"]["name"]), ("Stereo Madness", "Some Daily"), "by their own IDs (k1)")

    def test_a_level_is_known_by_its_own_id_not_its_key(self) -> None:
        raw = svb_save.encode(save_xml())
        data, changes = svb_save.merged(raw, {"1": {"k19": 90}, "26681070": {"k18": 3000}})
        self.assertEqual({(c["name"], c["key"], c["new"]) for c in changes}, {("Stereo Madness", "best", 90), ("Sonic Wave", "attempts", 3000)})
        got = svb_save.levels(svb_save.decode(data))
        self.assertEqual(got["99887766"], {"name": "Some Daily", "attempts": 9, "best": 20, "practice": 0}, "daily #1 isn't Stereo Madness")
        self.assertEqual(got["1"]["best"], 90)
        self.assertEqual(got["26681070"]["attempts"], 3000, "found as a daily too, under its daily number")
        self.assertEqual(svb_save.decode(svb_save.encode(save_xml())), save_xml())

    def test_only_ever_up_never_beaten_only_levels_there(self) -> None:
        changes, _edits = svb_save.plan(save_xml(), {
            "10565740": {"k19": 100.0, "k18": 4000},   # 100% becomes 99 (never beaten); fewer attempts: no change
            "14": {"k19": 61.9},                         # no best saved yet: added, whole %
            "26681070": {"k19": 50, "k20": 100},         # 12 as an online level, but 55 as a daily: the game shows 55
            "99999": {"k19": 80},                        # not in the save: never added
        })
        self.assertEqual([(c["name"], c["key"], c["old"], c["new"]) for c in changes],
                         [("Bloodbath", "best", 43, 99), ("Clubstep", "best", 0, 61), ("Sonic Wave", "practice", 40, 100)])

    def test_the_merge_changes_only_those_bytes_and_checks_itself(self) -> None:
        raw = svb_save.encode(save_xml())
        data, changes = svb_save.merged(raw, {"10565740": {"k19": 72.5, "k18": 4200}, "14": {"k19": 30}}, only={"10565740:best", "14:best"})
        self.assertEqual({(c["id"], c["key"], c["new"]) for c in changes}, {("10565740", "best", 72), ("14", "best", 30)})
        xml = svb_save.decode(data)
        self.assertIn(b"<k>k19</k><i>72</i>", xml)
        self.assertIn(b"<k>k18</k><i>4128</i>", xml, "attempts weren't ticked: left alone")
        # Everything else byte for byte: the old file with exactly these two values changed.
        old = save_xml()
        self.assertEqual(xml, old.replace(b"<k>k19</k><i>43</i>", b"<k>k19</k><i>72</i>", 1)
                         .replace(b"<k>14</k><d>", b"<k>14</k><d><k>k19</k><i>30</i>", 1))
        self.assertEqual(svb_save.levels(xml)["10565740"]["best"], 72)

    def test_a_wrong_edit_is_caught_before_anything_is_written(self) -> None:
        real = svb_save.apply_edits

        def sloppy(xml, edits):   # (as if the edit also touched the next value)
            return real(xml, edits).replace(b"<s>4521</s>", b"<s>9999</s>")

        with patch.object(svb_save, "apply_edits", side_effect=sloppy), self.assertRaises(svb_save.SaveError):
            svb_save.merged(svb_save.encode(save_xml()), {"14": {"k19": 30}})

    def test_the_online_copy_has_no_login(self) -> None:
        xml = svb_save.decode(svb_save.without_login(svb_save.encode(save_xml())))
        self.assertNotIn(b"hunter2", xml)
        self.assertNotIn(b"GJA_005", xml)
        self.assertIn(b"<k>GJA_001</k><s>Kody</s>", xml)
        self.assertIn(b"<k>GJA_003</k><i>12345</i>", xml)
        self.assertEqual(svb_save.levels(xml), svb_save.levels(save_xml()), "the levels are all still there")

    def test_what_a_save_is_made_of(self) -> None:
        b = svb_save.breakdown(save_xml())
        keys = [p["key"] for p in b["parts"]]
        self.assertEqual(keys[0], "GLM_03", "the biggest part first")
        self.assertEqual(sorted(keys), sorted(["valueKeeper", "GJA_001", "GJA_002", "GJA_003", "GJA_005", "GLM_01", "GLM_03", "GLM_10", "GS_value"]))
        self.assertLessEqual(sum(p["bytes"] for p in b["parts"]), b["total"])
        self.assertEqual(b["level_count"], 6)
        sizes = [lv["bytes"] for lv in b["levels"]]
        self.assertEqual(sizes, sorted(sizes, reverse=True), "the biggest level first")
        self.assertEqual((b["levels"][0]["name"], b["levels"][0]["list"]), ("Sonic Wave", "GLM_03"), "(the most numbers kept)")
        self.assertEqual({lv["list"] for lv in b["levels"]}, {"GLM_01", "GLM_03", "GLM_10"})

    def test_cleaning_up_takes_out_only_the_levels_data(self) -> None:
        xml = save_with_level_data()
        self.assertEqual({k: v["levels"] for k, v in svb_save.cleanable(xml).items()}, {"GLM_03": 1, "GLM_10": 1}, "official levels: never")
        raw = svb_save.encode(xml)
        data, freed = svb_save.cleaned(raw, {"GLM_03"})
        after = svb_save.decode(data)
        self.assertEqual(freed["levels"], 1)
        self.assertGreater(freed["bytes"], 5000)
        self.assertNotIn(b"<s>Bloodbath</s><k>k4</k>", after)
        self.assertIn(b"<s>Some Daily</s><k>k4</k>", after, "only the lists picked")
        self.assertIn(b"<s>Stereo Madness</s><k>k4</k>", after)
        self.assertEqual(svb_save.levels(after), svb_save.levels(xml), "every level's progress the same")
        self.assertEqual(svb_save.cleaned(raw, {"GLM_01", "LLM_01"}), (raw, {"levels": 0, "bytes": 0}), "only lists that can be")
        both, freed = svb_save.cleaned(raw, {"GLM_03", "GLM_10"})
        self.assertEqual(freed["levels"], 2)
        self.assertEqual(svb_save.cleanable(svb_save.decode(both)), {"GLM_03": {"levels": 0, "bytes": 0}, "GLM_10": {"levels": 0, "bytes": 0}})

    def test_a_clean_up_that_changes_anything_else_is_refused(self) -> None:
        xml = save_with_level_data()
        good = xml.replace(b"<k>k4</k><s>H4sI" + b"A" * 5000 + b"</s>", b"")
        svb_save.check_clean(xml, good, {"GLM_03"})
        for bad in (good.replace(b"<i>4128</i>", b"<i>4129</i>"),             # progress
                    good.replace(b"<k>k2</k><s>Clubstep</s>", b""),             # another value
                    good.replace(b"<k>GS_value</k><d><k>1</k><s>4521</s></d>", b"<k>GS_value</k><d><k>1</k><s>1</s></d>")):
            with self.assertRaises(svb_save.SaveError):
                svb_save.check_clean(xml, bad, {"GLM_03"})
        with self.assertRaises(svb_save.SaveError):
            svb_save.check_clean(xml, good, {"GLM_10"})   # (taken out of a list that wasn't picked)

    def test_not_a_save_file(self) -> None:
        with self.assertRaises(svb_save.SaveError):
            svb_save.decode(b"hello")
        with self.assertRaises(svb_save.SaveError):
            svb_save.levels(b"<html></html>")


# This PC's own Geometry Dash save, if it has one (the developer's PC, before each release): read from
# a copy, never written. (Path.home: the tests' own LOCALAPPDATA points elsewhere.)
REAL_SAVE = Path.home() / "AppData" / "Local" / "GeometryDash" / "CCGameManager.dat"


@unittest.skipUnless(REAL_SAVE.is_file(), "no Geometry Dash save on this PC")
class RealSaveTests(unittest.TestCase):
    def test_a_real_save_reads_fills_in_and_checks_right(self) -> None:
        import shutil
        import sys as _sys

        _sys.path.insert(0, str(ROOT / "app"))
        import gd_save

        folder = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, folder, True)
        copy = folder / "copy.dat"
        shutil.copyfile(REAL_SAVE, copy)
        raw = copy.read_bytes()
        xml = svb_save.decode(raw)
        mine = svb_save.levels(xml)
        theirs = gd_save.parse(xml)   # (GD Quiet's own reader, written separately: the two must agree)
        self.assertEqual(sorted(mine), sorted(map(str, theirs)))
        for lid, lv in theirs.items():
            self.assertEqual((mine[str(lid)]["best"], mine[str(lid)]["attempts"], mine[str(lid)]["practice"]), (lv.best, lv.attempts, lv.practice_best))
        self.assertEqual(svb_save.decode(svb_save.encode(xml)), xml)
        want = {lid: {"k18": row["attempts"] + 1, **({"k19": row["best"] + 1} if row["best"] < 98 else {})} for lid, row in list(mine.items())[:15]}
        data, changes = svb_save.merged(raw, want)
        after = svb_save.levels(svb_save.decode(data))
        self.assertTrue(all(after[c["id"]][c["key"]] == c["new"] for c in changes))
        self.assertTrue(all(after[k] == v for k, v in mine.items() if k not in want))
        self.assertEqual(svb_save.levels(svb_save.decode(svb_save.without_login(raw))), mine)
        lean, _freed = svb_save.cleaned(raw, {"GLM_03", "GLM_10"})   # (checked inside: only the levels' data goes)
        self.assertEqual(svb_save.levels(svb_save.decode(lean)), mine)
        self.assertEqual(REAL_SAVE.read_bytes()[:64], raw[:64], "the real one was only read")


class AddonCase(unittest.TestCase):
    """The add-on in a GD Quiet of its own, with a small save to back up."""

    def setUp(self) -> None:
        self.gd = Path(tempfile.mkdtemp()) / "GeometryDash"
        self.gd.mkdir()
        env = patch.dict(os.environ, {"APPDATA": tempfile.mkdtemp(), "LOCALAPPDATA": str(self.gd.parent)})
        env.start()
        self.addCleanup(env.stop)
        os.environ[addons.DEV_DIR_ENV] = str(FOLDER)
        addons.reset()
        self.web_ui, self.app, done = make_app()

        def finish() -> None:
            done()
            os.environ.pop(addons.DEV_DIR_ENV, None)
            addons.reset()

        self.addCleanup(finish)
        self.part = self.app._addon_parts["savebackup"]
        self.part.worker.put = lambda job: job()
        self.running = False
        p = patch.object(svb_backup, "game_running", side_effect=lambda: self.running)
        p.start()
        self.addCleanup(p.stop)
        (self.gd / "CCGameManager.dat").write_bytes(svb_save.encode(save_xml()))
        (self.gd / "CCLocalLevels.dat").write_bytes(b"my own levels")


class AddonTests(AddonCase):
    def test_whats_in_your_save_is_a_supporter_perk(self) -> None:
        signed_in = patch.object(self.app.auth, "user_id", return_value="acct")
        with patch.object(self.app.auth, "user_id", return_value=""):
            self.assertEqual(self.part.insights(), {"allowed": False}, "signed out: no perks")
        with signed_in, patch.object(self.app, "_discord_status", return_value={"member": True, "perks": []}):
            self.assertEqual(self.part.insights(), {"allowed": False})
        # Not known yet (the check still running, or offline): no boost note for someone who may have it.
        with signed_in, patch.object(self.app, "_discord_status", return_value={}):
            self.assertEqual(self.part.insights(), {"allowed": None})
        with signed_in, patch.object(self.app, "_discord_status", return_value={"member": True, "perks": ["save_insights"]}):
            got = self.part.insights()
        self.assertTrue(got["allowed"])
        self.assertEqual(got["progress"]["level_count"], 6)
        self.assertEqual(got["progress"]["file"], (self.gd / "CCGameManager.dat").stat().st_size)
        self.assertIn("error", got["levels"], "a file that isn't a save: said, not a crash")

    def test_cleaning_up_the_save_and_undoing_it(self) -> None:
        gm = self.gd / "CCGameManager.dat"
        gm.write_bytes(svb_save.encode(save_with_level_data()))
        original = gm.read_bytes()
        with patch.object(self.app.auth, "user_id", return_value="acct"), \
                patch.object(self.app, "_discord_status", return_value={"member": True, "perks": []}):
            self.assertEqual(self.part.clean(["GLM_03"]), {"allowed": False})
            self.assertEqual(gm.read_bytes(), original, "a booster perk")
        with patch.object(self.app.auth, "user_id", return_value="acct"), \
                patch.object(self.app, "_discord_status", return_value={"member": True, "perks": ["save_insights"]}):
            st = self.part.insights()
            self.assertEqual(st["progress"]["cleanable"]["GLM_10"]["levels"], 1)
            self.assertFalse(st["undo"])
            self.assertIn("Pick what", self.part.clean([])["message"])
            self.running = True
            self.assertIn("Close Geometry Dash first", self.part.clean(["GLM_03", "GLM_10"])["message"])
            self.assertEqual(gm.read_bytes(), original)
            self.running = False
            st = self.part.clean(["GLM_03", "GLM_10"])
            self.assertIn("Cleaned up", st["message"])
            self.assertLess(len(gm.read_bytes()), len(original))
            self.assertEqual(svb_save.levels(svb_save.decode(gm.read_bytes())), svb_save.levels(save_with_level_data()))
            self.assertEqual(st["progress"]["cleanable"]["GLM_03"]["levels"], 0)
            self.assertTrue(st["undo"])
            self.assertEqual([b["reason"] for b in self.part.backups()], ["before-clean"])
            # The save from before is kept apart, so 25 newer backups can't push it out.
            for _ in range(svb_backup.KEEP + 1):
                self.part._backup("manual")
            self.assertNotIn("before-clean", [b["reason"] for b in self.part.backups()])
            self.assertIn("Nothing to clean up", self.part.clean(["GLM_03"])["message"])
            st = self.part.clean_undo()
            self.assertIn("is back", st["message"])
            self.assertEqual(gm.read_bytes(), original)
            self.assertFalse(st["undo"])
            self.assertIn("no clean-up to undo", self.part.clean_undo()["message"])

    def test_looking_again_reads_the_save_again(self) -> None:
        ok = {"member": True, "perks": ["save_insights"]}
        with patch.object(self.app.auth, "user_id", return_value="acct"), patch.object(self.app, "_discord_status", return_value=ok):
            (self.gd / "CCLocalLevels.dat").write_bytes(svb_save.encode(save_xml()))
            first = self.part.insights()
            with patch.object(svb_save, "breakdown", side_effect=AssertionError("read again")):
                self.assertEqual(self.part.insights(), first, "kept while the files don't change (not read again)")
                self.assertIn("read again", self.part.insights(fresh=True)["progress"]["error"], "Look again reads it")
            # A failed read isn't kept: once the file reads, it shows.
            (self.gd / "CCLocalLevels.dat").write_bytes(b"half written")
            self.assertIn("error", self.part.insights(fresh=True)["levels"])
            with patch.object(svb_save, "decode", side_effect=lambda raw: save_xml()):
                self.assertEqual(self.part.insights()["levels"]["level_count"], 6, "the error wasn't kept")

    def test_an_add_on_with_a_translated_page(self) -> None:
        sys.path.insert(0, str(ROOT / "scripts"))
        import i18n_strings as I

        meta = json.loads((FOLDER / "addon.json").read_text(encoding="utf-8"))
        self.assertNotIn("beta", meta)                             # (tried with a real save in the real game)
        h = I.html_strings(FOLDER / "ui" / "view.html")
        for code in ("es", "pt"):
            table = {**I.load_table(code), **json.loads((FOLDER / "ui" / "i18n" / f"{code}.json").read_text(encoding="utf-8"))}
            self.assertEqual(sorted(w for w in h["text"] | h["attr"] | h["rich"] if w not in table), [], code)
        self.assertIsInstance(self.web_ui.WebApi(self.app).addon_call("savebackup", "state", []), dict)

    def test_its_rows_and_messages_are_translated_too(self) -> None:
        import ast
        import re

        js = (FOLDER / "ui" / "savebackup.js").read_text(encoding="utf-8")

        def names(const: str) -> list[str]:
            return re.findall(r': "([^"]+)"', re.search(rf"const {const} = \{{(.*?)\}};", js, re.S).group(1))

        reasons = names("SVB_REASONS")
        want = {*names("SVB_PARTS"), *(f"{r} · {{0}}" for r in reasons), *(f"{{0}} · {r}" for r in reasons if r != "Damaged"),
                *(f"{k}: {{0}} → {{1}}" for k in names("SVB_KEYS"))}
        self.assertGreater(len(want), 25)
        # What it says after each thing you do.
        for node in ast.walk(ast.parse((FOLDER / "app" / "svb_backup.py").read_text(encoding="utf-8"))):
            if isinstance(node, ast.Assign) and any("message" in ast.unparse(t) for t in node.targets):
                want |= {c.value for c in ast.walk(node.value) if isinstance(c, ast.Constant) and isinstance(c.value, str)
                         and c.value.endswith(".") and c.value[:1].isupper() and not isinstance(node.value, (ast.JoinedStr, ast.BinOp))}
        for code in ("es", "pt"):
            own = json.loads((FOLDER / "ui" / "i18n" / f"{code}.json").read_text(encoding="utf-8"))
            self.assertEqual(sorted(w for w in want if w not in own), [], code)
            for english, theirs in own.items():
                self.assertEqual(sorted(re.findall(r"\{\d\}", english)), sorted(re.findall(r"\{\d\}", theirs)), english)

    def test_backing_up_and_restoring(self) -> None:
        st = self.part.backup_now()
        self.assertEqual(st["message"], "Backed up.")
        self.assertEqual([b["reason"] for b in st["backups"]], ["manual"])
        files, _m = svb_backup.read_zip(svb_backup.backup_dir() / st["backups"][0]["name"])
        self.assertEqual(files["CCLocalLevels.dat"], b"my own levels")
        (self.gd / "CCLocalLevels.dat").write_bytes(b"oops, broken")
        name = st["backups"][0]["name"]
        self.running = True
        self.assertIn("Close Geometry Dash first", self.part.restore(name)["message"])
        self.assertEqual((self.gd / "CCLocalLevels.dat").read_bytes(), b"oops, broken", "nothing changed with the game open")
        self.running = False
        st = self.part.restore(name)
        self.assertEqual(st["message"], "Restored.")
        self.assertEqual((self.gd / "CCLocalLevels.dat").read_bytes(), b"my own levels")
        self.assertIn("before-restore", [b["reason"] for b in st["backups"]], "what was there is backed up first")
        self.assertIn("wasn't found", self.part.restore("..\\..\\secrets.zip")["message"])

    def test_a_damaged_save_can_still_be_restored_over(self) -> None:
        name = self.part.backup_now()["backups"][0]["name"]
        (self.gd / "CCGameManager.dat").write_bytes(b"half-written garbage")   # (the game crashed while saving)
        st = self.part.restore(name)
        self.assertEqual(st["message"], "Restored.")
        self.assertEqual(svb_save.decode((self.gd / "CCGameManager.dat").read_bytes()), save_xml())
        kept = [b for b in st["backups"] if b["reason"] == "before-restore"]
        self.assertEqual(len(kept), 1, "the damaged file is kept too, in case")
        self.assertEqual(svb_backup.read_zip(svb_backup.backup_dir() / kept[0]["name"])[0]["CCGameManager.dat"], b"half-written garbage")

    def test_a_restore_is_all_or_nothing(self) -> None:
        name = self.part.backup_now()["backups"][0]["name"]
        (self.gd / "CCGameManager.dat").write_bytes(svb_save.encode(save_xml().replace(b"4128", b"5000")))
        (self.gd / "CCLocalLevels.dat").write_bytes(b"newer levels")
        now = {n: (self.gd / n).read_bytes() for n in svb_backup.FILES}
        real, calls = os.replace, []

        def flaky(src, dst):   # (the second file can't be swapped in)
            calls.append(str(dst))
            if str(dst).endswith("CCLocalLevels.dat") and str(src).endswith(".gdquiet-tmp"):
                raise PermissionError("in use")
            return real(src, dst)

        with patch.object(svb_backup.os, "replace", side_effect=flaky):
            st = self.part.restore(name)
        self.assertIn("Nothing was restored", st["message"])
        self.assertEqual({n: (self.gd / n).read_bytes() for n in svb_backup.FILES}, now, "the first file was put back")
        self.assertEqual(sorted(p.name for p in self.gd.iterdir()), sorted(svb_backup.FILES), "no files left over")

    def test_geometry_dashs_own_spare_copy(self) -> None:
        self.assertEqual(self.part.state()["spare"], {})
        spare = save_xml().replace(b"4128", b"4500")
        (self.gd / "CCGameManager2.dat").write_bytes(svb_save.encode(spare))
        st = self.part.state()
        self.assertEqual((st["spare"]["ok"], st["spare"]["levels"]), (True, 5))
        self.running = True
        self.assertIn("Close Geometry Dash first", self.part.restore_spare()["message"])
        self.running = False
        st = self.part.restore_spare()
        self.assertIn("Restored Geometry Dash's own spare copy", st["message"])
        self.assertEqual(svb_save.decode((self.gd / "CCGameManager.dat").read_bytes()), spare)
        self.assertEqual((self.gd / "CCLocalLevels.dat").read_bytes(), b"my own levels", "your own levels stay")
        self.assertEqual([b["reason"] for b in st["backups"]], ["before-restore"])
        (self.gd / "CCGameManager2.dat").write_bytes(b"junk")
        self.assertIn("Nothing was restored", self.part.restore_spare()["message"], "a spare that doesn't read is never put back")

    def test_a_new_pc_is_offered_its_newest_online_copy(self) -> None:
        self.assertIsNone(self.part.state()["offer"], "no copies online: nothing offered")
        online_zip = io.BytesIO()
        with zipfile.ZipFile(online_zip, "w") as z:
            z.writestr("CCGameManager.dat", svb_save.encode(save_xml().replace(b"4128", b"9000")))
            z.writestr("manifest.json", json.dumps({"reason": "online"}))
        self.part.online = {"allowed": True, "reason": "", "backups": [{"id": "old-1", "at": 10, "size": 5}, {"id": "new-2", "at": 20, "size": 6}]}
        self.assertEqual(self.part.state()["offer"]["id"], "new-2", "the newest one")
        got = []
        with patch.object(self.part, "_call", side_effect=lambda method, url, *a: got.append(url) or online_zip.getvalue()):
            st = self.part.online_bring_back()
        self.assertTrue(got[0].endswith("/new-2"))
        self.assertIn("Restored", st["message"])
        self.assertIn("Log in to your Geometry Dash account again", st["message"])
        self.assertEqual(svb_save.levels(svb_save.decode((self.gd / "CCGameManager.dat").read_bytes()))["10565740"]["attempts"], 9000)
        self.assertIn("before-restore", [b["reason"] for b in st["backups"]], "what was here is backed up first")
        self.assertIsNone(st["offer"], "offered once: done")

    def test_the_offer_can_be_turned_down(self) -> None:
        self.part.online = {"allowed": True, "reason": "", "backups": [{"id": "x", "at": 1, "size": 1}]}
        self.assertIsNotNone(self.part.state()["offer"])
        self.assertIsNone(self.part.offer_dismiss()["offer"])
        self.assertIs(self.app.cfg["svb_offer_done"], True)

    def test_copies_to_your_google_drive(self) -> None:
        g = FakeGoogle()
        with patch.object(svb_drive.urllib.request, "urlopen", side_effect=g.urlopen), \
                patch.object(svb_drive, "client_settings", return_value=("client-1", "secret-1")):
            self.assertFalse(self.part.state()["drive"]["connected"])
            self.app._set_secret("svb_drive_refresh_enc", "refresh-1")
            with self.app.cfg_lock:
                self.app.cfg["svb_drive"] = True
            self.part.backup_now()
            uploaded = [f for f in g.files.values() if not f.get("folder")]
            self.assertEqual(len(uploaded), 1)
            with zipfile.ZipFile(io.BytesIO(uploaded[0]["data"])) as z:
                self.assertNotIn(b"hunter2", svb_save.decode(z.read("CCGameManager.dat")), "without the Geometry Dash login")
            st = self.part.state()
            self.assertEqual((st["drive"]["connected"], len(st["drive"]["copies"])), (True, 1))
            self.part._backup("before-merge")
            self.assertEqual(len([f for f in g.files.values() if not f.get("folder")]), 1, "a copy before a fill-in stays here")
            st = self.part.drive_get(st["drive"]["copies"][0]["id"])
            self.assertIn("Downloaded from Google Drive", st["message"])
            self.assertIn("drive", [b["reason"] for b in st["backups"]])
            st = self.part.restore(next(b["name"] for b in st["backups"] if b["reason"] == "drive"))
            self.assertIn("Log in to your Geometry Dash account again", st["message"])
            with patch.object(svb_backup.threading, "Thread", side_effect=lambda target, args=(), **k: type("T", (), {"start": lambda s: target(*args)})()):
                st = self.part.drive_disconnect()
            self.assertFalse(st["drive"]["connected"])
            self.assertIn(("POST", svb_drive.REVOKE_URL), g.calls, "GD Quiet's permission taken back")
            self.assertIs(self.app.cfg["svb_drive"], False)
            g.calls.clear()   # With the Tracker connected, Google may sign that out with it: only forgotten here.
            self.app._set_secret("google_refresh_enc", "the-tracker's")
            self.app._set_secret("svb_drive_refresh_enc", "refresh-1")
            self.assertFalse(self.part.drive_disconnect()["drive"]["connected"])
            self.assertNotIn(("POST", svb_drive.REVOKE_URL), g.calls)

    def test_a_damaged_backup_isnt_restored(self) -> None:
        name = self.part.backup_now()["backups"][0]["name"]
        path = svb_backup.backup_dir() / name
        with zipfile.ZipFile(path) as z:
            members = {n: z.read(n) for n in z.namelist()}
        members["CCLocalLevels.dat"] = b"tampered"
        with zipfile.ZipFile(path, "w") as z:
            for n, b in members.items():
                z.writestr(n, b)
        self.assertIn("damaged", self.part.restore(name)["message"])
        self.assertEqual((self.gd / "CCLocalLevels.dat").read_bytes(), b"my own levels")

    def test_backs_up_by_itself_after_the_game_closes(self) -> None:
        clock = [1000.0]
        with patch.object(svb_backup.time, "monotonic", side_effect=lambda: clock[0]):
            self.running = True
            self.part.tick()                     # open: nothing
            self.assertEqual(self.part.backups(), [])
            self.running = False
            clock[0] += 6
            self.part.tick()                     # just closed: waits for the game to finish saving
            self.assertEqual(self.part.backups(), [], "not straight away, even when GD Quiet started with the game open")
            clock[0] += 9
            self.part.tick()
            self.assertEqual([b["reason"] for b in self.part.backups()], ["auto"])
            self.running, clock[0] = True, clock[0] + 6
            self.part.tick()
            self.running, clock[0] = False, clock[0] + 6
            self.part.tick()
            clock[0] += 9
            self.part.tick()
            self.assertEqual(len(self.part.backups()), 1, "the save didn't change: no new backup")

    def test_a_change_to_only_your_own_levels_is_backed_up(self) -> None:
        self.part.backup_now()
        (self.gd / "CCLocalLevels.dat").write_bytes(b"an evening in the editor")
        self.part._backup("auto", only_if_changed=True)
        self.assertEqual([b["reason"] for b in self.part.backups()], ["auto", "manual"])
        self.part._backup("auto", only_if_changed=True)
        self.assertEqual(len(self.part.backups()), 2, "nothing changed since: no new one")

    def test_filling_in_what_the_game_forgot(self) -> None:
        with self.app.cfg_lock:
            self.app.cfg["level_profiles"] = {
                # The game's own numbers (gd_*) count; GD Quiet's screen counts (best_percent, attempts) never do.
                "id:10565740": {"name": "Bloodbath", "level_id": "10565740", "best_percent": 88, "attempts": 9999, "gd_best": 61.2, "gd_attempts": 4300},
                "id:14": {"name": "Clubstep", "level_id": "14", "best_percent": 100, "gd_best": 100},   # beaten: never written as beaten
                "id:26681070": {"name": "Sonic Wave", "level_id": "26681070", "best_percent": 90},       # only a screen guess: nothing
            }
        st = self.part.merge_preview()
        self.assertEqual([(c["name"], c["key"], c["old"], c["new"]) for c in st["preview"]],
                         [("Bloodbath", "attempts", 4128, 4300), ("Bloodbath", "best", 43, 61), ("Clubstep", "best", 0, 99)])
        self.running = True
        self.assertIn("Close Geometry Dash first", self.part.merge_apply(["10565740:best"])["message"])
        self.running = False
        st = self.part.merge_apply(["10565740:best"])
        self.assertIn("Filled in 1 number", st["message"])
        now = svb_save.levels(svb_save.decode((self.gd / "CCGameManager.dat").read_bytes()))
        self.assertEqual((now["10565740"]["best"], now["10565740"]["attempts"]), (61, 4128), "only what was ticked")
        self.assertEqual([b["reason"] for b in st["backups"]], ["before-merge"])
        self.assertEqual([c["key"] for c in st["preview"] if c["name"] == "Bloodbath"], ["attempts"], "the rest still offered")

    def test_an_online_copy_without_the_login(self) -> None:
        sent = []

        def urlopen(req, timeout=60):
            sent.append((req.get_method(), req.full_url, req.data))
            body = {"allowed": True, "backups": [{"id": "x", "at": 1, "size": 9}]} if req.get_method() == "GET" else {"ok": True}
            return type("R", (), {"__enter__": lambda s: s, "__exit__": lambda s, *a: False, "read": lambda s: json.dumps(body).encode()})()

        with self.app.cfg_lock:
            self.app.cfg["svb_online"] = True
        with patch.object(svb_backup.urllib.request, "urlopen", side_effect=urlopen), \
                patch.object(svb_backup.online_api, "allowed", return_value=True), \
                patch.object(self.app.auth, "user_id", return_value="uuid-1"), patch.object(self.app.auth, "access_token", return_value="tok"):
            self.part.backup_now()
        put = [s for s in sent if s[0] == "PUT"]
        self.assertEqual(len(put), 1)
        with zipfile.ZipFile(io.BytesIO(put[0][2])) as z:
            online = svb_save.decode(z.read("CCGameManager.dat"))
        self.assertNotIn(b"hunter2", online)
        local = svb_backup.read_zip(svb_backup.backup_dir() / self.part.backups()[0]["name"])[0]
        self.assertIn(b"hunter2", svb_save.decode(local["CCGameManager.dat"]), "the copy on this PC is the whole save")
        self.assertTrue(self.part.online["allowed"])

    def test_online_copies_arent_pushed_out(self) -> None:
        sent = []
        online = {"allowed": True, "backups": [{"id": "x", "at": 1, "size": 9, "progress": 999999}]}

        def urlopen(req, timeout=60):
            sent.append((req.get_method(), req.headers.get("X-save-progress")))
            body = online if req.get_method() == "GET" else {"ok": True}
            return type("R", (), {"__enter__": lambda s: s, "__exit__": lambda s, *a: False, "read": lambda s: json.dumps(body).encode()})()

        with self.app.cfg_lock:
            self.app.cfg["svb_online"] = True
        with patch.object(svb_backup.urllib.request, "urlopen", side_effect=urlopen), \
                patch.object(svb_backup.online_api, "allowed", return_value=True), \
                patch.object(self.app.auth, "user_id", return_value="uuid-1"), patch.object(self.app.auth, "access_token", return_value="tok"):
            self.part._backup("before-merge")
            self.assertEqual(sent, [], "the copy made before a fill-in stays on this PC")
            self.part._backup("auto")
            self.assertNotIn("PUT", [m for m, _p in sent], "less progress than the online copies: not sent by itself")
            self.assertIn("less progress", self.part.message)
            self.part._backup("manual")
            self.assertIn(("PUT", str(4128 + 600 + 2210 + 9 + 50)), sent, "by hand it's sent, with its progress")


class FolderTests(AddonCase):
    """Where the backups are kept: the folder the player picks, or GD Quiet's own."""

    def setUp(self) -> None:
        super().setUp()
        self.usb = Path(tempfile.mkdtemp())   # (a drive of the player's, with their own things on it)
        (self.usb / "homework.zip").write_bytes(b"mine")
        self.there = self.usb / svb_drive.FOLDER
        self.own = svb_backup.backup_dir()

    def pick(self, folder: Path | str) -> dict:
        with patch.object(self.app, "_file_dialog", return_value=str(folder)) as asked:
            st = self.part.pick_folder()
        self.assertEqual(asked.call_args.kwargs["file_types"], ())
        self.said(st["folder_message"])
        return st

    def said(self, text: str) -> None:
        """Whatever it says is in Spanish and Portuguese too."""
        import re

        for code in ("es", "pt"):
            own = json.loads((FOLDER / "ui" / "i18n" / f"{code}.json").read_text(encoding="utf-8"))
            self.assertTrue(not text or any(re.fullmatch(re.sub(r"\\\{\d\\\}", ".+", re.escape(k)), text) for k in own), f"{code}: {text}")

    @staticmethod
    def zips(folder: Path) -> list[str]:
        return sorted(p.name for p in folder.glob("*")) if folder.is_dir() else []

    def test_picking_a_folder_moves_them_and_new_ones_go_there(self) -> None:
        self.part.backup_now()
        before = self.part.backup_now()["backups"]
        self.assertEqual(self.part.state()["folder"], "", "GD Quiet's own, until one is picked")
        st = self.pick(self.usb)
        self.assertEqual((st["folder"], st["folder_missing"]), (str(self.there), False))
        self.assertEqual(st["folder_message"], "Moved 2 backups there. New ones go there too.")
        self.assertEqual(st["backups"], before, "the same ones, in the same order")
        self.assertEqual(self.zips(self.there), sorted(b["name"] for b in before))
        self.assertEqual(self.zips(self.own), [])
        self.assertEqual(self.app.cfg["svb_folder"], str(self.there))
        # A new one goes there, and any of them is put back from there.
        self.part.backup_now()
        self.assertEqual((len(self.zips(self.there)), self.zips(self.own)), (3, []))
        (self.gd / "CCLocalLevels.dat").write_bytes(b"oops, broken")
        self.assertEqual(self.part.restore(before[0]["name"])["message"], "Restored.")
        self.assertEqual((self.gd / "CCLocalLevels.dat").read_bytes(), b"my own levels")
        with patch.object(svb_backup.os, "startfile") as opened:
            self.part.open_folder()
        opened.assert_called_once_with(str(self.there))

    def test_cancelling_changes_nothing(self) -> None:
        self.part.backup_now()
        st = self.pick("")
        self.assertEqual((st["folder"], st["folder_message"], len(self.zips(self.own))), ("", "", 1))
        self.assertEqual(sorted(p.name for p in self.usb.iterdir()), ["homework.zip"])

    def test_nothing_else_in_the_folder_is_ever_touched(self) -> None:
        self.there.mkdir()
        others = {"my notes.txt": b"a", "backup.zip": b"b", "2026-01-01_120000123_auto.zip.bak": b"c", "2026-01-01 save.zip": b"d"}
        for name, data in others.items():
            (self.there / name).write_bytes(data)
        self.part.backup_now()
        self.assertEqual(len(self.pick(self.usb)["backups"]), 1, "only GD Quiet's own backups are in the list")
        for _ in range(svb_backup.KEEP + 3):
            self.part._backup("manual")
        self.assertEqual(len(self.part.backups()), svb_backup.KEEP)
        self.assertEqual({n: (self.there / n).read_bytes() for n in others}, others)
        self.assertEqual((self.usb / "homework.zip").read_bytes(), b"mine")
        # Back to GD Quiet's own folder: the one it made stays, with what isn't its.
        self.assertEqual(self.part.own_folder()["folder"], "")
        self.assertEqual(self.zips(self.there), sorted(others))
        self.assertEqual(len(self.zips(self.own)), svb_backup.KEEP)

    def test_back_to_its_own_folder(self) -> None:
        self.part.backup_now()
        self.pick(self.usb)
        st = self.part.own_folder()
        self.said(st["folder_message"])
        self.assertEqual((st["folder"], st["folder_message"]), ("", "Moved 1 backup there. New ones go there too."))
        self.assertEqual((len(self.zips(self.own)), self.there.exists()), (1, False), "the folder it made is gone again, empty")
        st = self.part.own_folder()
        self.assertEqual((st["folder_message"], len(st["backups"])), ("They're kept there already.", 1))

    def test_a_drive_thats_unplugged(self) -> None:
        self.part.backup_now()
        self.pick(self.usb)
        away = self.usb.with_name(self.usb.name + "-away")
        self.usb.rename(away)
        st = self.part.state()
        self.assertEqual((st["folder"], st["folder_missing"], st["backups"]), (str(self.there), True, []))
        self.assertEqual(self.part.backup_now()["message"], "Backed up.")
        self.assertEqual(len(self.zips(self.own)), 1, "in GD Quiet's own folder meanwhile")
        self.assertFalse(self.usb.exists(), "nothing is made where the drive was")
        away.rename(self.usb)
        self.assertEqual(len(self.part.state()["backups"]), 2, "both are in the list, wherever they are")
        self.part.backup_now()
        self.assertEqual((len(self.zips(self.there)), self.zips(self.own)), (3, []), "and the one from meanwhile moves over")

    def test_another_folder_while_that_drive_is_unplugged(self) -> None:
        self.part.backup_now()
        self.pick(self.usb)
        away = self.usb.with_name(self.usb.name + "-away")
        self.usb.rename(away)
        self.part.backup_now()
        other = Path(tempfile.mkdtemp())
        st = self.pick(other)
        self.assertIn(f"The ones in {self.there} stayed", st["folder_message"])
        self.assertEqual(len(self.zips(other / svb_drive.FOLDER)), 1, "the one made meanwhile")
        self.assertEqual(len(self.zips(away / svb_drive.FOLDER)), 1, "still there, on the drive")

    def test_a_move_that_fails_changes_nothing(self) -> None:
        self.part.backup_now()
        before = self.part.backup_now()["backups"]
        real, calls = svb_backup.shutil.copyfile, []

        def full(src, dst):   # (the drive is full: the second copy stops half way)
            calls.append(dst)
            if len(calls) == 2:
                Path(dst).write_bytes(b"half")
                raise OSError(28, "No space left on device")
            return real(src, dst)

        with patch.object(svb_backup.shutil, "copyfile", side_effect=full):
            st = self.pick(self.usb)
        self.assertEqual((st["folder"], st["folder_message"]), ("", "Nothing changed: No space left on device."))
        self.assertEqual(st["backups"], before)
        self.assertFalse(self.there.exists(), "nothing is left behind there")
        # Settings that can't be saved: the same.
        with patch.object(self.app, "_save_cfg", side_effect=OSError(13, "Permission denied")):
            self.assertIn("Nothing changed", self.pick(self.usb)["folder_message"])
        self.assertEqual((len(self.zips(self.own)), self.zips(self.there)), (2, []))

    def test_the_same_folder_by_another_way_in(self) -> None:
        import _winapi

        links = Path(tempfile.mkdtemp())
        name = self.part.backup_now()["backups"][0]["name"]
        _winapi.CreateJunction(str(self.own), str(links / svb_drive.FOLDER))   # (a link to GD Quiet's own folder)
        self.assertEqual(self.pick(links)["folder_message"], "They're kept there already.")
        self.assertEqual((self.zips(self.own), self.app.cfg["svb_folder"]), ([name], ""))
        self.pick(self.usb)
        _winapi.CreateJunction(str(self.usb), str(links / "usb"))
        self.assertEqual(self.pick(links / "usb")["folder_message"], "They're kept there already.")
        self.assertEqual((self.zips(self.there), self.app.cfg["svb_folder"]), ([name], str(self.there)), "the only copy is still there")

    def test_folders_it_cant_use(self) -> None:
        name = self.part.backup_now()["backups"][0]["name"]
        for folder in (self.gd, self.gd / "Resources"):
            self.assertIn("Geometry Dash's own folder", self.pick(folder)["folder_message"])
        with patch.object(Path, "touch", side_effect=PermissionError(13, "Permission denied")):
            self.assertEqual(self.pick(self.usb)["folder_message"], "GD Quiet can't keep them there: Permission denied. Pick another folder.")
        self.assertFalse(self.there.exists(), "a folder it can't write in isn't left behind")
        self.assertEqual((self.app.cfg["svb_folder"], self.zips(self.own)), ("", [name]))

    def test_a_folder_that_stops_taking_them(self) -> None:
        self.pick(self.usb)
        real = svb_backup.write_zip

        def full(path, files, reason):
            if path.parent == self.there:
                raise OSError(28, "No space left on device")
            return real(path, files, reason)

        with patch.object(svb_backup, "write_zip", side_effect=full):
            st = self.part.backup_now()
        self.said(st["folder_message"])
        self.assertEqual((st["message"], st["folder_message"]), ("Backed up.", "The last backup is in GD Quiet's own folder: No space left on device."))
        self.assertEqual((self.zips(self.there), len(self.zips(self.own))), ([], 1))
        st = self.part.backup_now()
        self.assertEqual((st["folder_message"], len(self.zips(self.there)), self.zips(self.own)), ("", 2, []), "there's room again: both are there")

    def test_two_different_backups_with_the_same_name(self) -> None:
        name = self.part.backup_now()["backups"][0]["name"]
        mine = (self.own / name).read_bytes()
        self.there.mkdir()
        (self.there / name).write_bytes(b"another PC's")
        self.assertEqual(len(self.pick(self.usb)["backups"]), 2)
        self.assertEqual({p.read_bytes() for p in self.there.iterdir()}, {mine, b"another PC's"}, "neither replaced the other")
        # The very same one there already (a move that was stopped): not twice.
        (self.own / name).write_bytes(b"another PC's")
        self.part.backup_now()
        self.assertEqual((len(self.zips(self.there)), self.zips(self.own)), (3, []))

    def test_a_folder_two_pcs_share_goes_down_bit_by_bit(self) -> None:
        self.there.mkdir()
        for day in range(1, 29):
            (self.there / f"2026-01-{day:02d}_120000123_auto.zip").write_bytes(b"x")
        for day in range(1, 11):
            (self.there / f"2026-02-{day:02d}_120000123_auto.zip").write_bytes(b"x")
        self.assertEqual(len(self.pick(self.usb)["backups"]), 38, "picking a folder deletes nothing")
        self.part.backup_now()
        self.assertEqual(len(self.part.backups()), 37, "one more, and the two oldest went")
        self.assertFalse((self.there / "2026-01-02_120000123_auto.zip").exists())
        self.assertTrue((self.there / "2026-01-03_120000123_auto.zip").exists())

    def test_the_list_says_when_and_why_from_the_name(self) -> None:
        import time

        self.own.mkdir(parents=True)
        self.part.backup_now()
        (self.own / "2026-03-04_050607089_auto.zip").write_bytes(b"not a zip")
        rows = self.part.backups()
        self.assertEqual([b["reason"] for b in rows], ["manual", "damaged"])
        self.assertAlmostEqual(rows[0]["at"], time.time(), delta=5)
        # One that's only in the cloud so far isn't opened: that would download it.
        stat = type("S", (), {"st_mtime_ns": 1, "st_size": 9, "st_file_attributes": 0x400000})()
        cloud = type("P", (), {"name": "2026-03-04_050607089_before-restore.zip", "stat": lambda s: stat})()
        with patch.object(svb_backup, "read_manifest", side_effect=AssertionError("opened")):
            _stamp, row = self.part._look(cloud)
        self.assertEqual((row["reason"], row["size"], time.localtime(row["at"])[:6]), ("before-restore", 9, (2026, 3, 4, 5, 6, 7)))

    def test_only_the_folder_picker_changes_it_and_a_reset_keeps_it(self) -> None:
        import backup

        self.part.backup_now()
        self.pick(self.usb)
        self.app._set_secret("svb_drive_refresh_enc", "refresh-1")
        self.web_ui.WebApi(self.app).set_setting("svb_folder", str(self.gd))
        self.assertEqual(self.app.cfg["svb_folder"], str(self.there))
        self.assertIn("svb_folder", backup.THIS_PC_KEYS, "another PC's settings don't bring a folder that isn't there")
        with self.app.cfg_lock:
            self.app.cfg["svb_auto"] = False
        self.app.reset_defaults()
        self.assertEqual((self.app.cfg["svb_folder"], self.app.cfg["svb_auto"]), (str(self.there), True))
        self.assertEqual(self.app._secret("svb_drive_refresh_enc"), "refresh-1", "the accounts are kept, as it says")
        self.assertEqual(len(self.part.backups()), 1, "and the backups are still in the list")


class FakeGoogle:
    """Google's token and Drive APIs, as far as svb_drive uses them."""

    def __init__(self) -> None:
        self.files: dict[str, dict] = {}
        self.calls: list[tuple[str, str]] = []
        self.next = 1
        self.uploads: dict[str, dict] = {}

    def urlopen(self, req, timeout=None):
        import urllib.parse as up
        url, method = req.full_url, req.get_method()
        self.calls.append((method, url))
        body = req.data or b""
        headers: dict = {}
        if url == svb_drive.TOKEN_URL:
            fields = dict(up.parse_qsl(body.decode()))
            if fields.get("grant_type") == "authorization_code":
                out = {"refresh_token": "refresh-1", "access_token": "a", "expires_in": 3600, "scope": svb_drive.SCOPE}
            else:
                out = {"access_token": "access-" + fields.get("refresh_token", ""), "expires_in": 3600}
        elif url == svb_drive.REVOKE_URL:
            out = {}
        elif url.startswith(svb_drive.UPLOAD + "?uploadType=resumable"):
            meta = json.loads(body)
            sid = f"s{self.next}"
            self.next += 1
            self.uploads[sid] = meta
            headers["Location"] = f"https://www.googleapis.com/upload/drive/v3/files?upload_id={sid}"
            out = {}
        elif "upload_id=" in url and method == "PUT":
            sid = url.split("upload_id=")[1]
            fid = f"f{self.next}"
            self.next += 1
            self.files[fid] = {"name": self.uploads[sid]["name"], "parents": self.uploads[sid]["parents"], "data": body,
                               "created": f"2026-12-24T{10 + self.next // 60:02d}:{self.next % 60:02d}:00.000Z"}
            out = {"id": fid}
        elif url.startswith(svb_drive.FILES + "?") and method == "GET":
            q = dict(up.parse_qsl(url.split("?", 1)[1]))["q"]
            if "mimeType=" in q:
                found = [{"id": k} for k, f in self.files.items() if f.get("folder")]
            else:
                kids = [(k, f) for k, f in self.files.items() if not f.get("folder")]
                kids.sort(key=lambda kf: kf[1]["created"], reverse=True)
                found = [{"id": k, "name": f["name"], "size": str(len(f["data"])), "createdTime": f["created"]} for k, f in kids]
            out = {"files": found}
        elif url == svb_drive.FILES and method == "POST":
            fid = f"folder{self.next}"
            self.next += 1
            self.files[fid] = {"folder": True, "name": json.loads(body)["name"]}
            out = {"id": fid}
        elif url.startswith(svb_drive.FILES + "/") and method == "DELETE":
            self.files.pop(url.rsplit("/", 1)[1], None)
            out = {}
        elif url.endswith("?alt=media"):
            data = self.files[url.split("/files/")[1].split("?")[0]]["data"]
            return type("R", (), {"__enter__": lambda s: s, "__exit__": lambda s, *a: False, "read": lambda s: data, "headers": {}})()
        else:
            raise AssertionError(f"unexpected {method} {url}")
        raw = json.dumps(out).encode()
        return type("R", (), {"__enter__": lambda s: s, "__exit__": lambda s, *a: False, "read": lambda s: raw, "headers": headers})()


class DriveTests(unittest.TestCase):
    def setUp(self) -> None:
        self.g = FakeGoogle()
        for p in (patch.object(svb_drive.urllib.request, "urlopen", side_effect=self.g.urlopen),
                  patch.object(svb_drive, "client_settings", return_value=("client-1", "secret-1"))):
            p.start()
            self.addCleanup(p.stop)

    def test_signing_in_asks_for_the_files_gd_quiet_makes_only(self) -> None:
        import http.client
        import threading
        import urllib.parse as up

        seen = {}

        def browser(url: str) -> None:
            q = dict(up.parse_qsl(up.urlparse(url).query))
            seen.update(q)
            port = up.urlparse(q["redirect_uri"]).port

            def answer() -> None:
                c = http.client.HTTPConnection("127.0.0.1", port, timeout=5)
                c.request("GET", "/?" + up.urlencode({"state": q["state"], "code": "code-1", "scope": svb_drive.SCOPE}))
                c.getresponse().read()

            threading.Thread(target=answer, daemon=True).start()

        self.assertEqual(svb_drive.sign_in(browser, threading.Event()), "refresh-1")
        self.assertEqual(seen["scope"], "https://www.googleapis.com/auth/drive.file", "nothing else in the Drive")
        self.assertEqual((seen["code_challenge_method"], seen["access_type"]), ("S256", "offline"))
        self.assertTrue(seen["redirect_uri"].startswith("http://127.0.0.1:"))

    def test_copy_times_are_google_s_utc_times_summer_and_winter(self) -> None:
        import calendar

        self.g.files["folder9"] = {"folder": True, "name": svb_drive.FOLDER}
        self.g.files["s1"] = {"name": "summer.zip", "parents": ["folder9"], "data": b"PK", "created": "2026-07-01T12:00:00.000Z"}
        self.g.files["w1"] = {"name": "winter.zip", "parents": ["folder9"], "data": b"PK", "created": "2026-01-15T12:00:00.000Z"}
        at = {c["name"]: c["at"] for c in svb_drive.Drive("refresh-1").copies()}
        self.assertEqual(at["summer.zip"], calendar.timegm((2026, 7, 1, 12, 0, 0)))
        self.assertEqual(at["winter.zip"], calendar.timegm((2026, 1, 15, 12, 0, 0)))

    def test_a_no_from_google_says_what_it_was(self) -> None:
        import io
        import urllib.error

        def refused(code: int, reason: str):
            body = json.dumps({"error": {"code": code, "errors": [{"reason": reason}]}}).encode()
            return urllib.error.HTTPError("https://www.googleapis.com/x", code, "no", {}, io.BytesIO(body))

        cases = [(403, "storageQuotaExceeded", "full"), (403, "userRateLimitExceeded", "busy"), (429, "", "busy"),
                 (403, "insufficientPermissions", "connect it again")]
        for code, reason, says in cases:
            with self.subTest(reason=reason or code):
                d = svb_drive.Drive("refresh-1")
                d._token, d._token_until = "a", float("inf")
                with patch.object(svb_drive.urllib.request, "urlopen", side_effect=refused(code, reason)):
                    with self.assertRaises(svb_drive.DriveError) as ctx:
                        d.call("GET", svb_drive.FILES)
                self.assertIn(says, str(ctx.exception))

    def test_the_folder_uploads_and_only_the_newest_ten(self) -> None:
        d = svb_drive.Drive("refresh-1")
        for i in range(svb_drive.KEEP + 2):
            d.upload(f"copy {i}.zip", b"PK" + bytes([i]))
        folders = [f for f in self.g.files.values() if f.get("folder")]
        self.assertEqual([f["name"] for f in folders], ["GD Quiet save backups"], "one folder, made once")
        copies = d.copies()
        self.assertEqual(len(copies), svb_drive.KEEP)
        self.assertEqual(copies[0]["name"], f"copy {svb_drive.KEEP + 1}.zip", "newest first")
        self.assertEqual(d.download(copies[0]["id"]), b"PK" + bytes([svb_drive.KEEP + 1]))
        self.assertTrue(all(f["parents"] == [d.folder()] for f in self.g.files.values() if not f.get("folder")))


if __name__ == "__main__":
    unittest.main()
