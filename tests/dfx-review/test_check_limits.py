import json

from support import SUITE, ScriptCase


def size(feature="bore", value=20, tolerance=None, **more):
    return {"feature": feature, "value": value, "tolerance": tolerance, **more}


def chain(parts, overall):
    return {"name": "lengths", "parts": parts, "overall": overall}


class LimitsCase(ScriptCase):
    script = "check_limits.py"

    def check(self, *sizes, shop=None, **more):
        path = self.write(json.dumps({"units": "mm", "dimensions": sizes, **more}), "review.json")
        extra = ["--shop", self.write(json.dumps(shop), "shop.json")] if shop else []
        return self.read(path, *extra)

    def finding(self, *sizes, **more):
        found = self.check(*sizes, **more)
        self.assertEqual(len(found["findings"]), 1, found)
        return found["findings"][0]

    def not_run(self, found):
        """What wasn't checked, apart from a missing roughness, which most of these cases have and one is about."""
        return [entry for entry in found["not_run"] if entry["check"] != "roughness against process and tolerance"]

    def lengths(self, *values, overall, tolerances):
        names = [f"length {n}" for n in range(len(values))] + ["overall"]
        sizes = [size(*entry) for entry in zip(names, [*values, overall], tolerances)]
        return sizes, chain(names[:-1], "overall")


