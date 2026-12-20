"""app/qr.py: the Phone remote's QR code, checked against the QR standard's published
values and by reading every code back (a small decoder here, with its own error-correction
math), for each version a phone link can need and every mask."""

from __future__ import annotations

import re
import sys
import unittest
from pathlib import Path

APP_DIR = Path(__file__).resolve().parent.parent / "app"
sys.path.insert(0, str(APP_DIR))
import _isolation  # noqa: E402,F401

import qr  # noqa: E402

# The standard's format information strings (error level, mask) -> 15 bits.
FORMAT_TABLE = {
    "L": ["111011111000100", "111001011110011", "111110110101010", "111100010011101",
          "110011000101111", "110001100011000", "110110001000001", "110100101110110"],
    "M": ["101010000010010", "101000100100101", "101111001111100", "101101101001011",
          "100010111111001", "100000011001110", "100111110010111", "100101010100000"],
    "Q": ["011010101011111", "011000001101000", "011111100110001", "011101000000110",
          "010010010110100", "010000110000011", "010111011011010", "010101111101101"],
    "H": ["001011010001001", "001001110111110", "001110011100111", "001100111010000",
          "000011101100010", "000001001010101", "000110100001100", "000100000111011"],
}
VERSION_TABLE = {7: 0x07C94, 8: 0x085BC, 9: 0x09A99, 10: 0x0A4D3}
# Data codewords at level M, versions 1-10.
M_DATA_CODEWORDS = {1: 16, 2: 28, 3: 44, 4: 64, 5: 86, 6: 108, 7: 124, 8: 154, 9: 182, 10: 216}


def gf_pow2(n: int) -> int:
    v = 1
    for _ in range(n):
        v = qr._gf_mul(v, 2)
    return v


def syndromes_zero(codeword: list[int], ecc_len: int) -> bool:
    """A Reed-Solomon codeword is valid when it evaluates to 0 at alpha^0 .. alpha^(n-1)
    (Horner's rule: a separate path from the encoder's division)."""
    for i in range(ecc_len):
        a = gf_pow2(i)
        s = 0
        for c in codeword:
            s = qr._gf_mul(s, a) ^ c
        if s:
            return False
    return True


