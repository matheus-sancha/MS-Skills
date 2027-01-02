"""Checks sizes against tolerance grades, roughness limits and dimension chains, and prints findings as JSON.

    python3 check_limits.py <review.json> [--shop <shop.json>]

Input, the review's JSON. Only `units` and `dimensions` are needed:
    units              "mm" or "inch", for every size and tolerance
    dimensions         [{feature, value, tolerance, basic, reference, angle, thread, unsure, place, ra, made_by}]
        feature        a name of its own for each size, such as "pocket length" and "pocket depth".
                       The same name twice means that the drawing gives that size twice
        tolerance      as drawn: "±0.05", "0/-0.013" or "+0.021/0", or "19.98 to 20.02" when the
                       drawing gives the two limits. null means the general one. A code such as
                       "H7" or "ISO 2768-m" can't be checked: its limits aren't on the drawing
        angle          true for an angle. Its tolerance has no grade. Other values are lengths
        thread         true for a thread's diameter and pitch. Their `tolerance` is the class, such as "6H"
        ra             the roughness Ra asked of this feature, in µm, or in µin on an inch drawing
        made_by        turned, bored, reamed, milled, drilled or ground
    general_tolerance  for sizes without their own, such as "±0.2"
    general_ra         for features without their own, except basic and reference sizes, angles and threads
    general_ra_place   where the drawing states it, as a `place`
    chains             [{name, parts, overall}]: `feature` names of sizes along one line that
                       together, end to end, cover the whole overall size

Shop limits, each optional, and each one wins over the generic limit:
    shop, units        the shop's name, and "mm" or "inch" for its limits
    routine_tolerance  held every day, written as on a drawing, such as "±0.05"
    tightest_tolerance held at extra cost
    routine_ra         straight off the machine
    finest_ra          reached at extra cost

Output:
    limits      [{feature, total_tolerance, grade, ra_limit}], one per size that has a tolerance.
                `grade` is the coarsest grade the tolerance is good for, such as "IT10", or
                "tighter than IT5". `ra_limit` is one eighth of the total tolerance.
    findings    in the review's schema: title, severity, rule, where, why, fix, sure, place.
                Identical sizes with the same fault share one finding, and `where` names each.
                `place` is a list of places when a finding is about several sizes, and null without any
    not_run     [{check, reason}] for everything that couldn't be checked
    shop        the shop's name, or null for generic limits only

Grades come from the tolerance-unit formula of the ISO system of limits and fits, for sizes up
to 500 mm, with 5% allowed for the rounding in published tables. The formula, the processes that
normally reach a grade, and the one-eighth rule were checked against Machinery's Handbook, 29th
edition, pp. 635-637, 662 and 738-739. The severities are this skill's own.

Input that can't be used prints {"error": reason} and exits 1.
"""

import json
import math
import re
import sys
from decimal import Decimal, InvalidOperation

sys.dont_write_bytecode = True  # leave no __pycache__ in the skill's folder

from common import MOST_FRAMES, NUMBER, InputError, decimal, quote, read_file, run, too_much  # noqa: E402

STEPS = [1, 3, 6, 10, 18, 30, 50, 80, 120, 180, 250, 315, 400, 500]  # mm, ends of the size ranges
GRADES = {
    5: 7, 6: 10, 7: 16, 8: 25, 9: 40, 10: 64, 11: 100, 12: 160, 13: 250, 14: 400, 15: 640, 16: 1000, 17: 1600, 18: 2500,
}  # fmt: skip  # tolerance units in each grade
MM = {"mm": Decimal(1), "inch": Decimal("25.4")}
USUAL_RA = {  # the values that drawings normally use, in the unit of each
    "mm": [Decimal(value) for value in "50 25 12.5 6.3 3.2 1.6 0.8 0.4 0.2 0.1 0.05 0.025".split()],
    "inch": [Decimal(value) for value in "2000 1000 500 250 125 63 32 16 8 4 2 1".split()],
}
RA = {"mm": ("µm", Decimal(1000)), "inch": ("µin", Decimal(1_000_000))}  # and how many make one mm or inch
PROCESSES = ("turned", "bored", "reamed", "milled", "drilled", "ground")
LARGEST = 100_000
LARGEST_INPUT = 10 * 1024 * 1024  # bytes
LONGEST_NAME = 100

