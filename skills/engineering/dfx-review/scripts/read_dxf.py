"""Reads the GD&T tolerance frames, sizes, notes and lines of a DXF drawing and prints them as JSON.

    python3 read_dxf.py <file.dxf>

Output:
    frames    one entry per row of each frame, in file order:
        characteristic      "position", "flatness", ... or null
        tolerance           the number, in the drawing's own unit, or null
        diameter_zone       true or false, or null when the tolerance can't be read
        material_condition  "MMC", "LMC" or null (regardless of feature size)
        datums              the letters in order; two that act as one are "A-B"
        datum_modifiers     {letter: "MMC" or "LMC"}
        modifiers           other marks on the tolerance: "projected" with its height
                            when given, "free state", "tangent plane", "spherical"
        unsure, why         true, with the reasons, when any part can't be read for certain
        callout, row        frames with the same callout are rows of one frame
        at                  [x, y] where the frame is inserted, or null inside a block
        marks_datum         the datum letter tied to the frame, only when there is one
        feature, place      empty: the file doesn't say what a frame points to
    dimensions  one entry per dimension object:
        text        what the drawing shows, such as "20 ±0.1" or "(30)", or "" when it shows none
        measured    the length that the CAD program stored with it, or null. Always null for an angle,
                    which is stored in another unit than the drawing shows
        basic       true when the size is boxed
        kind        "linear", "angular", "diameter", "radius" or "ordinate"
        from, to    the two points it measures between, or null
        at          the middle of its text
        unsure      true when the file doesn't hold the text as drawn: `text` is then made from
                    `measured`, and a tolerance can be missing from it
    texts     {text, at} of every other note, title block text and datum letter
    shapes    the lines of the views, each one of
        {"line": [x1, y1, x2, y2]}          {"circle": [x, y, radius]}
        {"arc": [x, y, radius, start angle, end angle]}
        {"path": [[x, y], ...], "closed": bool, "curved": bool}      {"leader": [[x, y], ...]}
        with "linetype" when it isn't a full line: hidden edges are usually dashed
    blocks    [{name, in, at, scale, rotation}] for each place of a block that holds texts or shapes
    warnings  sentences about what the lists above can't show

Dimensions, texts and shapes say where they are with "in": "model", "paper", or the name of a block,
whose places count from the block's own origin. "layer_off" marks what a viewer doesn't show.
Lengths and angles are in the drawing's own unit and in degrees.

Symbols are looked up, never guessed. Frames on hidden layers are read too. What the file marks as
invisible is left out, and an invisible frame is unsure.
A file that can't be read prints {"error": reason} and exits 1.
"""

import codecs
import io
import json
import math
import re
import sys

sys.dont_write_bytecode = True  # leave no __pycache__ in the skill's folder

from common import (  # noqa: E402
    MOST_DATUMS,
    MOST_FRAMES,
    MOST_RECORDS,
    NUMBER,
    InputError,
    decimal,
    doubt,
    frame,
    quote,
    read_file,
    run,
    too_much,
)

# The letters that AutoCAD's symbol font, and the fonts that copy it, draw as symbols.
FONTS = {"gdt", "amgdt", "amgdtans", "aigdt"}
CODES = {
    "a": "∠", "b": "⟂", "c": "⏥", "d": "⌓", "e": "○", "f": "∥", "g": "⌭", "h": "↗", "i": "⌯", "j": "⌖",
    "k": "⌒", "r": "◎", "t": "⌰", "u": "⏤", "n": "⌀", "m": "Ⓜ", "l": "Ⓛ", "s": "Ⓢ", "p": "Ⓟ",
}  # fmt: skip
SAME = {"⊥": "⟂", "⫽": "∥", "Ø": "⌀", "ø": "⌀", "∅": "⌀"}
AS_ONE = str.maketrans(SAME)
CHARACTERISTICS = {
    "∠": "angularity", "⟂": "perpendicularity", "⏥": "flatness", "⌓": "profile of a surface", "○": "circularity",
    "∥": "parallelism", "⌭": "cylindricity", "↗": "circular runout", "⌯": "symmetry", "⌖": "position",
    "⌒": "profile of a line", "◎": "concentricity", "⌰": "total runout", "⏤": "straightness",
}  # fmt: skip
CONDITIONS = {"Ⓜ": "MMC", "Ⓛ": "LMC"}
MODIFIERS = {"Ⓕ": "free state", "Ⓣ": "tangent plane"}

