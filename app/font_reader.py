"""Read the progress % by matching character shapes instead of guessing with OCR.

Windows OCR sometimes reads GD's outlined digits wrong (7 as 1) or drops the
decimal point. This reader compares each character on screen with known shapes:

1. Seed shapes from Geometry Dash's own fonts (bigFont / Pusab, and the gold one some
   mods change the % to past your best), loaded at runtime from the player's GD
   install, so GD Quiet never ships RobTop's fonts.
2. Learned shapes from the player's own screen. Mods, texture packs and Eclipse
   can change the % font, so whenever OCR reads the % and the value continues
   smoothly from the previous frame (so it's almost certainly right), the shape
   of each character is saved. Learned shapes match the real font, size and
   outline exactly and are tried before the seed shapes. A font that changes during
   a run is learned next to the first one, so going back to it still works.

The game's other fonts (gjFont01 to 59: mods let players pick one) are only loaded, on
a thread of their own, once a number shows up on the screen that none of these fit.

It only answers when every character matches confidently and the result is a
valid percentage; otherwise it returns None and the caller uses OCR instead.
"""

from __future__ import annotations

import re
import threading
from dataclasses import dataclass, field
from pathlib import Path

from PIL import Image, ImageChops, ImageStat

GLYPHS = "0123456789.%"
_NORM_W, _NORM_H = 24, 30
_FONT_SIZES = ("-uhd", "-hd", "")
_FONTS = ("bigFont", "goldFont")   # the % is in the first one; mods change it to the other
_PERCENT_TEXT_RE = re.compile(r"^(\d{1,3})(?:\.(\d{1,2}))?%$")
_FILL_LUM = 200
_FILL_ALPHA = 200
_GOLD_LUM = 130     # the gold font's fill goes down to a dark orange


def _normalise(mask: Image.Image) -> Image.Image:
    return mask.resize((_NORM_W, _NORM_H), Image.Resampling.BILINEAR)


def _agreement(a: Image.Image, b: Image.Image) -> float:
    """1.0 for identical masks, lower the more pixels differ."""
    return 1.0 - ImageStat.Stat(ImageChops.difference(a, b)).mean[0] / 255.0


@dataclass
class _Shape:
    mask: Image.Image   # normalised 'L' mask, 255 = character fill
    aspect: float       # width / height of the fill
    rel_height: float   # fill height / digit height


@dataclass
class _Piece:
    x0: int
    x1: int
    y0: int
    y1: int
    mask: Image.Image   # cropped fill mask (not normalised)
    norm: Image.Image | None = None     # normalised, once it was compared with something

    @property
    def height(self) -> int:
        return self.y1 - self.y0