PLUS_MINUS = re.compile(rf"(?:±|\+/-)\s?({NUMBER})")
TWO_LIMITS = re.compile(rf"({NUMBER}) to ({NUMBER})")
UPPER_LOWER = re.compile(rf"([+-]?)({NUMBER})\s?[/ ]\s?([+-]?)({NUMBER})")

CODE = re.compile(r"[A-Za-z]{1,2} ?[0-9]{1,2}|ISO.*", re.IGNORECASE)  # of a fit, or a table of general tolerances

# The sources of the checks, in the words that the report shows.
BOOK = "Machinery's Handbook, 29th edition"
GRADE_RULE = f"Tolerance grade against process ({BOOK}, pp. 635-637 and 662)"
FINISH_RULE = f"Roughness against process ({BOOK}, p. 739)"
ROUGHNESS_RULE = f"Roughness against tolerance ({BOOK}, p. 738)"
CHAIN_RULE = f"Sizes that repeat or contradict ({BOOK}, pp. 626-629)"

NEEDS_PROCESS = f'it depends on the process: give "made_by" as one of {", ".join(PROCESSES)}'
OTHER_SHOPS = "Other shops may charge more."


# ── Input ──────────────────────────────────────────────────────────────────────


def load(path):
    def refuse(name):
        raise ValueError(f"{name} is not a number")

    def exact(text):
        try:
            return Decimal(text)
        except InvalidOperation:
            raise ValueError(f"the number {quote(text)} is too large or too small to use") from None

    try:
        text = read_file(path, LARGEST_INPUT).decode("utf-8-sig")
        found = json.loads(text, parse_float=exact, parse_int=exact, parse_constant=refuse)
    except ValueError as error:
        raise InputError(f"{path} is not valid JSON: {error}") from None
    if not isinstance(found, dict):
        raise InputError(f"{path} should hold one JSON object")
    return found


def units_of(data, path):
    if data.get("units") not in ("mm", "inch"):
        raise InputError(f'{path} needs "units": "mm" or "inch"')
    return data["units"]


def entries(data, key, path):
    found = data.get(key) or []
    if not isinstance(found, list) or not all(isinstance(entry, dict) for entry in found):
        raise InputError(f'"{key}" in {path} should be a list of objects')
    if len(found) > MOST_FRAMES:
        raise too_much(key)
    return found


def positive(value):
    """A number above zero and of a sensible size, or None."""
    return value if isinstance(value, Decimal) and Decimal("1e-9") < value < LARGEST else None


def name_of(value, otherwise):
    return str(value or otherwise)[:LONGEST_NAME]


def place_of(place):
    """The place given for a size, when it is one: [x, y, x, y], and the sheet when it isn't the first."""

    def is_coordinate(number):
        return isinstance(number, Decimal) and abs(number) < 10**9

    return place if isinstance(place, list) and len(place) in (4, 5) and all(map(is_coordinate, place)) else None


def limits_of(text, value=0):
    """How far a size may be under and over `value`, from a tolerance written as on a drawing: [low, high].

    None when it isn't in a form that is certain.
    """
    if not isinstance(text, str) or len(text) > 60:
        return None
    text = text.strip().replace("−", "-")
    if match := PLUS_MINUS.fullmatch(text):
        half = decimal(match[1])
        return None if half is None else [-half, half]
    if match := TWO_LIMITS.fullmatch(text):
        limits = [decimal(match[1]), decimal(match[2])]
        return None if None in limits else sorted(limit - value for limit in limits)
    if not (match := UPPER_LOWER.fullmatch(text)):
        return None
    limits = []
    for sign, limit in ((match[1], decimal(match[2])), (match[3], decimal(match[4]))):
        if limit is None or (limit and not sign):  # "0.02/0.01": which side of the size each is on would be a guess
            return None
        limits.append(-limit if sign == "-" else limit)
    return sorted(limits)


