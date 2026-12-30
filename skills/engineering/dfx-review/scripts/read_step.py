"""Reads the GD&T stored in a STEP file (ISO 10303-21) and prints it as JSON.

    python3 read_step.py <file.stp>

Output:
    frames    one entry per row of each frame, with the fields that read_dxf.py describes, except:
        feature     empty because it isn't read. The file does tie each frame to faces of the part
        tolerance   in `unit`
        unit        "mm", "inch", ... or null when the file doesn't say
        id          the number of the row in the file, such as "#112"
        modifiers   the height of a projected zone has its unit: "projected 10 mm"
    warnings  sentences about what the frames can't show

It reads only what the file states about tolerances, and nothing about the shape of the part.
A file that can't be read prints {"error": reason} and exits 1.
"""

import math
import re
import sys

sys.dont_write_bytecode = True  # leave no __pycache__ in the skill's folder

from common import (  # noqa: E402
    MOST_DATUMS,
    MOST_FRAMES,
    MOST_RECORDS,
    InputError,
    doubt,
    frame,
    quote,
    read_file,
    run,
    too_much,
)

CHARACTERISTICS = {
    "ANGULARITY_TOLERANCE": "angularity",
    "CIRCULAR_RUNOUT_TOLERANCE": "circular runout",
    "COAXIALITY_TOLERANCE": "coaxiality",
    "CONCENTRICITY_TOLERANCE": "concentricity",
    "CYLINDRICITY_TOLERANCE": "cylindricity",
    "FLATNESS_TOLERANCE": "flatness",
    "LINE_PROFILE_TOLERANCE": "profile of a line",
    "PARALLELISM_TOLERANCE": "parallelism",
    "PERPENDICULARITY_TOLERANCE": "perpendicularity",
    "POSITION_TOLERANCE": "position",
    "ROUNDNESS_TOLERANCE": "circularity",
    "STRAIGHTNESS_TOLERANCE": "straightness",
    "SURFACE_PROFILE_TOLERANCE": "profile of a surface",
    "SYMMETRY_TOLERANCE": "symmetry",
    "TOTAL_RUNOUT_TOLERANCE": "total runout",
}
BASE, WITH_DATUMS, WITH_MODIFIERS = (
    "GEOMETRIC_TOLERANCE",
    "GEOMETRIC_TOLERANCE_WITH_DATUM_REFERENCE",
    "GEOMETRIC_TOLERANCE_WITH_MODIFIERS",
)
IS_TOLERANCE = re.compile(r"(?:\w+_)?GEOMETRIC_TOLERANCE(?:_WITH_\w+)?")
IS_ZONE = re.compile(r"(?:\w+_)?TOLERANCE_ZONE(?:_WITH_\w+)?")
CONDITIONS = {"MAXIMUM_MATERIAL_REQUIREMENT": "MMC", "LEAST_MATERIAL_REQUIREMENT": "LMC"}
ROUND_ZONES = {"cylindrical or circular", "within a circle", "within a cylinder"}
SPHERES = {"spherical", "within a sphere"}
OTHER_ZONES = {
    "between two concentric circles", "between two equidistant curves", "between two coaxial cylinders",
    "between two equidistant surfaces",
}  # fmt: skip
UNITS = {"MILLI": "mm", "CENTI": "cm", "MICRO": "µm", None: "m"}
UNIT_NAMES = {"inch": "inch", "in": "inch", "millimetre": "mm", "millimeter": "mm", "mm": "mm"}

# ── ISO 10303-21 text ──────────────────────────────────────────────────────────

# The step-reader skill has a fuller reader. This is a smaller one, so that each skill works on its own.


class Ref(str):
    """A reference to another entity: #12."""


class Enum(str):
    """An enumeration value: .MILLI."""


BREAK = re.compile(r"'[^']*'|'|/\*|;")
ENTITY = re.compile(r"\s*#\s*([0-9]{1,20})\s*=\s*")
TOKEN = re.compile(
    r"\s*(?:(?P<text>'[^']*(?:''[^']*)*')"
    r"|\#(?P<ref>[0-9]{1,20})"
    r"|(?P<number>[+-]?[0-9]+(?:\.[0-9]*)?(?:[eE][+-]?[0-9]+)?)"
    r"|\.(?P<enum>\w+)\."
    r'|"(?P<binary>[0-9A-Fa-f]*)"'
    r"|(?P<keyword>!?[A-Za-z_]\w*)"
    r"|(?P<mark>[(),$*]))",
    re.ASCII,
)
FRAME_PART = re.compile(r"TOLERANCE|ZONE", re.IGNORECASE)
USED_BY_FRAMES = re.compile(r"DATUM|MEASURE|UNIT", re.IGNORECASE)
LONGEST_PARSED = 10_000_000  # characters of all the entities about frames together
LONGEST_NAME = 60  # of a unit or a zone, far above any real one


