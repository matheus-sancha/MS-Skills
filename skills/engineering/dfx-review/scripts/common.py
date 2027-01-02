"""What the scripts share: reading the files they are given, and printing JSON.

Nothing here or in the scripts uses the network or changes a file. Only draw_pages.py writes one: the PDF it draws.
"""

import argparse
import json
import math
import os
import re
import stat
import sys
from decimal import Decimal

# Limits that no drawing of a machined part reaches. They keep a file made to exhaust the computer from doing so.
LARGEST_FILE = 100 * 1024 * 1024  # bytes
MOST_RECORDS = 1_000_000  # kept from one file
MOST_FRAMES = 10_000
MOST_DATUMS = 6  # in one frame, and in one common datum
MOST_REASONS = 5  # for one frame

# A number as drawings write it: 0.05, .05 or 0,05. The limits keep a long run of digits from slowing the search.
NUMBER = r"(?:[0-9]{1,9}(?:[.,][0-9]{1,9})?|[.,][0-9]{1,9})"


class InputError(Exception):
    """The input can't be used. The message is shown to the user."""


class Arguments(argparse.ArgumentParser):
    def error(self, message):
        raise InputError(f"wrong command: {message}")


def run(work, description, options=(), given=("file",)):
    """Runs work(given..., options...) and prints what it returns, or {"error": reason} with exit status 1.

    Only the first of `given` is required.
    """
    parser = Arguments(description=description)
    for at, name in enumerate(given):
        parser.add_argument(name, nargs="?" if at else None)
    for option in options:
        parser.add_argument(f"--{option}", metavar="FILE")
    try:
        arguments = parser.parse_args()
        result = work(*(getattr(arguments, name) for name in (*given, *options)))
        output, status = json.dumps(result, default=float, allow_nan=False), 0
    except InputError as error:
        output, status = json.dumps({"error": str(error)[:500]}), 1
    except (MemoryError, RecursionError):
        output, status = json.dumps({"error": "the file is too large or too deeply nested to read"}), 1
    except Exception as error:  # a fault in the script still has to reach the caller as JSON
        output, status = (
            json.dumps({"error": f"the script failed on this file: {type(error).__name__}: {error}"[:500]}),
            1,
        )
    print(output)
    sys.exit(status)


def read_file(path, largest=LARGEST_FILE):
    """The bytes of an ordinary file, up to `largest`."""
    try:
        found = os.stat(path)
        if not stat.S_ISREG(found.st_mode):
            raise InputError(f"cannot read {path}: it is not a file")
        if found.st_size > largest:
            raise InputError(f"cannot read {path}: it is larger than {largest // 1024**2} MB")
        with open(path, "rb") as file:
            return file.read()
    except (OSError, ValueError) as error:
        raise InputError(f"cannot read {path}: {getattr(error, 'strerror', None) or error}") from None


def decimal(text):
    """The value of a NUMBER, or None when its comma could mean thousands: 1,500."""
    if re.fullmatch(r"[1-9][0-9]{0,2},[0-9]{3}", text):
        return None
    return Decimal(text.replace(",", "."))


def frame(callout, row):
    """An empty tolerance frame in the review's schema. `feature` and `place` are for the reviewer to fill in."""
    return {
        "feature": "",
        "characteristic": None,
        "tolerance": None,
        "diameter_zone": None,
        "material_condition": None,
        "datums": [],
        "unsure": False,
        "place": None,
        "datum_modifiers": {},
        "modifiers": [],
        "callout": callout,
        "row": row,
        "why": [],
    }


def too_much(what):
    return InputError(f"the file holds more {what} than any drawing of a part, so it wasn't read")


def doubt(frame, reason):
    """Marks a frame unsure, and says why. After a few reasons, more of them tell nobody anything."""
    frame["unsure"] = True
    if len(frame["why"]) < MOST_REASONS:
        frame["why"].append(reason)
    elif len(frame["why"]) == MOST_REASONS:
        frame["why"].append("there is more that can't be read")


def quote(text):
    """Text from the file, short and in quotes, so that it can't pass for the script's own words."""
    return repr(text if len(text) <= 40 else text[:40] + "...")


