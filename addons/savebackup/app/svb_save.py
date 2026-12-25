"""The Save backup add-on: Geometry Dash's save file, read and (carefully) changed.

The file on Windows: every byte XORed with 11, then URL-safe base64, of a gzip of an XML plist in
Geometry Dash's short form (<dict> at the top, then <d> dict, <k> key, <s> text, <i> whole number,
<r> number, <t /> true). Levels are dictionaries under GLM_01 (official), GLM_03 (online), GLM_10
(daily and weekly) and GLM_16 (gauntlets); in each: k1 the level's ID, k18 attempts, k19 best % in
normal mode, k20 best % in practice. A level is always known by its k1: the key it has in its list
isn't always its ID (dailies and weeklies are kept under their daily number).

How a change is made safe:
- only the bytes of the values being changed are touched (everything else stays byte for byte);
- a value only ever goes up, never down; the normal-mode best never reaches 100% (a completion
  also means stars, orbs and the account's stats: GD Quiet never marks a level beaten), and only
  levels already in the file are changed (none are added);
- the result is read again with a different reader (xml.etree) and compared with the original:
  everything must be the same except exactly the values asked for, and it must encode and decode
  back to the same bytes. Anything else and nothing is written.

The online copy (boosters) has the Geometry Dash account's login taken out (the GJA_ keys, all
but the account name and ID): restoring it means logging in again in Geometry Dash."""

from __future__ import annotations

import base64
import gzip
import re
import xml.etree.ElementTree as ET
import zlib
from typing import Any, Iterator

LEVEL_LISTS = (b"GLM_01", b"GLM_03", b"GLM_10", b"GLM_16")
KEYS = {"k18": "attempts", "k19": "best", "k20": "practice"}
MAX_ATTEMPTS = 10_000_000
KEEP_LOGIN = (b"GJA_001", b"GJA_003")   # the account's name and ID: not secret
_XOR_11 = bytes(b ^ 11 for b in range(256))
_TOKEN = re.compile(rb"<(/?)([A-Za-z]+)\s*(/?)>")
_DICTS = (b"d", b"dict")


class SaveError(RuntimeError):
    pass


def decode(raw: bytes) -> bytes:
    data = raw.translate(_XOR_11).rstrip(b"\0")
    data = data.replace(b"-", b"+").replace(b"_", b"/")
    data += b"=" * (-len(data) % 4)
    try:
        return zlib.decompress(base64.b64decode(data), 15 | 32)
    except Exception as exc:
        raise SaveError("The save file couldn't be read (it may be damaged, or from a Mac)") from exc


def encode(xml: bytes) -> bytes:
    data = base64.b64encode(gzip.compress(xml, mtime=0)).replace(b"+", b"-").replace(b"/", b"_")
    return data.translate(_XOR_11)


# ---- finding things in the XML without changing it ----

def _skip_ws(xml: bytes, p: int) -> int:
    while p < len(xml) and xml[p] in b" \t\r\n":
        p += 1
    return p


def _element_end(xml: bytes, pos: int) -> int:
    """The index just after the element starting at `pos`."""
    m = _TOKEN.match(xml, pos)
    if not m or m.group(1):
        raise SaveError("The save file isn't laid out as expected")
    tag = m.group(2)
    if m.group(3):
        return m.end()
    if tag not in _DICTS:
        close = xml.find(b"</" + tag + b">", m.end())
        if close < 0:
            raise SaveError("The save file is incomplete")
        return close + len(tag) + 3
    depth, p = 1, m.end()
    while depth:
        n = _TOKEN.search(xml, p)
        if not n:
            raise SaveError("The save file is incomplete")
        if n.group(2) in _DICTS and not n.group(3):
            depth += -1 if n.group(1) else 1
        p = n.end()
    return p


