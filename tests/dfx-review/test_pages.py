"""The layout of the marked-up drawing and the report, and the check of the finished pages."""

import copy
import json
import os
import re
import shutil
import subprocess
import sys
from concurrent.futures import ThreadPoolExecutor
from importlib.util import find_spec
from pathlib import Path
from unittest import skipUnless

from pages import HIGH, WIDE, Canvas, draw, font, part, pgm
from support import PARTS, SCRIPTS, SUITE, ScriptCase

ABOUT = {"part": "Plate", "drawing": "plate.pdf", "standard": "ASME Y14.5-2018", "limits": "Limits of Shop 7", "verdict": "Not ready.", "open": ["Is the bore intended?"]}  # fmt: skip
RED, BLUE = "#B3261E", "#1F5FA8"
DEJAVU = Path("/usr/share/fonts/truetype/dejavu")
TOOLS = (
    all(map(find_spec, ("pypdf", "reportlab"))) and shutil.which("pdftoppm") and (DEJAVU / "DejaVuSans.ttf").exists()
)
NO_TOOLS = "needs pdftoppm, pypdf, reportlab and the DejaVu fonts"


def finding(title="No depth", severity="serious", place=(0.3, 0.3, 0.4, 0.32), **more):
    place = list(place) if isinstance(place, tuple) else place
    texts = {
        "rule": "Depth is stated (general guidance)",
        "where": "pocket",
        "why": "Nobody can make it.",
        "fix": "Add the depth.",
    }
    return {"title": title, "severity": severity, **texts, "sure": True, "place": place, **more}


def overlap(a, b):
    return a[0] < b[2] and b[0] < a[2] and a[1] < b[3] and b[1] < a[3]


def texts(pages):
    return [drawn for page in pages for drawn in page["draw"] if "text" in drawn]


def joined(pages):
    return " ".join(text["text"] for text in texts(pages))


class PagesCase(ScriptCase):
    script = "lay_out_pages.py"

    def sheet(self, *boxes):
        """An empty sheet with a border, and a callout in each box given in fractions."""
        sheet = Canvas()
        sheet.outline(20, 20, WIDE - 20, HIGH - 20)
        for box in boxes:
            sheet.words([box[0] * WIDE, box[1] * HIGH, box[2] * WIDE, box[3] * HIGH])
        return sheet

    def review(self, *findings, **more):
        return {"units": "mm", "about": ABOUT, "findings": list(findings), "not_run": [], **more}

    def command(self, review, sheets, **fonts):
        command = [self.write(json.dumps(review), "review.json"), "--sheets"]
        command.append(self.write(pgm(*(sheet.picture() for sheet in sheets)), "sheets.pgm"))
        for name, content in (fonts or {"font": font()}).items():
            command += [f"--{name}", self.write(content, f"{name}.ttf")]
        return command

    def lay_out(self, review, *sheets, **fonts):
        self.script = "lay_out_pages.py"
        return self.read(*self.command(review, sheets or [self.sheet((0.3, 0.3, 0.4, 0.32))], **fonts))

    def check(self, layout, sheets, **finished):
        """What check_pages.py says about a layout, and about finished pictures of its pages."""
        self.script = "check_pages.py"
        command = [self.write(json.dumps(layout), "layout.json"), "--sheets"]
        command.append(self.write(pgm(*(sheet.picture() for sheet in sheets)), "sheets.pgm"))
        for name, pages in finished.items():
            command += [f"--{name}", self.write(pgm(*(page.picture() for page in pages)), f"{name}.pgm")]
        return self.read(*command)


