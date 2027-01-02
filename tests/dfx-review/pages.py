"""Pages, fonts and finished pictures for the tests of the two page scripts, made with the standard library only."""

import json
import math
import subprocess
import sys
from functools import lru_cache

from support import SCRIPTS, SUITE

WIDE, HIGH = 1600, 1131  # an A3 sheet, as `pdftoppm -scale-to 1600` prints it


def pgm(*pictures):
    return b"".join(b"P5\n%d %d\n255\n" % (width, height) + bytes(pixels) for width, height, pixels in pictures)


class Canvas:
    def __init__(self, width=WIDE, height=HIGH, pixels=None):
        self.width, self.height = width, height
        self.pixels = bytearray(pixels or b"\xff" * (width * height))

    def picture(self):
        return self.width, self.height, bytes(self.pixels)

    def fill(self, box, shade):
        left, top, right, bottom = (round(number) for number in box)
        for y in range(max(0, top), min(self.height, bottom)):
            start, end = max(0, left), min(self.width, right)
            self.pixels[y * self.width + start : y * self.width + end] = bytes([shade]) * max(0, end - start)

    def line(self, x, y, to_x, to_y, shade=0):
        steps = math.ceil(max(abs(to_x - x), abs(to_y - y), 1))
        for step in range(steps + 1):
            at_x, at_y = round(x + (to_x - x) * step / steps), round(y + (to_y - y) * step / steps)
            if 0 <= at_x < self.width and 0 <= at_y < self.height:
                self.pixels[at_y * self.width + at_x] = shade

    def outline(self, left, top, right, bottom, shade=0):
        for line in ((left, top, right, top), (right, top, right, bottom), (right, bottom, left, bottom), (left, bottom, left, top)):  # fmt: skip
            self.line(*line, shade)

    def words(self, box, shade=0):
        """Something that looks like a line of text: strokes with paper between them."""
        for x in range(math.ceil(box[0]), math.floor(box[2]), 4):
            self.fill([x, box[1], x + 2, box[3]], shade)


@lru_cache
def part(name):
    """The sheet of an invented part, drawn from its DXF, and the box around each of its callouts in fractions."""
    command = [sys.executable, str(SCRIPTS / "read_dxf.py"), str(SUITE / "parts" / f"{name}.dxf")]
    drawing = json.loads(subprocess.run(command, capture_output=True, text=True, check=True).stdout)
    sheet, scale, places = Canvas(), WIDE / 420, []
    sheet.outline(10 * scale, 10 * scale, 410 * scale, 287 * scale)

    def point(x, y):
        return x * scale, (297 - y) * scale

    for shape in drawing["shapes"]:
        if "line" in shape:
            sheet.line(*point(*shape["line"][:2]), *point(*shape["line"][2:]))
        if "circle" in shape or "arc" in shape:
            x, y, radius, start, end = [*(shape.get("arc") or [*shape["circle"], 0, 360])]
            end += 360 * (end < start)
            turns = [math.radians(start + (end - start) * step / 40) for step in range(41)]
            points = [point(x + radius * math.cos(turn), y + radius * math.sin(turn)) for turn in turns]
            for a, b in zip(points, points[1:]):
                sheet.line(*a, *b)
        for a, b in zip(shape.get("path", []), shape.get("path", [])[1:]):
            sheet.line(*point(*a), *point(*b))
    callouts = [(text["text"], text["at"], 0) for text in drawing["texts"]]
    callouts += [(size["text"], size["at"], 0.5) for size in drawing["dimensions"]]
    callouts += [("x" * 12, frame["at"], 0) for frame in drawing["frames"]]
    for text, at, centred in callouts:
        wide = max(len(text), 2) * 2.2 * scale
        x, y = point(*at)
        box = [max(x - centred * wide, 1), y - 2 * scale, min(x - centred * wide + wide, WIDE - 1), y + 2 * scale]
        sheet.words(box)
        places.append([box[0] / WIDE, box[1] / HIGH, box[2] / WIDE, box[3] / HIGH])
    return sheet, places


def font(lacks="", form=4):
    """A TrueType font in which every character up to U+2400 is half as wide as it is high."""
    codes = [code for code in range(32, 0x2400) if chr(code) not in lacks]
    runs, start = [], codes[0]
    for code, after in zip(codes, [*codes[1:], 0]):
        if after != code + 1:
            runs.append((start, code))
            start = after
    if form == 4:
        runs.append((0xFFFF, 0xFFFF))

        def row(numbers):
            return b"".join((number % 65536).to_bytes(2, "big") for number in numbers)

        table = row([4, 16 + 8 * len(runs), 0, 2 * len(runs), 0, 0, 0]) + row(last for _, last in runs) + row([0])
        table += row(first for first, _ in runs) + row(1 - first if first < 0xFFFF else 1 for first, _ in runs)
        table += row([0] * len(runs))
    else:
        numbers = [12 * 65536, 16 + 12 * len(runs), 0, len(runs)]
        numbers += [number for first, last in runs for number in (first, last, 1)]
        table = b"".join(number.to_bytes(4, "big") for number in numbers)
    tables = {
        b"cmap": bytes([0, 0, 0, 1, 0, 3, 0, 1, 0, 0, 0, 12]) + table,
        b"head": bytes(18) + (1000).to_bytes(2, "big") + bytes(34),
        b"hhea": bytes(34) + (2).to_bytes(2, "big"),
        b"hmtx": bytes([1, 244, 0, 0, 1, 244, 0, 0]),
    }
    at, head, body = 12 + 16 * len(tables), b"\0\1\0\0" + len(tables).to_bytes(2, "big") + bytes(6), b""
    for name, content in tables.items():
        head += name + bytes(4) + (at + len(body)).to_bytes(4, "big") + len(content).to_bytes(4, "big")
        body += content
    return head + body


def draw(page, sheets):
    """A finished page, as a drawing tool would make it from the layout."""
    if "sheet" in page:
        canvas, scale = Canvas(*sheets[page["sheet"] - 1].picture()), 1
    else:
        scale = 1600 / max(page["width"], page["height"])
        canvas = Canvas(round(page["width"] * scale), round(page["height"] * scale))
    for drawn in page["draw"]:
        kind = next(iter(drawn))
        numbers = [number * scale for number in drawn[kind]] if isinstance(drawn[kind], list) else []
        if kind == "line":
            x, y, to_x, to_y = numbers
            for aside in (0, 1, -1):  # as wide as pdftoppm shows a thin line with its soft edges
                canvas.line(x + aside, y, to_x + aside, to_y, 80)
        elif kind == "box":
            canvas.fill(numbers, 255)
            canvas.outline(*numbers, 80)
        elif kind == "disc":
            x, y, radius = numbers
            canvas.fill([x - radius, y - radius, x + radius, y + radius], 80)
        elif kind == "text":
            x, y = (number * scale for number in drawn["at"])
            shade = 255 if drawn["colour"] == "#FFFFFF" else 30
            canvas.words([x, y - 0.7 * drawn["size"] * scale, x + drawn["wide"] * scale, y], shade)
        elif kind == "picture":
            left, top, right, bottom = (number * scale for number in drawn["to"])
            canvas.words([left, top, right, top + 9], 30)
    return canvas