@dataclass
class FontPercentReader:
    seeds: dict[str, _Shape] = field(default_factory=dict)
    more_seeds: list[dict[str, _Shape]] = field(default_factory=list)   # the game's other fonts
    learned: dict[str, list[_Shape]] = field(default_factory=dict)

    MAX_LEARNED = 6         # examples kept per character
    MIN_SEED_SCORE = 0.80   # a seed (GD font) match must be at least this good
    MIN_LEARNED_SCORE = 0.86
    MIN_PARTLY_LEARNED = 0.95   # some digits not seen yet: a 6 looks a lot like the 0 it does know
    MIN_MARGIN = 0.03       # ...and beat the next-best character by this much
    SAME_SHAPE = 0.97       # a shape this close to a learned one isn't learned again
    MAX_RUNS = 6            # places in a picture that are tried, from the right
    MAX_MORE = 3            # other fonts kept close at hand once they were seen

    def __post_init__(self) -> None:
        self._lock = threading.Lock()
        self.folder: Path | None = None     # the game's, for its other fonts
        self.spare: list[dict[str, _Shape]] = []
        self._spare_asked = False

    # ---- loading the GD font ----

    @classmethod
    def from_font_files(cls, fnt_path: Path, png_path: Path, fill_lum: int = _FILL_LUM) -> "FontPercentReader":
        reader = cls()
        try:
            atlas = Image.open(png_path).convert("RGBA")
            chars: dict[str, dict[str, int]] = {}
            for line in fnt_path.read_text(encoding="utf-8", errors="replace").splitlines():
                if line.startswith("char id="):
                    fields = {k: int(v) for k, v in re.findall(r"(\w+)=(-?\d+)", line)}
                    if chr(fields["id"]) in GLYPHS:
                        chars[chr(fields["id"])] = fields
            masks: dict[str, Image.Image] = {}
            for ch, f in chars.items():
                glyph = atlas.crop((f["x"], f["y"], f["x"] + f["width"], f["y"] + f["height"]))
                lum = glyph.convert("L").point([255 if v > fill_lum else 0 for v in range(256)])
                alpha = glyph.getchannel("A").point([255 if v > _FILL_ALPHA else 0 for v in range(256)])
                fill = ImageChops.multiply(lum, alpha)
                box = fill.getbbox()
                if box:
                    masks[ch] = fill.crop(box)
            digits = [masks[d].height for d in "0123456789" if d in masks]
            digit_h = sum(digits) / len(digits) if digits else 1.0
            reader.seeds = {
                ch: _Shape(_normalise(m), m.width / max(1, m.height), m.height / digit_h) for ch, m in masks.items()
            }
        except Exception:
            reader.seeds = {}
        return reader

    @classmethod
    def from_game_folder(cls, game_dir: Path | None) -> "FontPercentReader":
        if game_dir is not None:
            resources = game_dir / "Resources"
            found: list[dict[str, _Shape]] = []
            for font in _FONTS:
                for size in _FONT_SIZES:
                    fnt, png = resources / f"{font}{size}.fnt", resources / f"{font}{size}.png"
                    if fnt.is_file() and png.is_file():
                        seeds = cls.from_font_files(fnt, png, _GOLD_LUM if font == "goldFont" else _FILL_LUM).seeds
                        if seeds:
                            found.append(seeds)
                            break
            if found:
                return cls(seeds=found[0], more_seeds=found[1:])
        return cls()

    def want_spare(self) -> None:
        """Load the game's other fonts in the background (once; about 1.5 s for all of them)."""
        if self._spare_asked or self.folder is None:
            return
        self._spare_asked = True
        threading.Thread(target=self._load_spare, daemon=True).start()

    def _load_spare(self) -> None:
        self.spare = spare_fonts(self.folder) if self.folder is not None else []

    # ---- segmenting the screen ----

    @staticmethod
    def _pieces(ink: Image.Image) -> list[_Piece]:
        """Split the text into characters by gaps between their fills."""
        binary = ink.point([255 if v < 128 else 0 for v in range(256)])  # 255 = text fill
        columns = binary.resize((binary.width, 1), Image.Resampling.BOX).tobytes()
        spans: list[tuple[int, int]] = []
        start = None
        for x, v in enumerate(columns):
            if v > 0 and start is None:
                start = x
            elif v == 0 and start is not None:
                spans.append((start, x))
                start = None
        if start is not None:
            spans.append((start, binary.width))
        pieces = []
        for x0, x1 in spans:
            column = binary.crop((x0, 0, x1, binary.height))
            box = column.getbbox()
            if box is None:
                continue
            mask = column.crop((0, box[1], x1 - x0, box[3]))
            if mask.width * mask.height >= 6:
                pieces.append(_Piece(x0, x1, box[1], box[3], mask))
        return pieces

    @classmethod
    def runs(cls, ink: Image.Image) -> list[tuple[list[_Piece], float]]:
        """Every row of text-like pieces that could be the %, from the right, with its digit
        height. Decorations next to the % make rows of their own."""
        left = cls._pieces(ink)
        out: list[tuple[list[_Piece], float]] = []
        while len(left) >= 2 and len(out) < cls.MAX_RUNS:
            run, digit_h = cls._number_run(left)
            if not run:
                break
            if len(run) >= 2 and digit_h >= 6:
                out.append((run, digit_h))
            left = [p for p in left if p.x1 <= run[0].x0]
        return out

    @staticmethod
    def _number_run(pieces: list[_Piece]) -> tuple[list[_Piece], float]:
        """The right-most run of text-like pieces (the % reading) and the digit height."""
        texty = [p for p in pieces if p.mask.width <= 2.6 * max(p.height, 1)]
        if not texty:
            return [], 0.0
        tallest = max(p.height for p in texty)
        tall = sorted(p.height for p in texty if p.height >= 0.5 * tallest)
        digit_h = float(tall[len(tall) // 2])
        texty = [p for p in texty if p.height <= 1.6 * digit_h]
        run: list[_Piece] = []
        for p in reversed(texty):
            if run and run[-1].x0 - p.x1 > 0.9 * digit_h:
                break
            if run and p.height >= 0.5 * digit_h and abs(p.y1 - run[-1].y1) > 0.35 * digit_h:
                break  # not on the same baseline
            run.append(p)
        run.reverse()
        return run, digit_h

    # ---- matching ----

    @staticmethod
    def _score(norm: Image.Image, piece: _Piece, digit_h: float, shape: _Shape) -> float:
        """How well a piece (`norm`: its mask, normalised) fits a shape; 1.0 is perfect."""
        aspect = piece.mask.width / max(1, piece.mask.height)
        return (
            _agreement(norm, shape.mask)
            - 0.25 * abs(aspect - shape.aspect) / max(shape.aspect, 0.3)
            - 0.5 * abs(piece.height / max(1.0, digit_h) - shape.rel_height)
        )

    def _classify(
        self, piece: _Piece, digit_h: float, learned: dict[str, list[_Shape]], seeds: dict[str, _Shape]
    ) -> tuple[str, float, float, bool]:
        """(char, score, margin over the next-best char, matched a learned shape)."""
        if piece.norm is None:
            piece.norm = _normalise(piece.mask)
        norm = piece.norm
        per_char: dict[str, tuple[float, bool]] = {}
        for ch in GLYPHS:
            shapes = learned.get(ch)
            from_learned = bool(shapes)
            if not shapes:
                seed = seeds.get(ch)
                if seed is None:
                    continue
                shapes = [seed]
            best = max(self._score(norm, piece, digit_h, s) for s in shapes)
            per_char[ch] = (best, from_learned)
        if len(per_char) < 2:
            return "", 0.0, 0.0, False
        ranked = sorted(per_char.items(), key=lambda kv: kv[1][0], reverse=True)
        ch, (score, from_learned) = ranked[0]
        score2 = ranked[1][1][0]
        return ch, score, score - score2, from_learned

    def read(self, ink: Image.Image) -> tuple[str, tuple[int, int, int, int]] | None:
        """Read "12.34%" from an ink image (dark text on white, as made by
        screen_reader._extract_ink). Returns (text, bbox) or None when unsure."""
        if ink.width < 8 or ink.height < 6 or not (self.seeds or self.learned):
            return None
        with self._lock:
            learned = {ch: list(shapes) for ch, shapes in self.learned.items() if shapes}
        # What was learned on the screen first, then each of the game's fonts on its own:
        # the % can be in another font than the one learned (some mods change it past your best).
        fonts = ([(learned, self.seeds)] if learned else []) + [({}, s) for s in (self.seeds, *self.more_seeds) if s]
        for run, digit_h in self.runs(ink):
            for shapes, seeds in fonts:
                found = self._read_run(run, digit_h, shapes, seeds)
                if found is not None:
                    return found[0], found[1]
        return None

    def read_spare(self, ink: Image.Image) -> tuple[str, tuple[int, int, int, int]] | None:
        """Like read(), with the game's other fonts: the one that fits best. It's kept with
        the known ones, so this is only needed once for each font."""
        if not self.spare:
            return None
        for run, digit_h in self.runs(ink)[:2]:
            fits = []
            last = run[-1]
            norm = _normalise(last.mask)
            for seeds in self.spare:
                # Its % sign first: most fonts are out after that one look.
                if self._score(norm, last, digit_h, seeds["%"]) < self.MIN_SEED_SCORE:
                    continue
                found = self._read_run(run, digit_h, {}, seeds)
                if found is not None:
                    fits.append((found[2], found, seeds))
            if fits:
                _score, found, seeds = max(fits, key=lambda f: f[0])
                self.more_seeds = [seeds, *(s for s in self.more_seeds if s is not seeds)][: self.MAX_MORE]
                return found[0], found[1]
        return None

    def _read_run(
        self, run: list[_Piece], digit_h: float, learned: dict[str, list[_Shape]], seeds: dict[str, _Shape]
    ) -> tuple[str, tuple[int, int, int, int], float] | None:
        """(text, where, how well it fits on average), or None when unsure."""
        chars = []
        total = 0.0
        all_known = all(learned.get(d) for d in "0123456789")
        least = self.MIN_LEARNED_SCORE if all_known else self.MIN_PARTLY_LEARNED
        for piece in run:
            ch, score, margin, from_learned = self._classify(piece, digit_h, learned, seeds)
            floor = least if from_learned else self.MIN_SEED_SCORE
            if not ch or score < floor or margin < self.MIN_MARGIN:
                return None
            chars.append(ch)
            total += score
        text = "".join(chars)
        if _PERCENT_TEXT_RE.match(text) is None or float(text[:-1]) > 100.0:
            return None
        bbox = (min(p.x0 for p in run), min(p.y0 for p in run), max(p.x1 for p in run), max(p.y1 for p in run))
        return text, bbox, total / len(run)

    # ---- learning the on-screen font ----

    def learn(self, ink: Image.Image, text: str) -> bool:
        """Save the on-screen shape of each character of a reading known to be right."""
        if _PERCENT_TEXT_RE.match(text) is None:
            return False
        run, digit_h = self._number_run(self._pieces(ink))
        if len(run) != len(text) or digit_h < 6:
            return False
        with self._lock:
            for piece, ch in zip(run, text):
                shapes = self.learned.setdefault(ch, [])
                mask = _normalise(piece.mask)
                # Known already: leave the room for the same character in another font.
                if len(shapes) > 1 and any(_agreement(mask, s.mask) >= self.SAME_SHAPE for s in shapes):
                    continue
                shapes.append(_Shape(mask, piece.mask.width / max(1, piece.mask.height), piece.height / digit_h))
                del shapes[: -self.MAX_LEARNED]
        return True

    def forget_learned(self) -> None:
        with self._lock:
            self.learned = {}

    @property
    def learned_chars(self) -> str:
        with self._lock:
            return "".join(ch for ch in GLYPHS if self.learned.get(ch))


# ---- finding the game's font ----

_cache_lock = threading.Lock()
_seed_cache: dict[str, FontPercentReader] = {}
_spare_lock = threading.Lock()
_spare_cache: dict[str, list[dict[str, _Shape]]] = {}


def spare_fonts(folder: Path) -> list[dict[str, _Shape]]:
    """The shapes of every other font in the game's folder that has all it takes for a %."""
    with _spare_lock:
        key = str(folder)
        if key not in _spare_cache:
            found = []
            for fnt in sorted((folder / "Resources").glob("gjFont??-uhd.fnt")):
                seeds = FontPercentReader.from_font_files(fnt, fnt.with_suffix(".png"), _GOLD_LUM).seeds
                if len(seeds) == len(GLYPHS):
                    found.append(seeds)
            _spare_cache[key] = found
        return _spare_cache[key]


def game_folder_for_process(process_name: str) -> Path | None:
    try:
        import psutil

        target = (process_name or "").strip().lower()
        for proc in psutil.process_iter(["name", "exe"]):
            if (proc.info.get("name") or "").lower() == target and proc.info.get("exe"):
                return Path(proc.info["exe"]).parent
    except Exception:
        pass
    return None


def reader_for_process(process_name: str) -> FontPercentReader:
    """A fresh reader seeded from the running game's font (seed shapes are cached)."""
    folder = game_folder_for_process(process_name)
    key = str(folder) if folder else ""
    with _cache_lock:
        if key not in _seed_cache:
            _seed_cache[key] = FontPercentReader.from_game_folder(folder)
        seeded = _seed_cache[key]
    reader = FontPercentReader(seeds=dict(seeded.seeds), more_seeds=list(seeded.more_seeds))
    reader.folder = folder
    return reader