def _entries(xml: bytes, start: int, end: int) -> Iterator[tuple[bytes, int, int, int]]:
    """A dict's (key, start of its <k>, start of its value, end of its value), in order."""
    p = _skip_ws(xml, start)
    while p < end:
        m = _TOKEN.match(xml, p)
        if not m or m.group(2) != b"k" or m.group(1) or m.group(3):
            raise SaveError("The save file isn't laid out as expected")
        close = xml.find(b"</k>", m.end())
        if close < 0 or close > end:
            raise SaveError("The save file is incomplete")
        key = xml[m.end():close]
        vstart = _skip_ws(xml, close + 4)
        vend = _element_end(xml, vstart)
        yield key, p, vstart, vend
        p = _skip_ws(xml, vend)


def _inside(xml: bytes, vstart: int, vend: int) -> tuple[int, int] | None:
    """A <d>...</d> value's content span (None: not a dict, or an empty <d />)."""
    m = _TOKEN.match(xml, vstart)
    if not m or m.group(2) not in _DICTS or m.group(3):
        return None
    return m.end(), xml.rfind(b"</", vstart, vend)


def _root(xml: bytes) -> tuple[int, int]:
    m = re.search(rb"<plist[^>]*>\s*<dict>", xml)
    end = xml.rfind(b"</dict>")
    if not m or end < m.end():
        raise SaveError("This isn't a Geometry Dash save file")
    return m.end(), end


def _number(xml: bytes, vstart: int, vend: int) -> float | None:
    m = re.fullmatch(rb"<([irs])>(-?\d+(?:\.\d+)?)</\1>", xml[vstart:vend])
    return float(m.group(2)) if m else None


def _level_id(xml: bytes, inner: tuple[int, int]) -> str:
    """A level's own ID (its k1), or "" when it has none."""
    for k, _kk, s, e in _entries(xml, *inner):
        if k == b"k1":
            n = _number(xml, s, e)
            return str(int(n)) if n and n > 0 else ""
    return ""


def levels(xml: bytes) -> dict[str, dict[str, Any]]:
    """Every level in the level lists: {id: {"name", "attempts", "best", "practice"}} (the higher
    numbers where a level is in more than one list)."""
    out: dict[str, dict[str, Any]] = {}
    for key, _k, vstart, vend in _entries(xml, *_root(xml)):
        if key not in LEVEL_LISTS:
            continue
        span = _inside(xml, vstart, vend)
        if not span:
            continue
        for _key, _lk, ls, le in _entries(xml, *span):
            inner = _inside(xml, ls, le)
            lid = _level_id(xml, inner) if inner else ""
            if not lid:
                continue
            row = out.setdefault(lid, {"name": "", "attempts": 0, "best": 0, "practice": 0})
            for k, _kk, s, e in _entries(xml, *inner):
                name = k.decode("ascii", "replace")
                if name in KEYS:
                    row[KEYS[name]] = max(row[KEYS[name]], int(_number(xml, s, e) or 0))
                elif name == "k2" and not row["name"]:
                    m = re.fullmatch(rb"<s>(.*)</s>", xml[s:e], re.S)
                    row["name"] = (m.group(1).decode("utf-8", "replace") if m else "")[:80]
    return out


# ---- the merge ----

