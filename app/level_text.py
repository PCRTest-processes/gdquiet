"""Reading GD Quiet's OCR text: the % from the progress bar, and the level's name and ID
from the pause menu's label (no Windows or screen access here, just text)."""

from __future__ import annotations

import re
from dataclasses import dataclass
from difflib import SequenceMatcher


# The lookbehind stops a match starting mid-number ("1852%" must not read as "852%").
# Up to 5 digits: "100.00%" with its point dropped by OCR reads "10000%", which the
# decimal-places logic turns back into 100 (4 digits missed the completion).
_PERCENT_RE = re.compile(r"(?<![\d.,])(\d{1,5}(?:[.,]\d{1,2})?)\s*%")
# Other Eclipse labels that can share the left side of the screen with the level name.
# A line is treated as a stat when it starts with one of these words and contains a number.
_LABEL_STAT_RE = re.compile(
    r"^(?:fps|cps|tps|attempts?|att|from|noclip|accuracy|deaths?|jumps?|clicks?|session|time|clock|"
    r"best|run|frames?|ping|speed|progress|level\s*id|id|cheat\w*|startpos|checkpoints?)\b",
    re.IGNORECASE,
)
_LABEL_STAT_WORDS = frozenset(
    {"fps", "cps", "tps", "attempt", "attempts", "from", "noclip", "accuracy", "deaths", "jumps",
     "clicks", "session", "best", "run", "frames", "progress", "checkpoints"}
)
_LABEL_ALWAYS_STAT_WORDS = frozenset({"attempt", "attempts"})
_LABEL_STATUS_WORDS = frozenset(
    {"testmode", "noclip", "cheating", "cheat", "safemode", "practice", "practicemode", "startpos", "paused",
     # Geometry Dash pause-menu text that can sit near the labels.
     "sfx", "music", "resume", "restart", "normalmode", "exit", "settings", "options", "menu", "levelcomplete"}
)
_DIGIT_LOOKALIKES = str.maketrans({"O": "0", "o": "0", "D": "0", "I": "1", "l": "1", "|": "1", "S": "5", "B": "8"})
# A run of digits (and letters OCR confuses with digits) right before a '%'.
_PERCENT_TOKEN_RE = re.compile(r"(?<![A-Za-z0-9])([0-9OoDIl|SB]{1,4}(?:\s*[.,]\s*[0-9OoDIl|SB]{1,2})?)\s*%")


def _normalize_percent_text(text: str) -> str:
    norm = text.replace("\n", " ").replace("\r", " ")
    # Windows OCR commonly reads bold outlined '%' as '0/0' or 'o/0'.
    norm = re.sub(r"[0oO°]\s*/\s*[0oO]", "%", norm)

    def fix_token(match: re.Match[str]) -> str:
        token = match.group(1)
        # Only fix letters inside a token that already has a real digit, or is a
        # lone O ("O%" is 0%); words that happen to end in '%' are left alone.
        if not any(ch.isdigit() for ch in token) and token not in ("O", "o"):
            return match.group(0)
        token = re.sub(r"\s+", "", token).translate(_DIGIT_LOOKALIKES)
        return f"{token}%"

    return _PERCENT_TOKEN_RE.sub(fix_token, norm)


def percent_decimal_places(text: str) -> int | None:
    """Decimal places shown in the first % reading in `text` (None if it has none)."""
    match = _PERCENT_RE.search(_normalize_percent_text(text or ""))
    if match is None:
        return None
    raw = match.group(1).replace(",", ".")
    return len(raw.split(".", 1)[1]) if "." in raw else 0