class Grades(LimitsCase):
    def test_worked_examples(self):
        for value, tolerance, grade in (
            (20, "±0.05", "IT10"),
            (20, "0/-0.013", "IT6"),
            (20, "±0.002", "tighter than IT5"),
            (20, "+/-0,05", "IT10"),
            (20, "+0.021/0", "IT7"),
            (20, "-0.02 / -0.041", "IT7"),
            (20, "19.987 to 20", "IT6"),
            (20, "20,000 to 19,987", None),
            # Published grades, whose rounding the 5% covers.
            (3, "0/-0.006", "IT6"),
            (50, "+0.025/0", "IT7"),
            (100, "+0.054/0", "IT8"),
            (500, "+0.063/0", "IT7"),
            # IT7 is 20.9 µm here before rounding. The 5% reaches down to 19.9 µm and no further.
            (20, "+0.0199/0", "IT7"),
            (20, "+0.0198/0", "IT6"),
        ):
            with self.subTest((value, tolerance)):
                found = self.check(size(value=value, tolerance=tolerance, made_by="turned"))
                self.assertEqual([entry["grade"] for entry in found["limits"]], [grade] if grade else [])

    def test_inches_are_the_same_as_millimetres(self):
        found = self.check(size(value=0.7874, tolerance="±0.002"), units="inch")["limits"][0]
        self.assertEqual((found["total_tolerance"], found["ra_limit"], found["grade"]), (0.004, 500, "IT10"))

    def test_findings_by_grade_and_process(self):
        for tolerance, made_by, severity in (
            ("±0.002", "ground", "costly"),
            ("0/-0.009", "ground", "costly"),
            ("0/-0.013", "ground", "costly"),
            ("+0.021/0", "drilled", "note"),
            ("+0.021/0", "milled", "note"),
        ):
            with self.subTest((tolerance, made_by)):
                self.assertEqual(self.finding(size(tolerance=tolerance, made_by=made_by))["severity"], severity)
        for tolerance, made_by in (("+0.021/0", "bored"), ("±0.05", "drilled")):
            with self.subTest((tolerance, made_by)):
                found = self.check(size(tolerance=tolerance, made_by=made_by))
                self.assertEqual((found["findings"], self.not_run(found)), ([], []))

    def test_what_cannot_be_checked_is_listed(self):
        for case, reason in (
            (size(tolerance="+0.021/0"), "made_by"),
            (size(tolerance="H7"), "'H7'"),
            (size(tolerance="0.02/0.01"), "can't be read"),
            (size(tolerance="±1,500"), "can't be read"),
            (size(tolerance=0.1), "can't be read"),
            (size(), "no tolerance"),
            (size(value=None, tolerance="±0.1"), "above zero"),
            (size(value=600, tolerance="±0.1"), "500 mm"),
        ):
            with self.subTest(case):
                found = self.check(case)
                self.assertEqual((found["findings"], len(self.not_run(found))), ([], 1))
                self.assertIn(reason, self.not_run(found)[0]["reason"])

    def test_codes_stay_unchecked_and_nobody_is_asked_to_write_them_out(self):
        found = self.check(size("bore", tolerance="H7"), size("a"), size("b"), general_tolerance="ISO 2768-m")
        self.assertEqual((found["limits"], found["findings"]), ([], []))
        self.assertEqual([entry["check"] for entry in self.not_run(found)], ["tolerance of bore", "general tolerance"])
        for entry in self.not_run(found):
            self.assertIn("is a code", entry["reason"])
            self.assertNotIn("Write it like", entry["reason"])
        self.assertIn("a, b", self.not_run(found)[1]["reason"])

    def test_sizes_without_any_tolerance_share_one_entry(self):
        self.assertEqual(
            [entry["check"] for entry in self.not_run(self.check(size("a"), size("b")))], ["tolerance of a, b"]
        )

    def test_basic_sizes_reference_sizes_angles_and_threads_have_no_grade(self):
        sizes = [size("a", basic=True), size("b", reference=True), size("c", angle=True, tolerance="±0.5")]
        threads = [size("thread", 8, "6H", thread=True), size("pitch", 1.25, thread=True)]
        found = self.check(*sizes, *threads, general_tolerance="±0.001")
        self.assertEqual((found["limits"], found["findings"], self.not_run(found)), ([], [], []))

    def test_the_general_tolerance_fills_in(self):
        self.assertEqual(self.check(size(), general_tolerance="±0.05")["limits"][0]["grade"], "IT10")
        self.assertIn("general tolerance", self.check(general_tolerance="ISO 2768-m")["not_run"][0]["check"])

    def test_a_finding_has_the_fields_of_the_schema(self):
        place = [1, 2.5, 3, 4]
        found = self.finding(size(tolerance="±0.002", unsure=True, place=place))
        self.assertEqual(list(found), ["title", "severity", "rule", "where", "why", "fix", "sure", "place"])
        self.assertEqual((found["where"], found["sure"], found["place"]), ("bore", False, place))

    def test_identical_features_share_a_finding(self):
        first, second = size("left journal", tolerance="0/-0.013", place=[1, 2, 3, 4]), size("right journal", tolerance="0/-0.013", place=[5, 6, 7, 8], unsure=True)  # fmt: skip
        [rough, tight] = self.check(first, second, size("bore", 30, "±0.2"), general_ra=3.2)["findings"]
        for finding in (rough, tight):
            self.assertEqual((finding["where"], finding["place"]), ("left journal, right journal", [[1, 2, 3, 4], [5, 6, 7, 8]]))  # fmt: skip
            self.assertFalse(finding["sure"])
        for other in (size("end", 21, "0/-0.013"), size("end", tolerance="0/-0.012")):
            self.assertEqual(len(self.check(first, other)["findings"]), 2)
        fine = [size(name, tolerance="±0.05", ra=0.2) for name in ("a", "b")]
        self.assertEqual(self.finding(*fine)["where"], "a, b")

    def test_the_fix_for_a_tight_shaft_is_not_a_reamer(self):
        self.assertNotIn("ream", self.finding(size(tolerance="0/-0.013", made_by="turned"))["why"])
        self.assertIn("grinding or reaming", self.finding(size(tolerance="0/-0.013", made_by="bored"))["why"])