def statements(text):
    """Splits on the semicolons that aren't inside text or comments, and drops the comments."""
    pieces, start, position = [], 0, 0
    while match := BREAK.search(text, position):
        found, position = match.group(), match.end()
        if found == "'":
            raise InputError("the STEP file is damaged: a quote is opened and never closed")
        if found[0] == "'":
            continue
        pieces.append(text[start : match.start()])
        if found == ";":
            yield " ".join(pieces).strip()
            pieces = []
        else:
            position = text.find("*/", position) + 2
            if position == 1:
                raise InputError("the STEP file is damaged: a comment is opened and never closed")
        start = position


def parse(text):
    """KEYWORD(...) or (KEYWORD(...)KEYWORD(...)) as {keyword: [parameters]}.

    A parameter is a str, float, Enum, Ref, list, None ($ or *), or a (keyword, [parameters]) tuple.
    """
    stack, keywords, keyword, position = [[]], [], None, 0
    text = text.rstrip()
    while position < len(text):
        match = TOKEN.match(text, position)
        if not match or (keyword and match["mark"] != "("):
            raise ValueError
        position, group, token = match.end(), match.lastgroup, match.group(match.lastgroup)
        if token == "(" and group == "mark":
            stack.append([])
            keywords.append(keyword)
            keyword = None
        elif token == ")" and group == "mark":
            if len(stack) == 1:
                raise ValueError
            values, name = stack.pop(), keywords.pop()
            stack[-1].append((name, values) if name else values)
        elif group == "keyword":
            keyword = token.upper()
        elif group == "mark":
            if token != ",":
                stack[-1].append(None)
        else:
            make = {
                "text": lambda text: text[1:-1],
                "ref": Ref,
                "number": float,
                "enum": lambda text: Enum(text.upper()),
            }.get(group, str)
            stack[-1].append(make(token))
    if keyword or len(stack) != 1 or len(stack[0]) != 1:
        raise ValueError
    found = stack[0] if isinstance(stack[0][0], tuple) else stack[0][0]
    if not isinstance(found, list) or not all(isinstance(record, tuple) for record in found):
        raise ValueError
    return dict(found)


def references(values):
    """Every reference in a parameter list, however deep, in the order the file has them."""
    found, waiting = [], [values]
    while waiting:
        value = waiting.pop()
        if isinstance(value, Ref):
            found.append(value)
        elif isinstance(value, (list, tuple)):
            waiting.extend(reversed(value))
    return found


class StepFile:
    """The entities that can say something about tolerances, each parsed the first time it is asked for."""

    def __init__(self, text):
        self._entities, self.frame_parts, self.has_drawn_notes, self._parsed = {}, {}, False, 0
        source = statements(text)
        if next(source, "").upper() != "ISO-10303-21":
            raise InputError('this is not a STEP file: it does not start with "ISO-10303-21;"')
        has_data = ended = False
        for line in source:
            word = line[:20].upper()
            if word == "END-ISO-10303-21":
                ended = True
                break
            has_data = has_data or word.startswith("DATA")
            match = ENTITY.match(line)
            if line[:1] == "#" and not match:
                raise InputError(f"the STEP file is damaged: {quote(line)} is not an entity")
            if match and has_data:
                self.has_drawn_notes = self.has_drawn_notes or "ANNOTATION" in line
                is_frame_part = FRAME_PART.search(line)
                if is_frame_part or USED_BY_FRAMES.search(line):
                    self._entities[match.group(1)] = line[match.end() :]
                    if len(self._entities) > MOST_RECORDS:
                        raise too_much("data about tolerances and units")
                if is_frame_part:
                    self.frame_parts[Ref(match.group(1))] = None
        if not ended:
            raise InputError('the STEP file is cut short: there is no closing "END-ISO-10303-21;"')
        if not has_data:
            raise InputError("the STEP file is not complete: it has no DATA section")
        # The entities that make up frames: tolerances, their zones and the relations between them.
        self.frame_parts = {ref: self.entity(ref) for ref in self.frame_parts}

    def entity(self, ref):
        """The {keyword: [parameters]} of an entity, or {} when `ref` doesn't lead to one."""
        if not isinstance(ref, Ref) or ref not in self._entities:
            return {}
        if isinstance(self._entities[ref], str):
            self._parsed += len(self._entities[ref])
            if self._parsed > LONGEST_PARSED:
                raise too_much("data about tolerances")
            try:
                self._entities[ref] = parse(self._entities[ref])
            except ValueError:
                raise InputError(f"the STEP file is damaged: entity #{ref} can't be read") from None
        return self._entities[ref]

    def get(self, ref, index, keyword):
        """One parameter of an entity, or None when the entity, the keyword or the parameter isn't there."""
        parameters = self.entity(ref).get(keyword, [])
        return parameters[index] if -len(parameters) <= index < len(parameters) else None