def plan(xml: bytes, wanted: dict[str, dict[str, float]]) -> tuple[list[dict[str, Any]], list[tuple[int, int, bytes]]]:
    """What filling in GD Quiet's numbers would change: ([{id, name, key, old, new}], byte edits).
    `wanted`: {level id: {"k18": attempts, "k19": best %, "k20": practice best %}}. Only ever up,
    the normal best never to 100, only levels already in the file."""
    changes: dict[tuple[str, str], dict[str, Any]] = {}
    edits: list[tuple[int, int, bytes]] = []
    known = levels(xml)   # (the game shows the higher number where a level is in two lists)
    names = {lid: row["name"] for lid, row in known.items()}
    for key, _k, vstart, vend in _entries(xml, *_root(xml)):
        if key not in LEVEL_LISTS:
            continue
        span = _inside(xml, vstart, vend)
        if not span:
            continue
        for _key, _lk, ls, le in _entries(xml, *span):
            inner = _inside(xml, ls, le)
            lid = _level_id(xml, inner) if inner else ""
            if lid not in wanted:
                continue
            have: dict[str, tuple[int, int, int]] = {}
            for k, _kk, s, e in _entries(xml, *inner):
                name = k.decode("ascii", "replace")
                if name in KEYS:
                    have[name] = (int(_number(xml, s, e) or 0), s, e)
            for name, value in wanted[lid].items():
                if name not in KEYS:
                    continue
                cap = MAX_ATTEMPTS if name == "k18" else 99 if name == "k19" else 100
                new = min(int(value), cap)
                old = have[name][0] if name in have else 0
                if new <= old or new <= known.get(lid, {}).get(KEYS[name], 0):
                    continue
                if name in have:
                    edits.append((have[name][1], have[name][2], b"<i>%d</i>" % new))
                else:
                    edits.append((inner[0], inner[0], b"<k>%s</k><i>%d</i>" % (name.encode(), new)))
                c = changes.setdefault((lid, name), {"id": lid, "name": names.get(lid, ""), "key": KEYS[name], "old": old, "new": new})
                c["old"], c["new"] = max(c["old"], old), max(c["new"], new)
    return sorted(changes.values(), key=lambda c: (c["name"].lower(), c["id"], c["key"])), edits


def apply_edits(xml: bytes, edits: list[tuple[int, int, bytes]]) -> bytes:
    out = xml
    for start, end, text in sorted(edits, key=lambda e: (e[0], e[1]), reverse=True):
        out = out[:start] + text + out[end:]
    return out


def _tree(el: ET.Element) -> Any:
    """A parsed value, as plain Python (a different reader from the one that made the edits)."""
    if el.tag in ("d", "dict"):
        kids = list(el)
        if len(kids) % 2:
            raise SaveError("The changed save file doesn't read back right")
        return {(kids[i].text or ""): _tree(kids[i + 1]) for i in range(0, len(kids), 2)}
    return (el.tag, el.text or "")


def check(old_xml: bytes, new_xml: bytes, changes: list[dict[str, Any]]) -> None:
    """The new XML must be the old one with exactly these values changed, and nothing else."""
    try:
        old = _tree(ET.fromstring(old_xml).find("dict"))
        new = _tree(ET.fromstring(new_xml).find("dict"))
    except ET.ParseError as exc:
        raise SaveError("The changed save file doesn't read back right") from exc
    want = {(c["id"], k): c["new"] for c in changes for k, v in KEYS.items() if v == c["key"]}
    seen = set()
    if set(old) != set(new):
        raise SaveError("The changed save file has different parts from the original")
    for top, value in old.items():
        if top.encode() not in LEVEL_LISTS:
            if new[top] != value:
                raise SaveError("Something outside the levels would change")
            continue
        if not isinstance(value, dict) or set(value) != set(new[top]):
            raise SaveError("The list of levels would change")
        for slot, level in value.items():
            after = new[top][slot]
            lid = ""
            if isinstance(level, dict) and isinstance(level.get("k1"), tuple):
                lid = level["k1"][1].strip()
            if not isinstance(level, dict):
                if after != level:
                    raise SaveError("A level would change in a way that wasn't asked for")
                continue
            for k in set(level) | set(after):
                if (lid, k) in want and level.get(k) != after.get(k):
                    if after.get(k) != ("i", str(want[(lid, k)])):
                        raise SaveError("A value didn't come out as asked")
                    seen.add((lid, k))
                elif (lid, k) in want:
                    # (Unchanged in this list: only right if it already had as much: a level in two lists.)
                    try:
                        ok = float(level[k][1]) >= want[(lid, k)]
                    except (KeyError, ValueError, TypeError):
                        ok = False
                    if not ok:
                        raise SaveError("A value didn't come out as asked")
                elif level.get(k) != after.get(k):
                    raise SaveError("A level would change in a way that wasn't asked for")
    if seen != set(want):
        raise SaveError("Not every change was found in the changed file")


