"""Draws a synthetic preview.png, laid out like the Wordle Activity's."""

import io

from PIL import Image, ImageDraw

from wordle_elo.preview import COLORS, DIGIT_PIXELS


class FakeAttachment:
    def __init__(self, data: bytes | None):
        self.data = data

    async def read(self):
        if self.data is None:
            raise OSError("download failed")
        return self.data


def draw_preview(puzzle_no: int, grids: list[str], per_row: int = 3) -> bytes:
    im = Image.new("RGB", (512, 280), (18, 18, 19))
    draw = ImageDraw.Draw(im)
    for i, digit in enumerate(str(puzzle_no)):
        for x, y in DIGIT_PIXELS[digit]:
            im.putpixel((270 + 8 * i + x, 18 + y), (255, 255, 255))
    cell = 8
    for i, grid in enumerate(grids):
        left, top = 60 + 130 * (i % per_row), 50 + 78 * (i // per_row)
        rows = grid.split()
        for y in range(6):
            for x in range(5):
                x0, y0 = left + x * (cell + 1), top + y * (cell + 1)
                box = (x0, y0, x0 + cell - 1, y0 + cell - 1)
                if y < len(rows):
                    draw.rectangle(box, fill=COLORS[rows[y][x]])
                else:
                    draw.rectangle(box, outline=COLORS["."])
    out = io.BytesIO()
    im.save(out, "PNG")
    return out.getvalue()