def parse_percent_from_text(
    text: str,
    last_percent: float | None = None,
    decimal_places: int | None = None,
) -> float | None:
    """Parse the progress % from OCR text.

    `decimal_places` is how many decimals the game has been showing (e.g. 2 for
    "13.16%"). When it's set, a reading with no decimal point means OCR dropped
    the point: "476%" is read as 4.76, and one too short to place it ("44%")
    is skipped rather than trusted.
    """
    if not text:
        return None
    norm = _normalize_percent_text(text)

    candidates: list[float] = []
    for match in _PERCENT_RE.finditer(norm):
        raw = match.group(1).replace(",", ".")
        try:
            val = float(raw)
        except ValueError:
            continue
        if "." not in raw and decimal_places and raw != "100":
            if len(raw) <= decimal_places:
                continue
            val = int(raw) / (10 ** decimal_places)
        elif val > 100.0 and "." not in raw:
            if len(raw) == 3:
                val = val / 10.0
            elif len(raw) == 4:
                val = val / 100.0
        if 0.0 <= val <= 100.0:
            candidates.append(round(val, 2))

    if not candidates and decimal_places:
        # Some fonts' '%' comes back as "00": with 2 decimals, "0.0000" is
        # "0.00" + a misread '%'. Only safe once the decimal format is known.
        pattern = rf"(?<![\d.,])(\d{{1,3}})[.,](\d{{{decimal_places}}})[0oO]{{2}}(?![\d%])"
        for match in re.finditer(pattern, norm):
            val = float(f"{match.group(1)}.{match.group(2)}")
            if 0.0 <= val <= 100.0:
                candidates.append(round(val, 2))

    if not candidates:
        return None
    if len(candidates) == 1 or last_percent is None:
        return candidates[0]
    return min(candidates, key=lambda c: abs(c - last_percent))


def normalize_level_name(name: str) -> str:
    return re.sub(r"[^a-z0-9]+", "", (name or "").casefold())


# A number standing on its own in a name ("Theory of Everything 2", "Sonic Wave 2.0"),
# not digits inside a word (OCR reads "Bloodbath" as "B1oodbath").
_NAME_NUMBER_RE = re.compile(r"(?<![A-Za-z0-9])\d+(?![A-Za-z0-9])")


def level_name_similarity(a: str, b: str) -> float:
    """0..1 similarity of two level names, ignoring case, spaces and punctuation.

    Names whose standalone numbers differ are different levels however alike the
    rest is: "Theory of Everything" and "Theory of Everything 2" scored 0.97, so a
    name-only label for one matched (and used the settings of) the other."""
    ka, kb = normalize_level_name(a), normalize_level_name(b)
    if not ka or not kb:
        return 0.0
    if ka == kb:
        return 1.0
    ratio = SequenceMatcher(None, ka, kb).ratio()
    if _NAME_NUMBER_RE.findall(a or "") != _NAME_NUMBER_RE.findall(b or ""):
        return min(ratio, 0.5)
    return ratio


def name_letters(name: str) -> tuple[int, int]:
    """How long a level name is once normalised, and which letters and digits are in it
    (one bit each), for names_could_match."""
    key = normalize_level_name(name)
    bits = 0
    for ch in key:
        bits |= 1 << (ord(ch) - 48)  # only 0-9 and a-z are left
    return len(key), bits


def names_could_match(a: tuple[int, int], b: tuple[int, int], cutoff: float) -> bool:
    """False when level_name_similarity of two names (as name_letters) can't be `cutoff`
    or more, without comparing them: a letter only one of them has can't match anything.
    Many times faster than comparing them, for going through every pair of levels."""
    if not a[0] or not b[0]:
        return False
    alike = min(a[0] - (a[1] & ~b[1]).bit_count(), b[0] - (b[1] & ~a[1]).bit_count())
    return 2.0 * alike / (a[0] + b[0]) >= cutoff


@dataclass
class OcrLine:
    """One OCR line with the left/top/height of its first word, in source-image pixels."""

    text: str
    x: float = 0.0
    y: float = 0.0
    h: float = 0.0
    w: float = 0.0

    @property
    def cy(self) -> float:
        return self.y + self.h / 2.0


_OCR_LETTER_FIXES = str.maketrans({"+": "t", "|": "l", "!": "l", "1": "l", "0": "o", "4": "a", "@": "a", "5": "s", "$": "s"})


def _first_token_letters(line: str) -> str:
    """Letters of the first whitespace-separated token, undoing common OCR swaps
    ("At+emptl" -> "attemptl", "c!ubstep" -> "clubstep")."""
    token = (line or "").strip().split(" ", 1)[0].casefold().translate(_OCR_LETTER_FIXES)
    return re.sub(r"[^a-z]", "", token)


def _fuzzy_prefix(letters: str, keyword: str, cutoff: float) -> bool:
    if not letters:
        return False
    if letters.startswith(keyword):
        return True
    if len(keyword) < 4 or len(letters) < 4:
        return False
    return SequenceMatcher(None, letters[: len(keyword) + 1], keyword).ratio() >= cutoff


