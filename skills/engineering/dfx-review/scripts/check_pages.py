"""Checks the finished marked-up drawing and report against their layout, and prints what is wrong as JSON.

    python3 check_pages.py <layout.json> --sheets <sheets.pgm> [--marked <marked.pgm>] [--report <report.pgm>]

Input: what lay_out_pages.py printed, the same pictures of the original sheets, and pictures of the finished
pages, made in the same way: `pdftoppm -gray -scale-to 1600`.

Output:
    checked   {findings, comments, pages}: how many there are, and how many pictures of finished pages were compared
    problems  sentences about what is wrong, each with its page. Empty when all is well

The layout: every finding has its number and its comment, and each of its places is in a crop or the report says that
it isn't. No comment lies on the drawing's ink, on a callout or on another comment. Every line starts at its comment
and ends at its own callout, where no other finding's callout could claim it. It passes through no other callout,
touches no other comment or its line, and doesn't go across a view or table that it could have gone around.
The pictures: every text and picture is there, all of the drawing's ink still shows, and nothing is drawn where
the layout has nothing, as happens when a text is drawn in another font and runs out of its box.

What a picture can't tell, such as whether the callout is the right one, is for whoever looks at the pages.
Input that can't be used prints {"error": reason} and exits 1.
"""

import json
import math
import sys

sys.dont_write_bytecode = True  # leave no __pycache__ in the skill's folder

from common import (  # noqa: E402
    InputError,
    also_at,
    grown,
    ink_of,
    is_region,
    overlap,
    passes,
    quote,
    read_file,
    read_pages,
    run,
    shared,
)
from paper import Paper  # noqa: E402

LARGEST_INPUT = 50 * 1024 * 1024  # bytes
MOST_PROBLEMS = 50
DARK, FAINT = 110, 40  # how much lighter ink may get, and how different a text has to be from what is around it
STRAY = 12  # pixels: fewer than this outside the layout is the edge of a line


def near(point, box, by):
    return box[0] - by <= point[0] <= box[2] + by and box[1] - by <= point[1] <= box[3] + by


def apart(one, other):
    """The distance between two lines. 0 when they cross."""

    def side(line, point):
        x, y, to_x, to_y = line
        return (to_x - x) * (point[1] - y) - (to_y - y) * (point[0] - x)

    def away(point, line):
        x, y, to_x, to_y = line
        long = (to_x - x) ** 2 + (to_y - y) ** 2
        share = ((point[0] - x) * (to_x - x) + (point[1] - y) * (to_y - y)) / long if long else 0
        share = min(max(share, 0), 1)
        return math.dist(point, (x + share * (to_x - x), y + share * (to_y - y)))

    ends = [(one[:2], other), (one[2:], other), (other[:2], one), (other[2:], one)]
    sides = [side(line, point) for point, line in ends]
    if sides[0] * sides[1] < 0 and sides[2] * sides[3] < 0:
        return 0
    return min(away(*pair) for pair in ends)


class Pixels:
    """The pixels of a picture that are inside a box."""

    def __init__(self, picture):
        self.width, self.height, self.pixels = picture

    def rows(self, box):
        left, right = max(0, math.floor(box[0])), min(self.width, math.ceil(box[2]))
        for y in range(max(0, math.floor(box[1])), min(self.height, math.ceil(box[3]))):
            if left < right:
                yield y * self.width + left, y * self.width + right

    def shades(self, box):
        return set(b"".join(self.pixels[start:end] for start, end in self.rows(box)))