# ── Frames ─────────────────────────────────────────────────────────────────────


# Many frames can point to the same entity, so nothing below goes through a whole shared entity for each frame.


def short_name(value):
    return value.strip().lower() if isinstance(value, str) and len(value) <= LONGEST_NAME else None


def measure(step, ref):
    """(value, unit) of a length, each None when it can't be read."""
    for keyword in ("LENGTH_MEASURE_WITH_UNIT", "MEASURE_WITH_UNIT"):
        parameters = step.entity(ref).get(keyword, [])
        if len(parameters) == 2 and isinstance(parameters[0], tuple) and isinstance(parameters[1], Ref):
            kind, values = parameters[0]
            if kind.endswith("LENGTH_MEASURE") and len(values) == 1 and isinstance(values[0], float):
                value = round(values[0], 9)  # files carry noise such as 0.0250000000001
                return (value if math.isfinite(value) and value >= 0 else None), unit(step, parameters[1])
    return None, None


def unit(step, ref):
    name = step.get(ref, 0, "CONVERSION_BASED_UNIT")
    if name is not None:
        return UNIT_NAMES.get(short_name(name))
    prefix, base = step.get(ref, 0, "SI_UNIT"), step.get(ref, 1, "SI_UNIT")
    return UNITS.get(prefix) if base == "METRE" and (prefix is None or isinstance(prefix, str)) else None


def read_modifiers(values, row, where):
    """The material condition among modifiers, and doubt about any that isn't one."""
    condition, values = None, values if isinstance(values, list) else []
    if len(values) > MOST_DATUMS:
        return doubt(row, f"the {where} has {len(values)} modifiers")
    for value in values:
        name = value[1][0] if isinstance(value, tuple) and len(value[1]) == 1 else value
        if not isinstance(name, Enum):
            doubt(row, f"a modifier on the {where} isn't understood")
        elif name in CONDITIONS and condition is None:
            condition = CONDITIONS[name]
        elif where == "tolerance" and name in ("FREE_STATE", "TANGENT_PLANE"):
            row["modifiers"].append(name.lower().replace("_", " "))
        else:
            doubt(row, f"a modifier on the {where} isn't understood: {quote(name)}")
    return condition


def read_datum(step, compartment, row):
    """Adds one datum compartment to the row: a letter, or several that act as one datum."""
    base = step.get(compartment, 4, "DATUM_REFERENCE_COMPARTMENT")
    parts = [(base, step.get(compartment, 5, "DATUM_REFERENCE_COMPARTMENT"))]
    if isinstance(base, tuple) and base[0] == "COMMON_DATUM_LIST":
        kind, elements = "DATUM_REFERENCE_ELEMENT", base[1][0] if len(base[1]) == 1 else None
        if not isinstance(elements, list) or len(elements) > MOST_DATUMS:
            return doubt(row, "a common datum isn't understood")
        parts = [(step.get(ref, 4, kind), step.get(ref, 5, kind)) for ref in elements]
    letters = [step.get(ref, -1, "DATUM") for ref, _ in parts]
    if not letters or not all(isinstance(letter, str) and re.fullmatch("[A-Z]{1,2}", letter) for letter in letters):
        return doubt(row, "a datum reference isn't understood")
    row["datums"].append("-".join(letters))
    for letter, (_, modifiers) in zip(letters, parts):
        condition = read_modifiers(modifiers, row, f"datum {letter}")
        if condition:
            row["datum_modifiers"][letter] = condition


def read_shape(step, entity, named):
    """(diameter or None, sphere, reason for doubt) of a tolerance zone, from the entities it names."""
    form = next((ref for ref in named if "TOLERANCE_ZONE_FORM" in step.entity(ref)), None)
    name = step.get(form, 0, "TOLERANCE_ZONE_FORM")
    other = next((keyword for keyword in entity if IS_ZONE.fullmatch(keyword) and keyword != "TOLERANCE_ZONE"), None)
    if other or short_name(name) not in ROUND_ZONES | SPHERES | OTHER_ZONES:
        what = other or (name if isinstance(name, str) else "no name")
        return None, False, f"the shape of the tolerance zone isn't understood: {quote(what)}"
    return short_name(name) not in OTHER_ZONES, short_name(name) in SPHERES, None


