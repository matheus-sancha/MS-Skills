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
outline such as a part, a table or the title block while there is room elsewhere. A comment without a good spot
gives up its fix, then some of its size, and then all but its number. Its whole text goes on a page after the drawing.
Input that can't be used prints {"error": reason} and exits 1.
"""

import json
import math
import sys
from itertools import accumulate
from operator import add

sys.dont_write_bytecode = True  # leave no __pycache__ in the skill's folder

from common import (  # noqa: E402
    InputError,
    also_at,
    area,
    boxes_of,
    grown,
    is_region,
    overlap,
    passes,
    quote,
    read_file,
    read_pages,
    run,
    shared,
    too_much,
)
from fonts import Font  # noqa: E402
from paper import Paper  # noqa: E402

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
MOST_PLACES = 200  # of all findings together. They keep the time near a minute at worst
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

FREE, LINE, REGION, LEADER, SOLID = range(5)  # nothing, ink, a marked view or table, a comment's line, a callout or box
PRICE = {FREE: 0, LINE: 2, REGION: 2, LEADER: 80, SOLID: 1000}  # what a cell costs the line through it, in cells
INSIDE = 1.5  # and what it costs more inside an outline, so that a line goes around a view when it can
NEAR, FAR = 0.12, 0.45  # of the sheet's longer side: how long a line may get. Near spots are tried first
TEXT_SIZE = 0.0092  # of the sheet's longer side
CROSSING = 200  # in cells: what a line across a view costs. A comment gives up its fix before it takes such a line
STYLES = [(1, True), (1, False), (0.8, False)]  # size of the text, and whether the fix is in the comment
FEW, TRIES = 3, 8  # so many comments without a good spot choose first in the next try, and the most tries in one go
FULL = 10  # with more comments without room than this, trying again in another order doesn't help
MOST_WORK = 200_000  # lines to price on one sheet. After that, no more tries
WIDTHS = [0.17, 0.23, 0.125]  # of a comment box, from the one tried first


def nearest(point, box):
    return [min(max(point[0], box[0]), box[2]), min(max(point[1], box[1]), box[3])]


def middle(box):
    return [(box[0] + box[2]) / 2, (box[1] + box[3]) / 2]


def same_place(a, b):
    """Do the boxes share more than half of the larger one?"""
    return shared(a, b) * min(area(a), area(b)) > max(area(a), area(b)) / 2


def ends_of(callout, others, long):
    """Where a line may end on a callout's edge: away from its corners, and from every other callout when it can be."""
    left, top, right, bottom = callout
    inset = 0.3 * min(right - left, bottom - top)
    points = [[left + inset + (right - left - 2 * inset) * at / 6, y] for at in range(7) for y in (top, bottom)]
    points += [[x, top + inset + (bottom - top - 2 * inset) * at / 2] for at in range(3) for x in (left, right)]
    room = [min((math.dist(point, nearest(point, other)) for other in others), default=long) for point in points]
    enough = min(max(room), inset)
    return [point for point, free in zip(points, room) if free >= enough]


