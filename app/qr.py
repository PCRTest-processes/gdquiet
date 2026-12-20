"""QR codes for Settings > Phone remote (the link to scan), made here on this PC: the link
holds the remote's private key, so it never goes to a QR website or service.

The standard QR Code (ISO/IEC 18004) in byte mode: the text as UTF-8, Reed-Solomon error
correction (level M: a quarter of the code can be unreadable), the smallest version that
fits, and the mask with the lowest penalty. `matrix()` gives the modules, `svg()` a picture.
tests/test_qr.py checks every version and mask against another QR library."""

from __future__ import annotations

# Error-correction codewords per block, and the number of blocks, for versions 1-40.
# Index 0 is unused (there's no version 0). Levels in the order L, M, Q, H.
_ECC_PER_BLOCK = {
    "L": (0, 7, 10, 15, 20, 26, 18, 20, 24, 30, 18, 20, 24, 26, 30, 22, 24, 28, 30, 28, 28, 28, 28, 30, 30, 26, 28, 30,
          30, 30, 30, 30, 30, 30, 30, 30, 30, 30, 30, 30, 30),
    "M": (0, 10, 16, 26, 18, 24, 16, 18, 22, 22, 26, 30, 22, 22, 24, 24, 28, 28, 26, 26, 26, 26, 28, 28, 28, 28, 28, 28,
          28, 28, 28, 28, 28, 28, 28, 28, 28, 28, 28, 28, 28),
    "Q": (0, 13, 22, 18, 26, 18, 24, 18, 22, 20, 24, 28, 26, 24, 20, 30, 24, 28, 28, 26, 30, 28, 30, 30, 30, 30, 28, 30,
          30, 30, 30, 30, 30, 30, 30, 30, 30, 30, 30, 30, 30),
    "H": (0, 17, 28, 22, 16, 22, 28, 26, 26, 24, 28, 24, 28, 22, 24, 24, 30, 28, 28, 26, 28, 30, 24, 30, 30, 30, 30, 30,
          30, 30, 30, 30, 30, 30, 30, 30, 30, 30, 30, 30, 30),
}
_BLOCKS = {
    "L": (0, 1, 1, 1, 1, 1, 2, 2, 2, 2, 4, 4, 4, 4, 4, 6, 6, 6, 6, 7, 8, 8, 9, 9, 10, 12, 12, 12, 13, 14, 15, 16, 17, 18,
          19, 19, 20, 21, 22, 24, 25),
    "M": (0, 1, 1, 1, 2, 2, 4, 4, 4, 5, 5, 5, 8, 9, 9, 10, 10, 11, 13, 14, 16, 17, 17, 18, 20, 21, 23, 25, 26, 28, 29, 31,
          33, 35, 37, 38, 40, 43, 45, 47, 49),
    "Q": (0, 1, 1, 2, 2, 4, 4, 6, 6, 8, 8, 8, 10, 12, 16, 12, 17, 16, 18, 21, 20, 23, 23, 25, 27, 29, 34, 34, 35, 38, 40,
          43, 45, 48, 51, 53, 56, 59, 62, 65, 68),
    "H": (0, 1, 1, 2, 4, 4, 4, 5, 6, 8, 8, 11, 11, 16, 16, 18, 16, 19, 21, 25, 25, 25, 34, 30, 32, 35, 37, 40, 42, 45, 48,
          51, 54, 57, 60, 63, 66, 70, 74, 77, 81),
}
_FORMAT_BITS = {"L": 1, "M": 0, "Q": 3, "H": 2}


def _gf_mul(x: int, y: int) -> int:
    """Multiply in GF(2^8) with the QR polynomial x^8 + x^4 + x^3 + x^2 + 1."""
    z = 0
    for i in reversed(range(8)):
        z = (z << 1) ^ ((z >> 7) * 0x11D)
        z ^= ((y >> i) & 1) * x
    return z


def _rs_divisor(degree: int) -> list[int]:
    result = [0] * (degree - 1) + [1]
    root = 1
    for _ in range(degree):
        for j in range(degree):
            result[j] = _gf_mul(result[j], root)
            if j + 1 < degree:
                result[j] ^= result[j + 1]
        root = _gf_mul(root, 0x02)
    return result


def _rs_remainder(data: list[int], divisor: list[int]) -> list[int]:
    result = [0] * len(divisor)
    for b in data:
        factor = b ^ result.pop(0)
        result.append(0)
        for i, coef in enumerate(divisor):
            result[i] ^= _gf_mul(coef, factor)
    return result


def _raw_modules(ver: int) -> int:
    """Modules left for data and error correction once the fixed patterns are drawn."""
    result = (16 * ver + 128) * ver + 64
    if ver >= 2:
        align = ver // 7 + 2
        result -= (25 * align - 10) * align - 55
        if ver >= 7:
            result -= 36
    return result


def _data_codewords(ver: int, ecl: str) -> int:
    return _raw_modules(ver) // 8 - _ECC_PER_BLOCK[ecl][ver] * _BLOCKS[ecl][ver]