# Every repeat below has a limit or can only match one way, so no text makes them slow.
TEXT = re.compile(
    r"\\U\+(?P<unicode>[0-9A-Fa-f]{4})"
    r"|\\[Ff](?P<font>[^;\\{}]{0,200});"
    r"|(?P<skip>\\[ACHQTWp][^;\\{}]{0,60};|\\[LlOoKk]|%%[UuOoKk])"
    r"|(?P<line>\\P|\^J|\n)"
    r"|\\S(?P<stack>[^;\\{}]{1,60});"
    r"|\\(?P<plain>[\\{}~])"
    r"|%%(?P<code>[CcDdPpVv%])"
    r"|(?P<brace>[{}])"
    r"|(?P<other>[^\\{}%^\n]+|.)",
    re.DOTALL,
)
CODE = {"c": "⌀", "d": "°", "p": "±", "v": "\v", "%": "%"}
MARK = rf"(?:[ⓂⓁⓈⒻⓉ]|Ⓟ(?:\s*{NUMBER})?)"
TOLERANCE = re.compile(rf"(?P<zone>S?⌀)?\s*(?P<value>{NUMBER})(?P<marks>(?:\s*{MARK}){{0,6}})")
LETTER = r"[A-Z]{1,2}(?:\s*[ⓂⓁⓈ])?"
DATUM = re.compile(rf"{LETTER}(?:\s*-\s*{LETTER}){{0,{MOST_DATUMS - 1}}}")

LONGEST_FRAME = 1000  # characters, formatting included
MOST_TEXT = 5_000_000  # characters in the texts of one file
MOST_LISTED = 5_000  # dimensions, texts and shapes, each
MOST_PRINTED = 300_000  # characters printed of each of those lists
MOST_POINTS = 200  # in one shape
LONGEST_TEXT = 4_000  # characters printed of one text
LONGEST_DECODED = 100_000  # characters of one text, formatting included
LONGEST_FONT = 40  # characters of a font's name: every letter in an unknown one repeats it

TEXTS = {"TEXT", "MTEXT", "ATTRIB", "MULTILEADER"}
SHAPES = {"LINE", "CIRCLE", "ARC", "LWPOLYLINE", "LEADER"}
NOT_LISTED = {"ELLIPSE", "SPLINE", "POLYLINE", "HATCH", "SOLID", "REGION", "3DSOLID", "IMAGE", "OLE2FRAME", "VIEWPORT"}
KINDS = ("linear", "linear", "angular", "diameter", "radius", "angular", "ordinate")
CODES_READ = {
    1, 2, 3, 4, 6, 7, 8, 10, 11, 12, 13, 14, 20, 21, 22, 23, 24, 40, 41, 42, 44, 45, 50, 51, 60, 62, 67, 70, 71, 147,
    230, 304, 1000, 1040, 1070,
}  # fmt: skip


# ── DXF text ───────────────────────────────────────────────────────────────────


def lines(data):
    if data.startswith(b"AutoCAD Binary DXF"):
        raise InputError(
            "this is a binary DXF, which can't be read here: export the drawing again as a text (ASCII) DXF"
        )
    if re.match(rb"AC10[0-9]{2}", data):
        raise InputError("this is a DWG file, not a DXF: export the drawing as a text (ASCII) DXF")
    try:
        data.decode("utf-8")
        encoding = "utf-8-sig"
    except UnicodeDecodeError:
        page = re.search(rb"\$DWGCODEPAGE\s{1,4}3\s{1,4}ANSI_([0-9]{3,5})\s", data[:100_000], re.IGNORECASE)
        encoding = "cp" + page.group(1).decode() if page else "cp1252"
        try:
            codecs.lookup(encoding)
        except LookupError:
            encoding = "ascii"
    # Only line ends count as line ends: str.splitlines would also split on characters inside a text.
    for line in io.TextIOWrapper(io.BytesIO(data), encoding=encoding, errors="replace", newline=None):
        yield line.rstrip("\n")


