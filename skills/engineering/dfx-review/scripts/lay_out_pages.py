"""Works out where everything goes on the marked-up drawing and in the report, and prints it as JSON.

    python3 lay_out_pages.py <review.json> --sheets <sheets.pgm> --font <font.ttf> [--bold <bold.ttf>]

Input:
    review.json  the review. Besides `findings` and `not_run` it needs
        about       {part, drawing, standard, limits, verdict, open}: short texts, and `open` a list of questions
        place       of each finding: one box or a list of boxes, in fractions of the sheet, with the number of
                    the sheet as a fifth number when it isn't the first. Without one, no line can lead anywhere
        keep_clear  optional: a list of boxes, in the same form, where no comment may go
    sheets.pgm   a grey picture of every sheet, one after the other, as `pdftoppm -gray -scale-to 1600` prints them
    font, bold   the TrueType fonts that the pages will be drawn with. Their widths decide where lines break

Output:
    marked    the pages of the marked-up drawing. Those with "sheet" are drawn on top of that sheet
    report    the pages of the report
    findings  [{number, title, severity, sheet, comment, boxes, places, crops}], in the order of their numbers.
              `boxes` are [{sheet, box, line}], the comment's first. Others hold the number alone, beside
              another place of the same finding. `comment` is false when only the number fitted
    replaced  the characters that the font lacks, with what is written instead
    problems  sentences about what the pages can't show as they should. Empty when all is well

A page is {width, height, draw}, and a sheet's page also has "sheet". Everything on it is measured in the units
of its own width and height, from its top left corner. `draw` lists, in this order, what to draw:
    {"mark": [left, top, right, bottom], colour}         see-through colour over a callout
    {"line": [x, y, x, y], colour, width}
    {"box": [left, top, right, bottom], colour, width}   white inside
    {"disc": [x, y, radius], colour}
    {"text": "...", "at": [x, y of the baseline], size, bold, colour, wide}   `wide` is its width in this font
    {"picture": sheet, "marked": bool, "crop": [left, top, right, bottom], "to": [left, top, right, bottom]}
                                                         a part of the sheet, in fractions, and where it goes

Comments go on empty paper only: not over ink, a callout, another comment or a line, and not inside an
outline such as a part, a table or the title block while there is room elsewhere.
Input that can't be used prints {"error": reason} and exits 1.
"""

import json
import math
import sys

sys.dont_write_bytecode = True  # leave no __pycache__ in the skill's folder

from common import InputError, boxes_of, ink_of, quote, read_file, read_pages, run, too_much  # noqa: E402

RED, BLUE, GREY, INK, WHITE = "#B3261E", "#1F5FA8", "#5B6470", "#1B1F24", "#FFFFFF"
COLOURS = {"serious": RED, "costly": RED, "minor": BLUE, "note": GREY}  # in the order of the numbers
HEADINGS = {
    "serious": "Serious",
    "costly": "Costly: serious until someone confirms that it is intended",
    "minor": "Minor",
    "note": "Notes",
}
ABOUT = ("part", "drawing", "standard", "limits", "verdict")
MOST_FINDINGS = 200
MOST_PLACES = 8  # of one finding
LARGEST_INPUT = 10 * 1024 * 1024  # bytes

# What to write when the font lacks a symbol.
INSTEAD = {
    "⌀": "Ø", "∅": "Ø", "Ⓜ": "(M)", "Ⓛ": "(L)", "Ⓢ": "(S)", "Ⓟ": "(P)", "⟂": "perpendicularity", "⊥": "perpendicularity",
    "⏥": "flatness", "⌓": "surface profile", "⌒": "line profile", "○": "circularity", "∥": "parallelism",
    "⌭": "cylindricity", "↗": "runout", "⌰": "total runout", "⌖": "position", "◎": "concentricity", "⌯": "symmetry",
    "⏤": "straightness", "∠": "angularity", "−": "-", "–": "-", "≤": "at most", "≥": "at least", "×": "x", "’": "'",
    "…": "...", "•": "-", "→": "to",
}  # fmt: skip


# ── Text ───────────────────────────────────────────────────────────────────────