def _alignment_positions(ver: int, size: int) -> list[int]:
    if ver == 1:
        return []
    count = ver // 7 + 2
    step = (ver * 8 + count * 3 + 5) // (count * 4 - 4) * 2
    return sorted([size - 7 - i * step for i in range(count - 1)] + [6])


def format_bits(ecl: str, mask: int) -> int:
    """The 15 format bits (error level and mask, BCH-protected, XOR-masked)."""
    data = _FORMAT_BITS[ecl] << 3 | mask
    rem = data
    for _ in range(10):
        rem = (rem << 1) ^ ((rem >> 9) * 0x537)
    return (data << 10 | rem) ^ 0x5412


def version_bits(ver: int) -> int:
    """The 18 version bits (versions 7 and up)."""
    rem = ver
    for _ in range(12):
        rem = (rem << 1) ^ ((rem >> 11) * 0x1F25)
    return ver << 12 | rem


class _Code:
    def __init__(self, ver: int, ecl: str) -> None:
        self.ver, self.ecl = ver, ecl
        self.size = ver * 4 + 17
        self.dark = [[False] * self.size for _ in range(self.size)]
        self.fixed = [[False] * self.size for _ in range(self.size)]

    def put(self, x: int, y: int, dark: bool) -> None:
        self.dark[y][x] = dark
        self.fixed[y][x] = True

    def draw_patterns(self) -> None:
        size = self.size
        for i in range(size):   # timing patterns
            self.put(6, i, i % 2 == 0)
            self.put(i, 6, i % 2 == 0)
        for cx, cy in ((3, 3), (size - 4, 3), (3, size - 4)):   # finder patterns and their separators
            for dy in range(-4, 5):
                for dx in range(-4, 5):
                    x, y = cx + dx, cy + dy
                    if 0 <= x < size and 0 <= y < size:
                        self.put(x, y, max(abs(dx), abs(dy)) not in (2, 4))
        pos = _alignment_positions(self.ver, size)
        last = len(pos) - 1
        for i, ax in enumerate(pos):
            for j, ay in enumerate(pos):
                if (i, j) in ((0, 0), (0, last), (last, 0)):
                    continue   # (where the finder patterns are)
                for dy in range(-2, 3):
                    for dx in range(-2, 3):
                        self.put(ax + dx, ay + dy, max(abs(dx), abs(dy)) != 1)
        self.draw_format(0)   # (reserved now, the real mask's bits drawn at the end)
        if self.ver >= 7:
            bits = version_bits(self.ver)
            for i in range(18):
                bit = (bits >> i) & 1 != 0
                a, b = size - 11 + i % 3, i // 3
                self.put(a, b, bit)
                self.put(b, a, bit)

    def draw_format(self, mask: int) -> None:
        bits = format_bits(self.ecl, mask)
        size = self.size

        def bit(i: int) -> bool:
            return (bits >> i) & 1 != 0

        for i in range(6):
            self.put(8, i, bit(i))
        self.put(8, 7, bit(6))
        self.put(8, 8, bit(7))
        self.put(7, 8, bit(8))
        for i in range(9, 15):
            self.put(14 - i, 8, bit(i))
        for i in range(8):
            self.put(size - 1 - i, 8, bit(i))
        for i in range(8, 15):
            self.put(8, size - 15 + i, bit(i))
        self.put(8, size - 8, True)   # (the one always-dark module)

    def draw_codewords(self, data: list[int]) -> None:
        size = self.size
        i = 0
        right = size - 1
        while right >= 1:
            if right == 6:
                right = 5   # (the vertical timing pattern's column is skipped)
            for vert in range(size):
                for j in range(2):
                    x = right - j
                    upward = (right + 1) & 2 == 0
                    y = size - 1 - vert if upward else vert
                    if not self.fixed[y][x] and i < len(data) * 8:
                        self.dark[y][x] = (data[i >> 3] >> (7 - (i & 7))) & 1 != 0
                        i += 1
            right -= 2

    def apply_mask(self, mask: int) -> None:
        tests = (
            lambda x, y: (x + y) % 2 == 0,
            lambda x, y: y % 2 == 0,
            lambda x, y: x % 3 == 0,
            lambda x, y: (x + y) % 3 == 0,
            lambda x, y: (x // 3 + y // 2) % 2 == 0,
            lambda x, y: x * y % 2 + x * y % 3 == 0,
            lambda x, y: (x * y % 2 + x * y % 3) % 2 == 0,
            lambda x, y: ((x + y) % 2 + x * y % 3) % 2 == 0,
        )
        test = tests[mask]
        for y in range(self.size):
            for x in range(self.size):
                if not self.fixed[y][x] and test(x, y):
                    self.dark[y][x] = not self.dark[y][x]

    def penalty(self) -> int:
        """The standard's four penalty rules (a lower score scans more easily)."""
        size, dark = self.size, self.dark
        score = 0
        lines = [row for row in dark] + [[dark[y][x] for y in range(size)] for x in range(size)]
        finder_like = ([True, False, True, True, True, False, True, False, False, False, False],
                       [False, False, False, False, True, False, True, True, True, False, True])
        for line in lines:
            run, prev = 0, None
            for cell in line + [None]:
                if cell == prev:
                    run += 1
                else:
                    if prev is not None and run >= 5:
                        score += 3 + (run - 5)
                    run, prev = 1, cell
            for start in range(size - 10):
                if line[start:start + 11] in finder_like:
                    score += 40
        for y in range(size - 1):
            for x in range(size - 1):
                c = dark[y][x]
                if c == dark[y][x + 1] == dark[y + 1][x] == dark[y + 1][x + 1]:
                    score += 3
        total = size * size
        darks = sum(sum(row) for row in dark)
        score += 10 * (abs(darks * 20 - total * 10) // total)
        return score


def _codewords(text: str, ecl: str, min_version: int = 1) -> tuple[int, list[int]]:
    """The smallest version (from `min_version`) the text fits in, and its codewords."""
    data = text.encode("utf-8")
    for ver in range(min_version, 41):
        count_bits = 8 if ver <= 9 else 16
        capacity = _data_codewords(ver, ecl) * 8
        if 4 + count_bits + len(data) * 8 <= capacity:
            break
    else:
        raise ValueError("too long for a QR code")
    bits: list[int] = []

    def add(value: int, length: int) -> None:
        bits.extend((value >> i) & 1 for i in reversed(range(length)))

    add(0b0100, 4)            # byte mode
    add(len(data), count_bits)
    for b in data:
        add(b, 8)
    add(0, min(4, capacity - len(bits)))   # terminator
    add(0, -len(bits) % 8)
    pad = 0xEC
    while len(bits) < capacity:
        add(pad, 8)
        pad ^= 0xEC ^ 0x11
    words = [int("".join(map(str, bits[i:i + 8])), 2) for i in range(0, len(bits), 8)]

    # Split into blocks, add each block's error correction, and interleave.
    blocks_n = _BLOCKS[ecl][ver]
    ecc_len = _ECC_PER_BLOCK[ecl][ver]
    raw = _raw_modules(ver) // 8
    short_blocks = blocks_n - raw % blocks_n
    short_len = raw // blocks_n
    divisor = _rs_divisor(ecc_len)
    blocks: list[list[int]] = []
    k = 0
    for i in range(blocks_n):
        dat = words[k:k + short_len - ecc_len + (0 if i < short_blocks else 1)]
        k += len(dat)
        ecc = _rs_remainder(dat, divisor)
        if i < short_blocks:
            dat = dat + [0]
        blocks.append(dat + ecc)
    out: list[int] = []
    for i in range(len(blocks[0])):
        for j, block in enumerate(blocks):
            if i != short_len - ecc_len or j >= short_blocks:
                out.append(block[i])
    return ver, out


def matrix(text: str, ecl: str = "M", mask: int | None = None, version: int | None = None) -> list[list[bool]]:
    """The QR code's modules for `text`: rows of True (dark) / False. `mask` and `version`
    are chosen when not given (only the tests give them)."""
    ver, data = _codewords(text, ecl, version or 1)
    if version is not None and ver != version:
        raise ValueError("the text doesn't fit in that version")
    best: _Code | None = None
    best_score = 0
    for m in ([mask] if mask is not None else range(8)):
        code = _Code(ver, ecl)
        code.draw_patterns()
        code.draw_codewords(data)
        code.apply_mask(m)
        code.draw_format(m)
        score = code.penalty() if mask is None else 0
        if best is None or score < best_score:
            best, best_score = code, score
    assert best is not None
    return best.dark


def svg(text: str, border: int = 4) -> str:
    """The QR code as an SVG picture: dark modules on white, with the quiet zone round it
    that scanners need. Its parts have classes for a page to color them its own way: the
    background "qr-bg", the three corner squares "qr-eye" and the rest "qr-on"."""
    modules = matrix(text)
    n = len(modules)
    size = n + border * 2

    def eye(x: int, y: int) -> bool:   # (in one of the three 7x7 corner squares)
        return (x < 7 or x >= n - 7) and y < 7 or x < 7 and y >= n - 7

    parts: dict[bool, list[str]] = {False: [], True: []}
    for y, row in enumerate(modules):
        x = 0
        while x < n:
            if not row[x]:
                x += 1
                continue
            kind = eye(x, y)
            run = 1
            while x + run < n and row[x + run] and eye(x + run, y) == kind:
                run += 1
            parts[kind].append(f"M{x + border},{y + border}h{run}v1h-{run}z")   # (a run of dark modules)
            x += run
    return (f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {size} {size}" shape-rendering="crispEdges">'
            f'<rect class="qr-bg" width="{size}" height="{size}" fill="#fff"/>'
            f'<path class="qr-on" d="{"".join(parts[False])}" fill="#000"/>'
            f'<path class="qr-eye" d="{"".join(parts[True])}" fill="#000"/></svg>')