def records(data):
    """(section, block, name, {group code: [values]}) for each record this script needs."""
    needed = {"TOLERANCE", "STYLE", "LAYER", "DIMSTYLE", "INSERT", "DIMENSION", "ACAD_TABLE"} | TEXTS | SHAPES
    source = lines(data)
    section = block = name = None
    values, started, ended, number, kept = {}, False, False, 0, 0
    for code in source:
        value = next(source, "")
        number += 2
        try:
            code = int(code[:20])
        except ValueError:
            if not started:
                raise InputError("this is not a DXF file") from None
            raise InputError(f"the DXF is damaged: line {number - 1} should hold a group code") from None
        if code == 999:
            continue
        if not started and (code, value.strip()) != (0, "SECTION"):
            raise InputError("this is not a DXF file")
        started = True
        if code != 0:
            if code in CODES_READ and (name in needed or name in ("SECTION", "BLOCK")):
                found = values.setdefault(code, [])
                if name in SHAPES:  # only a few are kept, so only each one's own length counts
                    if len(found) <= (MOST_POINTS if code in (10, 20, 42) else 0):
                        found.append(value)
                    continue
                found.append(value)
                if code in (1040, 1070):
                    values.setdefault("extended", []).append((code, value.strip()))
                kept += 1
                if kept > MOST_RECORDS:
                    raise too_much("texts and blocks")
            continue
        if name == "SECTION":
            section = values.get(2, [""])[0].strip()
        elif name == "BLOCK":
            block = values.get(2, [""])[0].strip()
        elif name in needed or name in NOT_LISTED:
            yield section, block, name, values
        name, values = value.strip(), {}
        if name in needed and name not in SHAPES:
            kept += 1  # a record without any values takes memory too
            if kept > MOST_RECORDS:
                raise too_much("texts and blocks")
        if name in ("ENDBLK", "ENDSEC"):
            block = None
        if name == "EOF":
            ended = True
            break
    if not started:
        raise InputError("this is not a DXF file: it is empty")
    if not ended:
        raise InputError("the DXF is cut short: it has no EOF at its end. Export it again")


# ── Symbols ────────────────────────────────────────────────────────────────────


def font_name(text):
    """A font such as "gdt.shx" or "AIGDT|b0|i0" by its bare name, when it is a GD&T font. Otherwise None."""
    name = text.split("|")[0].strip().lower().removesuffix(".shx").removesuffix(".ttf")
    if "gdt" not in name:
        return None
    return name if len(name) <= LONGEST_FONT else "gdt..."


def plain(text, font=None):
    """Drawing text with its formatting removed and each symbol as one Unicode character.

    Compartments end up separated by \\v and rows by \\n. A letter of a GD&T font that has no
    known symbol becomes <font:letter>, which fits none of the patterns above.
    """
    found, outside = [], []
    for match in TEXT.finditer(text):
        kind, value = match.lastgroup, match.group(match.lastgroup)
        if kind == "font":
            font = font_name(value)
        elif kind == "brace":
            if value == "{":
                outside.append(font)
            elif outside:
                font = outside.pop()
        elif kind == "line":
            found.append("\n")
        elif kind == "code":
            found.append(CODE[value.lower()])
        elif kind == "plain":
            found.append(" " if value == "~" else value)
        elif kind == "stack":  # two limits one above the other: "+0.02^ 0"
            found.append(" " + "/".join(part.strip() for part in re.split(r"[\^/#]", value)))
        elif kind != "skip":
            characters = chr(int(value, 16)) if kind == "unicode" else value
            if not font:
                found.append(characters.translate(AS_ONE))
                continue
            for character in characters:
                if (character.islower() or font not in FONTS) and not character.isspace():
                    known = font in FONTS and CODES.get(character)
                    found.append(known or f"<{font}:{character}>")
                else:
                    found.append(SAME.get(character, character))
    return "".join(found)


# ── Frames ─────────────────────────────────────────────────────────────────────


def read_tolerance(row, text):
    match = TOLERANCE.fullmatch(text)
    if not match:
        return doubt(row, f"the tolerance isn't a plain number: {quote(text)}")
    value = decimal(match["value"])
    if value is None:
        return doubt(row, f"the tolerance {match['value']} can be read with a decimal or a thousands comma")
    marks = re.findall(MARK, match["marks"])
    row["tolerance"] = float(value)
    row["diameter_zone"] = bool(match["zone"])
    if match["zone"] == "S⌀":
        row["modifiers"].append("spherical")
    conditions = [mark for mark in marks if mark in "ⓂⓁⓈ"]
    if len(conditions) > 1:
        doubt(row, f"the tolerance has more than one material condition: {quote(text)}")
    elif conditions:
        row["material_condition"] = CONDITIONS.get(conditions[0])
    for mark in marks:
        if mark in MODIFIERS:
            row["modifiers"].append(MODIFIERS[mark])
        elif mark[0] == "Ⓟ":
            row["modifiers"].append(f"projected {mark[1:].strip().replace(',', '.')}".strip())


