"""Reads the GD&T tolerance frames in a DXF drawing and prints them as JSON.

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
    warnings  sentences about what the frames can't show

Symbols are looked up, never guessed. Hidden layers are read too.
A file that can't be read prints {"error": reason} and exits 1.
"""

import codecs
import io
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
    r"|\\(?P<plain>[\\{}~])"
    r"|%%(?P<code>[CcDdPpVv%])"
    r"|(?P<brace>[{}])"
    r"|(?P<other>.)",
    re.DOTALL,
)
CODE = {"c": "⌀", "d": "°", "p": "±", "v": "\v", "%": "%"}
MARK = rf"(?:[ⓂⓁⓈⒻⓉ]|Ⓟ(?:\s*{NUMBER})?)"
TOLERANCE = re.compile(rf"(?P<zone>S?⌀)?\s*(?P<value>{NUMBER})(?P<marks>(?:\s*{MARK}){{0,6}})")
LETTER = r"[A-Z]{1,2}(?:\s*[ⓂⓁⓈ])?"
DATUM = re.compile(rf"{LETTER}(?:\s*-\s*{LETTER}){{0,{MOST_DATUMS - 1}}}")

LONGEST_FRAME = 1000  # characters, formatting included
# What a text must hold to be a loose symbol, unless its style has a symbol font.
MAYBE_SYMBOL = re.compile(rf"gdt|\\U\+|[{''.join([*CHARACTERISTICS, *SAME])}]", re.IGNORECASE)
CODES_READ = {1, 2, 3, 4, 7, 10, 20, 304, 1000}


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
    needed = {"TOLERANCE", "TEXT", "MTEXT", "ATTRIB", "MULTILEADER", "STYLE", "INSERT", "DIMENSION", "ACAD_TABLE"}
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
                values.setdefault(code, []).append(value)
                kept += 1
                if kept > MOST_RECORDS:
                    raise too_much("texts and blocks")
            continue
        if name == "SECTION":
            section = values.get(2, [""])[0].strip()
        elif name == "BLOCK":
            block = values.get(2, [""])[0].strip()
        elif name in needed:
            yield section, block, name, values
        name, values = value.strip(), {}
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
    return name if "gdt" in name else None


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
        elif kind != "skip":
            character = chr(int(value, 16)) if kind == "unicode" else value
            if font and (character.islower() or font not in FONTS) and not character.isspace():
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


def point(values):
    try:
        found = [float(values[code][0]) for code in (10, 20)]
    except (KeyError, ValueError):
        return None
    return found if all(map(math.isfinite, found)) else None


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


def is_loose_symbol(text, font):
    """True for a characteristic symbol, or any letter of a GD&T font whose symbols aren't known.

    A diameter, depth or counterbore symbol doesn't count: hole notes use those.
    """
    if not font and not MAYBE_SYMBOL.search(text):
        return False
    if len(text) > LONGEST_FRAME:
        return True  # a warning too many costs less than taking a very long text apart
    text = plain(text, font)
    fonts = re.findall(r"<([^<>:]{1,200}):", text)
    return any(character in CHARACTERISTICS for character in text) or any(map(is_strange_font, fonts))


def is_strange_font(name):
    return "gdt" in name and name not in FONTS


def read(path):
    fonts, frames, texts, inserts, letters = {}, [], [], [], []
    for section, block, name, values in records(read_file(path)):
        block = block and block.upper()
        if name == "STYLE":
            files = values.get(3, []) + values.get(4, []) + values.get(1000, [])
            fonts[values.get(2, [""])[0].strip().upper()] = next(filter(None, map(font_name, files)), None)
        elif section not in ("ENTITIES", "BLOCKS"):
            continue
        elif name in ("INSERT", "DIMENSION", "ACAD_TABLE"):
            inserts.append((block, values.get(2, [""])[0].strip().upper()))
        elif name == "TOLERANCE":
            frames.append((block, values))
            if len(frames) > MOST_FRAMES:
                raise too_much("tolerance frames")
        else:
            codes = {"MTEXT": (3, 1), "MULTILEADER": (304,)}.get(name, (1,))
            text = "".join(value for code in codes for value in values.get(code, []))
            texts.append((block, values.get(7, [""])[0].strip().upper(), text))

    shown = used_blocks(inserts)
    rows = []
    for callout, (block, values) in enumerate(frames, 1):
        found, letter = read_frame(values.get(1, [""])[0], callout)
        in_block = block is not None and not is_layout(block)
        for row in found:
            row["at"] = None if in_block else point(values)
            if in_block and block not in shown:
                doubt(row, f"it is in the block {quote(block)}, which the drawing doesn't seem to show")
        if letter and found:
            found[-1]["marks_datum"] = letter
        elif letter:
            letters.append(letter)
        rows += found
        if len(rows) > MOST_FRAMES:
            raise too_much("tolerance frames")

    warnings = []
    loose = any(
        is_loose_symbol(text, fonts.get(style))
        for block, style, text in texts
        if block is None or is_layout(block) or block in shown
    )
    if loose:
        warnings.append(
            "The drawing has GD&T symbols in loose texts, outside any frame object. "
            "Read those frames from the picture of the drawing, and mark each one unsure."
        )
    if letters:
        warnings.append(f"Tolerance objects without a frame mark these datums: {', '.join(letters)}.")
    if not rows and not loose:
        warnings.append("No tolerance frames were found. Frames drawn as plain lines can only be seen in the picture.")
    return {"frames": rows, "warnings": warnings}


if __name__ == "__main__":
    run(read, "Print the GD&T tolerance frames of a DXF drawing as JSON.")