class Roughness(LimitsCase):
    def test_a_drawing_without_any_roughness_is_listed(self):
        for sizes, listed in (([size()], 1), ([size(ra=3.2), size("slot")], 0), ([size(basic=True)], 0)):
            checks = [entry["check"] for entry in self.check(*sizes, general_tolerance="±0.05")["not_run"]]
            self.assertEqual(checks, ["roughness against process and tolerance"] * listed)

    def test_rules_are_named_in_words(self):
        sizes, line = self.lengths(30, 52, overall=80, tolerances=["0/-0.009", "±0.1", "±0.1"])
        found = self.check(*sizes, sizes[1], chains=[line], general_ra=0.2)["findings"]
        self.assertEqual(len({finding["rule"] for finding in found}), 3)
        for finding in found:
            self.assertRegex(
                finding["rule"], r"^[A-Z][a-z ]+ \(Machinery's Handbook, 29th edition, pp?\. [0-9, and-]+\)$"
            )

    def test_above_one_eighth_of_the_tolerance(self):
        found = self.check(size(tolerance="0/-0.013", ra=3.2))["findings"]
        rough = [finding for finding in found if finding["title"].startswith("Surface too rough")]
        self.assertEqual(len(rough), 1)
        self.assertEqual(rough[0]["severity"], "minor")
        self.assertIn("1.625 µm", rough[0]["why"])
        self.assertIn("0.013 mm", rough[0]["why"])

    def test_the_fix_names_a_usual_roughness(self):
        for units, value, tolerance, ra, usual in (
            ("mm", 20, "+0.021/0", 3.2, "Ra 1.6 µm"),  # one eighth is 2.625 µm
            ("mm", 20, "±0.0128", 6.3, "Ra 3.2 µm"),  # exactly 3.2 µm
            ("inch", 0.8, "±0.0005", 250, "Ra 125 µin"),
            ("inch", 0.8, "±0.0004", 250, "Ra 63 µin"),
        ):
            with self.subTest((units, tolerance)):
                found = self.check(size(value=value, tolerance=tolerance, ra=ra, made_by="bored"), units=units)
                fixes = [entry["fix"] for entry in found["findings"] if entry["title"].startswith("Surface too rough")]
                self.assertEqual(fixes, [f"Ask for {usual} or smoother here, or widen the tolerance."])
        found = self.check(size(tolerance="±0.00005", ra=0.05))["findings"]
        self.assertIn("Widen the tolerance.", [entry["fix"] for entry in found])

    def test_exactly_one_eighth_is_fine(self):
        self.assertEqual(self.check(size(value=3, tolerance="±0.0064", ra=1.6, made_by="bored"))["findings"], [])
        self.assertEqual(self.finding(size(tolerance="±0.05"), general_ra=12.6)["title"][:17], "Surface too rough")

    def test_inches_use_microinches(self):
        self.assertIn("125 µin", self.finding(size(tolerance="±0.0005", ra=250), units="inch")["why"])

    def test_findings_by_roughness_and_process(self):
        for ra, made_by, severity in (
            (0.05, "ground", "costly"),
            (0.2, "ground", "costly"),
            (0.4, "milled", "note"),
            (0.8, "drilled", "note"),
        ):
            with self.subTest((ra, made_by)):
                self.assertEqual(self.finding(size(tolerance="±0.05", ra=ra, made_by=made_by))["severity"], severity)
        for ra, made_by in ((0.4, "turned"), (0.8, "milled"), (1.6, "drilled")):
            with self.subTest((ra, made_by)):
                self.assertEqual(self.check(size(tolerance="±0.05", ra=ra, made_by=made_by))["findings"], [])

    def test_a_fine_finish_in_microinches(self):
        found = self.finding(size(tolerance="±0.002", ra=8), units="inch")  # 8 µin is 0.2 µm
        self.assertEqual(found["severity"], "costly")
        self.assertIn("Ra 8 µin", found["why"])

    def test_the_general_finish_is_judged_for_each_feature_without_its_own(self):
        found = self.check(
            size("hole", tolerance="±0.05", made_by="drilled", place=[1, 2, 3, 4]),
            size("bore", tolerance="±0.05", made_by="bored"),
            size("slot", tolerance="±0.05"),
            size("face", tolerance="±0.05", made_by="drilled", ra=3.2),
            size("spacing", basic=True, made_by="drilled"),
            size("second hole", tolerance="±0.05", made_by="drilled"),
            general_ra=0.8,
        )
        self.assertEqual(
            [(entry["where"], entry["severity"]) for entry in found["findings"]], [("hole, second hole", "note")]
        )
        self.assertEqual([entry["check"] for entry in self.not_run(found)], ["surface finish of slot"])

    def test_one_finding_for_several_features_gives_each_place(self):
        note, first, second = [9, 9, 9, 9], [1, 2, 3, 4], [5, 6, 7, 8]
        sizes = [size("hole", tolerance="±0.05", place=first), size("bore", tolerance="±0.05", place=second)]
        self.assertEqual(self.finding(*sizes, general_ra=0.2)["place"], [first, second])
        self.assertEqual(self.finding(*sizes, general_ra=0.2, general_ra_place=note)["place"], note)
        self.assertEqual(self.finding(sizes[0], general_ra=0.2)["place"], first)
        self.assertEqual(self.finding(*sizes, general_ra=0.2, general_ra_place="title block")["place"], [first, second])
        sizes[1]["place"] = first
        self.assertEqual(self.finding(*sizes, general_ra=0.2)["place"], first)

    def test_what_cannot_be_checked_is_listed(self):
        self.assertIn("made_by", self.check(general_ra=0.8)["not_run"][0]["reason"])
        self.assertIn("'N7'", self.check(general_ra="N7")["not_run"][0]["reason"])