class Font:
    """The widths of a TrueType font's characters, from the tables that every such font has."""

    def __init__(self, path):
        self.data, self.path = read_file(path), path
        try:
            start = self.number(12, 4) if self.data[:4] == b"ttcf" else 0
            if self.data[start : start + 4] not in (b"\0\1\0\0", b"true", b"OTTO"):
                raise ValueError
            tables = {}
            for entry in range(start + 12, start + 12 + 16 * self.number(start + 4, 2), 16):
                tables[self.data[entry : entry + 4]] = self.number(entry + 8, 4)
            self.em = self.number(tables[b"head"] + 18, 2)
            many = self.number(tables[b"hhea"] + 34, 2)
            self.widths = [self.number(tables[b"hmtx"] + 4 * glyph, 2) for glyph in range(many)]
            self.glyphs = self.read_characters(tables[b"cmap"])
            if not (self.em and self.widths and self.glyphs.get(ord("?"))):
                raise ValueError
        except (KeyError, ValueError, IndexError):
            raise InputError(f"{path} isn't a TrueType font that can be read") from None

    def number(self, at, size):
        if at + size > len(self.data):
            raise ValueError
        return int.from_bytes(self.data[at : at + size], "big")

    def read_characters(self, at):
        """{character code: glyph}, from the widest Unicode table."""
        found = {}
        for entry in range(at + 4, at + 4 + 8 * min(self.number(at + 2, 2), 20), 8):
            table = at + self.number(entry + 4, 4)
            platform, encoding, form = self.number(entry, 2), self.number(entry + 2, 2), self.number(table, 2)
            if platform not in (0, 3) or (platform == 3 and encoding not in (1, 10)):
                continue
            if form == 4:
                glyphs = self.read_segments(table)
            elif form == 12:
                glyphs = {}
                for group in range(table + 16, table + 16 + 12 * min(self.number(table + 12, 4), 20_000), 12):
                    first, last, glyph = (self.number(group + 4 * part, 4) for part in range(3))
                    for code in range(first, min(last, 0x1FFFF) + 1):
                        glyphs[code] = glyph + code - first
            else:
                continue
            found = max(found, glyphs, key=len)
        return found

    def read_segments(self, table):
        many, found = self.number(table + 6, 2) // 2, {}
        ends, starts = table + 14, table + 16 + 2 * many
        for segment in range(many):
            last, first = self.number(ends + 2 * segment, 2), self.number(starts + 2 * segment, 2)
            shift = self.number(starts + 2 * (many + segment), 2)
            here = starts + 2 * (2 * many + segment)
            offset = self.number(here, 2)
            for code in range(first, min(last, 0xFFFE) + 1):
                glyph = code
                if offset:
                    glyph = self.number(here + offset + 2 * (code - first), 2)
                if glyph := (glyph + shift) % 65536 if glyph else 0:
                    found[code] = glyph
        return found

    def width(self, text, size):
        glyphs = (min(self.glyphs.get(ord(character), 0), len(self.widths) - 1) for character in text)
        return sum(self.widths[glyph] for glyph in glyphs) * size / self.em


class Writer:
    """Cleans texts, and breaks them into lines."""

    def __init__(self, font, bold):
        self.fonts = {False: Font(font), True: Font(bold or font)}
        self.replaced = {}

    def clean(self, text, longest, bold=False):
        """Plain text on one line, with only characters that its font has."""
        text = " ".join("".join(c if c.isprintable() else " " for c in str(text or "")[: 4 * longest]).split())
        text = text if len(text) <= longest else text[: longest - 1].rstrip() + "…"
        return "".join(self.character(character, bold) for character in text)

    def character(self, character, bold=False):
        glyphs = self.fonts[bold].glyphs
        if glyphs.get(ord(character)) or character == " ":
            return character
        written = "".join(c if glyphs.get(ord(c)) else "?" for c in INSTEAD.get(character, "?"))
        self.replaced[character] = written
        return written

    def wrap(self, text, size, wide, bold=False, taken=0):
        """The lines of a text. `taken` is what the first one has less room for."""
        font, lines, line = self.fonts[bold], [], ""
        for word in text.split(" "):
            longer = f"{line} {word}".strip()
            if font.width(longer, size) <= wide - (0 if lines else taken):
                line = longer
                continue
            if line:
                lines.append(line)
            line = word
            while font.width(line, size) > wide and len(line) > 1:  # a word wider than the line is cut
                fits = next(n for n in range(len(line) - 1, 0, -1) if n == 1 or font.width(line[:n], size) <= wide)
                lines.append(line[:fits])
                line = line[fits:]
        return [*lines, line] if line else lines

    def text(self, text, x, y, size, colour=INK, bold=False):
        wide = round(self.fonts[bold].width(text, size), 2)
        return {"text": text, "at": [round(x, 2), round(y, 2)], "size": round(size, 2), "bold": bold, "colour": colour, "wide": wide}  # fmt: skip


# ── Comments on empty paper ────────────────────────────────────────────────────

CELLS = 400  # along the longer side of a sheet. A box moves from cell to cell
FREE, LINE, LEADER, SOLID = 0, 1, 2, 3  # what is in a cell: nothing, ink, another comment's line, a callout or box
CROSSING = {FREE: 0, LINE: 3, LEADER: 60, SOLID: 1000}  # what it costs a line to pass through, in cells
LONGEST_LINE = 0.45  # of the sheet's longer side. Without a spot that near, a shorter comment is tried
TEXT_SIZE, GAP = 0.0092, 0.004  # of the sheet's longer side
STYLES = [(1, True), (1, False), (0.8, False)]  # size of the text, and whether the fix is in the comment
WIDTHS = [0.17, 0.23, 0.125]  # of a comment box, from the one tried first