def read_row(text, callout, position):
    row = frame(callout, position)
    first, *others = [cell.strip() for cell in text.split("\v")]
    row["characteristic"] = CHARACTERISTICS.get(first)
    if not row["characteristic"]:
        doubt(row, f"the characteristic symbol isn't known: {quote(first)}")
    read_tolerance(row, others[0] if others else "")
    cells = list(filter(None, others[1:]))
    if len(cells) > MOST_DATUMS:
        doubt(row, f"it has {len(cells)} compartments after the tolerance")
        cells = []
    for cell in cells:
        if not DATUM.fullmatch(cell):
            doubt(row, f"a compartment isn't a datum: {quote(cell)}")
            continue
        parts = [part.strip() for part in cell.split("-")]
        row["datums"].append("-".join(part.rstrip("ⓂⓁⓈ").strip() for part in parts))
        for part in parts:
            if part[-1] in CONDITIONS:
                row["datum_modifiers"][part[:-1].strip()] = CONDITIONS[part[-1]]
    return row


def read_frame(text, callout):
    """(rows, datum letter) of one TOLERANCE object. AutoCAD puts the letter of a datum it marks on a line below."""
    rows, letter, with_height = [], None, set()
    if len(text) > LONGEST_FRAME:
        row = frame(callout, 1)
        doubt(row, f"its text is too long for a tolerance frame: {quote(text)}")
        return [row], None
    for line in filter(None, (line.strip(" ") for line in plain(text).split("\n"))):
        height = re.fullmatch(rf"({NUMBER})\s*Ⓟ", line)
        if "\v" in line or not (height or re.fullmatch(r"-?[A-Z]{1,2}-?", line)):
            rows.append(read_row(line, callout, len(rows) + 1))
        elif not height:
            letter = line.strip("-")
        elif rows:
            others = [mark for mark in rows[-1]["modifiers"] if not mark.startswith("projected")]
            if len(rows) in with_height or any(mark.startswith("projected ") for mark in rows[-1]["modifiers"]):
                doubt(rows[-1], "it has more than one height for the projected zone")
                rows[-1]["modifiers"] = [*others, "projected"]
            else:
                rows[-1]["modifiers"] = [*others, f"projected {height[1].replace(',', '.')}"]
            with_height.add(len(rows))
    if not rows and not letter:
        rows = [read_row("", callout, 1)]
    return rows, letter


def used_blocks(inserts):
    """The blocks that the drawing shows, directly or inside another one, from (block or None, block it uses) pairs."""
    uses, shown = {}, set()
    for outer, inner in inserts:
        uses.setdefault(outer, []).append(inner)
    waiting = [outer for outer in uses if outer is None or is_layout(outer)]
    while waiting:
        for inner in uses.get(waiting.pop(), []):
            if inner not in shown:
                shown.add(inner)
                waiting.append(inner)
    return shown


def is_layout(block):
    return block[:1] in ("*", "$") and block[1:].startswith(("MODEL_SPACE", "PAPER_SPACE"))


def is_dimension(block):
    return (block or "").startswith("*D")


def is_loose_symbol(text):
    """True when decoded text has a characteristic symbol, or any letter of a GD&T font whose symbols aren't known.

    A diameter, depth or counterbore symbol doesn't count: hole notes use those.
    """
    if any(character in CHARACTERISTICS for character in text):
        return True
    return "gdt" in text and any(map(is_strange_font, re.findall(r"<([^<>:]{1,200}):", text)))


def is_strange_font(name):
    return "gdt" in name and name not in FONTS


# ── Sizes, notes and lines ─────────────────────────────────────────────────────


def number(values, code, otherwise=None):
    try:
        found = float(values[code][0])
    except (KeyError, ValueError):
        return otherwise
    return round(found, 4) if abs(found) < 1e9 else otherwise  # also false for nan


def pair(values, code):
    found = [number(values, code), number(values, code + 10)]
    return None if None in found else found


def path(values):
    """Every point of a shape that has many, or None when one can't be read."""
    across, up = values.get(10, []), values.get(20, [])
    if len(across) != len(up) or not 2 <= len(across) <= MOST_POINTS:
        return None
    found = [pair({10: [x], 20: [y]}, 10) for x, y in zip(across, up)]
    return None if None in found else found


