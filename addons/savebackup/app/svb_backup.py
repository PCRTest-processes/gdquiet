"""The Save backup add-on: copies of Geometry Dash's save files, and the numbers it forgot.

- Backups: CCGameManager.dat (your progress) and CCLocalLevels.dat (your own levels), as a zip in
  GD Quiet's settings folder (save_backups), each checked after it's written. Made by themselves
  when Geometry Dash closes and its save changed (Back up by itself), or with Back up now. The
  newest KEEP are kept.
- Where they're kept can be changed: they go in a "GD Quiet save backups" folder in the one picked,
  and the ones there are move along. While that folder isn't there (its drive unplugged, say), new
  ones are kept in GD Quiet's own, and move over once it's back.
- Geometry Dash's own spare copy (CCGameManager2.dat, which the game keeps itself) can be put back
  the same way: right after a crash it can be the newest copy there is.
- Restore: puts a backup back. Only with Geometry Dash closed, and the files there now are backed up
  first, so a restore can be undone too.
- Fill in what Geometry Dash forgot: sometimes the game closes without saving, but GD Quiet read the
  game's own numbers while you played (best %, attempts and practice best, from game memory). The
  page shows each level where those are higher than the save, and you tick what to fill in. GD
  Quiet's own counts from reading the screen are never used: they're guesses (a practice run from
  0% looks like a normal one). Only best % and attempts, only ever up,
  never a level marked beaten, only levels already in the file; checked before anything is written
  (svb_save.py), with Geometry Dash closed and a backup first.
- Online copies (boosting the GD Quiet Discord): with Keep a copy online on, backups made after
  playing (and by hand) also go to GD Quiet's helper, without the Geometry Dash login in it; the newest
  few are kept there. Only your Discord sign-in can see them. A save with less progress than the
  online copies (a new PC's empty save, say) isn't sent by itself, so it can't push them out.
  On a PC with no backups yet (a new one), the page offers to put your newest online copy back.
- Google Drive (free for everyone): with your Google Drive connected and Copy to my Google Drive on,
  each backup also goes to your own Drive, in a "GD Quiet save backups" folder (the newest 10),
  without the Geometry Dash login. GD Quiet can only see the files it puts there (svb_drive.py).

Nothing here runs while Geometry Dash is open, except noticing that it is."""

from __future__ import annotations

import hashlib
import io
import json
import os
import re
import secrets
import shutil
import threading
import time
import urllib.error
import urllib.request
import zipfile
from pathlib import Path
from typing import Any, Callable

import online_api
from addon_kit import Worker, cfg
from diagnostics import log

import svb_drive
import svb_save

FILES = ("CCGameManager.dat", "CCLocalLevels.dat")
SPARE = "CCGameManager2.dat"   # (Geometry Dash's own spare copy of your progress)
KEEP = 25
KEEP_CLEAN = 3
MAX_FILE = 300 * 1024 * 1024
CHECK_GAME_S = 5.0
AFTER_CLOSE_S = 8.0          # Geometry Dash finishes writing its save as it closes
ONLINE_URL = f"{online_api.API_BASE}/v1/saves"
UA = "GDQuiet-SaveBackup"
GAME = "geometrydash.exe"
NOT_HERE = 0x400000 | 0x40000 | 0x1000   # Windows' marks on a cloud folder's file that isn't on this PC yet
# A backup's file: when it was made (to the millisecond) and why. Nothing else in a folder is touched.
NAME = re.compile(r"(\d{4}-\d\d-\d\d_\d{6})(\d{3})(?:-\d+)?_([a-z-]+)\.zip")


def save_dir() -> Path:
    base = os.environ.get("LOCALAPPDATA") or str(Path.home() / "AppData" / "Local")
    return Path(base) / "GeometryDash"


def backup_dir() -> Path:
    """GD Quiet's own folder for them (the player can pick another: SaveBackup.folder)."""
    from config import app_data_dir

    return app_data_dir() / "save_backups"


def kept_dir() -> Path:
    """Saves from before a clean-up (the newest KEEP_CLEAN), apart from the backups."""
    return backup_dir() / "before-clean"


def svb_size(n: int) -> str:
    return f"{n / 1048576:.1f} MB" if n >= 1048576 else f"{max(1, round(n / 1024))} KB"


def sha256(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def game_running() -> bool:
    import psutil

    for p in psutil.process_iter(["name"]):
        try:
            if str(p.info.get("name") or "").lower() == GAME:
                return True
        except Exception:
            continue
    return False


def read_files() -> dict[str, bytes]:
    out = {}
    for name in FILES:
        path = save_dir() / name
        try:
            if path.is_file() and 0 < path.stat().st_size <= MAX_FILE:
                out[name] = path.read_bytes()
        except OSError:
            continue
    return out


def write_zip(path: Path, files: dict[str, bytes], reason: str) -> dict[str, Any]:
    """A backup zip, written aside, read back and checked, then put in place."""
    manifest = {"at": time.time(), "reason": reason, "files": {n: {"size": len(b), "sha256": sha256(b)} for n, b in files.items()}}
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".tmp")
    try:
        with zipfile.ZipFile(tmp, "w", zipfile.ZIP_STORED) as z:   # (the files are compressed already)
            for name, data in files.items():
                z.writestr(name, data)
            z.writestr("manifest.json", json.dumps(manifest))
        if read_zip(tmp)[1] != manifest:
            raise OSError("the backup didn't read back right")
        tmp.replace(path)
    finally:
        tmp.unlink(missing_ok=True)   # (half of one, on a full drive)
    return manifest