def nearest(point, box):
    return [min(max(point[0], box[0]), box[2]), min(max(point[1], box[1]), box[3])]


def middle(box):
    return [(box[0] + box[2]) / 2, (box[1] + box[3]) / 2]


def grown(box, by):
    return [box[0] - by, box[1] - by, box[2] + by, box[3] + by]


def area(box):
    return max(box[2] - box[0], 0) * max(box[3] - box[1], 0)


def same_place(a, b):
    """Do the boxes share more than half of the larger one?"""
    shared = [max(a[0], b[0]), max(a[1], b[1]), min(a[2], b[2]), min(a[3], b[3])]
    return area(shared) > max(area(a), area(b)) / 2


def line_between(box, callout):
    """From the box's edge to the callout's edge, and not to a corner that a neighbour could claim."""
    inset = 0.3 * min(callout[2] - callout[0], callout[3] - callout[1])
    aim = nearest(middle(box), grown(callout, -inset))
    start = nearest(aim, box)
    reach = [  # how far along the line each edge of the callout is
        (edge - start[axis]) / (aim[axis] - start[axis])
        for axis in (0, 1)
        for edge in (callout[axis], callout[axis + 2])
        if (edge - start[axis]) * (aim[axis] - start[axis]) > 0
    ]
    on_edge = [[start[axis] + share * (aim[axis] - start[axis]) for axis in (0, 1)] for share in sorted(reach)]
    edge = next((point for point in on_edge if math.dist(point, nearest(point, callout)) < 0.01), aim)
    return [*start, *edge]


def overlap(a, b):
    return a[0] < b[2] and b[0] < a[2] and a[1] < b[3] and b[1] < a[3]