def read_row(step, number, callout, position):
    entity, row = step.entity(number), frame(callout, position)
    row["id"], row["unit"] = f"#{number}", None
    row["diameter_zone"] = False  # a file states only a zone that isn't the usual one for its characteristic
    kinds = [keyword for keyword in entity if keyword in CHARACTERISTICS]
    if len(kinds) == 1:
        row["characteristic"] = CHARACTERISTICS[kinds[0]]
    else:
        doubt(row, "the file doesn't name one known characteristic")
    for keyword in entity:
        if keyword not in CHARACTERISTICS and keyword not in (BASE, WITH_DATUMS, WITH_MODIFIERS):
            doubt(row, f"the frame says more than these fields hold: {quote(keyword)}")

    # One keyword carries every parameter; several share them out.
    if len(entity) == 1:
        parameters = next(iter(entity.values()))
        systems, modifiers = parameters[4:5], []
        if len(parameters) not in (4, 5):
            doubt(row, "the frame doesn't have the usual parameters")
    else:
        parameters, systems, modifiers = (entity.get(keyword, []) for keyword in (BASE, WITH_DATUMS, WITH_MODIFIERS))
    row["tolerance"], row["unit"] = measure(step, parameters[2] if len(parameters) > 2 else None)
    if row["tolerance"] is None:
        doubt(row, "the tolerance can't be read")
    elif row["unit"] is None:
        doubt(row, "the unit of the tolerance isn't known")
    row["material_condition"] = read_modifiers(modifiers[0] if modifiers else [], row, "tolerance")
    if systems:
        found = systems[0] if isinstance(systems[0], list) and len(systems[0]) == 1 else [None]
        compartments = step.get(found[0], 4, "DATUM_SYSTEM")
        if not isinstance(compartments, list) or not 0 < len(compartments) <= MOST_DATUMS:
            doubt(row, "the datum references aren't understood")
            compartments = []
        for compartment in compartments:
            read_datum(step, compartment, row)
    return row


def read_rows(step, numbers):
    """(number, callout, row) of each tolerance. A composite frame is stored as rows that follow each other."""
    below = {}
    for entity in step.frame_parts.values():
        name, _, upper, lower = (entity.get("GEOMETRIC_TOLERANCE_RELATIONSHIP", []) + [None] * 4)[:4]
        if name == "composite" and all(isinstance(ref, Ref) and ref in numbers for ref in (upper, lower)):
            below[upper] = lower
    lowers, placed, callout = set(below.values()), set(), 0
    # Tops first, so that a row is counted under its own frame. A loop has no top, so the rest follows.
    for start in [number for number in numbers if number not in lowers] + list(numbers):
        if start in placed:
            continue
        callout, position, number = callout + 1, 1, start
        while number is not None and number not in placed:
            placed.add(number)
            yield number, callout, position
            number, position = below.get(number), position + 1


def read(path):
    data = read_file(path)
    try:
        text = data.decode("utf-8-sig")
    except UnicodeDecodeError:
        text = data.decode("latin-1")
    step = StepFile(text)
    zones = {  # of each tolerance
        ref: []
        for ref, entity in step.frame_parts.items()
        if any(keyword in CHARACTERISTICS or IS_TOLERANCE.fullmatch(keyword) for keyword in entity)
    }
    if len(zones) > MOST_FRAMES:
        raise too_much("tolerance frames")
    shapes, projected = {}, {}  # of each zone: what read_shape found, and the words for its height
    for ref, entity in step.frame_parts.items():
        if "PROJECTED_ZONE_DEFINITION" in entity:
            height, unit_name = measure(step, step.get(ref, -1, "PROJECTED_ZONE_DEFINITION"))
            for zone in references(entity["PROJECTED_ZONE_DEFINITION"][:1]):
                projected[zone] = "projected" if None in (height, unit_name) else f"projected {height:g} {unit_name}"
        elif any(IS_ZONE.fullmatch(keyword) for keyword in entity):
            named = references(list(entity.values()))
            shapes[ref] = read_shape(step, entity, named)
            for tolerance in set(named) & zones.keys():
                zones[tolerance].append(ref)

    frames = []
    for ref, callout, position in read_rows(step, zones):
        row = read_row(step, ref, callout, position)
        if len(zones[ref]) > 1:
            row["diameter_zone"] = None
            doubt(row, f"it has {len(zones[ref])} tolerance zones")
        for zone in zones[ref][:1]:
            row["diameter_zone"], sphere, reason = shapes[zone]
            if sphere:
                row["modifiers"].append("spherical")
            if zone in projected:
                row["modifiers"].append(projected[zone])
            if reason:
                doubt(row, reason)
        frames.append(row)
    warnings = []
    if not frames:
        warnings.append("The file stores no tolerance frames as data.")
        if step.has_drawn_notes:
            warnings.append("It holds notes that are only drawn. They can be read from a picture, not from the file.")
    return {"frames": frames, "warnings": warnings}


if __name__ == "__main__":
    run(read, "Print the GD&T stored in a STEP file as JSON.")
