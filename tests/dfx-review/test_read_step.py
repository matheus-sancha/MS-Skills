import os
import sys

from support import ScriptCase

NIST_PAGE = (
    "https://www.nist.gov/ctl/smart-connected-systems-division/smart-connected-manufacturing-systems-group/mbe-pmi-0"
)

# #1 is a millimetre, #2 an inch and #3 a length of 0.1 mm. #11 to #13 are the datums A to C.
SHARED = """
#1=(LENGTH_UNIT()NAMED_UNIT(*)SI_UNIT(.MILLI.,.METRE.));
#2=(CONVERSION_BASED_UNIT('INCH',#4)LENGTH_UNIT()NAMED_UNIT(#5));
#3=LENGTH_MEASURE_WITH_UNIT(LENGTH_MEASURE(0.1000000000002),#1);
#11=DATUM('',$,#90,.F.,'A');#12=DATUM('',$,#90,.F.,'B');#13=DATUM('',$,#90,.F.,'C');
#21=DATUM_REFERENCE_COMPARTMENT('',$,#90,.F.,#11,$);
#22=DATUM_REFERENCE_COMPARTMENT('',$,#90,.F.,#12,(SIMPLE_DATUM_REFERENCE_MODIFIER(.MAXIMUM_MATERIAL_REQUIREMENT.)));
#23=DATUM_REFERENCE_COMPARTMENT('',$,#90,.F.,COMMON_DATUM_LIST((#24,#25)),$);
#24=DATUM_REFERENCE_ELEMENT('',$,#90,.F.,#11,$);
#25=DATUM_REFERENCE_ELEMENT('',$,#90,.F.,#13,(SIMPLE_DATUM_REFERENCE_MODIFIER(.LEAST_MATERIAL_REQUIREMENT.)));
#31=DATUM_SYSTEM('',$,#90,.F.,(#21,#22));
#32=DATUM_SYSTEM('',$,#90,.F.,(#23));
"""


def step(data):
    return (
        f"ISO-10303-21;\nHEADER;\nFILE_SCHEMA(('AP242'));\nENDSEC;\nDATA;\n{SHARED}{data}\nENDSEC;\nEND-ISO-10303-21;\n"
    )


def position(number, *more, magnitude="#3", datums="#31"):
    return (
        f"#{number}=(GEOMETRIC_TOLERANCE('Hole; it''s #1','',{magnitude},#90)"
        f"GEOMETRIC_TOLERANCE_WITH_DATUM_REFERENCE(({datums})){''.join(more)}POSITION_TOLERANCE());\n"
    )


class StepCase(ScriptCase):
    script = "read_step.py"

    def frames(self, data):
        return self.read(self.write(step(data)))["frames"]

    def one(self, data):
        frames = self.frames(data)
        self.assertEqual(len(frames), 1)
        return frames[0]