def read_manifest(path: Path) -> dict[str, Any]:
    with zipfile.ZipFile(path) as z:
        return json.loads(z.read("manifest.json").decode("utf-8"))


def read_zip(path: Path) -> tuple[dict[str, bytes], dict[str, Any]]:
    """A backup's files and what it says about them; raises if they don't match."""
    with zipfile.ZipFile(path) as z:
        manifest = json.loads(z.read("manifest.json").decode("utf-8"))
        files = {n: z.read(n) for n in FILES if n in z.namelist()}
    for name, info in (manifest.get("files") or {}).items():
        if name not in files or sha256(files[name]) != info.get("sha256"):
            raise OSError(f"{name} in the backup is damaged")
    return files, manifest


def there(folder: Path | None) -> bool:
    """Is that folder there now? (A network drive that's off is only "no": Path.is_dir can raise.)"""
    return folder is not None and os.path.isdir(folder)


def names(folder: Path) -> list[str]:
    """The backups in a folder ([] if it isn't there)."""
    try:
        return [n for n in os.listdir(folder) if NAME.fullmatch(n)]
    except OSError:
        return []


def new_name(reason: str, folder: Path) -> str:
    """A backup's file name: when it was made (to the millisecond, so they sort and never clash)."""
    t = time.time()
    return free_name(folder, time.strftime("%Y-%m-%d_%H%M%S", time.localtime(t)) + f"{int(t * 1000) % 1000:03d}", reason)


def free_name(folder: Path, made: str, reason: str) -> str:
    name, n = f"{made}_{reason}.zip", 1
    while (folder / name).exists():
        name, n = f"{made}-{n}_{reason}.zip", n + 1
    return name


def same(a: Path, b: Path) -> bool:
    """Whether two files hold the same, read right through. (Not filecmp: GD Quiet's .exe hasn't got it.)"""
    with a.open("rb") as one, b.open("rb") as two:
        while True:
            part = one.read(1 << 20)
            if part != two.read(1 << 20):
                return False
            if not part:
                return True


def move(paths: list[Path], to: Path, then: Callable[[], None] = lambda: None) -> None:
    """Backups to another folder: every one copied there and checked first, then `then()` (GD Quiet
    uses the new folder), and only then the old ones go. If one can't be copied, the copies are
    taken away again: nothing has changed."""
    pairs: list[tuple[Path, Path]] = []
    made: list[Path] = []
    try:
        for path in paths:
            dest = to / path.name
            if dest.is_file() and same(path, dest):
                pairs.append((path, dest))   # (there already)
                continue
            when = NAME.fullmatch(path.name)
            if when and dest.exists():   # (another backup called that: neither replaces the other)
                dest = to / free_name(to, when[1] + when[2], when[3])
            tmp = dest.with_suffix(".tmp")
            try:
                shutil.copyfile(path, tmp)
                if not same(path, tmp):
                    raise OSError("a copy didn't read back right")
                os.replace(tmp, dest)
            finally:
                tmp.unlink(missing_ok=True)
            made.append(dest)
            pairs.append((path, dest))
        then()
    except Exception:
        for copy in made:
            copy.unlink(missing_ok=True)
        raise
    for path, dest in pairs:
        try:
            if not path.samefile(dest):
                path.unlink()
        except OSError:
            pass   # (two copies are better than none)


def without_login_zip(files: dict[str, bytes], where: str, reason: str) -> bytes:
    """A backup for somewhere else (online, Google Drive): the save without the Geometry Dash login."""
    clean = {n: (svb_save.without_login(b) if n == FILES[0] else b) for n, b in files.items()}
    buf = io.BytesIO()
    manifest = {"at": time.time(), "reason": where, "from": reason, "files": {n: {"size": len(b), "sha256": sha256(b)} for n, b in clean.items()}}
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_STORED) as z:
        for name, data in clean.items():
            z.writestr(name, data)
        z.writestr("manifest.json", json.dumps(manifest))
    return buf.getvalue()