def total_tolerance(text):
    """The full width of a tolerance, or None when it can't be read for certain."""
    limits = limits_of(text)
    return positive(limits[1] - limits[0]) if limits else None


def unread(tolerance):
    """Why a tolerance can't be checked."""
    if isinstance(tolerance, str) and CODE.fullmatch(tolerance.strip()):
        return f"{quote(tolerance)} is a code, and its limits aren't on the drawing"
    return f'{quote(str(tolerance))} can\'t be read. Write it like "±0.05" or "0/-0.013"'


class Shop:
    """The shop's own limits, in mm and µm. A limit the shop didn't give is None."""

    def __init__(self, path=None):
        data = load(path) if path else {}
        self.name = None
        if path:
            self.name = name_of(data.get("shop"), "the shop")
        self.tolerance = self._pair(data, path, ("routine_tolerance", "tightest_tolerance"), total_tolerance, MM)
        in_um = {"mm": Decimal(1), "inch": Decimal("0.0254")}
        self.ra = self._pair(data, path, ("routine_ra", "finest_ra"), positive, in_um)

    @staticmethod
    def _pair(data, path, keys, read, factors):
        found = []
        for key in keys:
            value = None
            if data.get(key) is not None:
                value = read(data[key])
                if value is None:
                    example = '"±0.05"' if read is total_tolerance else "1.6"
                    raise InputError(f'"{key}" in {path} can\'t be read. Write it like {example}')
                value *= factors[units_of(data, path)]
            found.append(value)
        if None not in found and found[1] > found[0]:
            raise InputError(f'"{keys[1]}" in {path} is looser than "{keys[0]}"')
        return found


# ── Rules ──────────────────────────────────────────────────────────────────────


def show(number):
    return f"{number.normalize():f}"


def grade_of(size, tolerance):
    """The coarsest grade that `tolerance` is good for at `size`, both in mm. None when it is tighter than IT5."""
    low, high = next((a, b) for a, b in zip(STEPS, STEPS[1:]) if size <= b)
    middle = math.sqrt(low * high)
    tolerance_unit = 0.45 * middle ** (1 / 3) + 0.001 * middle  # µm
    good_for = [grade for grade, units in GRADES.items() if float(tolerance) * 1000 >= 0.95 * units * tolerance_unit]
    return max(good_for, default=None)


def judge_grade(grade, made_by):
    """(severity, reason) by generic limits, or None when any cutting process normally reaches the grade."""
    if grade is None:
        return "costly", "Few shops can hold it: it normally takes lapping or honing."
    if grade == 5:
        return "costly", "It normally takes grinding, broaching, or diamond turning or boring."
    if grade == 6:
        hole = made_by in ("bored", "reamed", "drilled")
        return "costly", f"It normally takes grinding{' or reaming' if hole else ''}."
    if grade <= 9 and made_by == "drilled":
        return "note", "A drill alone doesn't normally hold it: the hole needs reaming or boring."
    if grade <= 9 and made_by == "milled":
        return "note", "Milling doesn't normally hold it without extra care."
    return None


def judge_roughness(ra, made_by):
    """(severity, reason) by generic limits for a roughness in µm, or None when the process normally reaches it."""
    if ra < Decimal("0.1"):
        return "costly", "It normally takes lapping, polishing or superfinishing."
    if ra < Decimal("0.4"):
        return "costly", "It normally takes grinding or honing."
    if ra < Decimal("1.6") and made_by == "drilled":
        return "note", "Drilling doesn't normally reach it: the hole needs reaming or boring."
    if ra < Decimal("0.8") and made_by in ("milled", "reamed"):
        return "note", f"It is less usual for a {made_by} surface."
    return None