class Check:
    def __init__(self, layout, sheets):
        self.layout, self.sheets, self.problems = layout, sheets, []

    def say(self, problem):
        if len(self.problems) < MOST_PROBLEMS and problem not in self.problems:
            self.problems.append(problem)

    def check_layout(self):
        comments = []  # of the whole drawing: (number, sheet, box, line)
        findings = self.layout["findings"]
        papers = [Paper(sheet) for sheet in self.sheets]
        ink = [Pixels((width, height, ink_of((width, height, pixels)))) for width, height, pixels in self.sheets]
        for finding in findings:
            number = finding["number"]
            comments += [(number, comment["sheet"], comment["box"], comment["line"]) for comment in finding["boxes"]]
            if not finding["boxes"]:
                self.say(f"finding {number} isn't on the drawing")
            self.check_crops(finding)
        for page in ("marked", "report"):
            titles = [part["text"] for sheet in self.layout[page] for part in sheet["draw"] if "text" in part]
            for finding in findings:
                if str(finding["number"]) not in titles:
                    self.say(f"number {finding['number']} isn't on the pages of {page}")
        for at, (number, sheet, box, line) in enumerate(comments):
            where = f"comment {number} on sheet {sheet}"
            if 1 in ink[sheet - 1].shades(box):
                self.say(f"{where} covers the drawing")
            for other, on, other_box, other_line in comments[:at]:
                if on == sheet and overlap(box, other_box):
                    self.say(f"{where} covers comment {other}")
            places = [(f["number"], p["box"]) for f in findings for p in f["places"] if p["sheet"] == sheet]
            if any(overlap(box, place) for _, place in places):
                self.say(f"{where} covers a callout")
            if not line:
                continue
            reached = [place for owner, place in places if owner == number and near(line[2:], place, 1.5)]
            if not near(line[:2], box, 1.5) or not reached:
                self.say(f"the line of {where} doesn't lead from it to its callout")
                continue
            if papers[sheet - 1].crosses(papers[sheet - 1].inside(line, reached[0]), reached[0]):
                self.say(f"the line of {where} goes across a view or table")
            long = max(self.sheets[sheet - 1][:2])
            for owner, place in places:
                if owner == number or is_region(place, long) or any(shared(place, mine) >= 0.5 for mine in reached):
                    continue
                if near(line[2:], place, 1):
                    self.say(f"the line of {where} ends where it could mean the callout of comment {owner}")
                elif passes(line, place):
                    self.say(f"the line of {where} passes through the callout of comment {owner}")
            for other, on, other_box, other_line in comments:
                if on != sheet or other_box is box:
                    continue
                if passes(line, grown(other_box, 2)):
                    self.say(f"the line of {where} touches comment {other}")
                if other < number and other_line and apart(line, other_line) < 2:
                    self.say(f"the line of {where} touches the line of comment {other}")
        return len(comments)

    def check_crops(self, finding):
        """Is every place in a crop? The report has to say so of those that aren't."""
        number, hidden = finding["number"], 0
        if not finding["crops"]:
            return self.say(f"finding {number} has no crop in the report")
        for place in finding["places"]:
            width, height, _ = self.sheets[place["sheet"] - 1]
            corners = (place["box"][:2], place["box"][2:])
            for crop in finding["crops"]:
                left, top, right, bottom = crop["box"]
                seen = [left * width, top * height, right * width, bottom * height]
                if crop["sheet"] == place["sheet"] and all(near(corner, seen, 1.5) for corner in corners):
                    break
            else:
                hidden += 1
        written = (part.get("text") for page in self.layout["report"] for part in page["draw"])
        if hidden and also_at(number, hidden) not in written:
            self.say(f"finding {number} has {hidden} places in no crop, and the report doesn't say so")

    def check_pictures(self, name, pictures):
        pages = self.layout[name]
        if len(pages) != len(pictures):
            self.say(f"{name} has {len(pictures)} pages, and the layout has {len(pages)}")
        for number, (page, picture) in enumerate(zip(pages, pictures), 1):
            where, (width, height, _) = f"{name}, page {number}", picture
            scale = width / page["width"]
            if abs(page["height"] * scale - height) > 2:
                self.say(f"{where}: the page doesn't have the shape that the layout gives it")
                continue
            self.check_page(where, page, Pixels(picture), scale)

    def check_page(self, where, page, finished, scale):
        original = Pixels(self.sheets[page["sheet"] - 1]) if "sheet" in page else None
        if original and (original.width, original.height) != (finished.width, finished.height):
            return self.say(f"{where}: its picture doesn't have the size of the sheet's picture")
        allowed = bytearray(finished.width * finished.height)
        for part in page["draw"]:
            box = [number * scale for number in extent(part)]
            for start, end in finished.rows([box[0] - 3, box[1] - 3, box[2] + 3, box[3] + 3]):
                if "line" in part:  # only around the line, not the whole box that it crosses
                    start, end = along_row(part["line"], scale, start, end, finished.width)
                allowed[start:end] = b"\1" * (end - start)
            if "text" in part and part["text"].strip():
                shades = finished.shades(box)
                if not shades or max(shades) - min(shades) < FAINT:
                    self.say(f"{where}: the text {quote(part['text'])} isn't there, or can't be seen")
            if "picture" in part and len(finished.shades(box)) < 2:
                self.say(f"{where}: a picture of sheet {part['picture']} isn't there")
        drawn = ink_of((finished.width, finished.height, finished.pixels))
        if original:
            self.check_covered(where, original, finished)
            shown = ink_of((original.width, original.height, original.pixels))
            around = (0, 1, -1, original.width, -original.width)  # a line can end up one pixel beside itself
            for shift in around:
                allowed = merge(allowed, shown, shift)
        stray = int.from_bytes(drawn, "big") & ~int.from_bytes(allowed, "big")
        stray = stray.to_bytes(len(drawn), "big")
        if stray.count(1) >= STRAY:
            first = stray.index(1)
            x, y = first % finished.width, first // finished.width
            self.say(
                f"{where}: something is drawn outside the layout, {100 * x // finished.width}% from the left and "
                f"{100 * y // finished.height}% from the top"
            )

    def check_covered(self, where, original, finished):
        """Is all of the drawing's ink still dark on the finished page?"""
        width, paper = original.width, max(range(256), key=original.pixels.count)
        if paper < 128:
            return self.say(f"{where}: the sheet is dark, so whether its ink still shows wasn't checked")
        dark = original.pixels.translate(bytes(shade < 128 for shade in range(256)))
        covered, at = [], dark.find(1)
        while at >= 0:
            around = (at, at - 1, at + 1, at - width, at + width)
            shade = min(finished.pixels[pixel] for pixel in around if 0 <= pixel < len(dark))
            if shade > original.pixels[at] + DARK:
                covered.append(at)
            at = dark.find(1, at + 1)
        if len(covered) >= STRAY:
            x, y = covered[0] % width, covered[0] // width
            self.say(
                f"{where}: a part of the drawing no longer shows, {100 * x // width}% from the left and "
                f"{100 * y // original.height}% from the top"
            )