class SaveBackup:
    PAGE_METHODS = ("state", "backup_now", "restore", "restore_spare", "merge_preview", "merge_apply", "online_refresh", "online_get",
                    "online_bring_back", "offer_dismiss", "open_folder", "pick_folder", "own_folder",
                    "drive_connect", "drive_cancel", "drive_disconnect", "drive_refresh", "drive_get", "insights",
                    "clean", "clean_undo")

    def __init__(self, app: Any) -> None:
        self.app = app
        self.message = ""
        self.folder_message = ""
        self.worker = Worker("GDQuiet-SaveBackup")
        self._lock = threading.Lock()
        self._game = False
        self._game_at = float("-inf")
        self._closed_at: float | None = None
        self._started = False
        self.online: dict[str, Any] = {"allowed": None, "reason": "", "backups": []}
        self.preview: list[dict[str, Any]] = []
        self._spare: tuple[float, dict[str, Any]] | None = None   # (its time, what it says: read again when it changes)
        self._save_info: tuple[float, dict[str, Any]] | None = None   # (the same, for the save itself: the page's stats)
        self._insights: tuple[tuple[float, ...], dict[str, Any]] | None = None   # (What's in your save, by the files' times)
        self.clean_message = ""
        self.drive: dict[str, Any] = {"copies": [], "message": ""}
        self._drive: svb_drive.Drive | None = None
        self._drive_signing: threading.Event | None = None
        self._read: dict[str, tuple[tuple[int, int], dict[str, Any]]] = {}   # (what each backup says, by name: read once)

    # ---- where they're kept ----

    def _picked(self) -> Path | None:
        """The folder the player picked for them (None: GD Quiet's own)."""
        folder = cfg(self.app, "svb_folder")["svb_folder"]
        return Path(folder) if isinstance(folder, str) and folder else None

    def folder(self) -> Path:
        """Where a new backup goes: the folder picked, or GD Quiet's own while that one isn't there
        (its drive unplugged, say): a backup somewhere is better than none."""
        picked = self._picked()
        return picked if picked is not None and there(picked) else backup_dir()

    def _found(self) -> list[Path]:
        """Every backup, the newest first: in the folder picked and in GD Quiet's own."""
        found = {name: folder / name for folder in (backup_dir(), self._picked()) if folder is not None for name in names(folder)}
        return [found[name] for name in sorted(found, reverse=True)]

    def _path(self, name: Any) -> Path | None:
        """One of the backups, by its name."""
        return next((p for p in self._found() if p.name == name), None)

    def pick_folder(self) -> dict[str, Any]:
        """The page's "Pick a folder": Windows' own folder window, then every backup moves there."""
        import webview

        picked = self._picked()
        got = self.app._file_dialog(webview.FOLDER_DIALOG, file_types=(), directory=str(picked.parent) if there(picked) else "")
        if got:
            self._keep_in(Path(got))
        return self.state()

    def own_folder(self) -> dict[str, Any]:
        """Back to GD Quiet's own folder."""
        self._keep_in(None)
        return self.state()

    def _keep_in(self, folder: Path | None) -> None:
        """Backups go in a folder of their own in `folder` from now on (None: GD Quiet's own one),
        and the ones there are move with it."""
        if folder is not None and (folder == save_dir() or save_dir() in folder.parents):
            self.folder_message = "That's Geometry Dash's own folder. Pick another one, so your backups are safe if something happens to it."
            return
        own, old = backup_dir(), self._picked()
        to = own if folder is None or folder == own else folder if folder.name == svb_drive.FOLDER else folder / svb_drive.FOLDER
        new = not there(to)
        probe = to / f"gdquiet-{secrets.token_hex(8)}.tmp"
        try:
            to.mkdir(parents=True, exist_ok=True)
            probe.touch()   # (GD Quiet can write there. And it's another folder, not the same one by another way in:)
            same = [f for f in (old, own) if f is not None and os.path.exists(f / probe.name)]
            probe.unlink()
        except OSError as exc:
            if new:
                self._gone(to)
            self.folder_message = f"GD Quiet can't keep them there: {exc.strerror or exc}. Pick another folder."
            return
        if same:
            to = same[0]
        if to == (old or own):
            self.folder_message = "They're kept there already."
            return
        left = old is not None and not there(old)   # (its drive is unplugged: the ones in it can't come along)
        self.folder_message = "Moving your backups there…"
        try:
            with self._lock:
                paths = [f / name for f in (own, old) if f is not None and f != to for name in names(f)]
                move(paths, to, lambda: self._set_folder("" if to == own else str(to)))
        except Exception as exc:
            if new:
                self._gone(to)
            self.folder_message = f"Nothing changed: {getattr(exc, 'strerror', None) or exc}."
            log().info("Save backup: couldn't move the backups: %s", exc)
            return
        if old is not None and old != to:
            self._gone(old)
        log().info("Save backup: the backups' folder was changed (%d moved)", len(paths))
        self.folder_message = (f"New backups go there now. The ones in {old} stayed: that folder isn't there right now." if left
                               else f"Moved {len(paths)} backup{'s' if len(paths) != 1 else ''} there. New ones go there too." if paths
                               else "New backups go there now.")

    def _set_folder(self, folder: str) -> None:
        with self.app.cfg_lock:
            self.app.cfg["svb_folder"] = folder
        self.app._save_cfg()

    @staticmethod
    def _gone(folder: Path) -> None:
        """The folder made for them, away again if there's nothing in it."""
        try:
            folder.rmdir()
        except OSError:
            pass

    # ---- backups ----

    def backups(self) -> list[dict[str, Any]]:
        out, read = [], {}
        for path in self._found():
            try:
                read[path.name] = self._look(path)
                out.append(read[path.name][1])
            except OSError:
                continue   # (gone meanwhile)
        self._read = read
        return out

    def _look(self, path: Path) -> tuple[tuple[int, int], dict[str, Any]]:
        """What the list says of a backup. Its name has when and why it was made; it's opened (once)
        to see that it's whole, but not one that's only in the cloud so far: that would download it."""
        st = path.stat()
        stamp = (st.st_mtime_ns, st.st_size)
        known = self._read.get(path.name)
        if known and known[0] == stamp:
            return known
        when = NAME.fullmatch(path.name)
        assert when is not None   # (_found only has those)
        info = {"name": path.name, "at": time.mktime(time.strptime(when[1], "%Y-%m-%d_%H%M%S")) + int(when[2]) / 1000,
                "reason": when[3], "size": st.st_size}
        if not st.st_file_attributes & NOT_HERE:
            try:
                read_manifest(path)
            except Exception:
                info |= {"at": 0, "reason": "damaged", "size": 0}
        return stamp, info

    def _last_hashes(self) -> dict[str, str]:
        """Each file's hash in the newest backup that reads ({} none)."""
        for path in self._found():
            try:
                return {n: str(f.get("sha256") or "") for n, f in (read_manifest(path).get("files") or {}).items()}
            except Exception:
                continue
        return {}

    def _keep(self, files: dict[str, bytes], reason: str) -> str:
        """A new backup, in the folder picked: or in GD Quiet's own if it can't be written there."""
        with self._lock:
            folder = self.folder()
            try:
                name = new_name(reason, folder)
                write_zip(folder / name, files, reason)
            except OSError as exc:
                if folder == backup_dir():
                    raise
                log().info("Save backup: couldn't write to the folder picked: %s", exc)
                self.folder_message = f"The last backup is in GD Quiet's own folder: {exc.strerror or exc}."
                name = new_name(reason, backup_dir())
                write_zip(backup_dir() / name, files, reason)
            else:
                self.folder_message = ""   # (what it said of the last one, or of the move, is past)
                self._bring_over(folder)
            self._prune()
        return name

    def _bring_over(self, folder: Path) -> None:
        """The backups kept in GD Quiet's own folder while the one picked wasn't there, moved to it."""
        if folder == backup_dir():
            return
        for name in names(backup_dir()):
            try:
                move([backup_dir() / name], folder)
            except Exception as exc:   # (it stays where it is, and in the list)
                log().info("Save backup: %s couldn't be moved to the folder picked: %s", name, exc)
                return

    def _backup(self, reason: str, only_if_changed: bool = False, must_read: bool = True) -> str:
        """A new backup ("" if there was nothing to back up, or nothing changed). With `must_read`,
        a progress file that doesn't decode isn't backed up (it isn't worth keeping as "the latest");
        before a restore it is kept anyway (must_read=False): it's what's being replaced."""
        files = read_files()
        if not files or (must_read and FILES[0] not in files):
            return ""
        if must_read:
            svb_save.decode(files[FILES[0]])
        if only_if_changed and {n: sha256(b) for n, b in files.items()} == self._last_hashes():
            return ""
        name = self._keep(files, reason)
        log().info("Save backup: %s (%s)", name, reason)
        # Online and to Google Drive: only backups of what you played (not the copies made before a
        # restore or a fill-in).
        if reason in ("auto", "manual") and cfg(self.app, "svb_online")["svb_online"]:
            self.worker.put(lambda: self._upload(files, reason))
        if reason in ("auto", "manual") and cfg(self.app, "svb_drive")["svb_drive"] and self._drive_client():
            self.worker.put(lambda: self._drive_upload(files, reason))
        return name

    def _prune(self) -> None:
        """Only the newest KEEP stay. Two go at most each time: a folder with another PC's backups in
        it too gets down to that bit by bit, not all at once."""
        for path in self._found()[KEEP:][-2:]:
            try:
                path.unlink()
            except OSError:
                pass

    def _replace(self, files: dict[str, bytes]) -> None:
        """Geometry Dash's files replaced, all or none: every one written aside and read back first,
        then all swapped in; if one swap fails, the ones already swapped are put back."""
        tmps: dict[str, Path] = {}
        try:
            for name, data in files.items():
                tmp = save_dir() / (name + ".gdquiet-tmp")
                tmp.write_bytes(data)
                if tmp.read_bytes() != data:
                    raise OSError(f"{name} didn't write right")
                tmps[name] = tmp
            if game_running():
                raise RuntimeError("Geometry Dash opened meanwhile: nothing was changed. Close it and try again.")
            before = {n: ((save_dir() / n).read_bytes() if (save_dir() / n).is_file() else None) for n in files}
            done: list[str] = []
            try:
                for name, tmp in tmps.items():
                    os.replace(tmp, save_dir() / name)
                    done.append(name)
            except Exception:
                for name in done:   # (put back what was there)
                    dest, old = save_dir() / name, before[name]
                    if old is None:
                        dest.unlink(missing_ok=True)
                    else:
                        back = dest.with_name(dest.name + ".gdquiet-back")
                        back.write_bytes(old)
                        os.replace(back, dest)
                raise
        finally:
            for tmp in tmps.values():
                tmp.unlink(missing_ok=True)
            for name in files:
                (save_dir() / (name + ".gdquiet-tmp")).unlink(missing_ok=True)

    # ---- the loop (every 2 s): back up after Geometry Dash closes ----

    def tick(self) -> None:
        now = time.monotonic()
        if now - self._game_at < CHECK_GAME_S:
            return
        self._game_at = now
        running = game_running()
        if self._game and not running:
            self._closed_at = now
        self._game = running
        if not cfg(self.app, "svb_auto")["svb_auto"]:
            return
        if running:
            # (GD Quiet started with the game already open: no backup at start, the one after it
            # closes is it, and that one waits for the game to finish writing its save.)
            self._started = True
        due = (not self._started and not running) or (self._closed_at is not None and now - self._closed_at >= AFTER_CLOSE_S)
        if due and not running:
            self._started, self._closed_at = True, None
            self.worker.put(lambda: self._safely("auto", lambda: self._backup("auto", only_if_changed=True)))

    def _safely(self, what: str, job: Any) -> Any:
        try:
            return job()
        except Exception as exc:
            self.message = f"Couldn't {'back up' if what == 'auto' else what}: {exc}"
            log().info("Save backup: %s failed: %s", what, exc)
            return None

    # ---- the page ----

    def backup_now(self) -> dict[str, Any]:
        try:
            name = self._backup("manual")
            self.message = "Backed up." if name else "There's no Geometry Dash save file on this PC yet."
        except Exception as exc:
            self.message = f"Couldn't back up: {exc}"
        return self.state()

    def restore(self, name: Any) -> dict[str, Any]:
        path = self._path(name)
        if path is None:
            self.message = "That backup wasn't found."
            return self.state()
        if game_running():
            self.message = "Close Geometry Dash first: it would save over the restored files when it closes."
            return self.state()
        try:
            files, manifest = read_zip(path)
            if FILES[0] in files:
                svb_save.decode(files[FILES[0]])
            # (The files there now are kept even if they're damaged: often the reason for restoring.)
            self._backup("before-restore", must_read=False)
            self._replace(files)
            online = manifest.get("reason") in ("online", "drive")
            self.message = "Restored." + (" Log in to your Geometry Dash account again in the game (the online copy doesn't keep your login)." if online else "")
            log().info("Save backup: restored %s", path.name)
        except Exception as exc:
            self.message = f"Nothing was restored: {exc}"
        return self.state()

    def spare(self) -> dict[str, Any]:
        """Geometry Dash's own spare copy: when it's from and how many levels it has ({} none, or damaged)."""
        path = save_dir() / SPARE
        try:
            at = path.stat().st_mtime
        except OSError:
            return {}
        if self._spare is None or self._spare[0] != at:
            try:
                info = {"at": at, "levels": len(svb_save.levels(svb_save.decode(path.read_bytes()))), "ok": True}
            except Exception:
                info = {"at": at, "levels": 0, "ok": False}
            self._spare = (at, info)
        return self._spare[1]

    def save_info(self) -> dict[str, Any]:
        """The save as it is now: when it was written, its size and how many levels it has ({} none)."""
        path = save_dir() / FILES[0]
        try:
            st = path.stat()
        except OSError:
            return {}
        if self._save_info is None or self._save_info[0] != st.st_mtime:
            try:
                levels = len(svb_save.levels(svb_save.decode(path.read_bytes())))
            except Exception:
                levels = 0
            self._save_info = (st.st_mtime, {"at": st.st_mtime, "size": st.st_size, "levels": levels})
        return self._save_info[1]

    def _insights_allowed(self) -> bool | None:
        """What's in your save: a supporter perk (boosting, given it, or the team: GD Quiet's helper says).
        None while that isn't known yet (the check still running, or it couldn't reach the helper), so
        nobody who has the perk is shown the boost note meanwhile."""
        try:
            if not self.app.auth.user_id():
                return False   # (signed out: no perks to have)
            status = self.app._discord_status()
        except Exception:
            return None
        if "perks" not in status:   # (every answer from the helper has it; {} is "not known")
            return None
        return "save_insights" in (status.get("perks") or [])

    def insights(self, fresh: bool = False) -> dict[str, Any]:
        """What takes the space in your progress and your own levels (worked out here, from the files;
        again only when they change, or asked to look again)."""
        allowed = self._insights_allowed()
        if not allowed:
            return {"allowed": allowed}
        if fresh:
            self._insights = None
        paths = [save_dir() / n for n in FILES]
        try:
            stamp = tuple(p.stat().st_mtime if p.is_file() else 0.0 for p in paths)
        except OSError:
            stamp = (0.0, 0.0)
        if self._insights is None or self._insights[0] != stamp:
            out: dict[str, Any] = {"allowed": True}
            for key, path in zip(("progress", "levels"), paths):
                try:
                    raw = path.read_bytes()
                    xml = svb_save.decode(raw)
                    out[key] = {"file": len(raw), **svb_save.breakdown(xml)}
                    if key == "progress":
                        out[key]["cleanable"] = svb_save.cleanable(xml)
                except FileNotFoundError:
                    out[key] = None
                except Exception as exc:
                    out[key] = {"error": str(exc)}
            # (A read that failed, say mid-write by the game, isn't kept: tried again next time.)
            failed = any(isinstance(v, dict) and "error" in v for v in out.values())
            self._insights = None if failed else (stamp, out)
            return self._with_undo(out)
        return self._with_undo(self._insights[1])

    def _with_undo(self, out: dict[str, Any]) -> dict[str, Any]:
        return {**out, "undo": self._kept_clean() is not None, "message": self.clean_message}

    # ---- cleaning up (with What's in your save: the same perk) ----

    def _kept_clean(self) -> Path | None:
        """The newest save from before a clean-up (kept apart from the 25 backups, so newer ones never
        push it out: it has the levels' data that was taken out)."""
        found = sorted(kept_dir().glob("*.zip"), reverse=True) if kept_dir().is_dir() else []
        return found[0] if found else None

    def clean(self, lists: Any) -> dict[str, Any]:
        """Take the levels' data out of the lists picked ("GLM_03" saved online levels, "GLM_10" daily
        and weekly): Geometry Dash downloads a level again when it's opened. Backed up first."""
        picked = {str(x) for x in lists} if isinstance(lists, list) else set()
        if self._insights_allowed() is not True:
            self.clean_message = "Cleaning up is a booster perk."
        elif not picked:
            self.clean_message = "Pick what to clean up first."
        elif game_running():
            self.clean_message = "Close Geometry Dash first: it would save over the cleaned-up file when it closes."
        else:
            try:
                raw = (save_dir() / FILES[0]).read_bytes()
                data, freed = svb_save.cleaned(raw, picked)
                if not freed["levels"]:
                    self.clean_message = "Nothing to clean up there."
                else:
                    before = self._path(self._backup("before-clean"))
                    if before is None:
                        raise svb_save.SaveError("the save couldn't be backed up first")
                    kept_dir().mkdir(parents=True, exist_ok=True)
                    shutil.copyfile(before, kept_dir() / before.name)
                    for old in sorted(kept_dir().glob("*.zip"), reverse=True)[KEEP_CLEAN:]:
                        old.unlink(missing_ok=True)
                    self._replace({FILES[0]: data})
                    self.clean_message = (f"Cleaned up {svb_size(len(raw) - len(data))} ({freed['levels']} level"
                                          f"{'s' if freed['levels'] != 1 else ''}). Geometry Dash downloads a level again when you open it.")
                    log().info("Save backup: cleaned up %d levels' data", freed["levels"])
            except Exception as exc:
                self.clean_message = f"Nothing was changed: {exc}"
        self._insights = None
        return self.insights()

    def clean_undo(self) -> dict[str, Any]:
        """The save from before the last clean-up, back."""
        path = self._kept_clean()
        if path is None:
            self.clean_message = "There's no clean-up to undo."
        elif game_running():
            self.clean_message = "Close Geometry Dash first: it would save over the files when it closes."
        else:
            try:
                files, _manifest = read_zip(path)
                svb_save.decode(files[FILES[0]])
                self._backup("before-restore", must_read=False)
                self._replace({FILES[0]: files[FILES[0]]})
                path.unlink(missing_ok=True)
                self.clean_message = "The save from before the clean-up is back."
                log().info("Save backup: undid the clean-up (%s)", path.name)
            except Exception as exc:
                self.clean_message = f"Nothing was changed: {exc}"
        self._insights = None
        return self.insights()

    def restore_spare(self) -> dict[str, Any]:
        """Geometry Dash's spare copy back as your progress (your own levels stay as they are)."""
        if game_running():
            self.message = "Close Geometry Dash first: it would save over the restored file when it closes."
            return self.state()
        try:
            data = (save_dir() / SPARE).read_bytes()
            svb_save.decode(data)   # (a spare that doesn't read is never put back)
            self._backup("before-restore", must_read=False)
            self._replace({FILES[0]: data})
            self.message = "Restored Geometry Dash's own spare copy. Your progress from before is backed up."
            log().info("Save backup: restored Geometry Dash's spare copy")
        except FileNotFoundError:
            self.message = "Geometry Dash has no spare copy on this PC."
        except Exception as exc:
            self.message = f"Nothing was restored: {exc}"
        return self.state()

    def _wanted(self) -> dict[str, dict[str, float]]:
        """The game's own numbers GD Quiet read for each level with an ID (game memory, or the save):
        never GD Quiet's counts from the screen, which are guesses."""
        with self.app.cfg_lock:
            profiles = dict(self.app.cfg.get("level_profiles") or {})
        num = lambda v: float(v) if isinstance(v, (int, float)) and not isinstance(v, bool) else 0.0   # noqa: E731
        out: dict[str, dict[str, float]] = {}
        for p in profiles.values():
            if not isinstance(p, dict) or not str(p.get("level_id") or "").isdigit():
                continue
            want = {"k19": num(p.get("gd_best")), "k18": num(p.get("gd_attempts")), "k20": num(p.get("gd_practice_best"))}
            want = {k: v for k, v in want.items() if v > 0}
            if want:
                out[str(p["level_id"])] = want
        return out

    def merge_preview(self) -> dict[str, Any]:
        """What filling in GD Quiet's numbers would change (nothing is written)."""
        try:
            raw = (save_dir() / FILES[0]).read_bytes()
            self.preview, _edits = svb_save.plan(svb_save.decode(raw), self._wanted())
            self.message = "" if self.preview else "Geometry Dash already has everything GD Quiet saw."
        except FileNotFoundError:
            self.preview, self.message = [], "There's no Geometry Dash save file on this PC yet."
        except Exception as exc:
            self.preview, self.message = [], f"Couldn't read the save file: {exc}"
        return self.state()

    def merge_apply(self, picked: Any) -> dict[str, Any]:
        only = {str(p) for p in picked} if isinstance(picked, list) else set()
        if not only:
            self.message = "Tick what to fill in first."
            return self.state()
        if game_running():
            self.message = "Close Geometry Dash first: it would save over the changes when it closes."
            return self.state()
        try:
            raw = (save_dir() / FILES[0]).read_bytes()
            data, changes = svb_save.merged(raw, self._wanted(), only)
            if not changes:
                self.message = "Nothing to fill in any more."
                return self.merge_preview()
            self._backup("before-merge")
            self._replace({FILES[0]: data})
            self.message = f"Filled in {len(changes)} number{'s' if len(changes) != 1 else ''}. The save from before is backed up."
            log().info("Save backup: filled in %d numbers", len(changes))
        except Exception as exc:
            self.message = f"Nothing was changed: {exc}"
            return self.state()
        self.merge_preview()
        self.message = f"Filled in {len(changes)} number{'s' if len(changes) != 1 else ''}. The save from before is backed up."
        return self.state()

    def open_folder(self) -> dict[str, Any]:
        try:
            folder = self.folder()
            folder.mkdir(parents=True, exist_ok=True)
            os.startfile(str(folder))   # noqa: S606  (the page's "Open the folder")
        except OSError as exc:
            self.message = f"Couldn't open the folder: {exc.strerror or exc}"
        return self.state()

    # ---- online copies (boosters) ----

    def _call(self, method: str, url: str, data: bytes | None = None, progress: int | None = None) -> bytes:
        token = self.app.auth.access_token() if self.app.auth.user_id() and online_api.allowed() else None
        if not token:
            raise RuntimeError("Sign in with Discord first (Settings › Discord account).")
        headers = {"Authorization": f"Bearer {token}", "User-Agent": UA}
        if data is not None:
            headers["Content-Type"] = "application/zip"
        if progress is not None:
            headers["X-Save-Progress"] = str(int(progress))   # (attempts in all: compared before a later upload)
        req = urllib.request.Request(url, data=data, method=method, headers=headers)
        try:
            with urllib.request.urlopen(req, timeout=60) as resp:
                return resp.read()
        except urllib.error.HTTPError as exc:
            try:
                said = json.loads(exc.read().decode("utf-8")).get("error")
            except Exception:
                said = None
            raise RuntimeError(str(said or f"GD Quiet's helper said {exc.code}")) from exc

    def _upload(self, files: dict[str, bytes], reason: str) -> None:
        try:
            progress = sum(int(r.get("attempts") or 0) for r in svb_save.levels(svb_save.decode(files[FILES[0]])).values())
            if reason != "manual":
                # A save with less progress than the online copies (a new PC's empty save) isn't sent
                # by itself: it would push out the copies that are wanted back. Back up now sends it.
                self.online_refresh()
                most = max([int(b.get("progress") or 0) for b in self.online.get("backups") or []] or [0])
                if progress < most:
                    self.message = ("Not copied online: this save has less progress than your online copies. "
                                    "Download one, or use Back up now to copy this one anyway.")
                    log().info("Save backup: not copied online (less progress than the online copies)")
                    return
            self._call("PUT", ONLINE_URL, without_login_zip(files, "online", reason), progress)
            log().info("Save backup: copied online")
            self.online_refresh()
        except Exception as exc:
            self.message = f"Couldn't keep a copy online: {exc}"
            log().info("Save backup: online copy failed: %s", exc)

    # ---- Google Drive (everyone: the player's own Drive) ----

    def _drive_client(self) -> svb_drive.Drive | None:
        refresh = self.app._secret("svb_drive_refresh_enc")
        if not refresh:
            self._drive = None
            return None
        if self._drive is None or self._drive.refresh_token != refresh:
            self._drive = svb_drive.Drive(refresh)
        return self._drive

    def drive_connect(self) -> dict[str, Any]:
        """Google's page in the browser, for the "files GD Quiet makes" permission only."""
        if self._drive_signing is not None:
            return self.state()
        cancel = threading.Event()
        self._drive_signing = cancel

        def go() -> None:
            import webbrowser

            try:
                refresh = svb_drive.sign_in(webbrowser.open, cancel)
                self.app._set_secret("svb_drive_refresh_enc", refresh)
                with self.app.cfg_lock:
                    self.app.cfg["svb_drive"] = True
                self.app._save_cfg()
                self.drive["message"] = "Google Drive is connected: each backup is copied there now."
                log().info("Save backup: Google Drive connected")
                self.drive_refresh()
            except Exception as exc:
                self.drive["message"] = str(exc)
            finally:
                self._drive_signing = None

        threading.Thread(target=go, daemon=True, name="GDQuiet-DriveConnect").start()
        return self.state()

    def drive_cancel(self) -> dict[str, Any]:
        if self._drive_signing is not None:
            self._drive_signing.set()
        return self.state()

    def drive_disconnect(self) -> dict[str, Any]:
        """Google Drive disconnected (GD Quiet's permission taken back); the copies there stay yours."""
        refresh = self.app._secret("svb_drive_refresh_enc")
        self.app._set_secret("svb_drive_refresh_enc", "")
        with self.app.cfg_lock:
            self.app.cfg["svb_drive"] = False
        self.app._save_cfg()
        self._drive, self.drive = None, {"copies": [], "message": "Google Drive disconnected. The copies already there stay in your Drive."}
        # (Google may take back everything GD Quiet was allowed at once: not while the Tracker add-on is connected.)
        if refresh and not self.app._secret("google_refresh_enc"):
            threading.Thread(target=svb_drive.revoke, args=(refresh,), daemon=True, name="GDQuiet-DriveRevoke").start()
        return self.state()

    def _drive_upload(self, files: dict[str, bytes], reason: str) -> None:
        drive = self._drive_client()
        if drive is None:
            return
        try:
            drive.upload(time.strftime("GD Quiet save %Y-%m-%d %H-%M-%S.zip"), without_login_zip(files, "drive", reason))
            log().info("Save backup: copied to Google Drive")
            self.drive_refresh()
        except Exception as exc:
            self.drive["message"] = f"Couldn't copy it to Google Drive: {exc}"
            log().info("Save backup: Google Drive copy failed: %s", exc)

    def drive_refresh(self) -> dict[str, Any]:
        drive = self._drive_client()
        if drive is not None:
            try:
                self.drive = {"copies": drive.copies()[:svb_drive.KEEP], "message": self.drive.get("message", "")}
            except Exception as exc:
                self.drive = {"copies": [], "message": str(exc)}
        return self.state()

    def drive_get(self, file_id: Any) -> dict[str, Any]:
        """A copy from Google Drive brought down into the backups here (then restored like any other)."""
        fid = str(file_id or "")
        drive = self._drive_client()
        if drive is None or not fid.replace("-", "").replace("_", "").isalnum() or len(fid) > 128:
            self.message = "That copy wasn't found."
            return self.state()
        try:
            data = drive.download(fid)
            with zipfile.ZipFile(io.BytesIO(data)) as z:
                files = {n: z.read(n) for n in FILES if n in z.namelist()}
            if FILES[0] not in files:
                raise RuntimeError("it has no save file in it")
            svb_save.decode(files[FILES[0]])
            self._keep(files, "drive")
            self.message = "Downloaded from Google Drive: it's in the backups list now. Restore it from there."
        except Exception as exc:
            self.message = f"Couldn't download it: {exc}"
        return self.state()

    def online_refresh(self) -> dict[str, Any]:
        try:
            data = json.loads(self._call("GET", ONLINE_URL).decode("utf-8"))
            self.online = {"allowed": bool(data.get("allowed")), "reason": str(data.get("reason") or ""),
                           "backups": [b for b in data.get("backups") or [] if isinstance(b, dict)][:10]}
        except Exception as exc:
            self.online = {"allowed": None, "reason": str(exc), "backups": []}
        return self.state()

    def _offer(self) -> dict[str, Any] | None:
        """A new PC (no backups here yet) and copies online: the newest one, to offer back."""
        copies = self.online.get("backups") or []
        if not copies or cfg(self.app, "svb_offer_done")["svb_offer_done"] or self._found():
            return None
        newest = max(copies, key=lambda b: float(b.get("at") or 0))
        return {"id": str(newest.get("id") or ""), "at": float(newest.get("at") or 0), "size": int(newest.get("size") or 0)}

    def online_bring_back(self) -> dict[str, Any]:
        """The newest online copy, put back as this PC's save (the save there now backed up first)."""
        offer = self._offer()
        if not offer:
            self.message = "There's no online copy to bring back."
            return self.state()
        if game_running():
            self.message = "Close Geometry Dash first: it would save over the restored files when it closes."
            return self.state()
        self.online_get(offer["id"])
        newest = next((b for b in self.backups() if b["reason"] == "online"), None)
        if newest is None:
            return self.state()
        self.restore(newest["name"])
        if self.message.startswith("Restored"):
            self._set_offer_done()
        return self.state()

    def offer_dismiss(self) -> dict[str, Any]:
        self._set_offer_done()
        return self.state()

    def _set_offer_done(self) -> None:
        with self.app.cfg_lock:
            self.app.cfg["svb_offer_done"] = True
        self.app._save_cfg()

    def online_get(self, backup_id: Any) -> dict[str, Any]:
        """An online copy brought down into the backups here (then restored like any other)."""
        bid = str(backup_id or "")
        if not bid.replace("-", "").isalnum() or len(bid) > 64:
            self.message = "That online copy wasn't found."
            return self.state()
        try:
            data = self._call("GET", f"{ONLINE_URL}/{bid}")
            with zipfile.ZipFile(io.BytesIO(data)) as z:
                files = {n: z.read(n) for n in FILES if n in z.namelist()}
            if FILES[0] not in files:
                raise RuntimeError("it has no save file in it")
            svb_save.decode(files[FILES[0]])
            self._keep(files, "online")
            self.message = "Downloaded: it's in the backups list now. Restore it from there."
        except Exception as exc:
            self.message = f"Couldn't download it: {exc}"
        return self.state()

    def state(self) -> dict[str, Any]:
        c = cfg(self.app, "svb_auto", "svb_online", "svb_drive")
        picked = self._picked()
        return {"message": self.message, "game_running": self._game,
                "folder": str(picked or ""), "folder_missing": picked is not None and not there(picked), "folder_message": self.folder_message,
                "save_found": (save_dir() / FILES[0]).is_file(), "backups": self.backups(),
                "preview": self.preview, "online": self.online, "signed_in": bool(self.app.auth.user_id()), "spare": self.spare(), "save": self.save_info(),
                "auto": bool(c["svb_auto"]), "online_on": bool(c["svb_online"]), "offer": self._offer(),
                "drive": {"connected": bool(self.app._secret("svb_drive_refresh_enc")), "signing_in": self._drive_signing is not None,
                          "available": bool(svb_drive.client_settings()[0]), **self.drive}}

    def close(self) -> None:
        self.worker.stop()


DEFAULTS: dict[str, Any] = {"svb_auto": True, "svb_online": False, "svb_offer_done": False, "svb_drive": False, "svb_drive_refresh_enc": "",
                            "svb_folder": ""}   # (where the backups go: "" is GD Quiet's own folder)
PROFILE_KEYS: tuple[str, ...] = ()
PAGE_NEVER_SETS = ("svb_folder",)   # (only through the folder picker, which checks it and moves them)
THIS_PC_KEYS = ("svb_auto", "svb_online", "svb_offer_done", "svb_drive", "svb_drive_refresh_enc", "svb_folder")
RESET_KEEPS = ("svb_folder", "svb_drive_refresh_enc")   # (else the backups there leave the list, and Google stays allowed for nothing)


def make(app: Any) -> SaveBackup:
    return SaveBackup(app)