def _is_label_stat_line(line: str) -> bool:
    normalized = normalize_level_name(line)
    if normalized in _LABEL_STATUS_WORDS or normalized in _LABEL_STAT_WORDS:
        return True
    if "%" in line:
        return True
    digits =len(re.findall(r"\d", line))
    letters_total = len(re.findall(r"[A-Za-z]", line))
    has_digit = digits > 0
    first = _first_token_letters(line)
    # "Attempt 180" is also drawn huge in the middle of the screen and often comes
    # back garbled ("Attematq 4)", "At+emptl", "AtternpU"), so match it loosely
    # even without digits.
    if first.startswith("at") and any(_fuzzy_prefix(first, kw, 0.6) for kw in _LABEL_ALWAYS_STAT_WORDS):
        return True
    if has_digit and (
        _LABEL_STAT_RE.search(line) or any(_fuzzy_prefix(first, kw, 0.75) for kw in _LABEL_STAT_WORDS)
    ):
        return True
    # "Label: 123" style stats, including OCR reading the colon as . or ; ("cess. 240").
    if re.search(r":\s*[\d\-]", line):
        return True
    if re.fullmatch(r"\W*[A-Za-z]{1,6}[.:;,]\s*[\d.,/\-]+\W*", line):
        return True
    # Counters such as "0/0/0 CPS" (OCR sometimes reads 0 as o/O).
    if re.match(r"^\W*[\doO]+\s*/\s*[\doO]+", line):
        return True
    if re.search(r"\b(?:cps|fps|tps)\b", line, re.IGNORECASE) and has_digit:
        return True
    # Mostly numbers ("cess. 240", "-58.550/0"), clocks (12:34:56) and counters.
    if digits >= 3 and digits >= letters_total:
        return True
    if re.fullmatch(r"[\d\s:.,/\-]+", line):
        return True
    if re.search(r"\d{1,2}:\d{2}", line):
        return True
    return False


def _is_stat_name(name: str) -> bool:
    """The name part of an "... (digits)" line is an Eclipse stat label, not a level name."""
    normalized = normalize_level_name(name)
    if normalized in _LABEL_STATUS_WORDS or normalized in _LABEL_STAT_WORDS:
        return True
    if _LABEL_STAT_RE.search(name) and re.search(r"[:.;]\s*\S|\d", name):
        return True   # "FPS: 240", "Attempt 12" style
    first = _first_token_letters(name)
    return first.startswith("at") and any(_fuzzy_prefix(first, kw, 0.6) for kw in _LABEL_ALWAYS_STAT_WORDS)


def _is_plausible_id_name(name: str) -> bool:
    """A name next to a level ID: anything with a letter or digit, not mostly symbols."""
    normalized = normalize_level_name(name)
    return bool(normalized) and len(name) <= 60 and len(normalized) >= len(name.replace(" ", "")) * 0.5


def _clean_label_line(raw_line: str) -> str:
    line = re.sub(r"\s+", " ", raw_line).strip(" \t|•-")
    return re.sub(r"^level(?:\s+name)?\s*[:\-]\s*", "", line, flags=re.IGNORECASE).strip()


def _is_plausible_name(line: str) -> bool:
    normalized = normalize_level_name(line)
    if len(normalized) < 2 or len(line) > 60:
        return False
    letters = len(re.findall(r"[A-Za-z]", line))
    # Mostly symbols/noise ("{(@ &") is OCR garbage, not a name.
    return letters >= 2 and letters >= len(normalized) * 0.5


# "{levelName} ({levelID})": a bracketed number at the end of the line. OCR
# sometimes reads 0 as O and 1 as l/I/|, and occasionally drops the "(".
_LEVEL_ID_RE = re.compile(r"^(?P<name>.*?)\s*[\(\[\{]\s*(?P<id>[0-9OoIl|]{1,11})\s*[\)\]\}]?\s*$")
_LEVEL_ID_NO_OPEN_RE = re.compile(r"^(?P<name>.*?\S)\s+(?P<id>[0-9]{4,11})\s*[\)\]\}]\s*$")
_ID_DIGIT_FIXES = str.maketrans({"O": "0", "o": "0", "I": "1", "l": "1", "|": "1"})