def merge(allowed, shown, shift):
    moved = int.from_bytes(shown, "big")
    moved = moved >> 8 * shift if shift >= 0 else moved << -8 * shift & (1 << 8 * len(shown)) - 1
    return (int.from_bytes(allowed, "big") | moved).to_bytes(len(shown), "big")


def extent(part):
    """The box around what a part draws."""
    if "disc" in part:
        x, y, radius = part["disc"]
        return [x - radius, y - radius, x + radius, y + radius]
    if "line" in part:
        x, y, to_x, to_y = part["line"]
        return [min(x, to_x), min(y, to_y), max(x, to_x), max(y, to_y)]
    if "text" in part:
        x, y = part["at"]
        return [x, y - part["size"], x + part["wide"], y + 0.3 * part["size"]]
    return part.get("to") or part.get("box") or part["mark"]


def along_row(line, scale, start, end, width):
    """The stretch of one row of pixels that a sloping line can be on."""
    x, y, to_x, to_y = (number * scale for number in line)
    if abs(to_y - y) < 4 or abs(to_x - x) < 4:
        return start, end
    row = start // width
    slope = (to_x - x) / (to_y - y)
    across = sorted(x + (at - y) * slope for at in (row - 3, row + 4))
    left, right = max(start, row * width + int(across[0]) - 3), min(end, row * width + int(across[1]) + 4)
    return left, max(left, right)


def check(path, sheets, marked, report):
    try:
        layout = json.loads(read_file(path, LARGEST_INPUT).decode("utf-8-sig"))
        finder = Check(layout, read_pages(sheets, "the sheets with --sheets"))
        comments = finder.check_layout()
        pages = 0
        for name, pictures in (("marked", marked), ("report", report)):
            if pictures:
                pictures = read_pages(pictures, name)
                finder.check_pictures(name, pictures)
                pages += len(pictures)
    except (ValueError, KeyError, TypeError, IndexError, AttributeError):
        raise InputError(f"{path} isn't a layout that lay_out_pages.py printed for these sheets") from None
    checked = {"findings": len(layout["findings"]), "comments": comments, "pages": pages}
    return {"checked": checked, "problems": finder.problems}


if __name__ == "__main__":
    run(check, "Check the finished pages against their layout.", ["sheets", "marked", "report"])