class Frames(StepCase):
    def test_a_position_with_every_part(self):
        mmc = "GEOMETRIC_TOLERANCE_WITH_MODIFIERS((.MAXIMUM_MATERIAL_REQUIREMENT.,.FREE_STATE.))"
        zone = (
            "#50=TOLERANCE_ZONE_FORM('cylindrical or circular');#51=TOLERANCE_ZONE('',$,#90,.F.,(#40),#50);"
            "#52=PROJECTED_ZONE_DEFINITION(#51,(),#91,#53);#53=LENGTH_MEASURE_WITH_UNIT(LENGTH_MEASURE(12.5),#1);"
        )
        self.assertEqual(
            self.one("/* #41=FLATNESS_TOLERANCE('','',#3,#90); */" + position(40, mmc) + zone),
            {
                "feature": "",
                "characteristic": "position",
                "tolerance": 0.1,
                "unit": "mm",
                "diameter_zone": True,
                "material_condition": "MMC",
                "datums": ["A", "B"],
                "datum_modifiers": {"B": "MMC"},
                "modifiers": ["free state", "projected 12.5 mm"],
                "unsure": False,
                "why": [],
                "place": None,
                "callout": 1,
                "row": 1,
                "id": "#40",
            },
        )

    def test_plain_tolerances_in_inches(self):
        measure = (
            "#6=(LENGTH_MEASURE_WITH_UNIT()MEASURE_REPRESENTATION_ITEM()"
            "MEASURE_WITH_UNIT(LENGTH_MEASURE(5.E-3),#2)REPRESENTATION_ITEM('x'));"
        )
        flat, square = self.frames(
            measure + "#40=FLATNESS_TOLERANCE('','',#6,#90);#41=PERPENDICULARITY_TOLERANCE('','',#6,#90,(#32));"
        )
        self.assertEqual(
            [flat[k] for k in ("characteristic", "tolerance", "unit", "datums")], ["flatness", 0.005, "inch", []]
        )
        self.assertEqual((square["datums"], square["datum_modifiers"]), (["A-C"], {"C": "LMC"}))
        self.assertEqual((flat["unsure"], square["unsure"]), (False, False))

    def test_composite_rows_share_a_callout(self):
        data = (
            position(42) + position(40) + position(41) + "#60=GEOMETRIC_TOLERANCE_RELATIONSHIP('composite','',#41,#42);"
        )
        self.assertEqual(
            {row["id"]: (row["callout"], row["row"]) for row in self.frames(data)},
            {"#40": (1, 1), "#41": (2, 1), "#42": (2, 2)},
        )

    def test_a_spherical_zone(self):
        zone = "#50=TOLERANCE_ZONE_FORM('spherical');#51=TOLERANCE_ZONE('',$,#90,.F.,(#40),#50);"
        row = self.one(position(40) + zone)
        self.assertEqual((row["diameter_zone"], row["modifiers"]), (True, ["spherical"]))


class Doubt(StepCase):
    def test_what_is_not_understood_is_unsure_with_a_reason(self):
        cases = {
            "UNEQUALLY_DISPOSED": position(40, "UNEQUALLY_DISPOSED_GEOMETRIC_TOLERANCE(#3)"),
            "WITH_DEFINED_UNIT": position(40, "GEOMETRIC_TOLERANCE_WITH_DEFINED_UNIT(#3)"),
            "known characteristic": "#40=GEOMETRIC_TOLERANCE('','',#3,#90);",
            "tolerance can't be read": position(40, magnitude="#99"),
            "unit": "#7=LENGTH_MEASURE_WITH_UNIT(LENGTH_MEASURE(1.),#99);" + position(40, magnitude="#7"),
            "datum references": position(40, datums="#11"),
            "datum reference isn't": "#33=DATUM_SYSTEM('',$,#90,.F.,(#99));" + position(40, datums="#33"),
            "RECIPROCITY": position(40, "GEOMETRIC_TOLERANCE_WITH_MODIFIERS((.RECIPROCITY_REQUIREMENT.))"),
            "'odd'": position(40) + "#50=TOLERANCE_ZONE_FORM('odd');#51=TOLERANCE_ZONE('',$,#90,.F.,(#40),#50);",
        }
        for reason, data in cases.items():
            with self.subTest(reason):
                row = self.one(data)
                self.assertTrue(row["unsure"])
                self.assertIn(reason, " ".join(row["why"]))

    def test_an_unread_tolerance_is_null(self):
        for value in ("-1.", "1.E999"):
            measure = f"#7=LENGTH_MEASURE_WITH_UNIT(LENGTH_MEASURE({value}),#1);"
            self.assertIsNone(self.one(measure + position(40, magnitude="#7"))["tolerance"])

    def test_a_file_without_stored_frames_says_so(self):
        found = self.read(self.write(step("")))
        self.assertEqual((found["frames"], len(found["warnings"])), ([], 1))
        found = self.read(self.write(step("#40=ANNOTATION_OCCURRENCE('',(),#90);")))
        self.assertIn("only drawn", found["warnings"][1])