class Chains(LimitsCase):
    def test_sizes_that_do_not_add_up(self):
        sizes, line = self.lengths(30, 52, 30, overall=110, tolerances=["±0.1", "±0.1", None, "±0.2"])
        sizes[2]["reference"] = True
        places = [[n, 1, n + 1, 2, 3] for n in range(4)]  # on sheet 3
        for entry, place in zip(sizes, places):
            entry["place"] = place
        found = self.finding(*sizes, chains=[line])
        self.assertEqual(found["place"], places)
        self.assertEqual((found["severity"], found["title"]), ("serious", "Sizes don't add up"))
        self.assertIn("30 + 52 + 30 = 112", found["why"])

    def test_every_size_toleranced_is_a_closed_chain(self):
        for own in ("±0.1", None):  # None falls back to the general tolerance
            sizes, line = self.lengths(30, 50, 30, overall=110, tolerances=["±0.1", "±0.1", own, "±0.2"])
            found = self.finding(*sizes, chains=[line], general_tolerance="±0.2")
            self.assertEqual((found["severity"], found["title"]), ("minor", "Closed dimension chain"))

    def test_one_reference_size_opens_the_chain(self):
        sizes, line = self.lengths(30, 50, 30, overall=110, tolerances=["±0.1", "±0.1", None, "±0.2"])
        sizes[2]["reference"] = True
        found = self.check(*sizes, chains=[line])
        self.assertEqual((found["findings"], self.not_run(found)), ([], []))

    def test_decimals_add_up_exactly(self):
        sizes, line = self.lengths(0.1, 0.2, overall=0.3, tolerances=["±0.05"] * 3)
        self.assertEqual(self.finding(*sizes, chains=[line])["severity"], "minor")

    def test_the_invented_shafts(self):
        names = ["left journal length", "body length", "right journal length"]
        for part, expected in (("02", []), ("06", ["serious"]), ("08", ["minor"])):
            with self.subTest(part):
                data = json.loads((SUITE / f"answer-keys/part-{part}.json").read_text(encoding="utf-8"))
                found = self.check(*data["dimensions"], chains=[chain(names, "overall length")])["findings"]
                self.assertEqual(
                    [finding["severity"] for finding in found if finding["rule"].startswith("Sizes that repeat")],
                    expected,
                )

    def test_what_cannot_be_checked_is_listed(self):
        sizes, line = self.lengths(30, 50, overall=80, tolerances=["±0.1", None, "±0.1"])
        for listed, checked, reason in (
            (sizes, line, "not every size"),
            (sizes, chain(["length 0", "gap"], "overall"), "no dimensions are called 'gap'"),
            (sizes + [size("length 0", 31)], line, "2 dimensions are called 'length 0'"),
            (sizes, chain(["length 0"], "overall"), "at least two"),
            (sizes, chain(["length 0", "length 1"], None), "'None'"),
        ):
            with self.subTest(reason):
                skipped = [
                    entry for entry in self.check(*listed, chains=[checked])["not_run"] if "chain" in entry["check"]
                ]
                self.assertIn(reason, skipped[0]["reason"])