def shape_of(name, values):
    """A shape in the form the top of this file describes, or None when it can't be read for certain."""
    if number(values, 230, 1) < 0:  # drawn from behind, so its places are mirrored
        return None
    if name in ("LWPOLYLINE", "LEADER"):
        points = path(values)
        if points is None:
            return None
        if name == "LEADER":
            return {"leader": points}
        curved = any(bulge.strip().strip("-0.") for bulge in values.get(42, []))
        return {"path": points, "closed": int(number(values, 70, 0)) % 2 == 1, "curved": curved}
    codes = {"LINE": (10, 20, 11, 21), "CIRCLE": (10, 20, 40), "ARC": (10, 20, 40, 50, 51)}[name]
    found = [number(values, code) for code in codes]
    return None if None in found else {name.lower(): found}


def is_boxed(values):
    """A negative gap around the text is how a DXF says that a size is basic. None when it doesn't say."""
    if 147 in values:
        return number(values, 147, 0) < 0
    extended = values.get("extended", [])
    for (code, value), (_, gap) in zip(extended, extended[1:]):
        if (code, value) == (1070, "147"):
            return gap.startswith("-")
    return None


def name_in(values, code):
    return values.get(code, [""])[0].strip().upper()


def place_in(block, values):
    """Which space or block something is drawn in."""
    if block is None:
        return "paper" if number(values, 67) == 1 else "model"
    if is_layout(block):
        return "paper" if "PAPER" in block else "model"
    return block[:100]


def is_invisible(name, values):
    return number(values, 60, 0) == 1 or (name == "ATTRIB" and int(number(values, 70, 0)) % 2 == 1)


def places_of(name, values):
    """(at, scale, rotation) of each place of a block. One INSERT can be a grid of columns and rows."""
    at = pair(values, 10)
    if name == "ACAD_TABLE":  # the other codes mean something else in a table
        along = pair(values, 11) or [1, 0]
        yield at, [1, 1], round(math.degrees(math.atan2(along[1], along[0])), 4)
        return
    scale, rotation = [number(values, 41, 1), number(values, 42, 1)], number(values, 50, 0)
    turn = math.radians(rotation)
    for row in range(max(1, int(number(values, 71, 1))) if at else 1):
        for column in range(max(1, int(number(values, 70, 1))) if at else 1):
            across, up = column * number(values, 44, 0), row * number(values, 45, 0)
            x = at and at[0] + across * math.cos(turn) - up * math.sin(turn)
            y = at and at[1] + across * math.sin(turn) + up * math.cos(turn)
            yield at and [round(x, 4), round(y, 4)], scale, rotation


def shorten(text):
    return text if len(text) <= LONGEST_TEXT else text[:LONGEST_TEXT] + "..."


def cut(entries):
    """Shortens a list that is too long to print, and says whether it did."""
    left = MOST_PRINTED
    for count, entry in enumerate(entries):
        left -= len(json.dumps(entry))
        if left < 0 or count == MOST_LISTED:
            del entries[count:]
            return True
    return False