class Sheet(Paper):
    """One sheet of the drawing, as a grid that knows which cells are taken."""

    def __init__(self, number, picture, callouts, keep_clear):
        super().__init__(picture)
        self.number, self.comments, self.work = (
            number,
            [],
            0,
        )  # the boxes of the comments placed so far, and lines priced
        regions = [box for box in callouts if is_region(box, self.long)]
        self.callouts = [box for box in callouts if box not in regions]
        for boxes, what in ((regions, REGION), (self.callouts, SOLID)):
            for box in boxes:
                self.fill(grown(box, self.gap), what)
        self.closed = set()
        for box in keep_clear:
            self.closed.update(self.cells_in(box))

    def fill(self, box, what):
        for cell in self.cells_in(box):
            self.cells[cell] = what

    def prepare(self, anywhere):
        """Sums over the taken cells, so that any box can be tested at once."""
        taken = self.cells.translate(b"\0" + b"\1" * 255)
        if not anywhere:
            taken = bytearray(map(max, taken, self.open.translate(b"\1\0" + bytes(254))))
        for cell in self.closed:
            taken[cell] = 1
        self.sums = [[0] * (self.columns + 1)]
        for row in range(self.rows):
            line = accumulate(taken[row * self.columns : (row + 1) * self.columns], initial=0)
            self.sums.append(list(map(add, self.sums[-1], line)))

    def free_spots(self, wide, high, around, step):
        """Where a box fits with an empty cell on each side: the left top corners, in pixels, that lie in `around`.

        It tries every so many cells.
        """
        cell, margin = self.cell, 2
        across, down = math.ceil(wide / cell) + 2 * margin, math.ceil(high / cell) + 2 * margin
        left, top, right, bottom = (int(number // cell) for number in around)
        left, top = max(0, left) // step * step, max(0, top) // step * step
        right, bottom = min(self.columns - across, right), min(self.rows - down, bottom)
        for row in range(top, bottom + 1, step):
            above, below = self.sums[row], self.sums[row + down]
            for column in range(left, right + 1, step):
                if below[column + across] - below[column] - above[column + across] + above[column] == 0:
                    yield (column + margin) * cell, (row + margin) * cell

    def find_spot(self, shapes, callout):
        """The best (cost, box, line, shape) for one of the shapes [(wide, high)] near the callout, or None."""
        best, others, ends, target = None, [], [], callout or [self.width / 2, self.height * 0.9] * 2
        if callout:
            others = [other for other in self.callouts if shared(other, callout) < 0.5]
            ends = ends_of(callout, others, self.long)
            beside = self.beside(callout)  # obstacles keep their margin, except where they touch this callout
            others = [other if overlap(other, beside) else grown(other, self.gap) for other in others] + self.comments
        for shape, (wide, high) in enumerate(shapes):
            near, far = (NEAR * self.long, FAR * self.long) if callout else (0, 2 * self.long)
            for start, reach, step in ((0, near, 2), (near, far, 4)):
                spots = []
                around = [target[0] - wide - reach, target[1] - high - reach, target[2] + reach, target[3] + reach]
                for x, y in self.free_spots(wide, high, around, step):
                    away = math.hypot(max(x - target[2], target[0] - x - wide, 0), max(y - target[3], target[1] - y - high, 0))  # fmt: skip
                    if start <= away <= reach:
                        spots.append((away / self.cell, x, y))
                spots.sort()
                for cost, x, y in spots:
                    if best and cost >= best[0]:
                        break
                    box, line = [x, y, x + wide, y + high], None
                    if callout:
                        cost, line = self.lead(box, ends, callout, others, best[0] if best else math.inf)
                    if not best or cost < best[0]:
                        best = cost, box, line, shape
                if best and best[0] <= reach / self.cell:
                    break  # a spot further away can only be worse
            if best and best[0] < PRICE[LEADER]:
                break  # the first shape that does well
        return best

    def lead(self, box, ends, callout, others, most):
        """The shortest line from a comment to its callout that meets none of the others, and its price.

        The price stops counting above `most`.
        """
        self.work += 1
        lines = [[*nearest(end, box), *end] for end in ends]
        lines.sort(key=lambda line: math.dist(line[:2], line[2:]))
        for line in lines:
            left, right = sorted((line[0], line[2]))
            top, bottom = sorted((line[1], line[3]))
            for other in others:
                if other[0] < right + 1 and left - 1 < other[2] and other[1] < bottom + 1 and top - 1 < other[3]:
                    if passes(line, other):
                        break
            else:
                break
        else:
            return PRICE[SOLID], lines[0]
        price, inside = math.dist(line[:2], line[2:]) / self.cell, 0
        for cell in self.along(line, self.beside(callout)):
            inside += not self.open[cell]
            price += PRICE[self.cells[cell]] + INSIDE * (not self.open[cell])
            if price >= most:
                return price, line
        price += PRICE[LINE] * 10 * passes(line, grown(callout, -1))
        return price + CROSSING * self.crosses(inside, callout), line

    def take(self, box, line):
        """Marks the cells of a placed comment, and those around its line, so that the next one stays clear of both."""
        around = [row * self.columns + column for row in (-1, 0, 1) for column in (-1, 0, 1)]
        for cell in self.along(line) if line else ():
            for near in around:
                if 0 <= cell + near < len(self.cells) and self.cells[cell + near] != SOLID:
                    self.cells[cell + near] = LEADER
        self.fill(grown(box, self.cell), SOLID)
        self.comments.append(grown(box, self.cell))


class Marker:
    """Puts the comments of one sheet beside their callouts."""

    def __init__(self, sheet, findings, writer):
        self.sheet, self.findings, self.writer = sheet, findings, writer

    def run(self):
        """The best try: what was placed, and the numbers of the findings whose comment had no room, that have a line
        across a view or another line, whose fix had no room, and that lack their number at a place."""
        before, found, lowest, last = bytes(self.sheet.cells), [], {}, len(STYLES) - 1
        for style in range(len(STYLES)):
            first, hopeless = [], set()
            for _ in range(TRIES):
                self.sheet.cells, self.sheet.comments = bytearray(before), []
                found.append(self.attempt(lowest, first))
                _, left, rough, short, _ = found[-1]
                hopeless.update(number for number in first[:FEW] if number in left + rough + short)
                again = [number for worst in (left, rough, short) for number in sorted(worst) if number not in hopeless]
                again = list(dict.fromkeys(again))[:FEW]
                if not again or len(left) > FULL or self.sheet.work > MOST_WORK:
                    break
                # these choose first in the next try
                first = again + [number for number in first if number not in again]
            left = min(found, key=self.faults)[1]
            if hopeless.issuperset(left) or min(lowest.values(), default=0) == last:
                break
            for number in self.around(left):  # the comments around them make room
                lowest[number] = last if len(left) > FULL else min(style + 1, last)
        return min(found, key=self.faults)

    def faults(self, tried):
        """How bad a try is. A bad line weighs as much as a few lost fixes."""
        _, left, rough, short, _ = tried
        return len(left), FEW * len(rough) + len(short)

    def places(self, finding):
        return [box for box, sheet in finding["boxes"] if sheet == self.sheet.number]

    def around(self, left):
        """The numbers of the findings with a place near one of those in `left`."""
        reach = NEAR * self.sheet.long
        near = [
            grown(box, 2 * reach)
            for finding in self.findings
            if finding["number"] in left
            for box in self.places(finding)
        ]
        return {
            finding["number"]
            for finding in self.findings
            if finding["number"] in left or any(overlap(box, other) for box in self.places(finding) for other in near)
        }

    def attempt(self, lowest, first):
        """One try, with the same answer as run(). `lowest` is the first style that a comment may have, when not 0."""
        items, left, rough, short, bare = [], [], [], [], []
        order = {number: at - len(first) for at, number in enumerate(first)}
        for finding in sorted(self.findings, key=lambda finding: order.get(finding["number"], 0)):
            callouts, style = self.places(finding), lowest.get(finding["number"], 0)
            if len(left) > FULL and finding["number"] in self.around(left):
                style = len(STYLES) - 1
            size = TEXT_SIZE * self.sheet.long * STYLES[style][0]
            number_only = {"lines": [], "wide": 2.6 * size, "high": 2.2 * size, "size": size}
            layouts, spot = [number_only], None
            if finding["home"] == self.sheet.number:  # otherwise its comment is on another sheet
                layouts, spot, beside = self.place_comment(finding, callouts, style)
                if spot is None:
                    left.append(finding["number"])
                    layouts = [number_only]
                elif finding["short_fix"] and not layouts[0]["fix"]:
                    short.append(finding["number"])
            if spot is None:
                spot, beside = self.best_spot(layouts, callouts)
            if spot is None:
                continue
            price, box, line, shape = spot
            self.sheet.take(box, line)
            items.append({"finding": finding, "box": box, "line": line, **layouts[shape]})
            named = [beside]
            for other in callouts:  # the number again at each place that doesn't touch one that has it
                if any(overlap(grown(other, self.sheet.gap), box) for box in named):
                    continue
                again, _ = self.best_spot([number_only], [other])
                if again:
                    price = max(price, again[0])
                    self.sheet.take(again[1], again[2])
                    named.append(other)
                    items.append({"finding": finding, "box": again[1], "line": again[2], **number_only})
                elif finding["number"] not in bare:
                    bare.append(finding["number"])
            if price >= CROSSING:
                rough.append(finding["number"])
        return items, left, rough, short, bare

    def place_comment(self, finding, callouts, lowest):
        """(layouts, spot, callout) in the first style with a good spot, or else in the first with any."""
        found = [], None, None
        for scale, with_fix in STYLES[lowest:]:
            size = TEXT_SIZE * self.sheet.long * scale
            layouts = [self.comment(finding, size, width * self.sheet.long, with_fix) for width in WIDTHS]
            spot, beside = self.best_spot(layouts, callouts)
            if spot and (found[1] is None or spot[0] < CROSSING):
                found = layouts, spot, beside
            if spot and spot[0] < CROSSING:
                break
        return found

    def best_spot(self, layouts, callouts):
        """(spot, callout) at the callout with the best one. Open paper first, then any empty paper.

        A line through another callout or comment never does.
        """
        shapes = [(layout["wide"], layout["high"]) for layout in layouts]
        for anywhere in (False, True):
            self.sheet.prepare(anywhere)
            spots = [(self.sheet.find_spot(shapes, callout), callout) for callout in callouts or [None]]
            spots = [(spot, callout) for spot, callout in spots if spot and spot[0] < PRICE[SOLID]]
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
        return {
            "lines": lines,
            "wide": widest + 3.5 * size,
            "high": (1.3 * len(lines) + 0.9) * size,
            "size": size,
            "fix": with_fix,
        }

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
    """What the report shows of the sheet beside a finding: [(sheet, box in pixels)], and how many places it leaves out.

    Places that are close share a crop.
    """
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
                group[1:] = joined, group[2] + 1
                break
        else:
            groups.append([sheet, box, 1])
    low = len(groups) > 1
    found = []
    for sheet, (left, top, right, bottom), _ in groups[:MOST_CROPS]:
        wide = min(max(right - left + 0.06 * sheet.long, CROP * sheet.long), sheet.width)
        high = min(max(bottom - top + 0.05 * sheet.long, wide * (0.3 if low else 0.5)), sheet.height)
        x = min(max((left + right - wide) / 2, 0), sheet.width - wide)
        y = min(max((top + bottom - high) / 2, 0), sheet.height - high)
        found.append((sheet, [x, y, x + wide, y + high]))
    if not found:  # no place: the whole first sheet
        found = [(sheets[0], [0, 0, sheets[0].width, sheets[0].height])]
    return found, sum(group[2] for group in groups[MOST_CROPS:])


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
    if not finding["sure"]:
        sure = "not certain. It rests on something that nobody has confirmed"
    elif finding["severity"] == "costly":
        sure = "the sizes are certain. Whether this is intended is still open"
    else:
        sure = "this is certain"
    return [
        (finding["where"], SMALL, False, GREY),
        (finding["why"], BODY, False, INK),
        (finding["fix"], BODY, False, INK, "Fix:"),
        (f"How sure: {sure}", SMALL, False, GREY),
        (finding["rule"] and f"Rule: {finding['rule']}", SMALL, False, GREY),
    ]


def show_finding(flow, finding, sheets):
    """A finding with its crops on the left and its text on the right."""
    crops, parts, tall, (shown, hidden) = [], [], 0, crops_of(finding, sheets)
    for sheet, (left, top, right, bottom) in shown:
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
    also = also_at(finding["number"], hidden) if hidden else ""
    said = [text for text in [(also, SMALL, False, INK), *describe(finding)] if text[0]]
    rest = flow.lines(said, flow.wide - CROP_WIDE - BETWEEN)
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
    lying = sheet.width > sheet.height
    paper = tuple(sorted(flow.paper, reverse=lying))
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
    """An extra page of the marked-up drawing, for the comments that only have their number or their title on it."""
    flow = Flow(writer, paper, "Made by Claude. An engineer has to check it before use.")
    flow.heading("Comments that had too little room on the drawing")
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
            "places": boxes_of(entry.get("place")),
        }
        findings.append(finding)
    if sum(len(finding["places"]) for finding in findings) > MOST_PLACES:
        raise too_much("places")
    if not all(str(entry.get(key) or "").strip() for entry in lists["not_run"] for key in ("check", "reason")):
        raise InputError('each entry of "not_run" needs a "check" and the "reason" why it wasn\'t done')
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
        items, left, _, short, bare = marker.run()
        marked.append(marker.draw(items))
        for lost, what, shown in ((left, "comment", "number"), (short, "fix", "title")):
            if lost:
                named = ", ".join(map(str, sorted(lost)))
                named = f"finding{'s' * (len(lost) > 1)} {named}"
                problems.append(f"no room on sheet {number} for the {what} of {named}: only the {shown} is there")
        for item in items:
            placed.setdefault((item["finding"]["number"], number), []).append(item)
        for finding in here:
            finding["left"] = finding.get("left", False) or finding["number"] in left
            finding["cut"] = finding.get("cut", False) or finding["number"] in left + short
            if (finding["number"], number) not in placed:
                problems.append(f"finding {finding['number']} has no room for even its number on sheet {number}")
            elif finding["number"] in bare:
                problems.append(
                    f"finding {finding['number']} has no room for its number at each place on sheet {number}"
                )
    paper = PAPER[review["units"]]
    report = make_report(review, sheets, writer, paper)
    if cut := [finding for finding in findings if finding["cut"]]:
        marked += list_comments(cut, writer, paper)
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
