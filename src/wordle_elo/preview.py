"""Read the Wordle Activity's preview.png: puzzle number and per-player grids.

The image carries what the message text lacks: the title "Wordle No. N" and one
6x5 grid per player card, in the same order as the players in the text.
"""

from __future__ import annotations

import io

from PIL import Image

GREEN, YELLOW, GRAY = "g", "y", "."
COLORS = {GREEN: (83, 141, 78), YELLOW: (181, 159, 59), GRAY: (58, 58, 60)}
TOLERANCE = 14
TITLE_HEIGHT = 40  # cards start below this
ROWS, COLS = 6, 5

# shortcut: the title font at the current 512x280 rendering, redraw these if
# Wordle Activity changes the image (numbers then fall back to the post date).
DIGITS = {
    "0": "..###.. .##.##. ##...## ##...## ##...## ##...## ##...## .#...#. ..###..",
    "1": "..##. ####. ..##. ..##. ..##. ..##. ..##. ..##. #####",
    "2": ".####.. ###.##. ##...## .....## ....##. ...##.. ..##... .##.... #######",
    "3": ".####.. ###.##. .....## ....##. ..####. ....### #....## ##..### .#####.",
    "4": "....##.. ...###.. ..####.. ..#.##.. .#..##.. ##..##.. ######## ....##.. ....##..",
    "5": ".###### .#..... .#..... ######. .#...## .....## .....## ###..## .####..",
    "6": "..####. .##..## ##..... ######. ###..## ##...## ##...## .##..## ..####.",
    "7": "####### .....## .....#. ....#.. ...##.. ...#... ..##... ..##... ..#....",
    "8": ".#####. ##...#. ##...## .##.##. .#####. ##..### #....## ##...## .#####.",
    "9": ".####.. ##..##. ##...## ##...## ##..### .###### .....## ##..##. .####..",
}


def _pixels(rows: list[str]) -> set[tuple[int, int]]:
    return {(x, y) for y, row in enumerate(rows) for x, c in enumerate(row) if c == "#"}


DIGIT_PIXELS = {digit: _pixels(art.split()) for digit, art in DIGITS.items()}
MAX_DIGIT_DIFF = 3  # pixels; two different digits are 11+ apart


def _read_digit(glyph: set[tuple[int, int]]) -> str | None:
    diffs = {
        digit: min(len(glyph ^ {(x + dx, y) for x, y in art}) for dx in (-1, 0, 1))
        for digit, art in DIGIT_PIXELS.items()
    }
    best = min(diffs, key=diffs.get)
    return best if diffs[best] <= MAX_DIGIT_DIFF else None


def _read_puzzle_no(im: Image.Image) -> int | None:
    title = im.convert("L").crop((0, 0, im.width, TITLE_HEIGHT))
    px = title.load()
    columns = [[y for y in range(title.height) if px[x, y] > 110] for x in range(title.width)]
    glyphs: list[list[tuple[int, int]]] = [[]]
    for x, ys in enumerate(columns):
        if ys:
            # A "4" (8 px, the widest digit) touches the digit after it.
            if glyphs[-1] and x - glyphs[-1][0][0] >= 8:
                glyphs.append([])
            glyphs[-1].extend((x, y) for y in ys)
        elif glyphs[-1]:
            glyphs.append([])
    number = ""
    for glyph in reversed([g for g in glyphs if g]):
        left, top = min(x for x, _ in glyph), min(y for _, y in glyph)
        digit = _read_digit({(x - left, y - top) for x, y in glyph})
        if digit is None:
            break
        number = digit + number
    return int(number) if len(number) == 4 else None


def _find_cells(im: Image.Image) -> list[tuple[int, int, int, str]]:
    """(top, left, size, colour) of every grid cell; colour " " is an unused one."""
    # One bit per colour; ANDing the three channels leaves the matching one.
    bands = [
        band.tobytes().translate(
            bytes(
                sum(
                    1 << i for i, rgb in enumerate(COLORS.values())
                    if abs(value - rgb[channel]) <= TOLERANCE
                )
                for value in range(256)
            )
        )
        for channel, band in enumerate(im.split())
    ]
    labels = bytearray(r & g & b for r, g, b in zip(*bands))
    names = {1 << i: name for i, name in enumerate(COLORS)}
    width = im.width
    cells = []
    for start in range(TITLE_HEIGHT * width, len(labels)):
        label = labels[start]
        if not label:
            continue
        labels[start] = 0
        stack, blob = [start], []
        while stack:
            p = stack.pop()
            blob.append(p)
            for q in (p - width, p + width, p - 1, p + 1):
                if 0 <= q < len(labels) and labels[q] == label:
                    labels[q] = 0
                    stack.append(q)
        xs = [p % width for p in blob]
        left, top = min(xs), min(blob) // width
        w, h = max(xs) - left + 1, max(blob) // width - top + 1
        if not (6 <= h <= 26 and abs(h - w) <= 2):
            continue
        fill = len(blob) / (h * w)
        if fill > 0.9:
            cells.append((top, left, h, names[label]))
        elif names[label] == GRAY and fill < 0.65:
            cells.append((top, left, h, " "))
    return cells


def _read_grids(im: Image.Image) -> list[str]:
    cells = _find_cells(im)
    grids = []
    while cells:
        cluster = [cells.pop()]
        for top, left, size, _ in cluster:  # grows while iterating
            near = [
                c for c in cells
                if abs(c[0] - top) <= size + 4 and abs(c[1] - left) <= size + 4
            ]
            cluster += near
            cells = [c for c in cells if c not in near]
        if len(cluster) != ROWS * COLS:
            continue
        cluster.sort()
        rows = [sorted(cluster[i:i + COLS], key=lambda c: c[1])
                for i in range(0, len(cluster), COLS)]
        text = " ".join("".join(c[3] for c in row) for row in rows if row[0][3] != " ")
        grids.append((round(rows[0][0][0] / 20), rows[0][0][1], text))
    return [text for _, _, text in sorted(grids)]


def read_preview(data: bytes) -> tuple[int | None, list[str]]:
    """(puzzle number or None, grids in player order). A grid is its filled rows,
    space-separated: "..y.. .gg.. ggggg"."""
    im = Image.open(io.BytesIO(data)).convert("RGB")
    return _read_puzzle_no(im), _read_grids(im)