def merged(raw: bytes, wanted: dict[str, dict[str, float]], only: set[str] | None = None) -> tuple[bytes, list[dict[str, Any]]]:
    """The save file with GD Quiet's numbers filled in (only the changes named "<id>:<key>" in
    `only`, if given), checked: (new file bytes, the changes). Raises SaveError if unsure."""
    xml = decode(raw)
    if only is not None:
        names = {v: k for k, v in KEYS.items()}
        picked: dict[str, dict[str, float]] = {}
        for item in only:
            lid, _, what = str(item).partition(":")
            k = names.get(what)
            if k and k in wanted.get(lid, {}):
                picked.setdefault(lid, {})[k] = wanted[lid][k]
        wanted = picked
    changes, edits = plan(xml, wanted)
    if not changes:
        return raw, []
    new_xml = apply_edits(xml, edits)
    check(xml, new_xml, changes)
    data = encode(new_xml)
    if decode(data) != new_xml:
        raise SaveError("The changed save file doesn't encode back the same")
    return data, changes


# ---- the online copy: without the Geometry Dash login ----

def without_login(raw: bytes) -> bytes:
    """The save file without the Geometry Dash account's login (GJA_ keys but its name and ID)."""
    xml = decode(raw)
    cut = [(k0, vend, b"") for key, k0, _v, vend in _entries(xml, *_root(xml))
           if key.startswith(b"GJA_") and key not in KEEP_LOGIN]
    if not cut:
        return raw
    new_xml = apply_edits(xml, cut)
    try:
        top = _tree(ET.fromstring(new_xml).find("dict"))
    except ET.ParseError as exc:
        raise SaveError("The online copy doesn't read back right") from exc
    if any(k.startswith("GJA_") and k.encode() not in KEEP_LOGIN for k in top):
        raise SaveError("The login couldn't be taken out")
    return encode(new_xml)


# ---- what a save is made of (Save backup's "What's in your save", a supporter perk) ----

LEVEL_LIST_KEYS = (b"LLM_01",)   # (CCLocalLevels.dat: your own levels)


def _level_name(xml: bytes, inner: tuple[int, int]) -> str:
    for k, _kk, s, e in _entries(xml, *inner):
        if k == b"k2":
            m = re.fullmatch(rb"<s>(.*)</s>", xml[s:e], re.S)
            return (m.group(1).decode("utf-8", "replace") if m else "")[:80]
    return ""


def breakdown(xml: bytes, top: int = 10) -> dict[str, Any]:
    """How much of a save each part takes ({"total", "parts": [{"key", "bytes"}], "levels": the biggest
    levels [{"id", "name", "bytes", "list"}]}), as written in its XML (GD gzips it on disk, so the file
    itself is smaller, in about the same proportions)."""
    start, end = _root(xml)
    parts: list[dict[str, Any]] = []
    levels: list[dict[str, Any]] = []
    for key, k0, vstart, vend in _entries(xml, start, end):
        name = key.decode("utf-8", "replace")[:40]
        parts.append({"key": name, "bytes": vend - k0})
        if key in LEVEL_LISTS or key in LEVEL_LIST_KEYS:
            span = _inside(xml, vstart, vend)
            if not span:
                continue
            for lkey, lk0, ls, le in _entries(xml, *span):
                inner = _inside(xml, ls, le)
                if not inner:
                    continue
                levels.append({"id": _level_id(xml, inner) or lkey.decode("utf-8", "replace")[:20],
                               "name": _level_name(xml, inner), "bytes": le - lk0, "list": name})
    parts.sort(key=lambda p: p["bytes"], reverse=True)
    levels.sort(key=lambda lv: lv["bytes"], reverse=True)
    return {"total": end - start, "parts": parts, "levels": levels[:top], "level_count": len(levels)}