def split_level_id(text: str) -> tuple[str, str | None]:
    """Split "clubstep startpos (12345678)" into ("clubstep startpos", "12345678").

    Returns (text, None) when there's no level ID.
    """
    line = (text or "").strip()
    match = _LEVEL_ID_RE.match(line) or _LEVEL_ID_NO_OPEN_RE.match(line)
    if not match:
        return line, None
    digits = match.group("id").translate(_ID_DIGIT_FIXES)
    if not digits.isdigit() or not re.search(r"\d", match.group("id")):
        return line, None
    level_id = str(int(digits))  # drop leading zeros so "0123" and "123" match
    name = match.group("name").strip(" \t|•-:")
    if not _brackets_balanced(name):
        # An unclosed bracket means OCR split or garbled the ID ("name (946 (3050)"):
        # don't trust any of its digits. A name with its own closed brackets
        # ("Bloodbath (SP) (10565740)", the Levels tab's own startpos example) is fine:
        # rejecting every bracket lost those levels' IDs.
        return line, None
    return name, level_id


def _brackets_balanced(text: str) -> bool:
    pairs = {")": "(", "]": "[", "}": "{"}
    stack: list[str] = []
    for ch in text:
        if ch in "([{":
            stack.append(ch)
        elif ch in pairs:
            if not stack or stack.pop() != pairs[ch]:
                return False
    return not stack


def level_ids_look_alike(a: str | None, b: str | None) -> bool:
    """Whether two level IDs are probably the same ID with an OCR misread
    (a dropped, added or swapped digit, or a cut-off end)."""
    if not a or not b or a == b:
        return bool(a) and a == b
    shorter, longer = sorted((a, b), key=len)
    if len(longer) >= 4 and shorter in longer:
        return True  # cut off or partly read: "(94" / "9463" / "33050" from "94633050"
    return SequenceMatcher(None, a, b).ratio() >= 0.7


def format_level_label(name: str, level_id: str | None) -> str:
    if level_id:
        return f"{name} ({level_id})" if name else f"({level_id})"
    return name


def pick_level_name(
    lines: list[OcrLine], align_tolerance: float = 10.0, prefer_y: float | None = None
) -> str | None:
    """Pick the level label from OCR lines of the Eclipse label region.

    Eclipse stacks its labels with a shared left edge. When stat labels (FPS,
    attempts, CPS, %) are visible, only lines starting at that same left edge
    are considered, which filters out other overlays and in-game text. The
    first remaining line that isn't a stat is the level label. When the box was
    drawn tightly around just the level-name label, there are no stat lines
    and the first plausible line wins.

    A "{levelName} ({levelID})" label is returned normalised as "name (id)";
    use split_level_id() to get the parts.

    With `prefer_y`, the candidate whose vertical centre is closest to it wins
    instead of the top-most one (used when the user drew a box: Eclipse's label
    stack shifts up and down between levels, so we scan a taller strip and take
    the line nearest the box).
    """
    candidates = level_label_candidates(lines, align_tolerance)
    if not candidates:
        return None
    # A "{levelName} ({levelID})" label on screen means other plain-text lines
    # (menu text, usernames, overlays) aren't the level, so ignore them.
    with_id = [c for c in candidates if split_level_id(c[0])[1]]
    if with_id:
        candidates = with_id
    if prefer_y is None:
        return candidates[0][0]
    return min(candidates, key=lambda c: abs(c[1].cy - prefer_y))[0]