class BadFiles(StepCase):
    def test_each_cause_is_named(self):
        whole = step(position(40))
        cases = {
            "not a STEP file": "hello",
            "cut short": whole[:-25],
            "no DATA": "ISO-10303-21;HEADER;ENDSEC;END-ISO-10303-21;",
            "#40 can't be read": step("#40=FLATNESS_TOLERANCE('',"),
            "a quote": step("#40=FLATNESS_TOLERANCE('"),
            "a comment": step("/* "),
        }
        for reason, content in cases.items():
            with self.subTest(reason):
                self.assertIn(reason, self.error(self.write(content)))
        self.assertIn("No such file", self.error(self.folder / "missing.stp"))

    def test_hostile_text_neither_crashes_nor_hangs(self):
        many = 200_000
        loops = "".join(f"#6{n}=GEOMETRIC_TOLERANCE_RELATIONSHIP('composite','',#4{n},#4{1 - n});" for n in (0, 1))
        for data in (
            "#40=FLATNESS_TOLERANCE('','',#3," + "(" * many + ")" * many + ");",
            "#40=FLATNESS_TOLERANCE('','',#3," + "''''" * many + ");",
            "#40=FLATNESS_TOLERANCE('','',#" + "9" * many + ",$);",
            "#40=FLATNESS_TOLERANCE('','',#3,$);" + "/**/" * many,
            "#40=FLATNESS_TOLERANCE('','',#3,$);" + "#9=X();" * many,
            position(40) + position(41) + loops,
        ):
            with self.subTest(data[:45]):
                self.assertTrue(self.frames(data))
        self.assertIn("comment", self.error(self.write(step("/*" * many))))


class Nist(StepCase):
    def test_ftc_06(self):
        path = os.environ.get("NIST_FTC_06")
        if not path:
            message = (
                f"NIST test skipped: set NIST_FTC_06 to the path of nist_ftc_06_asme1_ap242-e2.stp, from {NIST_PAGE}"
            )
            print(f"\n{message}", file=sys.stderr)  # a plain run doesn't show why a test is skipped
            self.skipTest(message)
        found = self.read(path)
        surface, square = "profile of a surface", "perpendicularity"
        self.assertEqual(
            [(row["characteristic"], row["tolerance"], "|".join(row["datums"]), row["row"]) for row in found["frames"]],
            [
                (square, 0.012, "A", 1), (square, 0.012, "A|B", 1),
                ("position", 0.025, "C|A|B", 1), ("position", 0.02, "F", 1), ("position", 0.025, "A|B|C", 1),
                ("position", 0.025, "A|B|C", 1), ("position", 0.015, "E|A|B", 1), ("position", 0.015, "C|A|B", 1),
                ("position", 0.025, "D|B|C", 1), ("position", 0.015, "D|H", 1), ("position", 0.015, "D|G", 1),
                ("position", 0.025, "D|C|J", 1), ("position", 0.025, "D|C|K", 1),
                ("flatness", 0.01, "", 1), ("flatness", 0.01, "", 1), ("flatness", 0.01, "", 1),
                (surface, 0.05, "D|B|C", 1), (surface, 0.01, "D", 2),
                (surface, 0.05, "D|B|C", 1), (surface, 0.01, "D", 2),
                (surface, 0.02, "A|B|C", 1), (surface, 0.02, "A|B|C", 1), (surface, 0.04, "A|B|C", 1),
                (surface, 0.05, "D|B|C", 1), (surface, 0.01, "D", 2),
                (surface, 0.05, "D|B|C", 1), (surface, 0.01, "D", 2),
                (surface, 0.05, "A|B|C", 1),
            ],
        )  # fmt: skip
        self.assertEqual(len(found["frames"]), 28)
        self.assertEqual(
            [row["id"] for row in found["frames"] if row["material_condition"] == "MMC"],
            ["#111", "#112", "#113", "#114"],
        )
        self.assertEqual({(row["unit"], row["unsure"]) for row in found["frames"]}, {("inch", False)})