# ---- cleaning up (Save backup's clean-up, with "What's in your save") ----
#
# A level you've played online is kept in your save with the whole level inside it (its k4, the level
# itself). Geometry Dash already keeps most saved levels without it, and downloads a level again when
# you open it, so taking it out frees the space and loses no progress: everything else about the
# level (attempts, best %, coins, its name) stays. Your own levels (CCLocalLevels.dat) and official
# levels are never touched.

CLEAN_LISTS = (b"GLM_03", b"GLM_10")   # (saved online levels; daily and weekly levels)
LEVEL_DATA = b"k4"


def _level_data(xml: bytes, lists: set[str] | None = None) -> Iterator[tuple[bytes, str, int, int]]:
    """Every (list, level id, start of its k4, end of its k4) in the lists that can be cleaned up."""
    for key, _k, vstart, vend in _entries(xml, *_root(xml)):
        if key not in CLEAN_LISTS or (lists is not None and key.decode() not in lists):
            continue
        span = _inside(xml, vstart, vend)
        if not span:
            continue
        for _lkey, _lk, ls, le in _entries(xml, *span):
            inner = _inside(xml, ls, le)
            if not inner:
                continue
            for k, kk, _s, e in _entries(xml, *inner):
                if k == LEVEL_DATA:
                    yield key, _level_id(xml, inner), kk, e


def cleanable(xml: bytes) -> dict[str, dict[str, int]]:
    """What a clean-up would free, by list: {"GLM_03": {"levels", "bytes"}, "GLM_10": {...}}."""
    out = {k.decode(): {"levels": 0, "bytes": 0} for k in CLEAN_LISTS}
    for key, _lid, s, e in _level_data(xml):
        out[key.decode()]["levels"] += 1
        out[key.decode()]["bytes"] += e - s
    return out


def check_clean(old_xml: bytes, new_xml: bytes, lists: set[str]) -> None:
    """The new XML must be the old one with only the levels' k4 gone from these lists: every list, every
    level, every other value the same (read with a different reader), and the same progress."""
    try:
        old = _tree(ET.fromstring(old_xml).find("dict"))
        new = _tree(ET.fromstring(new_xml).find("dict"))
    except ET.ParseError as exc:
        raise SaveError("The cleaned-up save file doesn't read back right") from exc
    if set(old) != set(new):
        raise SaveError("The cleaned-up save file has different parts from the original")
    for top, value in old.items():
        if top not in lists:
            if new[top] != value:
                raise SaveError("Something other than the levels' data would change")
            continue
        if not isinstance(value, dict) or set(value) != set(new[top]):
            raise SaveError("The list of levels would change")
        for slot, level in value.items():
            want = {k: v for k, v in level.items() if k != LEVEL_DATA.decode()} if isinstance(level, dict) else level
            if new[top][slot] != want:
                raise SaveError("A level would change in a way that wasn't asked for")
    if levels(old_xml) != levels(new_xml):
        raise SaveError("Your progress would change")


def cleaned(raw: bytes, lists: set[str]) -> tuple[bytes, dict[str, int]]:
    """The save file with the levels' data taken out of these lists ("GLM_03", "GLM_10"), checked:
    (new file bytes, {"levels", "bytes"} taken out). Raises SaveError if unsure."""
    lists = {k for k in lists if k.encode() in CLEAN_LISTS}
    xml = decode(raw)
    cut = [(s, e, b"") for _key, _lid, s, e in _level_data(xml, lists)]
    if not cut:
        return raw, {"levels": 0, "bytes": 0}
    new_xml = apply_edits(xml, cut)
    check_clean(xml, new_xml, lists)
    data = encode(new_xml)
    if decode(data) != new_xml:
        raise SaveError("The cleaned-up save file doesn't encode back the same")
    return data, {"levels": len(cut), "bytes": len(xml) - len(new_xml)}
