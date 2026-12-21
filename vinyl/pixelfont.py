"""A hand-drawn 5x7 uppercase pixel font for the LED strip.

Why not a TrueType font: on a 32-row display anti-aliasing is thrown away, so smooth fonts come out with
uneven strokes. A font drawn on the pixel grid stays crisp, and 7 rows (plus 1 spacing) leaves the bars
24 of 32 rows instead of 20. Uppercase only: at this size caps read better from across a room.
Accented letters are folded to plain ones (Sigur Rós -> SIGUR ROS); anything unknown becomes '?'.
"""
from __future__ import annotations

import unicodedata
from functools import lru_cache

from PIL import Image

HEIGHT = 7
_G = {
    "A": "01110 10001 10001 11111 10001 10001 10001",
    "B": "11110 10001 10001 11110 10001 10001 11110",
    "C": "01110 10001 10000 10000 10000 10001 01110",
    "D": "11110 10001 10001 10001 10001 10001 11110",
    "E": "11111 10000 10000 11110 10000 10000 11111",
    "F": "11111 10000 10000 11110 10000 10000 10000",
    "G": "01110 10001 10000 10111 10001 10001 01111",
    "H": "10001 10001 10001 11111 10001 10001 10001",
    "I": "111 010 010 010 010 010 111",
    "J": "00111 00010 00010 00010 00010 10010 01100",
    "K": "10001 10010 10100 11000 10100 10010 10001",
    "L": "10000 10000 10000 10000 10000 10000 11111",
    "M": "10001 11011 10101 10101 10001 10001 10001",
    "N": "10001 11001 10101 10011 10001 10001 10001",
    "O": "01110 10001 10001 10001 10001 10001 01110",
    "P": "11110 10001 10001 11110 10000 10000 10000",
    "Q": "01110 10001 10001 10001 10101 10010 01101",
    "R": "11110 10001 10001 11110 10100 10010 10001",
    "S": "01111 10000 10000 01110 00001 00001 11110",
    "T": "11111 00100 00100 00100 00100 00100 00100",
    "U": "10001 10001 10001 10001 10001 10001 01110",
    "V": "10001 10001 10001 10001 10001 01010 00100",
    "W": "10001 10001 10001 10101 10101 10101 01010",
    "X": "10001 10001 01010 00100 01010 10001 10001",
    "Y": "10001 10001 01010 00100 00100 00100 00100",
    "Z": "11111 00001 00010 00100 01000 10000 11111",
    "0": "01110 10001 10011 10101 11001 10001 01110",
    "1": "010 110 010 010 010 010 111",
    "2": "01110 10001 00001 00010 00100 01000 11111",
    "3": "11111 00010 00100 00010 00001 10001 01110",
    "4": "00010 00110 01010 10010 11111 00010 00010",
    "5": "11111 10000 11110 00001 00001 10001 01110",
    "6": "00110 01000 10000 11110 10001 10001 01110",
    "7": "11111 00001 00010 00100 01000 01000 01000",
    "8": "01110 10001 10001 01110 10001 10001 01110",
    "9": "01110 10001 10001 01111 00001 00010 01100",
    " ": "000 000 000 000 000 000 000",
    "-": "000 000 000 111 000 000 000",
    ".": "0 0 0 0 0 0 1",
    ",": "00 00 00 00 00 01 10",
    "'": "1 1 0 0 0 0 0",
    '"': "101 101 000 000 000 000 000",
    "!": "1 1 1 1 1 0 1",
    "?": "01110 10001 00001 00010 00100 00000 00100",
    ":": "0 1 0 0 0 1 0",
    ";": "00 01 00 00 00 01 10",
    "&": "01100 10010 10100 01000 10101 10010 01101",
    "(": "01 10 10 10 10 10 01",
    ")": "10 01 01 01 01 01 10",
    "/": "00001 00010 00010 00100 01000 01000 10000",
    "+": "00000 00100 00100 11111 00100 00100 00000",
    "#": "01010 11111 01010 01010 01010 11111 01010",
    "_": "00000 00000 00000 00000 00000 00000 11111",
    "*": "00000 10101 01110 11111 01110 10101 00000",
}
GLYPHS = {k: v.split() for k, v in _G.items()}
_SPECIAL = {"ß": "SS", "Æ": "AE", "Œ": "OE", "Ø": "O", "Ð": "D", "Þ": "TH", "Ł": "L",
            "–": "-", "—": "-", "‘": "'", "’": "'", "“": '"', "”": '"', "…": "..."}


def normalise(text: str) -> str:
    """Uppercase, accents folded, unknown characters as '?'."""
    out = []
    for ch in text.upper():
        ch = _SPECIAL.get(ch, ch)
        if all(c in GLYPHS for c in ch):
            out.append(ch)
            continue
        plain = "".join(c for c in unicodedata.normalize("NFKD", ch) if not unicodedata.combining(c))
        out.append(plain if plain and all(c in GLYPHS for c in plain) else "?")
    return "".join(out)


@lru_cache(maxsize=32)
def render(text: str, color: tuple[int, int, int]) -> Image.Image:
    """Text as an RGB strip HEIGHT rows tall, 1 px between glyphs."""
    cols: list[list[bool]] = []
    for ch in normalise(text):
        g = GLYPHS[ch]
        for x in range(len(g[0])):
            cols.append([g[y][x] == "1" for y in range(HEIGHT)])
        cols.append([False] * HEIGHT)
    im = Image.new("RGB", (max(1, len(cols) - 1), HEIGHT))
    px = im.load()
    for x, col in enumerate(cols[:-1] if cols else []):
        for y, on in enumerate(col):
            if on:
                px[x, y] = color
    return im
