"""Reads a STEP file (ISO 10303-21) and prints what it holds as JSON.

    python3 parse_step.py '<file.stp>'

Output:
    header    file_name, originating_system, schema ("AP203", "AP214", "AP242" or
              null for any other) and schema_id, the schema name as the file writes it
    units     length and mass, each {name, si_factor} (metres or kilograms per unit),
              or null when the file states none, or mixes several (see warnings)
    kind      "part", "assembly", "drawing", or null when the file holds none of them
    products  the top-level products. Each is {id, name, instance, placement, children}:
              instance names this use of the product in its parent; placement puts it in
              the parent's coordinates, p_parent = rotation * p + translation (rotation
              is a list of rows), and is null when the file gives none
    warnings  sentences about anything the values above can't show

A file that can't be read as STEP prints one line on stderr and exits 1.
"""

import argparse
import json
import re
import sys

SCHEMAS = [
    ("CONFIG_CONTROL_DESIGN", "AP203"),
    ("AP203_", "AP203"),
    ("AUTOMOTIVE_DESIGN", "AP214"),
    ("AP242_", "AP242"),
]

SI_PREFIXES = {
    "EXA": 18, "PETA": 15, "TERA": 12, "GIGA": 9, "MEGA": 6, "KILO": 3, "HECTO": 2, "DECA": 1,
    "DECI": -1, "CENTI": -2, "MILLI": -3, "MICRO": -6, "NANO": -9, "PICO": -12, "FEMTO": -15, "ATTO": -18,
}  # fmt: skip

# Any of these means the file holds a 3D body.
BODIES = [
    "CLOSED_SHELL", "OPEN_SHELL", "CONNECTED_FACE_SET", "ADVANCED_FACE", "TESSELLATED_SOLID", "TESSELLATED_SHELL",
    "EXTRUDED_AREA_SOLID", "REVOLVED_AREA_SOLID", "CSG_SOLID", "RECTANGULAR_TRIMMED_SURFACE", "CURVE_BOUNDED_SURFACE",
]  # fmt: skip
SHEETS = ["DRAWING_REVISION", "DRAUGHTING_DRAWING_REVISION", "DRAWING_SHEET_REVISION"]
CURVES = [
    "LINE", "POLYLINE", "CIRCLE", "ELLIPSE", "TRIMMED_CURVE", "COMPOSITE_CURVE", "B_SPLINE_CURVE",
    "B_SPLINE_CURVE_WITH_KNOTS", "BEZIER_CURVE", "UNIFORM_CURVE", "QUASI_UNIFORM_CURVE",
]  # fmt: skip


class StepError(Exception):
    """The file can't be read as STEP. The message is shown to the user."""


# ── ISO 10303-21 text ──────────────────────────────────────────────────────────


class Ref(int):
    """A reference to another entity: #12."""


class Enum(str):
    """An enumeration value: .MILLI."""


BREAK = re.compile(r"'[^']*'|/\*.*?\*/|;|'", re.DOTALL)
ENTITY = re.compile(r"\s*#\s*(\d+)\s*=\s*(!?[A-Za-z_]\w*)?")
TOKEN = re.compile(
    r"\s*(?:(?P<text>'[^']*(?:''[^']*)*')"
    r"|\#(?P<ref>\d+)"
    r"|(?P<number>[+-]?\d+(?:\.\d*)?(?:[eE][+-]?\d+)?)"
    r"|\.(?P<enum>\w+)\."
    r'|"(?P<binary>[0-9A-Fa-f]*)"'
    r"|(?P<keyword>!?[A-Za-z_]\w*)"
    r"|(?P<mark>[(),$*]))"
)
ESCAPE = re.compile(
    r"\\(?:(\\)|P([A-I])\\|S\\(.)|X\\([0-9A-F]{2})|X2\\((?:[0-9A-F]{4})*)\\X0\\|X4\\((?:[0-9A-F]{8})*)\\X0\\)",
    re.DOTALL,
)


def statements(text):
    """Splits on the semicolons that aren't inside text or comments, and drops the comments."""
    pieces, start = [], 0
    for match in BREAK.finditer(text):
        found = match.group()
        if found == "'":
            raise StepError("it is damaged: a quote is opened and never closed")
        if found[0] == "'":
            continue
        pieces.append(text[start : match.start()])
        start = match.end()
        if found == ";":
            yield " ".join(pieces).strip()
            pieces = []


