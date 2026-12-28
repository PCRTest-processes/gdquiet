"""Finding the progress % when it isn't white.

screen_reader's own two looks at the picture (white text, bright text) miss a % in a
colour. Mods and texture packs do that, and some only once you pass your best: green or
gold from then on. Here the colours that are on the screen are tried one by one, and the
ones whose shapes stand in a row like a number are handed on: to the shape reader first,
and to Windows OCR if the font is an unknown one (strip() and number_from_strip()).
"""

from __future__ import annotations

import base64
import functools
import re
import zlib
from dataclasses import dataclass

from PIL import Image, ImageChops

from font_reader import FontPercentReader

MAX_COLOURS = 8         # colours looked at in one picture
MIN_BRIGHT = 90         # darker than this is an outline or a background, never the text
_SAME_COLOUR = 48       # colours nearer to each other than this count as one


@dataclass(frozen=True)
class Tint:
    """What the text looks like: one flat colour, or (a gradient, like the gold font) a hue."""

    rgb: tuple[int, int, int]
    hue: int | None = None      # 0-255, as Pillow's HSV has it
    reach: int = 80             # how far off a colour may be: less with a background close to it


def _ramp(start: float, end: float) -> list[int]:
    """0 (ink) up to `start`, 255 (paper) from `end`, a straight line between."""
    span = max(1.0, end - start)
    return [max(0, min(255, int((v - start) * 255 / span))) for v in range(256)]


def _apart(a: tuple[int, int, int], b: tuple[int, int, int]) -> int:
    return max(abs(a[0] - b[0]), abs(a[1] - b[1]), abs(a[2] - b[2]))


def ink(img: Image.Image, tint: Tint) -> Image.Image:
    """The picture as dark text on white, keeping only what has the tint's colour."""
    rgb = img if img.mode == "RGB" else img.convert("RGB")
    if tint.hue is None:
        r, g, b = ImageChops.difference(rgb, Image.new("RGB", rgb.size, tint.rgb)).split()
        far = ImageChops.lighter(ImageChops.lighter(r, g), b)
        bright = max(tint.rgb) / 255.0      # a dim (see-through) text is nearer to its outline
        middle = min(tint.reach, 80 * bright)
        return far.point(_ramp(middle * 0.4, middle * 1.6))
    h, s, v = rgb.convert("HSV").split()
    near = _ramp(12, 28)
    hue = tint.hue
    away = h.point([near[min(abs(x - hue), 256 - abs(x - hue))] for x in range(256)])
    pale = s.point([255 - x for x in _ramp(60, 130)])
    dark = v.point([255 - x for x in _ramp(130, 215)])
    return ImageChops.lighter(ImageChops.lighter(away, pale), dark)