# ── Pictures of pages ──────────────────────────────────────────────────────────

LARGEST_PICTURE = 20_000_000  # pixels
MOST_SHEETS = 50
HEADER = re.compile(rb"P5\s+(?:#[^\n]{0,200}\n\s*){0,5}([0-9]{1,5})\s+([0-9]{1,5})\s+255\s")


def read_pages(path, what):
    """The grey pictures in a PGM file, one for each page: [(width, height, one byte for each pixel)]."""
    if not path:
        raise InputError(f"wrong command: give the pictures of {what}")
    data, start, pages = read_file(path), 0, []
    while start < len(data):
        header = HEADER.match(data, start, start + 1200)
        if not header:
            raise InputError(f"{path} should hold grey pictures in the PGM format, as pdftoppm -gray writes them")
        width, height = int(header[1]), int(header[2])
        start = header.end() + width * height
        if not 100 <= min(width, height) or width * height > LARGEST_PICTURE or start > len(data):
            raise InputError(f"picture {len(pages) + 1} in {path} is cut off, or has a size that can't be used")
        if len(pages) == MOST_SHEETS:
            raise too_much("sheets")
        pages.append((width, height, data[header.end() : start]))
    if not pages:
        raise InputError(f"{path} holds no picture")
    return pages


def ink_of(picture):
    """1 for each pixel that differs from the paper, whatever the paper's shade, and 0 for the rest."""
    _, _, pixels = picture
    paper = max(range(256), key=pixels.count)
    return pixels.translate(bytes(abs(shade - paper) > 24 for shade in range(256)))


def grown(box, by):
    return [box[0] - by, box[1] - by, box[2] + by, box[3] + by]


def area(box):
    return max(box[2] - box[0], 0) * max(box[3] - box[1], 0)


def overlap(a, b):
    return a[0] < b[2] and b[0] < a[2] and a[1] < b[3] and b[1] < a[3]


def shared(a, b):
    """How much of the smaller box lies inside the other one: 0 to 1."""
    both = [max(a[0], b[0]), max(a[1], b[1]), min(a[2], b[2]), min(a[3], b[3])]
    return area(both) / (min(area(a), area(b)) or 1)


def is_region(box, long):
    """Is a place a whole view or table, and not one callout? A line may have to cross it. `long` is of the sheet."""
    return min(box[2] - box[0], box[3] - box[1]) > 0.07 * long


def passes(line, box):
    """Does the line go through the box, more than along its edge?"""
    x, y, to_x, to_y = line
    low, high = 0, 1
    for start, move, least, most in ((x, to_x - x, box[0], box[2]), (y, to_y - y, box[1], box[3])):
        if not move:
            if not least < start < most:
                return False
            continue
        ends = sorted(((least - start) / move, (most - start) / move))
        low, high = max(low, ends[0]), min(high, ends[1])
    return (high - low) * math.hypot(to_x - x, to_y - y) > 1


def also_at(number, places):
    """What the report says of places that its crops don't show."""
    return f"Also at {places} more place{'s' * (places > 1)}, each with a {number} on the marked-up drawing."


def boxes_of(place):
    """The places of a finding: [[left, top, right, bottom, sheet]]. A place is one box or a list of boxes."""
    if not isinstance(place, list) or not place:
        return []
    found = []
    for box in place if isinstance(place[0], list) else [place]:
        numbers = isinstance(box, list) and all(type(number) in (int, float) for number in box)
        if not numbers or len(box) not in (4, 5):
            raise InputError(f"a place should be [left, top, right, bottom], or a list of these: {quote(str(box))}")
        left, top, right, bottom, sheet = [*box, 1][:5]
        if not (0 <= left < right <= 1 and 0 <= top < bottom <= 1):
            raise InputError(
                f"the place {quote(str(box))} isn't a box in fractions of the sheet, from 0 to 1. "
                "Places read from a DXF have to be found again on the PDF"
            )
        if sheet != int(sheet) or not 1 <= sheet <= MOST_SHEETS:
            raise InputError(f"the sheet in the place {quote(str(box))} isn't a sheet number")
        found.append([left, top, right, bottom, int(sheet)])
    return found