def decode(text):
    """Turns the standard's escapes for non-ASCII characters into those characters."""
    page = "iso8859-1"

    def character(match):
        nonlocal page
        backslash, new_page, shifted, latin, utf16, utf32 = match.groups()
        if backslash:
            return "\\"
        if new_page:
            page = f"iso8859-{ord(new_page) - ord('A') + 1}"
            return ""
        if shifted:
            return bytes([(ord(shifted) & 0x7F) | 0x80]).decode(page, "replace")
        if latin:
            return chr(int(latin, 16))
        if utf16:
            return bytes.fromhex(utf16).decode("utf-16-be", "replace")
        return bytes.fromhex(utf32 or "").decode("utf-32-be", "replace")

    return ESCAPE.sub(character, text.replace("''", "'"))


def parse_entity(text):
    """Parses KEYWORD(...) or (KEYWORD(...)KEYWORD(...)) into {keyword: [parameters]}.

    A parameter is a str, int, float, Enum, Ref, list, None ($ or *), or a
    (keyword, [parameters]) tuple for a typed value such as LENGTH_MEASURE(25.4).
    """
    stack, keywords, keyword, position = [[]], [], None, 0
    text = text.rstrip()
    while position < len(text):
        match = TOKEN.match(text, position)
        if not match:
            raise ValueError
        position = match.end()
        group, token = match.lastgroup, match.group(match.lastgroup)
        if keyword and token != "(":
            raise ValueError
        if token == "(":
            stack.append([])
            keywords.append(keyword)
            keyword = None
        elif token == ")":
            if len(stack) == 1:
                raise ValueError
            items, name = stack.pop(), keywords.pop()
            stack[-1].append((name, items) if name else items)
        elif group == "keyword":
            keyword = token.upper()
        elif group == "text":
            stack[-1].append(decode(token[1:-1]))
        elif group == "ref":
            stack[-1].append(Ref(token))
        elif group == "number":
            stack[-1].append(float(token) if re.search("[.eE]", token) else int(token))
        elif group == "enum":
            stack[-1].append(Enum(token.upper()))
        elif group == "binary":
            stack[-1].append(token)
        elif token != ",":
            stack[-1].append(None)
    if keyword or len(stack) != 1 or len(stack[0]) != 1:
        raise ValueError
    records = stack[0] if isinstance(stack[0][0], tuple) else stack[0][0]
    if not isinstance(records, list) or not all(isinstance(record, tuple) for record in records):
        raise ValueError
    return dict(records)


class StepFile:
    """The entities of a STEP file, each parsed the first time it is asked for."""

    def __init__(self, text):
        self.header = {}
        self._entities = {}
        self._by_keyword = {}
        section, sections, ended = None, set(), False
        lines = statements(text)
        if next(lines, "").upper() != "ISO-10303-21":
            raise StepError('it is not an ISO 10303-21 (STEP) file: it does not start with "ISO-10303-21;"')
        for line in lines:
            word = line[:20].upper()
            if word == "END-ISO-10303-21":
                ended = True
                break
            if word == "ENDSEC":
                section = None
            elif section is None:
                section = re.match(r"\w*", word).group()
                sections.add(section)
            elif section == "HEADER":
                self.header.update(self._parse(line, "the header"))
            elif section == "DATA":
                self._add(line)
        if not ended:
            raise StepError('it is cut short: there is no closing "END-ISO-10303-21;"')
        for needed in ("HEADER", "DATA"):
            if needed not in sections:
                raise StepError(f"it is not a complete STEP file: it has no {needed} section")

    def _parse(self, text, where):
        try:
            return parse_entity(text)
        except ValueError:
            raise StepError(f"it is damaged: {where} can't be read") from None

    def _add(self, line):
        match = ENTITY.match(line)
        if not match:
            raise StepError(f"it is damaged: {line[:40]!r} is not an entity")
        number, body = int(match.group(1)), line[match.start(2) if match.group(2) else match.end() :]
        if match.group(2):
            keywords = [match.group(2).upper()]
        else:
            body = self._parse(body, f"entity #{number}")
            keywords = body
        self._entities[number] = body
        for keyword in keywords:
            self._by_keyword.setdefault(keyword, []).append(Ref(number))

    def all(self, *keywords):
        """References to every entity of these types, in file order within each type."""
        return [ref for keyword in keywords for ref in self._by_keyword.get(keyword, [])]

    def entity(self, ref):
        """The {keyword: [parameters]} of an entity, or {} when `ref` doesn't lead to one."""
        if not isinstance(ref, Ref) or ref not in self._entities:
            return {}
        if isinstance(self._entities[ref], str):
            self._entities[ref] = self._parse(self._entities[ref], f"entity #{ref}")
        return self._entities[ref]

    def get(self, ref, index, *keywords):
        """One parameter of an entity, read under the first of `keywords` it has, or None."""
        entity = self.entity(ref)
        for keyword in keywords:
            parameters = entity.get(keyword, [])
            if -len(parameters) <= index < len(parameters):
                return parameters[index]
        return None

    def follow(self, ref, index, *keywords):
        """Like get, for a parameter that references another entity: a Ref, or None."""
        value = self.get(ref, index, *keywords)
        return value if isinstance(value, Ref) else None


