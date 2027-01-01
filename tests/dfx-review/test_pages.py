"""The layout of the marked-up drawing and the report, and the check of the finished pages."""

import copy
import json
import re
import shutil
import subprocess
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


def finding(title="No depth", severity="serious", place=(0.3, 0.3, 0.4, 0.32), **more):
    place = list(place) if isinstance(place, tuple) else place
    texts = {"rule": "Line 5", "where": "pocket", "why": "Nobody can make it.", "fix": "Add the depth."}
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
        found = self.lay_out(self.review(doubtful, not_run=[{"check": "Rule 4: wall thickness", "reason": reason}]))
        [picture] = [drawn for drawn in found["report"][0]["draw"] if "picture" in drawn]
        self.assertEqual((picture["marked"], picture["crop"]), (True, [0, 0, 1, 1]))
        said = joined(found["report"])
        wanted = (
            ABOUT["limits"],
            ABOUT["standard"],
            ABOUT["verdict"],
            *ABOUT["open"],
            f"Rule 4: wall thickness: {reason}",
        )
        for text in (
            *wanted,
            "pocket",
            "Nobody can make it.",
            "Fix:",
            "Add the depth.",
            "Line 5",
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

    def test_what_can_not_be_shown_as_it_should_is_said(self):
        unsure = {"feature": "bore", "unsure": True, "place": [0.3, 0.6, 0.4, 0.62]}
        findings = [finding(place=None), finding(place=(0.6, 0.6, 0.7, 0.62))]
        problems = self.lay_out(self.review(*findings, dimensions=[unsure]))["problems"]
        self.assertEqual(len(problems), 3, problems)
        for problem, words in zip(problems, ("'bore' is unsure", "1 has no place", "2 points at empty paper")):
            self.assertIn(words, problem)
        answered = finding("Can't be read for certain: bore", place=(0.3, 0.6, 0.4, 0.62))
        sheet = self.sheet((0.3, 0.6, 0.4, 0.62))
        self.assertEqual(self.lay_out(self.review(answered, dimensions=[unsure]), sheet)["problems"], [])

    def test_without_room_the_number_stays_and_the_text_goes_to_a_page_of_its_own(self):
        place = (0.3, 0.3, 0.4, 0.32)
        sheet = self.sheet(place)
        for x in range(30, WIDE - 30, 60):  # leaves only narrow strips of paper
            if not 420 < x < 700:
                sheet.fill([x, 30, x + 8, HIGH - 30], 0)
        sheet.fill([420, 392, 700, HIGH - 30], 0)
        sheet.fill([420, 30, 700, 310], 0)
        found = self.lay_out(self.review(finding(why="A reason of its own.")), sheet)
        self.assertEqual((found["problems"], found["findings"][0]["comment"]), ([], False))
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
            ({"box": [500, 800, 600, 900], "line": [550, 800, 550, 0.32 * HIGH]}, "passes through another callout"),
        ):
            with self.subTest(words):
                layout = copy.deepcopy(self.good)
                layout["findings"][0]["boxes"][0].update(change)
                self.assertIn(words, " ".join(self.problems(layout)))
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
        self.assertEqual(self.problems(layout), ["the line of comment 1 on sheet 1 passes through comment 2"])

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

    def test_a_layout_of_something_else_is_refused(self):
        self.script = "check_pages.py"
        sheets = self.write(pgm(self.sheets[0].picture()), "sheets.pgm")
        for content in ("[]", "{}", "no", '{"findings": [{"number": 1}], "marked": [], "report": []}'):
            self.assertIn("isn't a layout", self.error(self.write(content, "layout.json"), "--sheets", sheets))


def grown(box, by):
    return [box[0] - by, box[1] - by, box[2] + by, box[3] + by]


class Guide(PagesCase):
    """PAGES.md, followed to the letter on the PDF of an invented part."""

    guide = (SCRIPTS.parent / "PAGES.md").read_text(encoding="utf-8")

    def test_the_guide_covers_everything_that_a_layout_draws(self):
        code = re.search(r"```python\n(.*?)```", self.guide, re.DOTALL)[1]
        compile(code, "draw_pages.py", "exec")
        found = self.lay_out(self.review(finding()))
        kinds = {next(iter(drawn)) for page in found["marked"] + found["report"] for drawn in page["draw"]}
        self.assertEqual(set(re.findall(r'if "(\w+)" in part:', code)) - {"colour"}, kinds)

    @skipUnless(TOOLS, "needs pdftoppm, pypdf, reportlab and the DejaVu fonts")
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

    def follow(self, turn, place):
        from pypdf import PdfReader, PdfWriter
        from pypdf.generic import ArrayObject, DictionaryObject, NameObject, RectangleObject, TextStringObject

        script = DictionaryObject(
            {NameObject("/S"): NameObject("/JavaScript"), NameObject("/JS"): TextStringObject("1")}
        )
        note = {"/Type": NameObject("/Annot"), "/Subtype": NameObject("/Link"), "/Rect": RectangleObject([0, 0, 9, 9]), "/A": script}  # fmt: skip
        note = DictionaryObject({NameObject(key): value for key, value in note.items()})
        source = PdfWriter(clone_from=SUITE / "parts/part-06.pdf")
        source.pages[0][NameObject("/AA")] = DictionaryObject({NameObject("/O"): script})
        source.pages[0][NameObject("/Annots")] = ArrayObject([note])
        source.pages[0].rotate(turn)  # and the places turn with the sheet
        drawing = self.folder / "it's $(touch ran).pdf"
        source.write(drawing)
        before = drawing.read_bytes()
        hostile = finding("Thread of ⌀8 too deep", place=place, why="(Tj) ET </script><b>&amp;")
        self.write(json.dumps(self.review(hostile)), "review.json")
        first, *commands = re.findall(r"```sh\n(.*?)```", self.guide, re.DOTALL)
        names = {
            "<skill folder>": SCRIPTS.parent, "<temporary folder>": self.folder, "<drawing.pdf>": str(drawing).replace("'", r"'\''"),
            "<font.ttf>": DEJAVU / "DejaVuSans.ttf", "<bold.ttf>": DEJAVU / "DejaVuSans-Bold.ttf",
        }  # fmt: skip
        for name, path in names.items():
            commands = [command.replace(name, str(path)) for command in commands]
        command = ["bash", "-ec", "".join(commands)]
        result = subprocess.run(command, cwd=self.folder, capture_output=True, text=True, timeout=120)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn('"problems": []', result.stdout)
        self.assertEqual(drawing.read_bytes(), before)
        self.assertFalse((self.folder / "ran").exists())
        marked, report = (PdfReader(self.folder / f"{name}.pdf") for name in ("marked", "report"))
        self.assertIn("40 DEEP", marked.pages[0].extract_text())  # the drawing's own text is still text
        self.assertIn("(Tj) ET </script><b>&amp;", " ".join(page.extract_text() for page in report.pages))
        self.assertIn("⌀8", marked.pages[0].extract_text())
        self.assertNotIn(b"/JavaScript", (self.folder / "marked.pdf").read_bytes())
        self.assertEqual((marked.pages[0].rotation, marked.pages[0].mediabox), (turn, source.pages[0].mediabox))