def shop_decides(asked, limits):
    """True when the shop's own limits settle it, so the process that makes the feature doesn't matter."""
    routine, best = limits
    return routine is not None or (best is not None and asked < best)


def judge_with_shop(asked, limits, shop, generic):
    """The shop's limits win over the generic judgement."""
    routine, best = limits
    if best is not None and asked < best:
        return "serious", f"It is beyond the best that {shop} can do."
    if routine is not None and asked < routine:
        return "costly", f"It is beyond what {shop} does routinely."
    if routine is not None:
        return ("note", f"{shop} does this routinely. {OTHER_SHOPS}") if generic else None
    return generic


class Review:
    def __init__(self, data, path, shop):
        self.units, self.shop = units_of(data, path), shop
        self.data, self.path = data, path
        self.limits, self.findings, self.not_run = [], [], []
        self.sizes, self.named = entries(data, "dimensions", path), {}
        self.alike = {}  # findings on one size, with each size that has the same one: {finding: [(name, size)]}
        for size in self.sizes:
            self.named.setdefault(name_of(size.get("feature"), ""), []).append(size)
        self.general, self.without = total_tolerance(data.get("general_tolerance")), []

    def skip(self, check, reason):
        self.not_run.append({"check": check, "reason": reason})

    def find(self, severity, title, rule, where, why, fix, sizes, place=None):
        places = []
        for given in [place] if place_of(place) else [size.get("place") for size in sizes]:
            if place_of(given) and given not in places:
                places.append(given)
        self.findings.append(
            {
                "title": title,
                "severity": severity,
                "rule": rule,
                "where": where,
                "why": why,
                "fix": fix,
                "sure": not any(size.get("unsure") for size in sizes),
                "place": places if len(places) > 1 else places[0] if places else None,
            }
        )

    def tolerance_of(self, size):
        own = size.get("tolerance")
        return self.general if own is None else total_tolerance(own)

    def run(self):
        general, finishes = [], {}  # the features that take the general roughness, and those with each of their own
        for number, size in enumerate(self.sizes, 1):
            name = name_of(size.get("feature"), f"dimension {number}")
            has_limits = not any(size.get(kind) for kind in ("basic", "reference", "angle", "thread"))
            if size.get("ra") is not None:
                finishes.setdefault(str(size["ra"]), []).append((name, size))
            elif has_limits:
                general.append((name, size))
            if has_limits:
                self.check_size(size, name)
        for features in finishes.values():
            self.check_finish(features[0][1]["ra"], features)
        for (severity, title, rule, why, fix), found in self.alike.items():
            names = ", ".join(dict.fromkeys(name for name, _ in found))
            self.find(severity, title, rule, names, why, fix, [size for _, size in found])
        general_tolerance, names = self.data.get("general_tolerance"), ", ".join(self.without)
        if general_tolerance is not None and self.general is None:
            left = f". Not checked, because they have no other tolerance: {names}" if names else ""
            self.skip("general tolerance", unread(general_tolerance) + left)
        elif names:
            self.skip(f"tolerance of {names}", "it has no tolerance, and the drawing gives no general one")
        if self.data.get("general_ra") is not None:
            place = self.data.get("general_ra_place")
            self.check_finish(self.data["general_ra"], general or [("general finish", {})], place)
        elif general and not finishes:
            self.skip("roughness against process and tolerance", "the drawing gives no roughness")
        for name, sizes in self.named.items():
            if name and len(sizes) > 1:
                self.check_twice(name, sizes)
        for number, chain in enumerate(entries(self.data, "chains", self.path), 1):
            self.check_chain(chain, name_of(chain.get("name"), f"chain {number}"))
        return {
            "limits": self.limits,
            "findings": self.findings,
            "not_run": self.not_run,
            "shop": self.shop.name,
        }

    def check_finish(self, ra, features, place=None):
        """Is the surface finer than the process normally reaches? Features with the same answer share a finding."""
        names = ", ".join(name for name, _ in features)
        asked = positive(ra)
        if asked is None:
            return self.skip(f"surface finish of {names}", f"the roughness {quote(str(ra))} isn't a plain number")
        in_um = asked if self.units == "mm" else asked * Decimal("0.0254")
        depends = Decimal("0.4") <= in_um < Decimal("1.6") and not shop_decides(in_um, self.shop.ra)
        answers = {}
        for name, size in features:
            made_by = size.get("made_by")
            if depends and made_by not in PROCESSES:
                answer = (None, NEEDS_PROCESS)
            else:
                answer = judge_with_shop(in_um, self.shop.ra, self.shop.name, judge_roughness(in_um, made_by))
            answers.setdefault(answer, []).append((name, size))
        answers.pop(None, None)
        for (severity, reason), found in answers.items():
            names, sizes = ", ".join(name for name, _ in found), [size for _, size in found]
            if severity is None:
                self.skip(f"surface finish of {names}", reason)
                continue
            why = f"Ra {show(asked)} {RA[self.units][0]} is asked for. {reason}"
            fix = "Ask for a rougher finish, or confirm that this one is intended."
            self.find(severity, "Very smooth surface", FINISH_RULE, names, why, fix, sizes, place)

    def check_size(self, size, name):
        value, tolerance, check = positive(size.get("value")), self.tolerance_of(size), f"tolerance of {name}"
        if value is None:
            return self.skip(check, "the size isn't a number above zero")
        if tolerance is None:
            if size.get("tolerance") is None:
                return self.without.append(name)
            return self.skip(check, unread(size["tolerance"]))
        ra_unit, ra_factor = RA[self.units]
        ra_limit = tolerance / 8 * ra_factor
        entry = {"feature": name, "total_tolerance": float(tolerance), "grade": None, "ra_limit": float(ra_limit)}
        self.limits.append(entry)

        ra = positive(size.get("ra") if size.get("ra") is not None else self.data.get("general_ra"))
        if ra is not None and ra > ra_limit:
            why = (
                f"Ra {show(ra)} {ra_unit} is above {show(ra_limit)} {ra_unit}, which is one eighth of the total "
                f"tolerance of {show(tolerance)} {self.units}. The roughness alone can use up the tolerance."
            )
            usual = next((value for value in USUAL_RA[self.units] if value <= ra_limit), None)
            fix = "Widen the tolerance."
            if usual:
                fix = f"Ask for Ra {show(usual)} {ra_unit} or smoother here, or widen the tolerance."
            title = "Surface too rough for its tolerance"
            self.alike.setdefault(("minor", title, ROUGHNESS_RULE, why, fix), []).append((name, size))

        size_mm, tolerance_mm = value * MM[self.units], tolerance * MM[self.units]
        generic, label = None, None
        if size_mm > STEPS[-1]:
            self.skip(f"tolerance grade of {name}", f"the formula used here stops at {STEPS[-1]} mm")
        else:
            grade = grade_of(size_mm, tolerance_mm)
            label = entry["grade"] = f"IT{grade}" if grade else "tighter than IT5"
            depends = grade is not None and 7 <= grade <= 9 and not shop_decides(tolerance_mm, self.shop.tolerance)
            if depends and size.get("made_by") not in PROCESSES:
                return self.skip(check, NEEDS_PROCESS)
            generic = judge_grade(grade, size.get("made_by"))
        found = judge_with_shop(tolerance_mm, self.shop.tolerance, self.shop.name, generic)
        if found:
            severity, reason = found
            asked = f"A total tolerance of {show(tolerance)} {self.units} on {show(value)} {self.units}"
            why = f"{asked} is {label}. {reason}" if label else f"{asked} is asked for. {reason}"
            fix = "Widen the tolerance if the part allows it, or confirm that it is intended."
            self.alike.setdefault((severity, "Tight tolerance", GRADE_RULE, why, fix), []).append((name, size))

    def check_twice(self, name, sizes):
        """Does the drawing give one size more than once? A reference size may repeat another."""
        values = {size.get("value") if positive(size.get("value")) else None for size in sizes}
        if None in values:
            return None  # already listed as a size that can't be checked
        if len(values) > 1:
            listed = " and ".join(map(show, sorted(values)))
            return self.skip(
                f"size given twice: {name}",
                f"{listed} have the same name. If they are different sizes, give each its own name. If the drawing "
                "gives this one size two values, it contradicts itself",
            )
        sizes = [size for size in sizes if not size.get("reference")]
        if len(sizes) < 2:
            return None
        value = sizes[0]["value"]
        given = [str(size["tolerance"]) for size in sizes if size.get("tolerance") is not None]
        listed = ", ".join(quote(text) for text in given[:5])
        read = {tuple(limits) for text in given if (limits := limits_of(text, value))}
        codes = {"".join(text.split()) for text in given if not limits_of(text, value)}
        if len(read) > 1:
            why = f"{show(value)} is given with different tolerances: {listed}."
            fix = "Keep the right one, and remove the others."
            return self.find("serious", "Contradicting tolerances", CHAIN_RULE, name, why, fix, sizes)
        if len(read) + len(codes) > 1:
            return self.skip(
                f"size given twice: {name}",
                f"{show(value)} is given with {listed}, and not all of these can be read here. Do they mean the same?",
            )
        why = f"{show(value)} is given {len(sizes)} times. A later change can miss one of them."
        fix = "Keep one, and remove the others or mark them as reference, in brackets."
        return self.find("minor", "Size given twice", CHAIN_RULE, name, why, fix, sizes)

    def check_chain(self, chain, name):
        """Do the sizes along one line add up, and is one of them left free?"""
        check, sizes = f"dimension chain {name}", []
        parts = chain.get("parts")
        if not isinstance(parts, list) or len(parts) < 2:
            return self.skip(check, '"parts" should list at least two sizes')
        for wanted in [*parts, chain.get("overall")]:
            found = self.named.get(name_of(wanted, ""), []) if wanted else []
            if not found:
                return self.skip(check, f"no dimensions are called {quote(str(wanted))}")
            if any(positive(size.get("value")) is None for size in found):
                return self.skip(check, f"the size of {quote(str(wanted))} isn't a number above zero")
            if len({size["value"] for size in found}) > 1:
                return self.skip(check, f"{len(found)} dimensions are called {quote(str(wanted))}")
            sizes.append(found[0])
        *links, overall = [size["value"] for size in sizes]
        added = " + ".join(map(show, links))
        if sum(links) != overall:
            why = f"{added} = {show(sum(links))}, but the overall size says {show(overall)}."
            fix = "Correct the size that is wrong."
            return self.find("serious", "Sizes don't add up", CHAIN_RULE, name, why, fix, sizes)
        if any(size.get("reference") or size.get("basic") for size in sizes):
            return None
        if any(self.tolerance_of(size) is None for size in sizes):
            return self.skip(check, "it adds up, but not every size has a tolerance that can be read")
        why = f"{added} = {show(overall)}, and all of these sizes have a tolerance, so they can contradict each other."
        fix = "Mark the least important size as a reference, in brackets."
        return self.find("minor", "Closed dimension chain", CHAIN_RULE, name, why, fix, sizes)


def check(path, shop_path=None):
    return Review(load(path), path, Shop(shop_path)).run()


if __name__ == "__main__":
    run(check, "Check sizes against tolerance grades, roughness limits and dimension chains.", ["shop"])