class Layout(PagesCase):
    def crowd(self, name):
        """A part with a finding about every callout on its sheet, far more than a real review has."""
        sheet, places = part(name)
        severities = ("minor", "serious", "note", "costly")
        findings = [
            finding(f"Finding {at} of this sheet", severities[at % 4], place) for at, place in enumerate(places)
        ]
        folder = self.folder / name
        folder.mkdir()
        case = PagesCase()
        case.folder = folder
        layout = case.lay_out(self.review(*findings), sheet)
        pictures = {page: [draw(one, [sheet]) for one in layout[page]] for page in ("marked", "report")}
        return name, sheet, findings, layout, case.check(layout, [sheet], **pictures)

    def test_every_comment_on_the_invented_parts_is_on_empty_paper_and_points_at_its_callout(self):
        with ThreadPoolExecutor(4) as pool:
            results = list(pool.map(self.crowd, [path.stem for path in PARTS]))
        self.assertEqual(len(results), 8)
        for name, sheet, findings, layout, checked in results:
            with self.subTest(name):
                self.assertGreater(len(findings), 10)
                self.assertEqual((layout["problems"], checked["problems"]), ([], []))
                self.assertEqual(len(layout["findings"]), len(findings))
                boxes = [entry["boxes"][0]["box"] for entry in layout["findings"]]
                for at, box in enumerate(boxes):  # measured here too, without the scripts
                    left, top, right, bottom = (int(number) for number in box)
                    covered = {
                        sheet.pixels[y * WIDE + x] for y in range(top, bottom + 1) for x in range(left, right + 1)
                    }
                    self.assertEqual(covered, {255})
                    self.assertFalse(any(overlap(box, other) for other in boxes[:at]))
                by_title = {entry["title"]: entry for entry in findings}
                for entry in layout["findings"]:
                    place, [x, y] = by_title[entry["title"]]["place"], entry["boxes"][0]["line"][2:]
                    self.assertTrue(place[0] * WIDE - 4 <= x <= place[2] * WIDE + 4, entry)
                    self.assertTrue(place[1] * HIGH - 4 <= y <= place[3] * HIGH + 4, entry)
                    [crop] = entry["crops"]
                    self.assertTrue(crop["box"][0] <= place[0] + 0.001 and crop["box"][2] >= place[2] - 0.001)
                    self.assertTrue(crop["box"][1] <= place[1] + 0.001 and crop["box"][3] >= place[3] - 0.001)

    def test_serious_first_and_red_then_minor_in_blue(self):
        places = [(0.2 * n, 0.5, 0.2 * n + 0.1, 0.52) for n in range(1, 5)]
        order = ("note", "minor", "costly", "serious")
        findings = [finding(f"About {severity}", severity, place) for severity, place in zip(order, places)]
        found = self.lay_out(self.review(*findings), self.sheet(*places))
        self.assertEqual([entry["severity"] for entry in found["findings"]], ["serious", "costly", "minor", "note"])
        self.assertEqual([entry["number"] for entry in found["findings"]], [1, 2, 3, 4])
        for page in (found["marked"], found["report"]):
            colours = {text["text"]: text["colour"] for text in texts(page)}
            self.assertEqual(
                (colours["About serious"], colours["About costly"], colours["About minor"]), (RED, RED, BLUE)
            )
        self.assertLess(joined(found["report"]).index("About costly"), joined(found["report"]).index("About minor"))

    def test_a_callout_has_the_colour_of_its_most_serious_finding_and_each_place_shows(self):
        view, corner = (0.3, 0.3, 0.6, 0.6), (0.3, 0.3, 0.33, 0.33)
        findings = [finding("a", "minor", corner), finding("b", "minor", view), finding("c", "serious", view)]
        found = self.lay_out(self.review(*findings), self.sheet(view))
        marks = [(drawn["colour"], round(drawn["mark"][2] / WIDE, 2)) for drawn in found["marked"][0]["draw"] if "mark" in drawn]  # fmt: skip
        self.assertEqual(marks, [(RED, 0.6), (BLUE, 0.33)])

    def test_the_report_opens_with_the_whole_marked_up_drawing_and_says_all_of_it(self):
        reason = "there is no 3D model"
        doubtful = finding("A doubtful one", sure=False)
        found = self.lay_out(self.review(doubtful, not_run=[{"check": "Wall thickness", "reason": reason}]))
        [picture] = [drawn for drawn in found["report"][0]["draw"] if "picture" in drawn]
        self.assertEqual((picture["marked"], picture["crop"]), (True, [0, 0, 1, 1]))
        said = joined(found["report"])
        wanted = (
            ABOUT["limits"],
            ABOUT["standard"],
            ABOUT["verdict"],
            *ABOUT["open"],
            f"Wall thickness: {reason}",
        )
        for text in (
            *wanted,
            "pocket",
            "Nobody can make it.",
            "Fix:",
            "Add the depth.",
            "Depth is stated (general guidance)",
            "How sure: not certain",
        ):
            self.assertIn(text, said)
        self.assertIn("No depth Add the depth.", joined(self.lay_out(self.review(finding()))["marked"]))

    def test_a_finding_about_several_places_has_its_number_at_each(self):
        places = [(0.1, 0.3, 0.2, 0.32), (0.7, 0.3, 0.8, 0.32)]
        sheet = self.sheet(*places)
        [entry] = self.lay_out(self.review(finding(place=[list(place) for place in places])), sheet)["findings"]
        self.assertEqual((len(entry["boxes"]), len(entry["places"]), len(entry["crops"])), (2, 2, 2))
        both = [[*places[0]], [*places[1], 2]]
        found = self.lay_out(self.review(finding(place=both)), sheet, sheet)
        self.assertEqual([box["sheet"] for box in found["findings"][0]["boxes"]], [1, 2])
        self.assertEqual([page["sheet"] for page in found["marked"]], [1, 2])
        self.assertEqual(self.check(found, [sheet, sheet])["problems"], [])

    def test_every_place_has_its_highlight_and_number_and_the_report_says_which_have_no_crop(self):
        places = [[0.05 + 0.3 * (at % 3), 0.1 + 0.2 * (at // 3), 0.11 + 0.3 * (at % 3), 0.12 + 0.2 * (at // 3)] for at in range(12)]  # fmt: skip
        sheet = self.sheet(*places)
        found = self.lay_out(self.review(finding(place=places)), sheet)
        [entry], [page] = found["findings"], found["marked"]
        self.assertEqual((found["problems"], self.check(found, [sheet])["problems"]), ([], []))
        self.assertEqual(sum("mark" in drawn for drawn in page["draw"]), 12)
        self.assertEqual(sum(drawn.get("text") == "1" for drawn in page["draw"]), 12)
        reached = {tuple(place) for place in places for box in entry["boxes"] if overlap(place, self.end(box))}
        self.assertEqual(len(reached), 12)
        self.assertEqual(len(entry["crops"]), 3)
        hidden = [p for p in places if not any(c["box"][0] < p[0] and p[2] < c["box"][2] and c["box"][1] < p[1] and p[3] < c["box"][3] for c in entry["crops"])]  # fmt: skip
        self.assertGreater(len(hidden), 1)
        said = f"Also at {len(hidden)} more places, each with a 1 on the marked-up drawing."
        self.assertIn(said, joined(found["report"]))
        for page in found["report"]:
            page["draw"] = [drawn for drawn in page["draw"] if drawn.get("text") != said]
        self.assertEqual(
            self.check(found, [sheet])["problems"],
            [f"finding 1 has {len(hidden)} places in no crop, and the report doesn't say so"],
        )

    def end(self, box):
        """The last point of a comment's line, as a small box in fractions."""
        x, y = box["line"][2] / WIDE, box["line"][3] / HIGH
        return [x - 0.003, y - 0.003, x + 0.003, y + 0.003]

    def test_a_number_without_room_at_one_place_is_said(self):
        places = [[0.3, 0.3, 0.4, 0.32], [0.7, 0.7, 0.8, 0.72]]
        review = self.review(finding(place=places), keep_clear=[[0.2, 0, 1, 1]])
        said = ["no room on sheet 1 for the number of finding 1: it is missing at one or more of its places"]
        sheet = self.sheet(*places)
        self.assertEqual(self.lay_out(review, sheet)["problems"], said)
        review["keep_clear"] = [[0, 0, 1, 1]]
        said = ["no room on sheet 1 for the comment of finding 1: not even the number is there"]
        self.assertEqual(self.lay_out(review, sheet)["problems"], said)

    def test_a_line_ends_where_no_neighbour_can_claim_it(self):
        first, second = [0.3, 0.3, 0.37, 0.328], [0.3, 0.328, 0.39, 0.356]  # two frames that share a border
        sheet = self.sheet(first, second)
        found = self.lay_out(self.review(finding(place=first), finding(place=second)), sheet)
        self.assertEqual((found["problems"], self.check(found, [sheet])["problems"]), ([], []))
        for entry, side in zip(found["findings"], (-1, 1)):
            [box] = entry["boxes"]
            self.assertGreater(side * (box["line"][3] - 0.328 * HIGH), 6, entry)
        below = self.review(finding(place=first), finding(place=second), keep_clear=[[0, 0, 1, 0.37]])
        [end] = [entry["boxes"][0]["line"][3] for entry in self.lay_out(below, sheet)["findings"][:1]]
        self.assertGreater(0.328 * HIGH - end, 11)  # the lowest third of the frame is too near the other one

    def test_a_comment_without_room_may_choose_its_spot_first(self):
        place = [0.6, 0.84, 0.84, 0.92]  # three comments on one corner of the sheet
        sheet = self.sheet(place)
        sheet.outline(952, 938, 1580, 1111)
        findings = [
            finding("Units are not stated", place=place, fix="Add the units to the title block."),
            finding("Drawing standard is not named", place=place, fix="Name the standard and its year, such as this."),
            finding(
                "Edge condition, projection symbol, part number, revision and scale are missing",
                "minor",
                place,
                fix="Add an edge note with a limit, the symbol, a part number, a revision and the scale.",
            ),
        ]
        found = self.lay_out(self.review(*findings, keep_clear=[[0, 0, 0.55, 1], [0.55, 0, 1, 0.55]]), sheet)
        for text in ("Add the units", "Name the", "Add an edge"):  # the fixes, which go when a comment has no room
            self.assertIn(text, joined(found["marked"]))

    def tight(self):
        """A sheet and a review on which a comment loses its fix, unless it chooses its spot first in a second try."""
        places = [(x, y, x + 0.06, y + 0.02) for x, y in ((0.3, 0.4), (0.41, 0.4), (0.52, 0.4), (0.3, 0.45))]
        endings = (" and so on" * 3, "", " and so on" * 2, " and so on" * 2)
        findings = [
            finding(f"Number {at} {'word' * (at == 2)}", place=place, fix=f"Add the value here, as the standard asks{end}")
            for at, (place, end) in enumerate(zip(places, endings))
        ]  # fmt: skip
        clear = [[0, 0, 1, 0.31], [0, 0.54, 1, 1], [0, 0, 0.2, 1], [0.78, 0, 1, 1]]
        return self.sheet(*places), findings, clear

    def with_limits(self, review, *sheets, **limits):
        """The layout, with other values for some of the script's constants."""
        scripts = self.folder / "scripts"
        shutil.copytree(SCRIPTS, scripts, ignore=shutil.ignore_patterns("__pycache__"), dirs_exist_ok=True)
        text = (scripts / "lay_out_pages.py").read_text(encoding="utf-8")
        for name, value in limits.items():
            text, changed = re.subn(rf"(?m)^{name} = \S+", f"{name} = {value}", text)
            self.assertEqual(changed, 1)
        self.script = self.write(text, "scripts/lay_out_pages.py")
        return self.read(*self.command(review, sheets))

    def test_a_second_try_finds_room_for_a_fix(self):
        sheet, findings, clear = self.tight()
        review = self.review(*findings, keep_clear=clear)
        self.assertEqual(self.lay_out(review, sheet)["problems"], [])
        lost = ["no room on sheet 1 for the fix of finding 4: only the title is there"]
        self.assertEqual(self.with_limits(review, sheet, TRIES=1)["problems"], lost)

    def test_the_limit_on_work_counts_for_all_sheets_and_leaves_each_its_first_try(self):
        sheet, findings, clear = self.tight()
        findings += [{**entry, "place": [*entry["place"], 2]} for entry in findings]
        clear += [[*box, 2] for box in clear]
        review = self.review(*findings, keep_clear=clear)
        self.assertEqual(self.lay_out(review, sheet, sheet)["problems"], [])
        found = self.with_limits(review, sheet, sheet, MOST_WORK=2_200)
        self.assertEqual(found["problems"], ["no room on sheet 2 for the fix of finding 8: only the title is there"])

    def test_the_search_stops_when_the_work_is_used_up(self):
        boxes = []  # six callouts, each walled in by four others, so that no line can reach them
        for x, y in ((x, y) for y in (0.3, 0.7) for x in (0.2, 0.5, 0.8)):
            boxes += [(x, y, x + 0.03, y + 0.02), (x - 0.03, y - 0.03, x - 0.02, y + 0.05)]
            boxes += [(x + 0.05, y - 0.03, x + 0.06, y + 0.05), (x - 0.03, y - 0.045, x + 0.06, y - 0.03)]
            boxes += [(x - 0.03, y + 0.05, x + 0.06, y + 0.065)]
        review = self.review(*(finding(place=box) for box in boxes))
        found = self.with_limits(review, self.sheet(*boxes), MOST_WORK=1_000)  # without the stop: longer than SECONDS
        walled = [entry["number"] for entry in found["findings"] if not entry["boxes"]]
        self.assertEqual(walled, [1, 6, 11, 16, 21, 26])

    def test_a_comment_gives_up_its_fix_before_its_line_crosses_a_view(self):
        place = [0.33, 0.45, 0.38, 0.47]
        sheet = self.sheet(place)
        sheet.outline(500, 300, 1000, 800)
        clear = [[0, 0, 0.62, 0.43], [0, 0.49, 0.62, 1], [0.62, 0, 1, 0.3], [0.62, 0.65, 1, 1]]
        review = self.review(finding(place=place, fix="Add the depth, with its tolerance. " * 4), keep_clear=clear)
        found = self.lay_out(review, sheet)  # the whole comment fits only behind the view
        said = ["no room on sheet 1 for the fix of finding 1: only the title is there"]
        self.assertEqual((found["problems"], self.check(found, [sheet])["problems"]), (said, []))
        self.assertLess(found["findings"][0]["boxes"][0]["box"][2], 500)

    def test_a_crowded_title_block_takes_the_fix_only_from_comments_without_room(self):
        sheet, places = part("template-page")
        block = [value for label, value in zip(places, places[1:]) if label[1] > 0.74 and value[0] == label[0]][:6]
        views = [place for place in places if place[1] < 0.15]
        self.assertEqual((len(block), len(views)), (6, 3))
        findings = [
            finding(f"Field {at} holds text of the template", "minor", place, fix=f"Replace{at} it with the real one, as the list of the office has it.")
            for at, place in enumerate(block + views)
        ]  # fmt: skip
        found = self.lay_out(self.review(*findings, keep_clear=[[0, 0.6, 0.3, 1], [0.3, 0.45, 1, 0.55]]), sheet)
        drawn, listed = joined(found["marked"][:1]), joined(found["marked"][1:])
        [said] = found["problems"]
        self.assertRegex(said, r"^no room on sheet 1 for the fix of findings? [\d, ]+: only the title is there$")
        lost = {int(number) for number in re.findall(r"\d+", said)[1:]}
        for entry in found["findings"]:
            word = re.search(r"Replace\d+", next(f["fix"] for f in findings if f["title"] == entry["title"]))[0]
            with self.subTest(entry["title"]):
                named = entry["number"] in lost
                self.assertEqual((f"{word} " in drawn, f"{word} " in listed), (not named, named))
        kept = {entry["number"] for entry in found["findings"]} - lost
        self.assertGreater(len(kept), len(views))
        for view in range(len(block), len(findings)):  # the views have room
            self.assertIn(f"Replace{view} ", drawn)

    def test_the_report_calls_certain_only_what_is(self):
        sure, costly, doubtful = (
            self.lay_out(self.review(entry))["report"] for entry in (finding(), finding(severity="costly"), finding(sure=False))
        )  # fmt: skip
        self.assertIn("How sure: this is certain", joined(sure))
        self.assertIn("Whether this is intended is still open", joined(costly))
        self.assertIn("How sure: not certain", joined(doubtful))
        for pages in (costly, doubtful):
            self.assertNotIn("this is certain", joined(pages))

    def test_a_line_goes_around_a_view_when_it_can(self):
        place = [0.756, 0.5, 0.8, 0.52]
        sheet = self.sheet(place)
        sheet.outline(900, 300, 1200, 800)
        clear = [[0.75, 0.1, 1, 1], [0.3, 0.75, 1, 1]]  # leaves the left of the view, and the top of the sheet
        [entry] = self.lay_out(self.review(finding(place=place), keep_clear=clear), sheet)["findings"]
        x, y = entry["boxes"][0]["line"][:2]
        self.assertTrue(y < 120 and x > 1200, entry)

    def test_a_marked_view_does_not_block_the_callouts_in_it(self):
        view, inner = [0.2, 0.2, 0.6, 0.6], [0.35, 0.4, 0.42, 0.42]
        sheet = self.sheet(inner)
        sheet.outline(0.2 * WIDE, 0.2 * HIGH, 0.6 * WIDE, 0.6 * HIGH)
        found = self.lay_out(self.review(finding(place=view), finding(place=inner)), sheet)
        self.assertEqual((found["problems"], self.check(found, [sheet])["problems"]), ([], []))
        self.assertEqual([entry["comment"] for entry in found["findings"]], [True, True])

    def test_the_report_shows_the_original_in_its_crops_and_names_each_sheet(self):
        sheet = self.sheet((0.3, 0.3, 0.4, 0.32))
        places = [[0.3, 0.3, 0.4, 0.32], [0.3, 0.3, 0.4, 0.32, 2]]
        for units, paper in (("mm", (595, 842)), ("inch", (612, 792))):
            pages = self.lay_out({**self.review(finding(place=places)), "units": units}, sheet, sheet)["report"]
            first, second, *rest = [(page["width"], page["height"]) for page in pages]
            self.assertEqual((first, second, set(rest)), (paper[::-1], paper[::-1], {paper}))  # the sheets lie down
            pictures = [(at > 1, drawn["marked"], drawn["picture"]) for at, page in enumerate(pages) for drawn in page["draw"] if "picture" in drawn]  # fmt: skip
            self.assertEqual(pictures, [(False, True, 1), (False, True, 2), (True, False, 1), (True, False, 2)])
            for number in (1, 2):
                self.assertIn(f"Design review: Plate, sheet {number}", joined([pages[number - 1]]))

    def test_what_can_not_be_shown_as_it_should_is_said(self):
        unsure = {"feature": "bore", "unsure": True, "place": [0.3, 0.6, 0.4, 0.62]}
        findings = [finding(place=None), finding(place=(0.6, 0.6, 0.7, 0.62))]
        problems = self.lay_out(self.review(*findings, dimensions=[unsure]))["problems"]
        self.assertEqual(len(problems), 3, problems)
        for problem, words in zip(problems, ("'bore' is unsure", "1 has no place", "2 points at empty paper")):
            self.assertIn(words, problem)
        unread, sheet = finding("Can't be read for certain: bore", place=(0.3, 0.6, 0.4, 0.62)), self.sheet((0.3, 0.6, 0.4, 0.62))  # fmt: skip
        for dimension, sure, count in ((unsure, False, 0), (unsure, True, 1), ({**unsure, "unsure": False}, True, 0)):
            found = self.lay_out(self.review({**unread, "sure": sure}, dimensions=[dimension]), sheet)
            self.assertEqual(len(found["problems"]), count)  # while it is open, no finding about it is certain
            self.assertEqual("this is certain" in joined(found["report"]), sure)

    def test_without_room_the_number_stays_and_the_text_goes_to_a_page_of_its_own(self):
        place = (0.3, 0.3, 0.4, 0.32)
        sheet = self.sheet(place)
        for x in range(30, WIDE - 30, 60):  # leaves only narrow strips of paper
            if not 420 < x < 700:
                sheet.fill([x, 30, x + 8, HIGH - 30], 0)
        sheet.fill([420, 392, 700, HIGH - 30], 0)
        sheet.fill([420, 30, 700, 310], 0)
        found = self.lay_out(self.review(finding(why="A reason of its own.")), sheet)
        said = "no room on sheet 1 for the comment of finding 1: only the number is there"
        self.assertEqual((found["problems"], found["findings"][0]["comment"]), ([said], False))
        self.assertEqual(len(found["marked"]), 2)
        self.assertIn("A reason of its own.", joined(found["marked"][1:]))
        self.assertEqual(self.check(found, [sheet])["problems"], [])

    def test_a_comment_stays_out_of_an_outline_and_of_what_has_to_stay_clear(self):
        place = (0.45, 0.45, 0.5, 0.47)
        sheet = self.sheet(place)
        sheet.outline(400, 300, 1200, 800)
        [entry] = self.lay_out(self.review(finding(place=place)), sheet)["findings"]
        self.assertFalse(overlap(entry["boxes"][0]["box"], [400, 300, 1200, 800]))
        sheet, near = self.sheet(place), [0.2, 0.2, 0.8, 0.8]
        [entry] = self.lay_out(self.review(finding(place=place), keep_clear=[near]), sheet)["findings"]
        box = entry["boxes"][0]["box"]
        self.assertFalse(overlap(box, [near[0] * WIDE, near[1] * HIGH, near[2] * WIDE, near[3] * HIGH]))

    def test_no_line_of_text_leaves_its_box(self):
        long = finding("Averylongwordwithoutanyplacetobreakit" * 4, fix="Use a wider radius here. " * 20)
        found = self.lay_out(self.review(long))
        [page], [entry] = found["marked"], found["findings"]
        left, top, right, bottom = entry["boxes"][0]["box"]
        for text in texts([page]):
            (x, y), wide = text["at"], text["wide"]
            self.assertTrue(left < x and x + wide < right and top < y < bottom, text)
            self.assertAlmostEqual(wide, len(text["text"]) * text["size"] / 2, delta=0.1)  # half as wide as high
        self.assertTrue(all(text["at"][0] + text["wide"] < 595 - 40 for text in texts(found["report"][1:])))

    def test_a_symbol_that_the_font_lacks_is_written_out(self):
        text = finding(where="⌀20 Ⓜ ±0.1 \u202e日\x07")
        for form in (4, 12):
            found = self.lay_out(self.review(text), font=font(form=form))
            self.assertIn("⌀20 (M) ±0.1 ?", joined(found["report"]))
            self.assertEqual(found["replaced"], {"Ⓜ": "(M)", "日": "?"})  # both are above U+2400
        found = self.lay_out(self.review(text), font=font(lacks="⌀"), bold=font())
        self.assertIn("Ø20 (M)", joined(found["report"]))

    def test_input_that_can_not_be_used_gives_a_reason(self):
        review, sheet = self.review(finding()), self.sheet()
        from_dxf = self.review(finding(place=[255, 192, 255, 192]))
        for changed, words in (
            (from_dxf, "found again on the PDF"),
            (self.review(finding(place=(0.1, 0.1, 0.2, 0.2, 3))), "names sheet 3"),
            (self.review(finding(place=["a", 1, 2, 3])), "a place should be"),
            (self.review(finding(severity="bad")), "needs a title and a severity"),
            ({**review, "about": {**ABOUT, "limits": " "}}, '"about"'),
            ({**review, "units": None}, '"units"'),
            (self.review(*[finding()] * 201), "more findings"),
            (self.review(*[finding(place=[[0.1, 0.1, 0.2, 0.2]] * 41)] * 5), "more places"),
            (self.review(not_run=[{"check": "Wall thickness", "reason": " "}]), 'the "reason" why'),
            (self.review(not_run=[{"reason": "no model"}]), 'needs a "check"'),
        ):
            with self.subTest(words):
                self.assertIn(words, self.error(*self.command(changed, [sheet])))
        good = self.command(review, [sheet])
        for name, content, words in (
            ("sheets.pgm", b"%PDF-1.4", "PGM"),
            ("sheets.pgm", b"", "no picture"),
            ("sheets.pgm", pgm(sheet.picture())[:-1], "cut off"),
            ("sheets.pgm", b"P5\n99999 99999\n255\n", "cut off"),
            ("font.ttf", b"\0\1\0\0" + b"\xff" * 300, "TrueType"),
            ("font.ttf", font()[:200], "TrueType"),
        ):
            with self.subTest((name, words)):
                self.command(review, [sheet])
                self.write(content, name)
                self.assertIn(words, self.error(*good))
        self.assertIn("--font", self.error(*good[:3]))

    def test_very_long_texts_are_cut(self):
        huge = {key: "word " * 200_000 for key in ("title", "fix", "why", "where", "rule")}
        result = self.run_script(*self.command(self.review(finding(**huge)), [self.sheet((0.3, 0.3, 0.4, 0.32))]))
        self.assertLess(len(result.stdout), 100_000)
        self.assertEqual(json.loads(result.stdout)["problems"], [])


class Check(PagesCase):
    """Each test spoils a good page in one way."""

    def setUp(self):
        super().setUp()
        places = [(0.3, 0.3, 0.4, 0.32), (0.3, 0.6, 0.4, 0.62)]
        self.sheets = [self.sheet(*places)]
        self.good = self.lay_out(self.review(*(finding(f"Number {at}", place=place) for at, place in enumerate(places))), *self.sheets)  # fmt: skip
        self.marked = [draw(page, self.sheets) for page in self.good["marked"]]
        self.report = [draw(page, self.sheets) for page in self.good["report"]]

    def problems(self, layout=None, **finished):
        return self.check(layout or self.good, self.sheets, **finished)["problems"]

    def test_good_pages_pass(self):
        found = self.check(self.good, self.sheets, marked=self.marked, report=self.report)
        self.assertEqual(
            found, {"checked": {"findings": 2, "comments": 2, "pages": 1 + len(self.report)}, "problems": []}
        )

    def test_a_bad_layout(self):
        (first, other) = (entry["boxes"][0]["box"] for entry in self.good["findings"])
        line = self.good["findings"][0]["boxes"][0]["line"]
        place, far = ([0.3 * WIDE, top * HIGH, 0.4 * WIDE, (top + 0.02) * HIGH] for top in (0.3, 0.6))
        for change, words in (
            ({"box": place}, "covers the drawing"),
            ({"box": other}, "covers comment"),
            ({"box": grown(other, -5)}, "covers comment"),
            ({"line": [*line[:2], far[0], far[1]]}, "doesn't lead from it to its callout"),
            ({"line": [5, 5, *line[2:]]}, "doesn't lead from it to its callout"),
            (
                {"box": [500, 800, 600, 900], "line": [550, 800, 550, 0.32 * HIGH]},
                "passes through the callout of comment 2",
            ),
        ):
            with self.subTest(words):
                layout = copy.deepcopy(self.good)
                layout["findings"][0]["boxes"][0].update(change)
                self.assertIn(words, " ".join(self.problems(layout)))
        layout = copy.deepcopy(self.good)
        layout["findings"][0]["crops"][0]["box"][0] = 0.35  # its callout starts at 0.3
        self.assertEqual(self.problems(layout), ["finding 1 has 1 places in no crop, and the report doesn't say so"])
        layout = copy.deepcopy(self.good)
        layout["findings"][0].update(boxes=[], crops=[])
        self.assertEqual(len(self.problems(layout)), 2)
        layout = copy.deepcopy(self.good)
        for page in layout["marked"] + layout["report"]:
            page["draw"] = [drawn for drawn in page["draw"] if drawn.get("text") != "2"]
        self.assertEqual(len(self.problems(layout)), 2)

    def test_a_line_through_another_comment(self):
        layout = copy.deepcopy(self.good)
        mine, other = (entry["boxes"][0] for entry in layout["findings"])
        x, top = mine["line"][2], 0.32 * HIGH
        mine.update(box=[x - 20, 500, x + 20, 540], line=[x, 500, x, top])
        other.update(box=[x - 20, 400, x + 20, 440], line=None)
        self.assertEqual(self.problems(layout), ["the line of comment 1 on sheet 1 touches comment 2"])
        other.update(box=[x + 1, 400, x + 41, 440])  # only its corner
        self.assertEqual(self.problems(layout), ["the line of comment 1 on sheet 1 touches comment 2"])

    def test_a_line_across_a_view_is_said_when_it_could_go_around(self):
        place = [0.3, 0.3, 0.36, 0.32]
        around, thin = (
            (400, 300, 1000, 800),
            (660, 300, 684, 800),
        )  # a view around the callout, and a thin one beside it
        letter = (660, 348, 684, 372)  # as large as the closed part of a big letter
        left, right = [300, 350, 380, 370], [1100, 350, 1180, 370]
        for view, box, x, crosses in (
            (around, left, 380, False),
            (around, right, 1100, True),
            (thin, left, 380, False),
            (thin, right, 1100, True),
            (letter, right, 1100, False),
        ):
            with self.subTest(view=view, box=box):
                sheet = self.sheet(place)
                sheet.outline(*view)
                layout = self.lay_out(self.review(finding(place=place)), sheet)
                end = place[0 if box == left else 2] * WIDE
                layout["findings"][0]["boxes"][0].update(box=box, line=[x, 360, end, 0.31 * HIGH])
                words = ["the line of comment 1 on sheet 1 goes across a view or table"] * crosses
                self.assertEqual(self.check(layout, [sheet])["problems"], words)

    def test_lines_that_can_be_mistaken_for_each_other(self):
        place, below = [480, 339, 640, 362], [480, 362, 640, 385]
        for own, mine, other, words in (
            (below, [470, 300, 560, 339], [720, 440, 640, 375], []),
            (below, [700, 500, 640, 350], [700, 300, 640, 375], ["touches the line of comment 1"]),
            (below, [700, 300, 640, 361], [700, 420, 640, 378], ["ends where it could mean the callout of comment 2"]),
        ):
            with self.subTest(words):
                layout = copy.deepcopy(self.good)
                for entry, callout, line in zip(layout["findings"], (place, own), (mine, other)):
                    x, y = line[:2]
                    away = -1 if x < line[2] else 1
                    entry["boxes"] = [{"sheet": 1, "box": sorted([x, x + away * 9])[:1] + [y - 4] + sorted([x, x + away * 9])[1:] + [y + 4], "line": line}]  # fmt: skip
                    entry["places"] = [{"sheet": 1, "box": callout}]
                    entry["crops"] = [{"sheet": 1, "box": [0, 0, 1, 1]}]
                found = [problem for problem in self.problems(layout) if "line" in problem]
                self.assertEqual(len(found), len(words), found)
                for problem, wanted in zip(found, words):
                    self.assertIn(wanted, problem)

    def test_a_badly_drawn_page(self):
        def spoil(canvas, box, shade):
            spoiled = Canvas(*canvas.picture())
            spoiled.fill(box, shade)
            return [spoiled]

        text = next(text for text in texts(self.good["marked"]) if text["text"].startswith("Number"))
        x, y = text["at"]
        box = [x - 1, y - text["size"], x + text["wide"] + 1, y + 0.4 * text["size"]]
        place = [0.3 * WIDE, 0.3 * HIGH, 0.4 * WIDE, 0.32 * HIGH]
        for page, words in (
            (spoil(self.marked[0], place, 255), "a part of the drawing no longer shows"),
            (
                spoil(self.marked[0], [1300, 900, 1320, 910], 0),
                "something is drawn outside the layout, 81% from the left",
            ),
            (spoil(self.marked[0], box, 255), f"the text '{text['text']}' isn't there"),
            ([Canvas(800, 800)], "doesn't have the shape"),
            (self.marked * 2, "marked has 2 pages, and the layout has 1"),
        ):
            with self.subTest(words):
                [problem] = self.problems(marked=page)
                self.assertIn(words, problem)
        empty = [Canvas(*page.picture()[:2]) for page in self.report]
        self.assertIn("a picture of sheet 1 isn't there", " ".join(self.problems(report=empty)))

    def test_a_steep_line_is_not_taken_for_a_stray_one(self):
        layout = copy.deepcopy(self.good)
        next(drawn for drawn in layout["marked"][0]["draw"] if "line" in drawn)["line"] = [500, 500, 507, 600]
        self.assertEqual(self.problems(layout, marked=[draw(layout["marked"][0], self.sheets)]), [])

    def test_a_dark_sheet_is_not_passed_in_silence(self):
        dark = [
            Canvas(sheet.width, sheet.height, bytes(255 - shade for shade in sheet.pixels)) for sheet in self.sheets
        ]
        layout = self.lay_out(self.review(finding()), *dark)
        problems = self.check(layout, dark, marked=[draw(page, dark) for page in layout["marked"]])["problems"]
        self.assertEqual(problems, ["marked, page 1: the sheet is dark, so whether its ink still shows wasn't checked"])

    def test_a_layout_of_something_else_is_refused(self):
        self.script = "check_pages.py"
        sheets = self.write(pgm(self.sheets[0].picture()), "sheets.pgm")
        for content in ("[]", "{}", "no", '{"findings": [{"number": 1}], "marked": [], "report": []}'):
            self.assertIn("isn't a layout", self.error(self.write(content, "layout.json"), "--sheets", sheets))


def grown(box, by):
    return [box[0] - by, box[1] - by, box[2] + by, box[3] + by]


class Draw(PagesCase):
    """draw_pages.py, and PAGES.md followed to the letter on the PDF of an invented part."""

    script = "draw_pages.py"
    guide = (SCRIPTS.parent / "PAGES.md").read_text(encoding="utf-8")

    def test_it_draws_everything_that_a_layout_has(self):
        code = (SCRIPTS / "draw_pages.py").read_text(encoding="utf-8")
        found = self.lay_out(self.review(finding()))
        kinds = {next(iter(drawn)) for page in found["marked"] + found["report"] for drawn in page["draw"]}
        self.assertEqual(set(re.findall(r'if "(\w+)" in part:', code)) - {"colour"}, kinds)

    def check_tools(self, *options, **environment):
        command = [sys.executable, *options, str(SCRIPTS / "draw_pages.py"), "check"]
        environment = {**os.environ, **environment}
        result = subprocess.run(command, cwd=self.folder, capture_output=True, text=True, timeout=60, env=environment)
        self.assertEqual(result.stderr, "")
        return result.returncode, json.loads(result.stdout)

    def test_a_missing_library_is_said_without_a_trace(self):
        code, found = self.check_tools("-S", PYTHONPATH="")  # without the folder that holds installed libraries
        self.assertEqual((code, list(found)), (1, ["error"]))
        self.assertRegex(found["error"], r"^pypdf isn't here, so the report and the marked-up drawing can't be made")

    def test_no_library_comes_from_the_folder_it_runs_in(self):
        for name in ("json", "pypdf", "reportlab", "PIL", "reportlab_settings"):
            self.write(f"open({str(self.folder / 'ran')!r}, 'w')", f"{name}.py")
        for path in ("", str(self.folder), f"{self.folder}/."):
            self.check_tools(PYTHONPATH=path)
            self.assertFalse((self.folder / "ran").exists(), path)
        code, _ = self.check_tools("-S", PYTHONPATH=str(self.folder))
        self.assertEqual((code, (self.folder / "ran").exists()), (1, False))

    @skipUnless(TOOLS, NO_TOOLS)
    def test_wrong_input_gives_a_reason(self):
        fonts = ["--font", DEJAVU / "DejaVuSans.ttf", "--bold", DEJAVU / "DejaVuSans-Bold.ttf"]
        drawing = SUITE / "parts/part-06.pdf"
        self.write('{"marked": [], "report": [{"draw": [{"picture": 1}]}]}', "layout.json")
        for command, words in (
            (["other", self.folder, drawing, *fonts], "wrong command"),
            (["marked", self.folder, *fonts], "wrong command"),
            (["report", self.folder, drawing, *fonts], "wrong command"),
            (["marked", self.folder, drawing], "wrong command"),
            (["marked", self.folder, drawing, *fonts], "has 1 pages, and the layout has 0 sheets"),
            (["report", self.folder, *fonts], "a picture of each sheet: original-1.png"),
            (["report", self.folder / "other", *fonts], "No such file"),
        ):
            with self.subTest(words):
                self.assertIn(words, self.error(*command))
        self.assertEqual([path.name for path in self.folder.iterdir()], ["layout.json"])

    @skipUnless(TOOLS, NO_TOOLS)
    def test_a_long_list_of_what_is_left_out_is_cut(self):
        from pypdf import PdfWriter

        source = PdfWriter(clone_from=SUITE / "parts/part-06.pdf")
        self.hostile_notes(source)
        attached = source.pages[0]["/Annots"][1:2]
        source.pages[0]["/Annots"].extend(attached * 1000)
        source.write(self.folder / "drawing.pdf")
        self.write('{"marked": [{"sheet": 1, "width": 842, "height": 595, "draw": []}]}', "layout.json")
        fonts = ["--font", DEJAVU / "DejaVuSans.ttf", "--bold", DEJAVU / "DejaVuSans-Bold.ttf"]
        left_out = self.read("marked", self.folder, self.folder / "drawing.pdf", *fonts)["left_out"]
        self.assertEqual((len(left_out), left_out[-1]), (21, "984 more like these"))

    @skipUnless(TOOLS, NO_TOOLS)
    def test_the_commands_make_pages_that_pass(self):
        for turn, place in (
            (0, [0.5714, 0.4822, 0.6914, 0.4982]),
            (90, [0.5018, 0.5714, 0.5178, 0.6914]),
            (180, [0.3086, 0.5018, 0.4286, 0.5178]),
            (270, [0.4822, 0.3086, 0.4982, 0.4286]),
        ):
            with self.subTest(turn):
                self.folder = self.folder / str(turn)
                self.folder.mkdir()
                self.follow(turn, place)

    def hostile_notes(self, writer):
        """A page's own action and file, and notes that run a script, open an address or carry a file."""
        from pypdf.generic import (
            ArrayObject,
            DictionaryObject,
            NameObject,
            NumberObject,
            StreamObject,
            TextStringObject,
        )

        def made(**entries):
            return DictionaryObject({NameObject(f"/{key}"): value for key, value in entries.items()})

        script = made(S=NameObject("/JavaScript"), JS=TextStringObject("SCRIPT-1"))
        content = StreamObject()
        content.set_data(b"CARGO")
        content[NameObject("/Type")] = NameObject("/EmbeddedFile")
        cargo = writer._add_object(made(Type=NameObject("/Filespec"), EF=made(F=writer._add_object(content))))
        address = made(S=NameObject("/URI"), URI=TextStringObject("http://example.com/seen"))
        notes, box = [], ArrayObject([NumberObject(number) for number in (30, 40, 50, 60)])
        for kind, more in (
            ("Link", {"A": script, "PA": address}),
            ("FileAttachment", {"FS": cargo}),
            ("3D", {"3DD": cargo, "3DA": made(A=NameObject("/PO"))}),
            ("RichMedia", {"RichMediaContent": made(Assets=cargo)}),
            ("Screen", {"A": script}),
            ("Square", {"AA": made(E=script), "AF": ArrayObject([cargo]), "C": ArrayObject([NumberObject(0)])}),
        ):
            notes.append(writer._add_object(made(Type=NameObject("/Annot"), Subtype=NameObject(f"/{kind}"), Rect=box, **more)))  # fmt: skip
        window = made(Type=NameObject("/Annot"), Subtype=NameObject("/Popup"), Rect=box, Parent=notes[1])
        sheet = writer.pages[0]
        sheet[NameObject("/Annots")] = ArrayObject([*notes, writer._add_object(window)])
        sheet[NameObject("/AA")] = made(O=script)
        sheet[NameObject("/AF")] = ArrayObject([cargo])
        kind = writer._add_object(NameObject("/FileAttachment"))  # a kind that is an object of its own
        notes[1].get_object()[NameObject("/Subtype")] = kind

        # a layer that is off, with a black square and a note on it
        layer = writer._add_object(made(Type=NameObject("/OCG"), Name=TextStringObject("Off"), AF=ArrayObject([cargo])))
        states = made(OFF=ArrayObject([layer]), OpenAction=script)
        writer._root_object[NameObject("/OCProperties")] = made(OCGs=ArrayObject([layer]), D=states)
        sheet["/Resources"][NameObject("/Properties")] = made(Hidden=layer)
        hidden = StreamObject()
        hidden.set_data(b" /OC /Hidden BDC 200 200 200 200 re f EMC")
        sheet[NameObject("/Contents")] = ArrayObject([sheet.raw_get("/Contents"), writer._add_object(hidden)])
        notes[5].get_object()[NameObject("/OC")] = layer

    def follow(self, turn, place):
        from pypdf import PdfReader, PdfWriter

        source = PdfWriter(clone_from=SUITE / "parts/part-06.pdf")
        self.hostile_notes(source)
        source.pages[0].rotate(turn)  # and the places turn with the sheet
        drawing = self.folder / "it's $(touch ran).pdf"
        source.write(drawing)
        before = drawing.read_bytes()
        hostile = finding("Thread of ⌀8 too deep", place=place, why="(Tj) ET </script><b>&amp;")
        self.write(json.dumps(self.review(hostile)), "review.json")
        _, *commands = re.findall(r"```sh\n(.*?)```", self.guide, re.DOTALL)
        names = {
            "<skill folder>": SCRIPTS.parent, "<temporary folder>": self.folder, "<drawing.pdf>": str(drawing).replace("'", r"'\''"),
            "<font.ttf>": DEJAVU / "DejaVuSans.ttf", "<bold.ttf>": DEJAVU / "DejaVuSans-Bold.ttf",
        }  # fmt: skip
        for name, path in names.items():
            commands = [command.replace(name, str(path)) for command in commands]
        command = ["bash", "-ec", "".join(commands)]
        result = subprocess.run(command, cwd=self.folder, capture_output=True, text=True, timeout=120)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(drawing.read_bytes(), before)
        self.assertFalse((self.folder / "ran").exists())

        marked_says, report_says, checked = [json.loads(line) for line in result.stdout.split("\n") if line[:1] == "{"]
        corner = {0: (3, 94), 90: (6, 3), 180: (97, 6), 270: (94, 97)}[turn]  # of the sheet as it is shown
        for said, kind in zip(marked_says["left_out"], ("an attached file", "a 3D model", "rich media", "a video")):
            self.assertRegex(said, rf"^{kind}.* on sheet 1, {corner[0]}% from the left and {corner[1]}% from the top$")
        self.assertEqual((len(marked_says["left_out"]), report_says["left_out"]), (4, []))
        for problem in checked["problems"]:  # the icon of the attached file, which the copy leaves out
            self.assertIn("a part of the drawing no longer shows", problem)

        marked, report = (PdfReader(self.folder / f"{name}.pdf") for name in ("marked", "report"))
        self.assertIn("40 DEEP", marked.pages[0].extract_text())  # the drawing's own text is still text
        self.assertIn("(Tj) ET </script><b>&amp;", " ".join(page.extract_text() for page in report.pages))
        self.assertIn("⌀8", marked.pages[0].extract_text())
        self.assertEqual((marked.pages[0].rotation, marked.pages[0].mediabox), (turn, source.pages[0].mediabox))
        kinds = [note.get_object()["/Subtype"] for note in marked.pages[0]["/Annots"]]
        self.assertEqual(kinds, ["/Link", "/Square"])
        layers = marked.trailer["/Root"]["/OCProperties"]
        [layer] = layers["/D"]["/OFF"]
        self.assertEqual((layers["/OCGs"][0], marked.pages[0]["/Annots"][1]["/OC"]["/Name"]), (layer, "Off"))
        everything = b"".join(self.contents(marked))
        for word in (b"JavaScript", b"SCRIPT-1", b"CARGO", b"EmbeddedFile", b"example.com", b"3DD", b"RichMedia"):
            self.assertIn(word, b"".join(self.contents(PdfReader(drawing))))
            self.assertNotIn(word, everything)

    def contents(self, reader):
        """Every object in a PDF, unpacked, also one that nothing points to."""
        for number in sorted({number for table in reader.xref.values() for number in table} | set(reader.xref_objStm)):
            found = reader.get_object(number)
            yield repr(found).encode()
            yield found.get_data() if hasattr(found, "get_data") else b""