def tints(img: Image.Image) -> list[Tint]:
    """The colours the text could have, the most common ones first."""
    rgb = img if img.mode == "RGB" else img.convert("RGB")
    small = rgb.resize((max(1, rgb.width // 2), max(1, rgb.height // 2)), Image.Resampling.NEAREST)
    counted = small.point([(v & 0xF0) | 8 for v in range(256)] * 3).getcolors(4096) or []
    floor = small.width * small.height * 0.0008
    colours: list[tuple[int, int, int]] = []
    hues = [0.0] * 32
    for count, colour in sorted(counted, reverse=True):
        if not isinstance(colour, tuple):
            continue
        r, g, b = colour[:3]
        top, low = max(r, g, b), min(r, g, b)
        if top < MIN_BRIGHT:
            continue
        if top - low >= 90 and top >= 150:
            if top == r:
                turn = ((g - b) / (top - low)) % 6
            elif top == g:
                turn = (b - r) / (top - low) + 2
            else:
                turn = (r - g) / (top - low) + 4
            hues[int(turn / 6 * 32) % 32] += count
        if count < floor or len(colours) >= MAX_COLOURS:
            continue
        if all(_apart((r, g, b), c) >= _SAME_COLOUR for c in colours):
            colours.append((r, g, b))
    found = []
    for colour in colours:
        nearest = min((_apart(colour, c) for c in colours if c != colour), default=255)
        found.append(Tint(colour, reach=max(24, min(80, nearest // 2))))
    # A gradient (or a background nearly the same) has shades that are close together: one
    # look that keeps them apart, and one that takes them as one.
    found += [Tint(t.rgb) for t in found[:4] if t.reach < 60]
    # A gradient has no single colour that's common enough, but it does have one hue.
    around = [hues[i - 1] + hues[i] + hues[(i + 1) % 32] for i in range(32)]
    best = sorted(range(32), key=lambda i: around[i], reverse=True)
    for i in best[:3]:
        if around[i] >= floor and around[i] >= around[i - 1] and around[i] >= around[(i + 1) % 32]:
            found.append(Tint((0, 0, 0), hue=int((i + 0.5) * 8)))
    return found


@dataclass(frozen=True)
class Row:
    """A place that looks like a number with a % behind it, whatever the font."""

    score: float                        # higher: likelier
    box: tuple[int, int, int, int]
    digits: int                         # high pieces, without the last one (the %)
    point_at: int | None                # digits before the decimal point; None: no point


def number_rows(ink: Image.Image) -> list[Row]:
    """The places in the ink with two to nine pieces in a row, most of them equally high."""
    out = []
    for run, digit_h in FontPercentReader.runs(ink):
        if not 2 <= len(run) <= 9 or digit_h < 8:
            continue
        even = sum(1 for p in run if abs(p.height - digit_h) <= 0.18 * digit_h)
        high = [p.height >= 0.6 * digit_h for p in run]
        if even < 2 or high.count(False) > 1:
            continue
        box = (min(p.x0 for p in run), min(p.y0 for p in run), max(p.x1 for p in run), max(p.y1 for p in run))
        point_at = high.index(False) if False in high else None
        out.append(Row(even / len(run) + min(even, 5) * 0.2, box, high.count(True) - 1, point_at))
    return out


# ---- handing one number to Windows OCR ----

_STRIP_H = 40
_BEFORE, _BETWEEN = "Progress is", "and"
_LOOKALIKES = str.maketrans({
    "O": "0", "o": "0", "D": "0", "Q": "0", "U": "0", "I": "1", "l": "1", "|": "1", "i": "1", "!": "1",
    "s": "5", "S": "5", "z": "2", "Z": "2", "B": "8", "e": "6", "G": "6", "b": "6", "q": "9", "g": "9",
})


_WHOLE_RE = re.compile(r"^(\d{1,3})\.(\d{1,2})%")


# Those words as pictures (width, then its grey pixels packed): black on white, _STRIP_H * 2 high.
# Not drawn here: Pillow's ImageDraw and ImageFont aren't in the apps before 8.8.9, and an
# update pack runs on what those came with.
_WORDS = {
    "Progress is": (281, (
        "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")),
    "and": (97, (
        "eNrtlnlIVEEcxzfbXH1WXu2mFhomlhJWtJGKimJiJGIYhR12WP0hCdEfSYcuRthhokSR+UcHUohQktlhSka3HZRpqSkRimGGeZHrlb72N+/5nJ"
        "m3m/NfIPP9Q3/XzOfNezO/WVHk4uLi4uLimqb6oLFoDwdwAAdMS0DbjdQQf73W3jUw4eQnPHHVUq4D41t2tKfOyTfqVIN60i9ZlpzOO+Gy2Qag"
        "PFyDK/y5CtCVMlNJxzZR029QUh6l1gDd8RpKdjkUoN4bTwv38eHXBDyX+l4F6FuhUauCALQYyKzQMjn8PDUyRgVIRvGg/LddI4MdVel65PqNY4"
        "BZyy1/HLdcKi87FynNkqiMrpqBlry9omOotThmgoID3qFI5sSEYm8iCrzEAKDdnZL/VFpMu5w2L0Sv/pXslghqwE4IJGGB4QCImEhArpKu04Jf"
        "IHu54Lg1K9kn9jRg1Nnia1vxd5YPJbsIQAKW3geBFMke9wGnCMueoAH9eftj/eKJXfUMf8sSANu34m0IrJdfGPpe+OARw9QnuQFK4nCAAU83QS"
        "RCsjPAPk6MPjg1oBFK1uGAODz9CyJrJDsK7MfE6Mp/A8aai/Z6ouOKAw7gJQMQMUq2B9g9xAw/bQDGWquvZGwzKqeSAGTilYMQWYXMITDnUDO5"
        "WgE0moIF6kASgBwbAPS0XtRkPirAZ6oXGVSAszYAbapNZFEQDSh2wCZ3DDPV1DMD0Ao8KUAgBbgjT61dtvHo9dpROKvMAPQNBAqwgAR0uaFmlV"
        "w9qIReMwPQZJofxPx/dCTgDJToHoj0mtgAqH3eJQAfqW1qBD+dKDmN2joTIBvsNGL0BQrgAv4LoiQMQlFMAPS4LgN4eiUFQM23Fq+oQN88jAkg"
        "rgbnEJa9RXdTdGHkYRXy9WhkA5SiLVKmJL/qacBW8N0nb4x786RdG8AGkNqdtlC+EGu8VDfaIxRwv9iHLoeba5UfIIyAdumBQovahjsfJttZuZ"
        "M3y79U/EODfaX8jmjwzWwA8Y0z2Wi8XCiAOZIsmF8iHob/lYwAsW4JPlzfoGp2o1lOWD6rXz5paawA8fexyVa86buVbir2FiQtddPOXRxxpHIY"
        "tRhY9exuVoAo9hQmLhIcvENMtVbbNRcXFxcXF9d/11/4FsMM")),
}


@functools.lru_cache(maxsize=4)
def _word(text: str) -> Image.Image:
    width, packed = _WORDS[text]
    return Image.frombytes("L", (width, _STRIP_H * 2), zlib.decompress(base64.b64decode(packed)))


def strip(ink: Image.Image, row: Row) -> Image.Image:
    """The number as Windows OCR reads it best: in a line of text, twice. On its own it
    finds nothing at all in a short one ("26%") more often than not."""
    number = ink.crop(row.box)
    number = number.resize((max(1, round(number.width * _STRIP_H / number.height)), _STRIP_H), Image.Resampling.BICUBIC)
    parts = [(_word(_BEFORE), 0), (number, _STRIP_H // 2), (_word(_BETWEEN), 0), (number, _STRIP_H // 2)]
    out = Image.new("L", (30 + sum(p.width + 30 for p, _y in parts), _STRIP_H * 2), 255)
    x = 30
    for part, y in parts:
        out.paste(part, (x, y))
        x += part.width + 30
    return out


def number_from_strip(text: str, row: Row) -> tuple[str, bool] | None:
    """(the % as text, whether its % sign was read for sure) from what OCR read in a strip.

    The shapes already said how many digits there are and where the point is, so a read
    with a digit too few ("3.0%" for 33.0%) is never taken for a number. One with more is
    fine if it has a point of its own: digits that touch are one shape."""
    for word in (_BEFORE, _BETWEEN):
        for part in word.split():
            text = text.replace(part, " ", 1)
    if not 1 <= row.digits <= 5 or (row.point_at is not None and not 0 < row.point_at < row.digits):
        return None
    for token in text.split():
        if not any(c.isdigit() for c in token[: row.digits + 1]):
            continue
        plain = token.replace(",", "").replace(".", "").translate(_LOOKALIKES)
        digits, sign = plain[: row.digits], plain[row.digits:]
        whole = _WHOLE_RE.match(token.replace(",", ".").translate(_LOOKALIKES))
        if whole is not None and len(whole.group(1)) + len(whole.group(2)) > row.digits:
            if float(f"{whole.group(1)}.{whole.group(2)}") <= 100.0:
                return f"{whole.group(1)}.{whole.group(2)}%", True
            continue
        if "%" in sign[1:]:     # more digits than shapes, and no point: which are they?
            continue
        sure = "%" in sign or "/" in sign
        if len(digits) < row.digits or not (digits.isascii() and digits.isdigit()) or not (sure or len(sign) >= 2):
            continue
        shown = digits if row.point_at is None else f"{digits[: row.point_at]}.{digits[row.point_at:]}"
        if float(shown) <= 100.0:
            return f"{shown}%", sure
    return None