class GivenTwice(LimitsCase):
    def test_the_same_size_twice(self):
        first, second = size("width", 60, "±0.2", place=[1, 2, 3, 4]), size("width", 60, "±0.2", unsure=True)
        found = self.finding(first, second)
        self.assertEqual((found["severity"], found["title"], found["where"]), ("minor", "Size given twice", "width"))
        self.assertEqual((found["sure"], found["place"]), (False, [1, 2, 3, 4]))
        self.assertIn("60 is given 2 times", found["why"])

    def test_a_reference_or_another_name_is_not_twice(self):
        width = size("width", 60, "±0.2")
        for other in (size("width", 60, reference=True), size("depth", 60, "±0.2"), size("", 60, "±0.2")):
            with self.subTest(other):
                self.assertEqual(self.check(width, other)["findings"], [])
        self.assertEqual(self.check(size("", 60, "±0.2"), size("", 60, "±0.2"))["findings"], [])

    def test_two_values_under_one_name_are_asked_about(self):
        found = self.check(size("width", 60, "±0.2"), size("width", 58, "±0.2"))
        self.assertEqual(found["findings"], [])
        self.assertEqual([entry["check"] for entry in self.not_run(found)], ["size given twice: width"])
        self.assertIn("58 and 60", self.not_run(found)[0]["reason"])

    def test_two_tolerances_for_one_size_contradict(self):
        for first, second in (("±0.2", "±0.05"), ("+0.1/0", "0/-0.1"), ("±0.1", "59.8 to 60.2")):
            with self.subTest((first, second)):
                found = self.check(size("width", 60, first), size("width", 60, second), size("width", 60))["findings"]
                self.assertEqual([entry["severity"] for entry in found], ["serious"])
                self.assertIn(f"{first!r}, {second!r}", found[0]["why"])
        for first, second in (("±0.2", "+/-0.20"), ("±0.2", "59.8 to 60.2"), ("±0.2", None), ("H7", "H 7")):
            with self.subTest((first, second)):
                self.assertEqual(self.finding(size("width", 60, first), size("width", 60, second))["severity"], "minor")

    def test_a_code_next_to_another_tolerance_is_a_question(self):
        for first, second in (("H7", "+0.03/0"), ("H7", "H8"), ("H7/g6", "±0.2")):
            with self.subTest((first, second)):
                found = self.check(size("width", 60, first), size("width", 60, second, made_by="bored"))
                self.assertEqual(found["findings"], [])
                asked = [
                    entry["reason"] for entry in self.not_run(found) if entry["check"] == "size given twice: width"
                ]
                self.assertEqual(len(asked), 1)
                self.assertIn(f"{first!r}, {second!r}", asked[0])
        found = self.check(*[size("width", 60, tolerance) for tolerance in ("H7", "±0.2", "±0.3")])["findings"]
        self.assertEqual([entry["severity"] for entry in found], ["serious"])

    def test_a_chain_still_adds_up_with_a_size_given_twice(self):
        sizes, line = self.lengths(30, 52, overall=80, tolerances=["±0.1"] * 3)
        found = self.check(*sizes, sizes[0], chains=[line])["findings"]
        self.assertEqual([finding["severity"] for finding in found], ["minor", "serious"])