def level_label_candidates(lines: list[OcrLine], align_tolerance: float = 10.0) -> list[tuple[str, OcrLine]]:
    """Every OCR line that looks like a level label, top to bottom, as (label, line)."""
    found: list[tuple[str, OcrLine]] = []
    cleaned = [(OcrLine(_clean_label_line(line.text), line.x, line.y, line.h, line.w)) for line in lines]
    cleaned = [line for line in cleaned if line.text]
    stat_xs = sorted(line.x for line in cleaned if _is_label_stat_line(line.text) and re.search(r"[A-Za-z]", line.text))
    anchor_x: float | None = stat_xs[len(stat_xs) // 2] if stat_xs else None
    for line in cleaned:
        if anchor_x is not None and abs(line.x - anchor_x) > align_tolerance:
            continue
        name, level_id = split_level_id(line.text)
        if level_id:
            # Judge only the name part: the ID's digits would otherwise make it look like a stat.
            # A line that ends in a level ID is the "{levelName} ({levelID})" label, so the
            # name only has to not BE a stat label: names like "Firework 100%", "9:00 PM" or
            # "2147" tripped the general stat tests (%, clocks, mostly digits) and were dropped.
            if name and (_is_stat_name(name) or not _is_plausible_id_name(name)):
                continue
            if not name and len(level_id) < 4:
                continue  # a lone "(2)" is noise, not a level
            found.append((format_level_label(name, level_id), line))
            continue
        if not _is_plausible_name(line.text) or _is_label_stat_line(line.text):
            continue
        found.append((line.text, line))
    return found


def extract_level_name_from_label_text(text: str) -> str | None:
    """Text-only version of pick_level_name (no position information)."""
    return pick_level_name([OcrLine(line) for line in (text or "").splitlines()])


def same_level_label(a: str, b: str) -> bool:
    """Whether two OCR reads are the same level.

    When both reads carry a level ID only the IDs are compared (different levels
    can share a name). Otherwise names are compared with OCR tolerance.
    """
    name_a, id_a = split_level_id(a)
    name_b, id_b = split_level_id(b)
    if id_a and id_b:
        return id_a == id_b
    return level_name_similarity(name_a, name_b) >= LevelNameTracker.SIMILAR


class LevelNameTracker:
    """Turns noisy per-scan OCR reads into a stable level label.

    Name-only labels: reported once a close spelling shows up in 2 of the last
    scans (most common spelling wins).

    "{levelName} ({levelID})" labels: the level ID is voted on. Reads with a
    similar name are grouped, and the most common ID among them is reported
    only once it has at least MIN_ID_VOTES votes and a majority, so a one-off
    misread ID ("94600050" for "94633050") never becomes a level.

    A label that was already reported isn't reported again until a different
    level wins (or reset()).
    """

    SIMILAR = 0.8
    WINDOW = 9
    NAME_WINDOW = 5
    NEEDED = 2
    MIN_ID_VOTES = 3

    def __init__(self) -> None:
        self._recent: list[str] = []
        self._reported_text = ""

    def reset(self) -> None:
        self._recent = []
        self._reported_text = ""

    def update(self, candidate: str | None) -> str | None:
        text = (candidate or "").strip()
        self._recent.append(text if normalize_level_name(text) else "")
        self._recent = self._recent[-self.WINDOW :]
        if not self._recent[-1]:
            return None

        name, _level_id = split_level_id(text)
        # Group by name only, so misread IDs of the same label land together.
        group = [
            r for r in self._recent if r and level_name_similarity(split_level_id(r)[0], name) >= self.SIMILAR
        ]
        with_id = [r for r in group if split_level_id(r)[1]]
        if with_id:
            id_votes: dict[str, int] = {}
            for r in with_id:
                lid = split_level_id(r)[1] or ""
                id_votes[lid] = id_votes.get(lid, 0) + 1
            best_id, votes = max(id_votes.items(), key=lambda kv: kv[1])
            if votes < self.MIN_ID_VOTES or votes * 2 <= len(with_id):
                return None
            winners = [r for r in with_id if split_level_id(r)[1] == best_id]
            counts: dict[str, int] = {}
            for r in winners:
                counts[r] = counts.get(r, 0) + 1
            best = max(reversed(winners), key=lambda r: counts[r])
        else:
            if any(split_level_id(r)[1] for r in self._recent if r):
                # ID labels are being read: plain text in between is noise, not a level.
                return None
            # Name-only labels keep the short window: 2 of the last 5 scans.
            cluster = [r for r in self._recent[-self.NAME_WINDOW :] if r and same_level_label(r, text)]
            if len(cluster) < self.NEEDED:
                return None
            counts = {}
            for r in cluster:
                counts[r] = counts.get(r, 0) + 1
            # Most common spelling; ties go to the most recent read.
            best = max(reversed(cluster), key=lambda r: counts[r])
        if self._reported_text and same_level_label(best, self._reported_text):
            return None
        self._reported_text = best
        return best