class Sheet:
    """One sheet of the drawing, as a grid that knows which cells are taken."""

    def __init__(self, number, picture, callouts, keep_clear):
        self.number, (self.width, self.height, _) = number, picture
        self.long = max(self.width, self.height)
        self.cell = max(1, round(self.long / CELLS))
        self.columns, self.rows = -(-self.width // self.cell), -(-self.height // self.cell)
        self.cells = self.read_ink(picture)
        self.open = self.find_open_paper()
        self.gap = GAP * self.long
        for box in callouts:
            self.fill(grown(box, self.gap), SOLID)
        self.closed = set()
        for box in keep_clear:
            self.closed.update(self.cells_in(box))

    def read_ink(self, picture):
        """One byte for each cell: LINE when any pixel in it is ink."""
        width, height, _ = picture
        ink, wide, cells = ink_of(picture), self.columns * self.cell, bytearray()
        for top in range(0, height, self.cell):
            row = 0
            for y in range(top, min(top + self.cell, height)):
                row |= int.from_bytes(ink[y * width : (y + 1) * width].ljust(wide, b"\0"), "big")
            spread = row
            for step in range(1, self.cell):
                spread |= row >> 8 * step
            cells += spread.to_bytes(wide, "big")[self.cell - 1 :: self.cell]
        return cells

    def find_open_paper(self):
        """The largest stretch of connected empty cells: the paper around the views, not what an outline closes off."""
        seen, largest = bytearray(self.cells), []
        for start in range(len(seen)):
            if seen[start]:
                continue
            seen[start], area = 1, [start]
            for cell in area:
                column = cell % self.columns
                around = (
                    cell - self.columns,
                    cell + self.columns,
                    cell - 1 if column else -1,
                    cell + 1 if column < self.columns - 1 else -1,
                )
                for next_cell in around:
                    if 0 <= next_cell < len(seen) and not seen[next_cell]:
                        seen[next_cell] = 1
                        area.append(next_cell)
            if len(area) > len(largest):
                largest = area
        return set(largest)

    def cells_in(self, box):
        left, top = max(0, int(box[0] // self.cell)), max(0, int(box[1] // self.cell))
        right, bottom = min(self.columns, math.ceil(box[2] / self.cell)), min(self.rows, math.ceil(box[3] / self.cell))
        return [y * self.columns + x for y in range(top, bottom) for x in range(left, right)]

    def fill(self, box, what):
        for cell in self.cells_in(box):
            self.cells[cell] = what

    def along(self, line, outside):
        """The cells that a line passes through, outside one box."""
        (x, y, to_x, to_y), cell = line, self.cell
        steps = int(max(abs(to_x - x), abs(to_y - y)) / cell * 2) + 1
        for step in range(steps + 1):
            at_x, at_y = x + (to_x - x) * step / steps, y + (to_y - y) * step / steps
            if outside[0] <= at_x <= outside[2] and outside[1] <= at_y <= outside[3]:
                continue
            column, row = int(at_x // cell), int(at_y // cell)
            if 0 <= column < self.columns and 0 <= row < self.rows:
                yield row * self.columns + column

    def prepare(self, anywhere):
        """Sums over the taken cells, so that any box can be tested at once."""
        taken = bytearray(1 if cell else 0 for cell in self.cells)
        if not anywhere:
            taken = bytearray(1 if cell or at not in self.open else 0 for at, cell in enumerate(self.cells))
        for cell in self.closed:
            taken[cell] = 1
        above, self.sums = [0] * (self.columns + 1), []
        self.sums.append(above)
        for row in range(self.rows):
            total, line = 0, [0]
            for cell in taken[row * self.columns : (row + 1) * self.columns]:
                total += cell
                line.append(total)
            above = [a + b for a, b in zip(above, line)]
            self.sums.append(above)

    def free_spots(self, wide, high):
        """Where a box fits with an empty cell on each side: the left top corners, in pixels."""
        cell, margin = self.cell, 2
        across, down = math.ceil(wide / cell) + 2 * margin, math.ceil(high / cell) + 2 * margin
        for row in range(0, self.rows - down + 1, 2):
            top, bottom = self.sums[row], self.sums[row + down]
            corners = zip(bottom[across::2], bottom[::2], top[across::2], top[::2])
            for column, (a, b, c, d) in enumerate(corners):
                if a - b - c + d == 0:
                    yield (2 * column + margin) * cell, (row + margin) * cell

    def find_spot(self, shapes, callout):
        """The best (cost, box, line, shape) for one of the shapes [(wide, high)] near the callout, or None."""
        best, target = None, callout or [self.width / 2, self.height * 0.9] * 2
        beside = callout and grown(callout, self.gap + self.cell)  # its own margin is no obstacle
        furthest = LONGEST_LINE * self.long if callout else self.long * 2
        for shape, (wide, high) in enumerate(shapes):
            spots = []
            for x, y in self.free_spots(wide, high):
                aside = max(x - target[2], target[0] - x - wide, 0)
                over = max(y - target[3], target[1] - y - high, 0)
                away = math.hypot(aside, over)
                if away <= furthest:
                    spots.append((away / self.cell, x, y))
            spots.sort()
            for cost, x, y in spots:
                if best and cost >= best[0]:
                    break
                box, line = [x, y, x + wide, y + high], None
                if callout:
                    line = line_between(box, callout)
                    last = None
                    for cell in self.along(line, beside):
                        if cell != last:
                            cost += CROSSING[self.cells[cell]]
                            last = cell
                            if best and cost >= best[0]:
                                break
                if not best or cost < best[0]:
                    best = cost, box, line, shape
            if best and best[0] < CROSSING[LEADER]:
                break  # the first shape that does well
        return best

    def take(self, box, line):
        if line:
            for cell in self.along(line, box):
                if self.cells[cell] != SOLID:
                    self.cells[cell] = LEADER
        self.fill(box, SOLID)


class Marker:
    """Puts the comments of one sheet beside their callouts."""

    def __init__(self, sheet, findings, writer):
        self.sheet, self.findings, self.writer = sheet, findings, writer

    def run(self):
        before = bytes(self.sheet.cells)
        for style in STYLES:
            self.sheet.cells = bytearray(before)
            items, left = self.attempt(*style)
            if not left:
                break
        return items, left

    def attempt(self, scale, with_fix):
        """A try with one style: what was placed, and the numbers of the findings whose comment had no good place."""
        items, left = [], []
        size = TEXT_SIZE * self.sheet.long * scale
        for finding in self.findings:
            callouts = [box for box, sheet in finding["boxes"] if sheet == self.sheet.number]
            number_only = [{"lines": [], "wide": 2.6 * size, "high": 2.2 * size}]
            if finding["home"] != self.sheet.number:  # its comment is on another sheet
                layouts, (spot, beside) = number_only, self.best_spot(number_only, callouts)
            else:
                layouts = [self.comment(finding, size, width * self.sheet.long, with_fix) for width in WIDTHS]
                spot, beside = self.best_spot(layouts, callouts)
            if spot is None and layouts is not number_only:
                left.append(finding["number"])
                layouts, (spot, beside) = number_only, self.best_spot(number_only, callouts)
            if spot is None:
                continue
            _, box, line, shape = spot
            self.sheet.take(box, line)
            items.append({"finding": finding, "box": box, "line": line, "size": size, **layouts[shape]})
            named = [beside]
            for other in callouts:  # the number again at each place that isn't beside one that has it
                if any(overlap(grown(other, 0.06 * self.sheet.long), box) for box in named):
                    continue
                again, _ = self.best_spot(number_only, [other])
                if again:
                    self.sheet.take(again[1], again[2])
                    named.append(other)
                    items.append(
                        {"finding": finding, "box": again[1], "line": again[2], "size": size, **number_only[0]}
                    )
        return items, left

    def best_spot(self, layouts, callouts):
        """(spot, callout) at the callout with the best one. Open paper first, then any empty paper.

        A line through another callout or comment never does.
        """
        shapes = [(layout["wide"], layout["high"]) for layout in layouts]
        for anywhere in (False, True):
            self.sheet.prepare(anywhere)
            spots = [(self.sheet.find_spot(shapes, callout), callout) for callout in callouts or [None]]
            spots = [(spot, callout) for spot, callout in spots if spot and spot[0] < CROSSING[SOLID]]
            if spots:
                return min(spots, key=lambda found: found[0][0])
        return None, None

    def comment(self, finding, size, wide, with_fix):
        """The lines of a comment, and the size of its box."""
        room = wide - 3.5 * size
        lines = [(line, True) for line in self.writer.wrap(finding["title"], size, room, True)]
        if with_fix and finding["short_fix"]:
            lines += [(line, False) for line in self.writer.wrap(finding["short_fix"], size, room)]
        widest = max(self.writer.fonts[bold].width(line, size) for line, bold in lines)
        return {"lines": lines, "wide": widest + 3.5 * size, "high": (1.3 * len(lines) + 0.9) * size}

    def draw(self, items):
        sheet, marks, lines, boxes = self.sheet, [], [], []
        for finding in self.findings:
            for box, number in finding["boxes"]:
                shown = any(same_place(box, mark["mark"]) for mark in marks)  # by a finding that is more serious
                if number == sheet.number and not shown:
                    marks.append({"mark": rounded(box), "colour": finding["colour"]})
        for item in items:
            (left, top, _, _), size, colour = item["box"], item["size"], item["finding"]["colour"]
            thin = round(size * 0.1, 2)
            if item["line"]:
                lines.append({"line": rounded(item["line"]), "colour": colour, "width": thin})
                lines.append({"disc": rounded([*item["line"][2:], size * 0.2]), "colour": colour})
            boxes.append({"box": rounded(item["box"]), "colour": colour, "width": thin})
            x = left + (1.5 if item["lines"] else 1.3) * size
            boxes += number_in_disc(self.writer, item["finding"], x, top + 1.1 * size, size)
            for row, (line, bold) in enumerate(item["lines"]):
                at = top + size * (1.4 + 1.3 * row)
                boxes.append(self.writer.text(line, left + 2.9 * size, at, size, colour if bold else INK, bold))
        return {"width": sheet.width, "height": sheet.height, "sheet": sheet.number, "draw": marks + lines + boxes}


def rounded(numbers):
    return [round(number, 2) for number in numbers]


def number_in_disc(writer, finding, x, y, size):
    """A white number on a disc around x, y."""
    number, small = str(finding["number"]), size * (0.95 if finding["number"] < 100 else 0.75)
    wide = writer.fonts[True].width(number, small)
    return [
        {"disc": rounded([x, y, size * 0.9]), "colour": finding["colour"]},
        writer.text(number, x - wide / 2, y + small * 0.36, small, WHITE, True),
    ]


# ── The report ─────────────────────────────────────────────────────────────────

PAPER = {"mm": (595, 842), "inch": (612, 792)}  # A4 and Letter, in points
MARGIN, FOOT, BODY, SMALL, LEADING = 45, 46, 8.8, 8, 1.4
CROP_WIDE, BETWEEN = 228, 14  # points
CROP = 0.26  # of the sheet's longer side: the least that a crop shows across
MOST_CROPS = 3


def crops_of(finding, sheets):
    """What the report shows of the sheet beside a finding: [(sheet, box in pixels)]. Places that are close share one."""
    groups = []
    for box, number in finding["boxes"]:
        sheet = sheets[number - 1]
        for group in groups:
            joined = [min(group[1][0], box[0]), min(group[1][1], box[1]), max(group[1][2], box[2]), max(group[1][3], box[3])]  # fmt: skip
            if (
                group[0] is sheet
                and joined[2] - joined[0] < 0.42 * sheet.long
                and joined[3] - joined[1] < 0.2 * sheet.long
            ):
                group[1] = joined
                break
        else:
            groups.append([sheet, box])
    low = len(groups) > 1
    found = []
    for sheet, (left, top, right, bottom) in groups[:MOST_CROPS]:
        wide = min(max(right - left + 0.06 * sheet.long, CROP * sheet.long), sheet.width)
        high = min(max(bottom - top + 0.05 * sheet.long, wide * (0.3 if low else 0.5)), sheet.height)
        x = min(max((left + right - wide) / 2, 0), sheet.width - wide)
        y = min(max((top + bottom - high) / 2, 0), sheet.height - high)
        found.append((sheet, [x, y, x + wide, y + high]))
    if not found:  # no place: the whole first sheet
        found = [(sheets[0], [0, 0, sheets[0].width, sheets[0].height])]
    return found


class Flow:
    """Fills pages from top to bottom."""

    def __init__(self, writer, paper, foot):
        self.writer, self.paper, self.foot = writer, paper, foot
        self.pages, self.y = [], 0
        self.wide = paper[0] - 2 * MARGIN
        self.room = paper[1] - MARGIN - FOOT

    def new_page(self, paper=None):
        width, height = paper or self.paper
        self.pages.append({"width": width, "height": height, "draw": []})
        self.y = MARGIN

    def add(self, parts):
        self.pages[-1]["draw"] += parts

    def keep(self, high):
        """Starts a new page when `high` doesn't fit on this one."""
        if not self.pages or (self.y + high > self.paper[1] - FOOT and self.y > MARGIN):
            self.new_page()

    def lines(self, texts, wide):
        """[(line, size, bold, colour, height, label)] of texts [(text, size, bold, colour, label)]. A label is optional."""
        found = []
        for text, size, bold, colour, *label in texts:
            label = f"{label[0]} " if label else ""
            lines = self.writer.wrap(text, size, wide, bold, self.writer.fonts[True].width(label, size))
            found += [(line, size, bold, colour, size * LEADING, "" if at else label) for at, line in enumerate(lines)]
        return found

    def write(self, lines, x):
        """Writes lines from the current height on, and goes on to a new page where they don't fit."""
        for line, size, bold, colour, high, label in lines:
            self.keep(high)
            label = self.writer.text(label, x, self.y + size, size, colour, True)
            self.add([label] if label["text"] else [])
            self.add([self.writer.text(line, x + label["wide"], self.y + size, size, colour, bold)])
            self.y += high

    def paragraph(self, text, size=BODY, bold=False, colour=INK, *label, indent=0, after=4):
        lines = self.lines([(text, size, bold, colour, *label)], self.wide - indent)
        self.keep(min(sum(line[4] for line in lines), self.room))
        self.write(lines, MARGIN + indent)
        self.y += after

    def heading(self, text, follows=60):
        high = sum(line[4] for line in self.lines([(text, 12, True, INK)], self.wide))
        self.keep(10 + high + follows)
        self.y += 10 if self.y > MARGIN else 0
        self.paragraph(text, 12, True, after=6)

    def finish(self):
        for number, page in enumerate(self.pages, 1):
            where = f"Page {number} of {len(self.pages)}"
            wide = self.writer.fonts[False].width(where, 7.5)
            y = page["height"] - 26
            page["draw"].append(self.writer.text(self.foot, MARGIN, y, 7.5, GREY))
            page["draw"].append(self.writer.text(where, page["width"] - MARGIN - wide, y, 7.5, GREY))
        return self.pages


def describe(finding):
    sure = "certain" if finding["sure"] else "not certain. It rests on a reading that nobody has confirmed"
    return [
        (finding["where"], SMALL, False, GREY),
        (finding["why"], BODY, False, INK),
        (finding["fix"], BODY, False, INK, "Fix:"),
        (f"How sure: {sure}", SMALL, False, GREY),
        (finding["rule"] and f"Rule: {finding['rule']}", SMALL, False, GREY),
    ]


def show_finding(flow, finding, sheets):
    """A finding with its crops on the left and its text on the right."""
    crops, parts, tall = [], [], 0
    for sheet, (left, top, right, bottom) in crops_of(finding, sheets):
        scale = min(CROP_WIDE / (right - left), 0.6 * flow.room / (bottom - top))
        to = [MARGIN, tall, MARGIN + (right - left) * scale, tall + (bottom - top) * scale]
        crop = [left / sheet.width, top / sheet.height, right / sheet.width, bottom / sheet.height]
        crops.append({"sheet": sheet.number, "box": [round(number, 4) for number in crop]})
        parts.append({"box": grown(to, 1), "colour": GREY, "width": 0.5})
        parts.append({"picture": sheet.number, "marked": False, "crop": crops[-1]["box"], "to": to})
        for box, number in finding["boxes"]:
            if number == sheet.number and overlap(box, [left, top, right, bottom]):
                x1, y1 = nearest(box[:2], [left, top, right, bottom])
                x2, y2 = nearest(box[2:], [left, top, right, bottom])
                place = [(x1 - left) * scale + to[0], (y1 - top) * scale + to[1], (x2 - left) * scale + to[0], (y2 - top) * scale + to[1]]  # fmt: skip
                parts.append({"mark": place, "colour": finding["colour"]})
        tall = to[3] + 6
    x = MARGIN + CROP_WIDE + BETWEEN
    title = flow.lines([(finding["title"], 10.5, True, finding["colour"])], flow.wide - CROP_WIDE - BETWEEN - 20)
    rest = flow.lines([text for text in describe(finding) if text[0]], flow.wide - CROP_WIDE - BETWEEN)
    flow.keep(min(max(tall, sum(line[4] for line in title + rest)), flow.room))
    top, page = flow.y, flow.pages[-1]
    for part in parts:
        key = next(key for key in ("to", "mark", "box") if key in part)
        left, above, right, below = part[key]
        part[key] = rounded([left, above + top, right, below + top])
    flow.add(parts)
    flow.add(number_in_disc(flow.writer, finding, x + 8, top + 7, 9))
    flow.write(title, x + 20)
    flow.y += 2
    flow.write(rest, x)
    flow.y = max(flow.y, top + tall) + 14 if flow.pages[-1] is page else flow.y + 14
    return crops


def show_sheet(flow, sheet, title, verdict):
    """A page with the whole marked-up sheet, turned the way the sheet is."""
    wide = sheet.width > sheet.height
    paper = tuple(sorted(flow.paper, reverse=wide))
    flow.new_page(paper)
    room = paper[0] - 2 * MARGIN
    lines = flow.lines([(title, 15, True, INK), (verdict, BODY, False, INK)], room)
    flow.write(lines[:6], MARGIN)
    top = flow.y + 4
    scale = min(room / sheet.width, (paper[1] - FOOT + 4 - top) / sheet.height)
    left = (paper[0] - sheet.width * scale) / 2
    to = rounded([left, top, left + sheet.width * scale, top + sheet.height * scale])
    flow.add([{"picture": sheet.number, "marked": True, "crop": [0, 0, 1, 1], "to": to}])


def make_report(review, sheets, writer, paper):
    about, findings = review["about"], review["findings"]
    title = f"Design review: {about['part']}"
    flow = Flow(writer, paper, "Made by Claude. An engineer has to check it before use.")
    for sheet in sheets:
        name = title if len(sheets) == 1 else f"{title}, sheet {sheet.number}"
        show_sheet(flow, sheet, name, about["verdict"] if sheet is sheets[0] else "")
    flow.new_page()
    flow.heading("Result")
    flow.paragraph(about["verdict"])
    counted = {severity: sum(finding["severity"] == severity for finding in findings) for severity in COLOURS}
    counts = ", ".join(f"{count} {severity}" for severity, count in counted.items() if count) or "none"
    for name, text in (
        ("Findings", f"{counts}. Serious and costly ones are red, minor ones blue and notes grey."),
        ("Drawing", f"{about['drawing']}, in {review['units']}"),
        ("Drawing standard", about["standard"]),
        ("Shop limits used", about["limits"]),
    ):
        flow.paragraph(text, BODY, False, INK, f"{name}:", after=1)
    flow.y += 4
    if about["open"]:
        flow.heading("Still open")
        for question in about["open"]:
            flow.paragraph(f"{writer.character('•')} {question}", indent=6, after=2)
    for severity, heading in HEADINGS.items():
        for number, finding in enumerate(finding for finding in findings if finding["severity"] == severity):
            if number == 0:
                flow.heading(heading, 150)
            finding["crops"] = show_finding(flow, finding, sheets)
    flow.heading("Not checked")
    if not review["not_run"]:
        flow.paragraph("Every check was done.")
    for check, reason in review["not_run"]:
        flow.paragraph(f"{writer.character('•')} {check}: {reason}", indent=6, after=2)
    return flow.finish()


def list_comments(findings, writer, paper):
    """An extra page of the marked-up drawing, for the comments that only have their number on it."""
    flow = Flow(writer, paper, "Made by Claude. An engineer has to check it before use.")
    flow.heading("Comments that had no room on the drawing")
    for finding in findings:
        flow.paragraph(f"{finding['number']}. {finding['title']}", 10, True, finding["colour"], after=1)
        for text in describe(finding):
            if text[0]:
                flow.paragraph(*text, after=1)
        flow.y += 8
    return flow.finish()


# ── Input and output ───────────────────────────────────────────────────────────


def load(path, writer):
    """The review, with clean texts and with numbers for the findings."""
    try:
        data = json.loads(read_file(path, LARGEST_INPUT).decode("utf-8-sig"))
    except ValueError as error:
        raise InputError(f"{path} is not valid JSON: {error}") from None
    if not isinstance(data, dict) or data.get("units") not in PAPER:
        raise InputError(f'{path} needs "units": "mm" or "inch"')
    about, lists = data.get("about"), {}
    if not isinstance(about, dict) or not all(isinstance(about.get(key), str) and about[key].strip() for key in ABOUT):
        raise InputError(f'{path} needs "about" with a text for each of: {", ".join(ABOUT)}')
    for name in ("findings", "not_run", "notes", "dimensions", "frames", "datums"):
        lists[name] = data.get(name) or []
        if not isinstance(lists[name], list) or not all(isinstance(entry, dict) for entry in lists[name]):
            raise InputError(f'"{name}" in {path} should be a list of objects')
    if max(len(lists["findings"]), len(lists["not_run"])) > MOST_FINDINGS:
        raise too_much("findings")
    questions = about.get("open") or []
    if not isinstance(questions, list):
        raise InputError('"open" should be a list of questions')
    findings = []
    for entry in lists["findings"]:
        if entry.get("severity") not in COLOURS or not str(entry.get("title") or "").strip():
            raise InputError(f"a finding needs a title and a severity: {', '.join(COLOURS)}")
        finding = {key: writer.clean(entry.get(key), 1200) for key in ("where", "why", "rule", "fix")}
        finding |= {
            "title": writer.clean(entry["title"], 200, True),
            "short_fix": writer.clean(entry.get("fix"), 160),
            "severity": entry["severity"],
            "colour": COLOURS[entry["severity"]],
            "sure": entry.get("sure") is not False,
            "places": boxes_of(entry.get("place"))[:MOST_PLACES],
        }
        findings.append(finding)
    findings.sort(key=lambda finding: list(COLOURS).index(finding["severity"]))
    for number, finding in enumerate(findings, 1):
        finding["number"] = number
    return {
        "units": data["units"],
        "about": {
            **{key: writer.clean(about[key], 600, key == "part") for key in ABOUT},
            "open": [writer.clean(question, 600) for question in questions[:MOST_FINDINGS]],
        },
        "findings": findings,
        "not_run": [(writer.clean(e.get("check"), 300), writer.clean(e.get("reason"), 600)) for e in lists["not_run"]],
        "callouts": [
            (str(entry.get("feature") or entry.get("text") or entry.get("letter") or ""), bool(entry.get("unsure")), boxes_of(entry.get("place")))
            for name in ("notes", "dimensions", "frames", "datums")
            for entry in lists[name]
        ],
        "keep_clear": boxes_of(data.get("keep_clear")),
    }  # fmt: skip


def has_ink(picture, box):
    width, _, pixels = picture
    left, top, right, bottom = math.floor(box[0]), math.floor(box[1]), math.ceil(box[2]), math.ceil(box[3])
    return len(set(b"".join(pixels[y * width + left : y * width + right] for y in range(top, bottom)))) > 1


def lay_out(path, sheets_path, font, bold):
    if not font:
        raise InputError("wrong command: give a TrueType font with --font")
    writer = Writer(font, bold)
    review, pictures = load(path, writer), read_pages(sheets_path, "the sheets with --sheets")
    findings, problems = review["findings"], []

    def on_sheet(place):
        left, top, right, bottom, number = place
        if number > len(pictures):
            raise InputError(f"a place names sheet {number}, and there are {len(pictures)} pictures")
        width, height, _ = pictures[number - 1]
        return [left * width, top * height, right * width, bottom * height], number

    marked_places = [place for finding in findings for place in finding["places"]]
    for name, unsure, places in review["callouts"]:
        shown = any(a[4] == b[4] and overlap(a, b) for a in places for b in marked_places)
        if unsure and not shown:
            problems.append(f"{quote(name)} is unsure, and no finding says so at its place")
    everywhere = [on_sheet(place) for _, _, places in review["callouts"] for place in places]
    for finding in findings:
        finding["boxes"] = []
        for place in finding["places"]:
            box, number = on_sheet(place)
            finding["boxes"].append((grown(box, 0.0015 * max(pictures[number - 1][:2])), number))
            if not has_ink(pictures[number - 1], box):
                problems.append(f"finding {finding['number']} points at empty paper: is its place right?")
        finding["home"] = finding["boxes"][0][1] if finding["boxes"] else 1
        if not finding["boxes"]:
            problems.append(f"finding {finding['number']} has no place, so no line leads from its comment")
    everywhere += [box for finding in findings for box in finding["boxes"]]
    clear = [on_sheet(place) for place in review["keep_clear"]]

    sheets, marked, placed = [], [], {}
    for number, picture in enumerate(pictures, 1):
        sheet = Sheet(number, picture, [box for box, at in everywhere if at == number], [box for box, at in clear if at == number])  # fmt: skip
        sheets.append(sheet)
        here = [f for f in findings if f["home"] == number or any(at == number for _, at in f["boxes"])]
        marker = Marker(sheet, here, writer)
        items, left = marker.run()
        marked.append(marker.draw(items))
        for item in items:
            placed.setdefault((item["finding"]["number"], number), []).append(item)
        for finding in here:
            finding["left"] = finding.get("left", False) or finding["number"] in left
            if (finding["number"], number) not in placed:
                problems.append(f"finding {finding['number']} has no room for even its number on sheet {number}")
    paper = PAPER[review["units"]]
    report = make_report(review, sheets, writer, paper)
    if left := [finding for finding in findings if finding["left"]]:
        marked += list_comments(left, writer, paper)
    listed = []
    for finding in findings:
        entry = {key: finding[key] for key in ("number", "title", "severity")}
        entry["sheet"], entry["comment"] = finding["home"], not finding["left"]
        entry["boxes"] = [
            {"sheet": sheet, "box": rounded(item["box"]), "line": item["line"] and rounded(item["line"])}
            for (number, sheet), items in placed.items()
            if number == finding["number"]
            for item in items
        ]
        entry["places"] = [{"sheet": sheet, "box": rounded(box)} for box, sheet in finding["boxes"]]
        listed.append({**entry, "crops": finding["crops"]})
    return {
        "marked": marked,
        "report": report,
        "findings": listed,
        "replaced": writer.replaced,
        "problems": problems,
    }


if __name__ == "__main__":
    run(lay_out, "Work out the pages of the marked-up drawing and the report.", ["sheets", "font", "bold"])