class ShopLimits(LimitsCase):
    SHOP = {
        "shop": "Example Shop", "units": "mm", "routine_tolerance": "±0.01", "tightest_tolerance": "±0.003",
        "routine_ra": 0.8, "finest_ra": 0.2,
    }  # fmt: skip

    def test_a_shop_limit_wins_over_the_generic_one(self):
        fine = size(tolerance="±0.01")  # IT7: generic needs the process
        self.assertEqual(self.check(fine, shop=self.SHOP)["findings"], [])
        coarse_shop = {"shop": "Example Shop", "units": "mm", "routine_tolerance": "±0.1"}
        self.assertEqual(self.check(size(tolerance="±0.05"))["findings"], [])
        found = self.finding(size(tolerance="±0.05"), shop=coarse_shop)
        self.assertEqual(found["severity"], "costly")
        self.assertIn("Example Shop", found["why"])

    def test_what_the_shop_does_routinely_is_only_a_note(self):
        shop = {**self.SHOP, "routine_tolerance": "±0.005"}
        self.assertEqual(self.finding(size(tolerance="0/-0.013"))["severity"], "costly")
        found = self.finding(size(tolerance="0/-0.013"), shop=shop)
        self.assertEqual(found["severity"], "note")
        self.assertIn("Other shops may charge more", found["why"])

    def test_beyond_the_shop(self):
        self.assertEqual(self.finding(size(tolerance="±0.005"), shop=self.SHOP)["severity"], "costly")
        self.assertEqual(self.finding(size(tolerance="±0.002"), shop=self.SHOP)["severity"], "serious")
        only_best = {"units": "mm", "tightest_tolerance": "±0.02"}
        self.assertEqual(self.finding(size(tolerance="±0.015"), shop=only_best)["severity"], "serious")

    def test_roughness(self):
        for ra, severity in ((0.1, "serious"), (0.4, "costly")):
            self.assertEqual(self.finding(size(tolerance="±0.05", ra=ra), shop=self.SHOP)["severity"], severity)
        self.assertEqual(self.check(size(tolerance="±0.05", ra=0.8), shop=self.SHOP)["findings"], [])

    def test_an_inch_shop_on_drawings_in_either_unit(self):
        shop = {"units": "inch", "routine_tolerance": "±0.002", "routine_ra": 32, "finest_ra": 16}
        for units, tolerance, ra, severities in (
            ("mm", "±0.051", 0.82, []),
            ("mm", "±0.05", 0.8, ["costly", "costly"]),
            ("mm", "±0.051", 0.4, ["serious"]),
            ("inch", "±0.002", 32, []),
            ("inch", "±0.0019", 15, ["serious", "costly"]),
        ):
            with self.subTest((units, tolerance, ra)):
                value = 20 if units == "mm" else 0.8
                found = self.check(size(value=value, tolerance=tolerance, ra=ra), units=units, shop=shop)
                self.assertEqual([finding["severity"] for finding in found["findings"]], severities)

    def test_a_limit_beyond_500_mm_still_counts(self):
        found = self.check(size(value=600, tolerance="±0.005"), shop=self.SHOP)
        self.assertEqual([finding["severity"] for finding in found["findings"]], ["costly"])

    def test_a_skipped_answer_uses_the_generic_limit(self):
        found = self.check(size(tolerance="0/-0.013"), shop={"shop": "Example Shop", "smallest_drill": 1})
        self.assertEqual((found["shop"], found["findings"][0]["severity"]), ("Example Shop", "costly"))
        self.assertNotIn("Example Shop", found["findings"][0]["why"])

    def test_limits_that_cannot_be_used(self):
        review = self.write('{"units": "mm"}', "review.json")
        for shop, reason in (
            ({"units": "mm", "routine_tolerance": 0.05}, "routine_tolerance"),
            ({"routine_tolerance": "±0.05"}, "units"),
            ({"units": "mm", "routine_ra": 0.4, "finest_ra": 0.8}, "looser"),
        ):
            with self.subTest(reason):
                self.assertIn(reason, self.error(review, "--shop", self.write(json.dumps(shop), "shop.json")))


class BadInput(LimitsCase):
    def test_each_cause_is_named(self):
        for reason, content in {
            "not valid JSON": "{",
            "NaN": '{"units": "mm", "general_ra": NaN}',
            "JSON object": "[]",
            "units": '{"dimensions": []}',
            "list of objects": '{"units": "mm", "dimensions": [1]}',
            "nested": "[" * 200_000,
            "'1e99999999999999999999' is too large": '{"units": "mm", "general_ra": 1e99999999999999999999}',
        }.items():
            with self.subTest(reason):
                self.assertIn(reason, self.error(self.write(content)))

    def test_a_place_that_is_not_one_is_left_out(self):
        for place in ("here", [1, 2], [1, 2, 3, "4"], {"x": 1}, [1, 2, 3, 10**400]):
            with self.subTest(str(place)[:40]):
                self.assertIsNone(self.finding(size(tolerance="±0.002", place=place))["place"])

    def test_long_names_are_cut(self):
        found = self.finding(size("a" * 5000, tolerance="±0.002"))
        self.assertLess(len(json.dumps(found)), 1000)

    def test_too_much_input_is_refused(self):
        self.assertIn("larger than 10 MB", self.error(self.write(" " * 11_000_000)))
        self.assertIn(
            "more dimensions", self.error(self.write(json.dumps({"units": "mm", "dimensions": [{}] * 10_001})))
        )

    def test_strange_values_are_skipped_not_calculated(self):
        for value in (1e300, -5, 0, True, "20", [], 1e-300):
            with self.subTest(value):
                found = self.check(size(value=value, tolerance="±0.1", ra=value))
                self.assertEqual((found["limits"], found["findings"]), ([], []))