def read_back(modules: list[list[bool]]) -> tuple[str, str, int]:
    """Decode a QR code drawn by qr.matrix: (text, error level, mask). Fails on any error."""
    size = len(modules)
    ver = (size - 17) // 4
    bits = 0
    for i in range(6):
        bits |= modules[i][8] << i
    bits |= modules[7][8] << 6
    bits |= modules[8][8] << 7
    bits |= modules[8][7] << 8
    for i in range(9, 15):
        bits |= modules[8][14 - i] << i
    found = [(ecl, m) for ecl in FORMAT_TABLE for m in range(8) if int(FORMAT_TABLE[ecl][m], 2) == bits]
    assert len(found) == 1, f"no valid format bits: {bits:015b}"
    ecl, mask = found[0]
    second = 0
    for i in range(8):
        second |= modules[8][size - 1 - i] << i
    for i in range(8, 15):
        second |= modules[size - 15 + i][8] << i
    assert second == bits, "the two copies of the format bits differ"
    assert modules[size - 8][8], "the dark module is missing"
    # The fixed parts, from a blank code of the same version (patterns only).
    blank = qr._Code(ver, ecl)
    blank.draw_patterns()
    masks = [
        lambda x, y: (x + y) % 2 == 0, lambda x, y: y % 2 == 0, lambda x, y: x % 3 == 0,
        lambda x, y: (x + y) % 3 == 0, lambda x, y: (x // 3 + y // 2) % 2 == 0,
        lambda x, y: x * y % 2 + x * y % 3 == 0, lambda x, y: (x * y % 2 + x * y % 3) % 2 == 0,
        lambda x, y: ((x + y) % 2 + x * y % 3) % 2 == 0,
    ]
    stream: list[int] = []
    right = size - 1
    while right >= 1:
        if right == 6:
            right = 5
        for vert in range(size):
            for j in range(2):
                x = right - j
                y = size - 1 - vert if (right + 1) & 2 == 0 else vert
                if not blank.fixed[y][x]:
                    stream.append(int(modules[y][x] ^ masks[mask](x, y)))
        right -= 2
    raw = qr._raw_modules(ver) // 8
    words = [int("".join(map(str, stream[i * 8:i * 8 + 8])), 2) for i in range(raw)]
    # Undo the interleaving, then check each block's error correction.
    blocks_n, ecc_len = qr._BLOCKS[ecl][ver], qr._ECC_PER_BLOCK[ecl][ver]
    short_blocks = blocks_n - raw % blocks_n
    short_data = raw // blocks_n - ecc_len
    sizes = [short_data + (0 if b < short_blocks else 1) for b in range(blocks_n)]
    blocks: list[list[int]] = [[] for _ in range(blocks_n)]
    k = 0
    for i in range(max(sizes)):
        for b in range(blocks_n):
            if i < sizes[b]:
                blocks[b].append(words[k])
                k += 1
    for i in range(ecc_len):
        for b in range(blocks_n):
            blocks[b].append(words[k])
            k += 1
    data: list[int] = []
    for b, block in enumerate(blocks):
        assert syndromes_zero(block, ecc_len), f"block {b}'s error correction doesn't check out"
        data += block[:sizes[b]]
    bitstr = "".join(format(w, "08b") for w in data)
    assert bitstr[:4] == "0100", "not byte mode"
    count_bits = 8 if ver <= 9 else 16
    n = int(bitstr[4:4 + count_bits], 2)
    start = 4 + count_bits
    text = bytes(int(bitstr[start + i * 8:start + i * 8 + 8], 2) for i in range(n)).decode("utf-8")
    return text, ecl, mask


class QrStandardTests(unittest.TestCase):
    def test_format_bits_match_the_standard(self) -> None:
        for ecl, rows in FORMAT_TABLE.items():
            for mask, want in enumerate(rows):
                self.assertEqual(format(qr.format_bits(ecl, mask), "015b"), want, (ecl, mask))

    def test_version_bits_match_the_standard(self) -> None:
        for ver, want in VERSION_TABLE.items():
            self.assertEqual(qr.version_bits(ver), want, ver)

    def test_data_capacity_matches_the_standard(self) -> None:
        for ver, want in M_DATA_CODEWORDS.items():
            self.assertEqual(qr._data_codewords(ver, "M"), want, ver)

    def test_error_correction_matches_the_published_example(self) -> None:
        # "HELLO WORLD", version 1-M: its data codewords and their 10 error-correction ones.
        data = [32, 91, 11, 120, 209, 114, 220, 77, 67, 64, 236, 17, 236, 17, 236, 17]
        self.assertEqual(qr._rs_remainder(data, qr._rs_divisor(10)), [196, 35, 39, 119, 235, 215, 231, 226, 93, 23])

    def test_alignment_patterns_where_the_standard_puts_them(self) -> None:
        self.assertEqual(qr._alignment_positions(2, 25), [6, 18])
        self.assertEqual(qr._alignment_positions(7, 45), [6, 22, 38])
        self.assertEqual(qr._alignment_positions(10, 57), [6, 28, 50])


class QrReadBackTests(unittest.TestCase):
    def test_every_version_and_mask_reads_back(self) -> None:
        texts = ["http://192.168.1.5:8766/r/" + "Ab9_-" * 7 + "x/", "hi", "é ü ✓"]
        for text in texts:
            first = len(qr.matrix(text)) // 4 - 4
            for ver in range(first, 11):
                for mask in range(8):
                    modules = qr.matrix(text, mask=mask, version=ver)
                    self.assertEqual(len(modules), ver * 4 + 17)
                    self.assertEqual(read_back(modules), (text, "M", mask), (text, ver, mask))

    def test_the_chosen_code_reads_back_and_a_phone_link_is_small(self) -> None:
        link = "http://192.168.100.200:65535/r/" + "k" * 32 + "/"
        modules = qr.matrix(link)
        self.assertLessEqual(len(modules), 37)          # version 5 or smaller: easy to scan
        self.assertEqual(read_back(modules)[0], link)

    def test_svg(self) -> None:
        out = qr.svg("hi")
        self.assertTrue(out.startswith('<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 29 29"'))
        self.assertIn('fill="#fff"', out)                # a white background and quiet zone

    def test_svg_draws_the_matrix(self) -> None:
        text = "http://192.168.1.23:8765/r/abcdefghijklmnopqrstuvwxyzAB/"
        modules = qr.matrix(text)
        size = len(modules)
        drawn = [[False] * size for _ in range(size)]
        for x, y, run in re.findall(r"M(\d+),(\d+)h(\d+)v1h-\3z", qr.svg(text, border=4)):
            for i in range(int(run)):
                cell = drawn[int(y) - 4][int(x) - 4 + i]
                self.assertFalse(cell)                    # no module drawn twice
                drawn[int(y) - 4][int(x) - 4 + i] = True
        self.assertEqual(drawn, modules)

    def test_the_corner_squares_can_be_colored_on_their_own(self) -> None:
        text = "http://192.168.1.23:8765/r/abcdefghijklmnopqrstuvwxyzAB/"
        out = qr.svg(text, border=0)
        n = len(qr.matrix(text))
        eyes = re.search(r'<path class="qr-eye" d="([^"]*)"', out).group(1)
        rest = re.search(r'<path class="qr-on" d="([^"]*)"', out).group(1)
        self.assertIn('<rect class="qr-bg"', out)
        cells = lambda d: {(int(x) + i, int(y)) for x, y, run in re.findall(r"M(\d+),(\d+)h(\d+)v1h-\3z", d) for i in range(int(run))}
        corners = [(0, 0), (n - 7, 0), (0, n - 7)]
        self.assertEqual(len(cells(eyes)), 3 * 33)                   # each finder: 24 + 9 dark modules
        for x, y in cells(eyes):
            self.assertTrue(any(cx <= x < cx + 7 and cy <= y < cy + 7 for cx, cy in corners))
        for x, y in cells(rest):
            self.assertFalse(any(cx <= x < cx + 7 and cy <= y < cy + 7 for cx, cy in corners))


if __name__ == "__main__":
    unittest.main()
