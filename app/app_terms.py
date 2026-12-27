"""GD Quiet's additional terms: plugtopower.com/gdquiet/terms.

The Setup's own terms (installer/TERMS.txt) say that what's on that page is part of them. So something
new in the terms is a few lines in the website's gdquiet/terms.txt, and never a new Setup (Windows
doesn't know a changed one yet, and Microsoft has to check it again). The page and the app read that file.

- It's looked at every half hour, with the news (app_community.py). Nothing about the player is sent.
- What this player hasn't agreed to yet is a note at the top of GD Quiet: Read them, then I agree.
  Which ones and when is kept in the settings (terms_agreed), for this PC only. Nothing stops working
  meanwhile: muting never waits for an answer.
- One is asked about again when its date or its title changes, not when a typo in its text is fixed.

Methods of GDQuietWebApp (web_ui.py), kept in their own file by feature."""

from __future__ import annotations

import datetime
import re
import time
import urllib.request
from typing import Any

import online_api
from app_helpers import AppPart
from diagnostics import log
from updater import APP_VERSION

TERMS_PAGE = "https://plugtopower.com/gdquiet/terms"
TERMS_FILE = TERMS_PAGE + ".txt"
MAX_BYTES = 256 * 1024
MAX_TERMS = 100
_HEAD = re.compile(r"---\s*(20\d{2}-\d{2}-\d{2})\s*\|\s*(\S.*)")


def parse_terms(text: str) -> list[dict[str, Any]]:
    """What terms.txt holds, in its order. Each one starts with a line like "--- 2027-01-05 | A title".
    Under it, an empty line ends a paragraph and "- " starts a line of a list. Lines that start with #
    are notes for whoever edits the file. One without a real date, a title or any text is left out.
    (The page on the website reads it the same way: a change here is a change there too.)"""
    found: list[dict[str, Any]] = []
    now: dict[str, Any] | None = None
    new_part = True
    for raw in text.lstrip("\ufeff").splitlines():
        line = raw.strip()
        if line.startswith("#"):
            continue
        if line.startswith("---"):
            now, new_part, head = None, True, _HEAD.fullmatch(line)
            if head and _is_date(head[1]):
                title = head[2].strip()[:160]
                now = {"id": f"{head[1]} {title}", "date": head[1], "title": title, "text": []}
                found.append(now)
        elif now is not None:
            if not line:
                new_part = True
            elif new_part or line.startswith("- "):
                now["text"].append(line)
                new_part = False
            else:
                now["text"][-1] += " " + line
    seen: set[str] = set()
    return [t for t in found if t["text"] and not (t["id"] in seen or seen.add(t["id"]))][:MAX_TERMS]   # type: ignore[func-returns-value]


def _is_date(value: str) -> bool:
    try:
        datetime.date.fromisoformat(value)
        return True
    except ValueError:
        return False


class TermsMixin(AppPart):
    _terms: list[dict[str, Any]] = []   # what the website has now (none until the first look)

    def _check_terms(self) -> None:
        if not online_api.allowed():
            return
        req = urllib.request.Request(TERMS_FILE, headers={"Accept": "text/plain", "User-Agent": f"GDQuiet/{APP_VERSION}"})
        with urllib.request.urlopen(req, timeout=15) as resp:
            self._terms = parse_terms(resp.read(MAX_BYTES).decode("utf-8", errors="replace"))

    def _terms_to_agree(self) -> list[dict[str, Any]]:
        agreed = self.cfg.get("terms_agreed")
        return [t for t in self._terms if not isinstance(agreed, dict) or t["id"] not in agreed]

    def get_terms(self) -> dict[str, Any]:
        """The additional terms this player hasn't agreed to yet, for the page's dialog."""
        with self.cfg_lock:
            return {"page": TERMS_PAGE, "terms": self._terms_to_agree()}

    def accept_terms(self, ids: Any = None) -> dict[str, Any]:
        """The player read them and agreed. Only the ones the page showed (`ids`): one that was added
        while they were reading is asked about on its own."""
        with self.cfg_lock:
            new = [t["id"] for t in self._terms_to_agree() if isinstance(ids, list) and t["id"] in ids]
            if new:
                before = self.cfg.get("terms_agreed")
                self.cfg["terms_agreed"] = {**(before if isinstance(before, dict) else {}), **dict.fromkeys(new, int(time.time()))}
        if new:
            self._save_cfg()
            log().info("Additional terms agreed to: %s", ", ".join(new))
        return self.get_state()