class Drawing:
    """What the file draws, collected in one pass and put in order after it: styles can come later than their use."""

    def __init__(self):
        self.fonts, self.layers, self.boxed = {}, {}, {}
        self.frames, self.texts, self.dimensions, self.shapes, self.inserts = [], [], [], [], []
        self.left_out, self.characters, self.warnings = {}, 0, []

    def add(self, section, block, name, values):
        if name == "STYLE":
            files = values.get(3, []) + values.get(4, []) + values.get(1000, [])
            self.fonts[name_in(values, 2)] = next(filter(None, map(font_name, files)), None)
        elif name == "LAYER":
            off = number(values, 62, 0) < 0 or int(number(values, 70, 0)) % 2 == 1
            self.layers[name_in(values, 2)] = (off, name_in(values, 6))
        elif name == "DIMSTYLE":
            self.boxed[name_in(values, 2)] = is_boxed(values)
        elif section not in ("ENTITIES", "BLOCKS"):
            return
        elif name != "TOLERANCE" and is_invisible(name, values):
            return
        elif name in TEXTS:
            codes = {"MTEXT": (3, 1), "MULTILEADER": (304,)}.get(name, (1,))
            text = "".join(value for code in codes for value in values.get(code, []) if value != "LEADER_LINE{")
            self.characters += len(text)
            if self.characters > MOST_TEXT:
                raise too_much("text")
            self.texts.append((block, text, name, values))
        elif name in SHAPES:
            if len(self.shapes) <= MOST_LISTED and not is_dimension(block):
                self.shapes.append((block, name, values))
        elif name in NOT_LISTED:
            self.left_out[(block, name)] = self.left_out.get((block, name), 0) + 1
        elif name == "TOLERANCE":
            self.frames.append((block, values))
            if len(self.frames) > MOST_FRAMES:
                raise too_much("tolerance frames")
        else:
            self.inserts.append((block, name_in(values, 2), name, values))
            if name == "DIMENSION":
                self.dimensions.append((block, values))

    def find_blocks(self):
        uses = [(outer, inner) for outer, inner, *_ in self.inserts]
        self.shown = used_blocks(uses)
        # A dimension draws its own block, with its text and arrows. Those aren't notes or lines of a view.
        self.in_views = used_blocks([(outer, inner) for outer, inner in uses if not is_dimension(inner)])

    def keep_shapes(self, found):
        """Fills the list of shapes again, only with those of blocks that the drawing shows."""
        self.shapes = []
        for section, block, name, values in found:
            if name in SHAPES and self.is_in_view(block and block.upper()):
                self.add(section, block and block.upper(), name, values)
                if len(self.shapes) > MOST_LISTED:
                    break

    def finish(self):
        rows, letters = self.read_frames()
        dimensions, texts, loose = self.read_texts()
        shapes = self.read_shapes()
        blocks = self.placed({entry["in"] for entry in [*texts, *shapes]})
        warnings = self.warnings
        if loose:
            warnings.append(
                "The drawing has GD&T symbols in loose texts, outside any frame object. Read those frames in a PDF of "
                "the same drawing or, without one, from the texts listed here. Mark each one unsure."
            )
        if letters:
            warnings.append(f"Tolerance objects without a frame mark these datums: {', '.join(letters)}.")
        if not rows and not loose:
            warnings.append(
                "No tolerance frames were found. Frames drawn as plain lines can only be seen in a PDF of the drawing."
            )
        for what, found in (("dimensions", dimensions), ("texts", texts), ("shapes", shapes)):
            if cut(found) or (what == "shapes" and len(self.shapes) > MOST_LISTED):
                warnings.append(f"The drawing has more {what} than the {len(found)} listed here.")
        if names := self.names_left_out():
            warnings.append(f"Drawn, but not listed here: {names}.")
        return {
            "frames": rows,
            "dimensions": dimensions,
            "texts": texts,
            "shapes": shapes,
            "blocks": blocks,
            "warnings": warnings,
        }

    def is_shown(self, block):
        return block is None or is_layout(block) or block in self.shown

    def is_in_view(self, block):
        return block is None or is_layout(block) or block in self.in_views

    def names_left_out(self):
        found = {}
        for (block, name), count in self.left_out.items():
            if self.is_in_view(block):
                found[name] = found.get(name, 0) + count
        return ", ".join(f"{count} {name}" for name, count in sorted(found.items()))

    def drawn(self, entry, block, values):
        """Adds where something is, and whether a viewer shows it."""
        entry["in"] = place_in(block, values)
        if self.layers.get(name_in(values, 8), (False, ""))[0]:
            entry["layer_off"] = True
        return entry

    def read_frames(self):
        rows, letters = [], []
        for callout, (block, values) in enumerate(self.frames, 1):
            found, letter = read_frame(values.get(1, [""])[0], callout)
            in_block = block is not None and not is_layout(block)
            for row in found:
                row["at"] = None if in_block else pair(values, 10)
                if is_invisible("TOLERANCE", values):
                    doubt(row, "the file marks it as invisible")
                if in_block and block not in self.shown:
                    doubt(row, f"it is in the block {quote(block)}, which the drawing doesn't seem to show")
            if letter and found:
                found[-1]["marks_datum"] = letter
            elif letter:
                letters.append(letter)
            rows += found
            if len(rows) > MOST_FRAMES:
                raise too_much("tolerance frames")
        return rows, letters

    def read_texts(self):
        """(dimensions, other texts, whether any of them has loose GD&T symbols)"""
        texts, by_block, loose, too_long = [], {}, False, 0
        for block, text, name, values in self.texts:
            if not self.is_shown(block):
                continue
            decoded = plain(text[:LONGEST_DECODED], self.fonts.get(name_in(values, 7)))
            loose = loose or is_loose_symbol(decoded)
            too_long += len(text) > LONGEST_DECODED or len(decoded) > LONGEST_TEXT
            text = shorten(decoded.replace("\v", " | ").strip())
            so_far = by_block.setdefault(block, "")
            if is_dimension(block):
                if len(so_far) <= LONGEST_TEXT:  # more than that is never printed
                    by_block[block] = f"{so_far} {text}".strip()
                continue
            if text and self.is_in_view(block) and len(texts) <= MOST_LISTED:
                at = pair(values, 12 if name == "MULTILEADER" else 10)
                texts.append(self.drawn({"text": text, "at": at}, block, values))
        for outer, inner, name, _ in self.inserts:
            if name == "ACAD_TABLE" and inner not in by_block:
                self.left_out[(outer, name)] = self.left_out.get((outer, name), 0) + 1
        dimensions = []
        for block, values in [entry for entry in self.dimensions if self.is_shown(entry[0])][: MOST_LISTED + 1]:
            kind = int(number(values, 70, 0)) % 8
            kind = KINDS[kind] if kind < len(KINDS) else None
            measured = None if kind == "angular" else number(values, 42)
            shown, own = by_block.get(name_in(values, 2), ""), values.get(1, [""])[0]
            too_long += len(shown or own) > LONGEST_TEXT
            shown, written = shorten(shown), plain(own[:LONGEST_TEXT] or "<>")
            rebuilt = not shown and "<>" in written
            if not shown:
                shown = shorten(written.replace("<>", "" if measured is None else f"{measured:g}").strip())
            boxed = is_boxed(values)
            entry = {
                "text": shown,
                "measured": measured,
                "basic": bool(self.boxed.get(name_in(values, 3)) if boxed is None else boxed),
                "kind": kind,
                "from": pair(values, 13),
                "to": pair(values, 14),
                "at": pair(values, 11),
            }
            if rebuilt:
                entry["unsure"] = True
            dimensions.append(self.drawn(entry, block, values))
        if too_long:
            self.warnings.append(f"{too_long} texts are too long to list whole. Read them in a PDF of the drawing.")
        return dimensions, texts, loose

    def read_shapes(self):
        found = []
        for block, name, values in self.shapes:
            if not self.is_in_view(block):
                continue
            shape = shape_of(name, values)
            if shape is None:
                self.left_out[(block, name)] = self.left_out.get((block, name), 0) + 1
                continue
            linetype = name_in(values, 6)
            if linetype in ("", "BYLAYER"):
                linetype = self.layers.get(name_in(values, 8), (False, ""))[1]
            if linetype not in ("", "CONTINUOUS", "BYBLOCK"):
                shape["linetype"] = linetype[:40]
            found.append(self.drawn(shape, block, values))
        return found

    def placed(self, used):
        """Where the blocks in `used`, and the ones around them, are inserted."""
        inserts = [insert for insert in self.inserts if insert[2] != "DIMENSION" and self.is_in_view(insert[0])]
        around = {}
        for outer, inner, *_ in inserts:
            around.setdefault(inner, set()).add(outer)
        waiting = [name for name in used if name in around]
        wanted = set(waiting)
        while waiting:
            new = {outer for outer in around.get(waiting.pop(), ()) if outer in around} - wanted
            wanted |= new
            waiting += new
        found = []
        for outer, inner, name, values in inserts:
            if inner not in wanted:
                continue
            for at, scale, rotation in places_of(name, values):
                if len(found) == MOST_LISTED:
                    self.warnings.append(f"The drawing has more places of blocks than the {MOST_LISTED} listed here.")
                    return found
                entry = {"name": inner[:100], "at": at, "scale": scale, "rotation": rotation}
                found.append(self.drawn(entry, outer, values))
        return found


def read(path):
    data, drawing = read_file(path), Drawing()
    for section, block, name, values in records(data):
        drawing.add(section, block and block.upper(), name, values)
    drawing.find_blocks()
    if len(drawing.shapes) > MOST_LISTED:  # blocks that aren't shown may have filled the list
        drawing.keep_shapes(records(data))
    return drawing.finish()


if __name__ == "__main__":
    run(read, "Print the tolerance frames, sizes, notes and lines of a DXF drawing as JSON.")