def text_or_none(value):
    return value if isinstance(value, str) and value.strip() else None


def items(value):
    return value if isinstance(value, list) else []


# ── Header ─────────────────────────────────────────────────────────────────────


def read_header(step):
    names = [name for value in step.header.get("FILE_SCHEMA", []) for name in items(value) if text_or_none(name)]
    if not names:
        raise StepError("it is not a complete STEP file: its header has no FILE_SCHEMA")
    schema_id, schema = names[0], None
    for name in names:
        known = [label for prefix, label in SCHEMAS if name.upper().startswith(prefix)]
        if known:
            schema_id, schema = name, known[0]
            break
    file_name = step.header.get("FILE_NAME", []) + [None] * 7
    return {
        "file_name": text_or_none(file_name[0]),
        "originating_system": text_or_none(file_name[5]),
        "schema": schema,
        "schema_id": schema_id,
    }


# ── Units ──────────────────────────────────────────────────────────────────────


def conversion_base(step, unit):
    """(value, unit) that a CONVERSION_BASED_UNIT such as the inch is defined by."""
    measure = step.follow(unit, 1, "CONVERSION_BASED_UNIT")
    for parameters in step.entity(measure).values():
        if len(parameters) == 2 and isinstance(parameters[0], tuple) and isinstance(parameters[1], Ref):
            value = parameters[0][1]
            if len(value) == 1 and isinstance(value[0], (int, float)):
                return value[0], parameters[1]
    return None, None


def read_unit(step, ref):
    """{name, si_factor} of a length or mass unit. The factor is None when the file doesn't define it."""
    name, factor, unit = None, 1.0, ref
    for _ in range(5):  # an inch defined by a centimetre is one step; more than a few is a loop
        si = step.entity(unit).get("SI_UNIT")
        if si and len(si) == 2 and isinstance(si[1], str):
            prefix = si[0] or ""
            exponent = SI_PREFIXES.get(prefix, 0) - (3 if si[1] == "GRAM" else 0)
            factor = float(f"{factor * float(f'1e{exponent}'):.12g}")
            return {"name": (name or prefix + si[1]).lower(), "si_factor": factor}
        name = name or text_or_none(step.get(unit, 0, "CONVERSION_BASED_UNIT", "CONTEXT_DEPENDENT_UNIT"))
        value, unit = conversion_base(step, unit)
        if value is None:
            break
        factor *= value
    return {"name": (name or "unknown").lower(), "si_factor": None}


def read_units(step, warnings):
    in_contexts = [
        unit
        for context in step.all("GLOBAL_UNIT_ASSIGNED_CONTEXT")
        for unit in items(step.get(context, -1, "GLOBAL_UNIT_ASSIGNED_CONTEXT"))
    ]
    lengths = [unit for unit in in_contexts if "LENGTH_UNIT" in step.entity(unit)]
    masses = [unit for unit in in_contexts if "MASS_UNIT" in step.entity(unit)]
    if not masses:
        # Geometry needs no mass unit, so a file may state one only where a property uses it.
        masses = step.all("MASS_UNIT")
        bases = {conversion_base(step, unit)[1] for unit in masses}
        masses = [unit for unit in masses if unit not in bases]

    units = {}
    for quantity, refs in (("length", lengths), ("mass", masses)):
        distinct = {}
        for ref in refs:
            unit = read_unit(step, ref)
            distinct.setdefault(unit["si_factor"] or unit["name"], unit)
        units[quantity] = next(iter(distinct.values())) if len(distinct) == 1 else None
        if len(distinct) > 1:
            names = ", ".join(unit["name"] for unit in distinct.values())
            warnings.append(f"The file mixes {quantity} units: {names}.")
    return units


# ── Kind ───────────────────────────────────────────────────────────────────────


def is_flat(step):
    """True when the file's points lie in one plane: 2D points, or 3D ones sharing an X, a Y or a Z."""
    points = [vector(step, ref, "CARTESIAN_POINT") for ref in step.all("CARTESIAN_POINT")]
    in_space = [point for point in points if point]
    return not in_space or any(max(axis) - min(axis) < 1e-6 for axis in zip(*in_space))


def read_kind(step):
    is_assembly = bool(step.all("NEXT_ASSEMBLY_USAGE_OCCURRENCE"))
    if not step.all(*BODIES):
        if step.all(*SHEETS):
            return "drawing"
        if not is_assembly and step.all(*CURVES) and is_flat(step):
            return "drawing"
    if is_assembly:
        return "assembly"
    return "part" if step.all("PRODUCT") or step.all(*BODIES) else None


# ── Placements ─────────────────────────────────────────────────────────────────


def vector(step, ref, keyword):
    """The three coordinates of a CARTESIAN_POINT or DIRECTION, or None when it isn't 3D."""
    values = items(step.get(ref, 1, keyword))
    if len(values) == 3 and all(isinstance(value, (int, float)) for value in values):
        return [float(value) for value in values]
    return None


def dot(a, b):
    return sum(x * y for x, y in zip(a, b))


def cross(a, b):
    return [a[1] * b[2] - a[2] * b[1], a[2] * b[0] - a[0] * b[2], a[0] * b[1] - a[1] * b[0]]


def unit_vector(a):
    length = dot(a, a) ** 0.5
    return [x / length for x in a] if length > 1e-12 else None


def frame(step, ref):
    """(axes, origin) of an AXIS2_PLACEMENT_3D: its X, Y and Z axes and its location."""
    origin = vector(step, step.follow(ref, 1, "AXIS2_PLACEMENT_3D"), "CARTESIAN_POINT")
    if origin is None:
        return None
    z = unit_vector(vector(step, step.follow(ref, 2, "AXIS2_PLACEMENT_3D"), "DIRECTION") or [0, 0, 1])
    hint = vector(step, step.follow(ref, 3, "AXIS2_PLACEMENT_3D"), "DIRECTION")
    if z is None:
        return None
    # The file's X direction is only a hint: X is its part square to Z. Without a usable
    # hint, the standard says to take the global X, or the global Y when Z is along X.
    for candidate in (hint, [1, 0, 0], [0, 1, 0]):
        x = candidate and unit_vector([c - dot(candidate, z) * d for c, d in zip(candidate, z)])
        if x:
            return [x, cross(z, x), z], origin
    return None


def move(source, target):
    """The placement that carries frame `source` onto frame `target`."""
    (from_axes, from_origin), (to_axes, to_origin) = source, target
    rotation = [
        [sum(to_axes[k][row] * from_axes[k][column] for k in range(3)) for column in range(3)] for row in range(3)
    ]
    translation = [to_origin[row] - dot(rotation[row], from_origin) for row in range(3)]
    return {"translation": [tidy(x) for x in translation], "rotation": [[tidy(x) for x in row] for row in rotation]}


def tidy(x):
    return round(x, 9) + 0.0  # + 0.0 turns -0.0 into 0.0


def read_placements(step):
    """{assembly usage: placement of the component in its assembly}"""
    shapes, relations = {}, {}
    for ref in step.all("SHAPE_DEFINITION_REPRESENTATION"):
        definition = step.follow(step.follow(ref, 0, "SHAPE_DEFINITION_REPRESENTATION"), 2, *SHAPE_OF)
        shapes.setdefault(definition, set()).add(step.follow(ref, 1, "SHAPE_DEFINITION_REPRESENTATION"))
    for ref in step.all("CONTEXT_DEPENDENT_SHAPE_REPRESENTATION"):
        usage = step.follow(step.follow(ref, 1, "CONTEXT_DEPENDENT_SHAPE_REPRESENTATION"), 2, *SHAPE_OF)
        relations[usage] = step.follow(ref, 0, "CONTEXT_DEPENDENT_SHAPE_REPRESENTATION")

    placements = {}
    for usage, relation in relations.items():
        transform = step.follow(relation, -1, "REPRESENTATION_RELATIONSHIP_WITH_TRANSFORMATION")
        first = frame(step, step.follow(transform, 2, "ITEM_DEFINED_TRANSFORMATION"))
        second = frame(step, step.follow(transform, 3, "ITEM_DEFINED_TRANSFORMATION"))
        if not first or not second:
            continue
        # The component normally comes first and the assembly second, but some exporters swap them.
        kinds = ("REPRESENTATION_RELATIONSHIP", "REPRESENTATION_RELATIONSHIP_WITH_TRANSFORMATION")
        first_shape, second_shape = step.follow(relation, 2, *kinds), step.follow(relation, 3, *kinds)
        assembly, component = (shapes.get(step.follow(usage, index, *USAGE), set()) for index in (3, 4))
        swapped = (first_shape in assembly - component) or (second_shape in component - assembly)
        placements[usage] = move(second, first) if swapped else move(first, second)
    return placements


# ── Products ───────────────────────────────────────────────────────────────────

# Each entity may be written as itself or as a more specific type with the same leading parameters.
SHAPE_OF = ("PRODUCT_DEFINITION_SHAPE", "PROPERTY_DEFINITION")
USAGE = ("PRODUCT_DEFINITION_RELATIONSHIP", "NEXT_ASSEMBLY_USAGE_OCCURRENCE")
DEFINITION = ("PRODUCT_DEFINITION", "PRODUCT_DEFINITION_WITH_ASSOCIATED_DOCUMENTS")
FORMATION = ("PRODUCT_DEFINITION_FORMATION", "PRODUCT_DEFINITION_FORMATION_WITH_SPECIFIED_SOURCE")


def read_products(step):
    placements = read_placements(step)
    uses = {}
    components = set()
    for usage in step.all("NEXT_ASSEMBLY_USAGE_OCCURRENCE"):
        assembly, component = step.follow(usage, 3, *USAGE), step.follow(usage, 4, *USAGE)
        uses.setdefault(assembly, []).append((usage, component))
        components.add(component)

    def node(definition, usage, above):
        if definition in above:
            raise StepError("it is damaged: an assembly contains itself")
        product = step.follow(step.follow(definition, 2, *DEFINITION), 2, *FORMATION)
        return {
            "id": text_or_none(step.get(product, 0, "PRODUCT")),
            "name": text_or_none(step.get(product, 1, "PRODUCT")),
            "instance": text_or_none(step.get(usage, 1, *USAGE)) or text_or_none(step.get(usage, 0, *USAGE)),
            "placement": placements.get(usage),
            "children": [node(child, use, above | {definition}) for use, child in uses.get(definition, [])],
        }

    definitions = dict.fromkeys(step.all(*DEFINITION))
    roots = [definition for definition in definitions if definition not in components]
    if definitions and not roots:
        raise StepError("it is damaged: an assembly contains itself")
    return [node(root, None, frozenset()) for root in roots]


# ── Command line ───────────────────────────────────────────────────────────────


def parse(data):
    """The JSON contract described at the top, from a STEP file's bytes."""
    try:
        text = data.decode("utf-8-sig")
    except UnicodeDecodeError:
        text = data.decode("latin-1")
    step = StepFile(text)
    warnings = []
    return {
        "header": read_header(step),
        "units": read_units(step, warnings),
        "kind": read_kind(step),
        "products": read_products(step),
        "warnings": warnings,
    }


def main():
    arguments = argparse.ArgumentParser(description="Print what a STEP file (ISO 10303-21) holds, as JSON.")
    arguments.add_argument("file")
    path = arguments.parse_args().file
    try:
        with open(path, "rb") as file:
            result = parse(file.read())
    except OSError as error:
        sys.exit(f"error: cannot read {path}: {error.strerror}")
    except StepError as error:
        sys.exit(f"error: cannot use {path}: {error}")
    print(json.dumps(result))


if __name__ == "__main__":
    main()
