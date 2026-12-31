"""Public-source regressions from the ten-year operational validation."""
import hashlib
import json
from collections import Counter
from pathlib import Path
import unittest

from parser.amendments import parse_session
from parser.extract import html_document, pdf_document, reading_regions
from parser.review import classify


ROOT = Path(__file__).resolve().parents[1]


class HistoricalConditionsTests(unittest.TestCase):
    def fixture(self, year, chapter, expected_hash):
        name = f"{year}orlaw{chapter:04d}.pdf"
        data = (ROOT / "fixtures" / name).read_bytes()
        self.assertEqual(hashlib.sha256(data).hexdigest(), expected_hash)
        return parse_session(pdf_document(data), "fixture", year, expected_chapter=chapter)

    def check_tokens(self, action):
        body = action["raw_diff_text"]
        for token in action["tokens"]:
            self.assertEqual(body[token["start"]:token["end"]], token["text"])

    def test_codified_interstate_compact_remains_one_replacement(self):
        result = self.fixture(2019, 43, "d57db9f3cccecc8d14a2d49e654c4a92aab103f88ad7a1ac9437bc385a7f1428")
        self.assertEqual(result["bill_number"], "HB 2092")
        self.assertEqual(result["clause_count"], 28)
        targets = ("182.454 182.460 182.462 445.010 676.150 676.160 676.177 "
                   "676.410 676.440 676.802 676.850 676.860 688.010 688.015 "
                   "688.040 688.050 688.055 688.080 688.090 688.100 688.110 "
                   "688.140 688.145 688.160 688.201 688.230 688.240").split()
        self.assertEqual([(a["session_law_section"], a["action_type"], a["affected_ors_section"])
                          for a in result["actions"]], [(str(i), "AMEND", target) for i,target in enumerate(targets,1)])
        compact = result["actions"][-1]
        for n in range(1, 13):
            self.assertIn(f"SECTION {n}.", compact["raw_diff_text"])
        self.assertNotIn("SECTION 28.", compact["raw_diff_text"])
        self.assertIn("all severable matters", compact["raw_diff_text"])
        self.check_tokens(compact)

    def test_compact_requires_matching_label_and_both_printed_rules(self):
        title = ("<p>OREGON LAWS 2023 Chap. 12</p><p>HB 2001</p>"
                 "<p>SECTION 1. ORS 161.005 is amended to read:</p>"
                 "<p>161.005. The provisions of the Example Compact are as follows:</p>"
                 "<p>____________________</p><p>EXAMPLE COMPACT</p>"
                 "<p>SECTION 1. PURPOSE</p><p>Purpose text.</p>"
                 "<p>SECTION 2. DEFINITIONS</p><p>Definition text.</p>")
        closing_rule = "<p>____________________</p>"
        tail = "<p>SECTION 2. This Act becomes operative on passage.</p>"
        result = parse_session(html_document(title + closing_rule + tail), "fixture", 2023)
        self.assertEqual(result["clause_count"], 2)
        self.assertEqual([a["affected_ors_section"] for a in result["actions"]], ["161.005"])
        for malformed in (title + tail,
                          title.replace("161.005. The provisions", "161.006. The provisions") + closing_rule + tail,
                          title.replace("EXAMPLE COMPACT", "OTHER COMPACT") + closing_rule + tail):
            with self.assertRaisesRegex(ValueError, "duplicate operative SECTION"):
                parse_session(html_document(malformed), "fixture", 2023)

    def test_compound_positive_negative_bill_conditions(self):
        result = self.fixture(2017, 297, "585237db8d380e1fb3344f48cfa2b8c59f08763244b727499f70ebcb2b64eac2")
        self.assertEqual(len(result["actions"]), 51)
        actions = {a["session_law_section"]: a for a in result["actions"]}
        for clause, target in [("40a", "657.730"), ("41a", "657.734")]:
            a = actions[clause]
            self.assertEqual((a["action_type"], a["affected_ors_section"]), ("AMEND", target))
            self.assertEqual(" ".join(a["condition_text"].split()),
                             "If Senate Bill 41 becomes law and House Bill 2312 does not become law")
            self.assertIn("is repealed", a["operative_text"])
            self.assertTrue(a["raw_diff_text"].lstrip().startswith(target + "."))
            self.check_tokens(a)
        self.assertFalse(any(classify(d)["disposition"] == "review_required" for d in result["diagnostics"]))

    def test_three_alternative_versions_of_same_ors_retained(self):
        result = self.fixture(2019, 507, "aacb611de75a91b8ef2b4d89461fb004b26248e6a248431d60ec014d9e457399")
        self.assertEqual(len(result["actions"]), 16)
        actions = {a["session_law_section"]: a for a in result["actions"]}
        expected = {
            "14a": "If House Bill 2076 becomes law and House Bill 2080 does not become law",
            "14b": "If House Bill 2080 becomes law and House Bill 2076 does not become law",
            "14c": "If both House Bill 2076 and House Bill 2080 become law",
        }
        for clause, condition in expected.items():
            a = actions[clause]
            self.assertEqual((a["action_type"], a["affected_ors_section"]), ("AMEND", "830.575"))
            self.assertEqual(" ".join(a["condition_text"].split()), condition)
            self.assertTrue(a["raw_diff_text"].lstrip().startswith("830.575."))
            self.check_tokens(a)
        self.assertEqual(len({actions[c]["id"] for c in expected}), 3)

    def test_conditional_repeal_trigger_retains_printed_date(self):
        result = self.fixture(2019, 421, "a34d1eb5ee544e988ecd4af72cf05d0ecd5cb859498e3cc08f255d0bcd5ecb4e")
        self.assertEqual(len(result["actions"]), 2)
        action = next(a for a in result["actions"] if a["session_law_section"] == "4")
        self.assertEqual(action["affected_ors_section"], "187.110")
        self.assertEqual(" ".join(action["condition_text"].split()),
                         "If section 2 of this 2019 Act is repealed by section 3 of this 2019 Act, on December 1, 2029")
        self.check_tokens(action)
        # The separate preceding repeal of an act provision is still evidence.
        self.assertTrue(any(d["clause"] == "3" for d in result["diagnostics"]))

    def test_voter_enacted_2021_measures_with_an_act_masthead(self):
        for chapter, ballot, clauses, expected, digest in (
            (1, 109, 134, ["475.005", "316.680", "317.363"],
             "c33c65a8447d552f2d4ffec4b2b26df150f0ba60b3f0ca45ac7440672db11172"),
            (2, 110, 26, ["475B.759", "475.752", "475.824", "475.834", "475.854", "475.874",
                          "475.884", "475.894", "153.012", "153.018", "423.478", "670.280"],
             "fac840c4c8fd3d62b67d734d58f8248401b00e071d10d6d45911880840b92297"),
        ):
            with self.subTest(chapter=chapter):
                result = self.fixture(2021, chapter, digest)
                self.assertEqual(result["bill_number"], f"Ballot Measure {ballot}")
                self.assertEqual(result["clause_count"], clauses)
                self.assertEqual([(a["action_type"], a["affected_ors_section"]) for a in result["actions"]],
                                 [("AMEND", target) for target in expected])
                self.assertTrue(any(d["reason"] == "voter-enacted initiative scope requires review"
                                    for d in result["diagnostics"]))
                self.assertTrue(all("Ballot Measure No." not in a["raw_diff_text"] for a in result["actions"]))

    def test_initiative_preamble_and_publication_qualification(self):
        result = self.fixture(2023, 1, "39b3be0f14dd587a8ae885cd60b5cd34a5a106390548b448503abe3051222e5d")
        self.assertEqual(result["bill_number"], "Ballot Measure 114")
        self.assertEqual(result["clause_count"], 13)
        self.assertEqual([(a["session_law_section"], a["action_type"], a["affected_ors_section"]) for a in result["actions"]],
                         [(n, "ADD", None) for n in ("2", "3", "4", "5", "10", "11")]
                         + [(n, "AMEND", target) for n,target in zip(("6", "7", "8", "9"),
                             ("166.412", "166.435", "166.436", "166.438"))])
        review = next(d for d in result["diagnostics"] if d["reason"] == "voter-enacted initiative scope requires review")
        self.assertIn("judgment", review["publication_note"])
        self.assertIn("Ballot Measure No. 114", review["publication_note"])
        self.assertEqual(classify(review)["disposition"], "review_required")

    def test_deletion_note_before_printed_unit_caption(self):
        result = self.fixture(2021, 681, "bf35a401bc46e0e62e7da5cb672689a093414d252c3f64cf486c3fd0171c1dda")
        self.assertEqual(result["bill_number"], "SB 582")
        self.assertEqual(result["clause_count"], 69)
        self.assertEqual(len(result["actions"]), 59)
        self.assertEqual([d["deleted_section"] for d in result["diagnostics"]
                          if d["reason"] == "documented deleted act section"], ["16"])
        adds = {a["session_law_section"] for a in result["actions"] if a["action_type"] == "ADD"}
        self.assertTrue(((set(str(n) for n in range(1,44)) - {"16"}) | {"19a", "26a"}) <= adds)
        self.assertNotIn("16", adds)

    def test_independent_table_detected_previously_missed_clean_amendment(self):
        # 2021 ch. 108 was marked parsed with six actions before the
        # full-width table-boundary fix. The published 2021 A/R table,
        # page 13, lists all seven direct references, including section 2.
        result = self.fixture(2021, 108, "f2dffef4c74013aa6ffc9c25c915882d4f4416a45e8af1b6d3c6dcc16fcf63cb")
        self.assertEqual(result["bill_number"], "HB 2062")
        self.assertEqual(result["clause_count"], 9)
        self.assertEqual([(a["session_law_section"], a["action_type"], a["affected_ors_section"])
                          for a in result["actions"]],
                         [("1", "AMEND", "469.229"), ("2", "AMEND", "469.233"),
                          ("3", "AMEND", "469.238"), ("4", "AMEND", "469.239"),
                          ("5", "AMEND", "469.255"), ("6", "AMEND", "469.261"),
                          ("7", "REPEAL", "469.235")])
        self.assertEqual(result["diagnostics"], [])

    def test_full_width_heading_with_space_at_gutter_between_rules(self):
        def glyphs(text, x, y, width=4):
            return [dict(text=c, x0=x+i*width, x1=x+(i+1)*width, top=y, bottom=y+8)
                    for i,c in enumerate(text)]
        # Full-width heading has one space at the midpoint (50); the
        # adjacent two-column band has a large gutter, not a word space.
        # Explicitly place a space across the centre between letters.
        heading = glyphs("SECTION 64. is amended", 4, 20)
        # At x=48..52 the space between SECTION 64. and is crosses mid.
        self.assertEqual(heading[11]["text"], " ")
        chars = (heading + glyphs("left1", 0, 45) + glyphs("right1", 65, 45)
                 + glyphs("left2", 0, 55) + glyphs("right2", 65, 55))
        regions = reading_regions(chars, 50, rule_positions=[35])
        self.assertEqual(["".join(c["text"] for c in r) for r in regions],
                         ["SECTION 64. is amended", "left1left2", "right1right2"])

    def test_printed_full_width_heading_between_mileage_tables(self):
        # Page 42 of the official 2017 chapter 750 PDF, SHA-256
        # 82b90a154b0d4671fde6ea32c7e14a7efdf84f381c50fcce46f7f4a303ad10e9.
        # Extracted as a single page with pypdf to keep the fixture small;
        # the actual layout, characters and graphical rules are retained.
        data = (ROOT / "tests" / "fixtures" / "2017orlaw0750-page42.pdf").read_bytes()
        self.assertEqual(hashlib.sha256(data).hexdigest(),
                         "faadeea43f38cc86f4c87546a28e466c9d7584e5fef00aef97aff35f623c799d")
        text = pdf_document(data).text
        self.assertIn("SECTION 64. ORS 825.476, as amended by section 63 of this 2017 Act, is amended to read:", text)
        self.assertIn("825.476. [(1) For the period beginning on January 1, 2018, and ending on December 31, 2019:]", text)

    def test_full_width_drawn_fee_schedule_rules_preserve_column_order(self):
        result = self.fixture(2025, 564, "3d792e6d0e561630f9b482c69fc09a3cbd941ea345f2f1a07dce5a42a084813e")
        self.assertEqual(result["bill_number"], "HB 2342")
        self.assertEqual(result["clause_count"], 102)
        self.assertEqual(len(result["actions"]), 48)
        reference = json.loads((ROOT / "tests" / "fixtures" / "2025-ch564-ar-references.json").read_text())
        key = lambda a: (a["session_law_section"], a["action_type"], a["affected_ors_section"])
        self.assertEqual(Counter(map(key, reference["references"])),
                         Counter(map(key, result["actions"])))
        actions = [a for a in result["actions"] if a["affected_ors_section"] == "497.061"]
        self.assertEqual([a["session_law_section"] for a in actions], ["1", "6", "8"])
        for a in actions:
            self.assertIn("STURGEON PROPAGATION PERMIT", a["raw_diff_text"])
            self.assertNotIn("SECTION 3a.", a["raw_diff_text"])
            self.check_tokens(a)
        diagnostic = next(d for d in result["diagnostics"] if d["clause"] == "3a")
        self.assertTrue(" ".join(diagnostic["text"].split()).startswith(
            "If House Bill 2343 becomes law, section 3 of this 2025 Act"))
        for d in result["diagnostics"]:
            if d["clause"] in {"2", "7", "9"}:
                self.assertNotIn("SECTION", d["text"])

    def test_deletion_note_without_amendment_qualifier(self):
        result = self.fixture(2025, 268, "ad2bab8caefe686b66a55238e80ea60d5d0c9a3337b3f321caa3bbb535a2ee30")
        self.assertEqual(result["bill_number"], "HB 2460")
        self.assertEqual(result["clause_count"], 77)
        self.assertEqual(len(result["actions"]), 75)
        self.assertEqual({a["session_law_section"] for a in result["actions"]
                          if a["action_type"] == "ADD"},
                         set("30c 37 37a 37b 38 39 39a 40 40a 41 41a 42 42a 43 43a 44 44a 45 46 47 49 50 51".split()))
        note = next(d for d in result["diagnostics"] if d["reason"] == "documented deleted act section")
        self.assertEqual(note["deleted_section"], "48")
        self.assertEqual(note["clause"], "36")
        self.assertEqual(next(a["affected_ors_section"] for a in result["actions"]
                              if a["session_law_section"] == "54"), "221.343")
        for a in result["actions"]:
            self.check_tokens(a)

    def test_missing_section_requires_bounded_explicit_deletion_note(self):
        prefix = ("<p>OREGON LAWS 2025 Chap. 12</p><p>HB 2001</p>"
                  "<p>SECTION 1. Sections 2 to 4 of this 2025 Act are added to and made a part of ORS chapter 221.</p>"
                  "<p>SECTION 2. Text.</p>")
        tail = "<p>SECTION 4. Text.</p>"
        for note in ("", "NOTE: Section 3 was deleted.",
                     "NOTE: Section 5 was deleted. Subsequent sections were not renumbered."):
            with self.subTest(note=note):
                with self.assertRaisesRegex(ValueError, "missing"):
                    parse_session(html_document(prefix + "<p>" + note + "</p>" + tail), "fixture", 2025)
        result = parse_session(html_document(prefix + "<p>NOTE: Section 3 was deleted. Subsequent sections were not renumbered.</p>" + tail),
                               "fixture", 2025)
        self.assertEqual([a["session_law_section"] for a in result["actions"]], ["2", "4"])

    def test_act_repeal_before_direct_ors_instruction(self):
        for instruction, targets, action in (
            ("Section 6, chapter 36, Oregon Laws 2018, and ORS 127.534 are repealed.",
             ["127.534"], "REPEAL"),
            ("Section 5 of this 2021 Act (amending ORS 458.650) is repealed and "
             "ORS 458.650, as amended by section 7, chapter 18, Oregon Laws 2021, is amended to read: 458.650. Text.",
             ["458.650"], "AMEND"),
            ("Section 2, chapter 89, Oregon Laws 2021 (Enrolled House Bill 2059) (amending ORS 329A.500), "
             "is repealed and ORS 329A.500, as amended by section 8 of this 2021 Act, is amended to read: 329A.500. Text.",
             ["329A.500"], "AMEND"),
            ("Repeal. ORS 167.785 and 431A.180 are repealed.", ["167.785", "431A.180"], "REPEAL"),
        ):
            with self.subTest(instruction=instruction):
                result = parse_session(html_document("<p>OREGON LAWS 2021 Chap. 12</p><p>HB 2001</p>"
                                                     + "<p>SECTION 1. " + instruction + "</p>"),
                                       "fixture", 2021)
                self.assertEqual([(a["action_type"], a["affected_ors_section"]) for a in result["actions"]],
                                 [(action, target) for target in targets])
                for a in result["actions"]:
                    self.assertIn(instruction, " ".join(a["operative_text"].split()))

    def test_plural_cross_bill_conditions_preserve_qualification_not_targets(self):
        for chapter in ("489", "[In committee upon adjourn-ment]"):
            condition = ("Notwithstanding sections 71 (amending ORS 419C.449), "
                         "75 (amending 419C.459) and 99 (amending ORS 419C.590), chapter "
                         + chapter + ", Oregon Laws 2021 (Enrolled Senate Bill 436), if Senate Bill 436 becomes law")
            result = parse_session(html_document("<p>OREGON LAWS 2021 Chap. 12</p><p>HB 2001</p>"
                                                + "<p>SECTION 1. " + condition + ", ORS 419C.449 and 419C.459 "
                                                "are repealed by section 2 of this 2021 Act.</p>"), "fixture", 2021)
            self.assertEqual([(a["action_type"], a["affected_ors_section"]) for a in result["actions"]],
                             [("REPEAL", "419C.449"), ("REPEAL", "419C.459")])
            self.assertTrue(all(a["condition_text"] == condition for a in result["actions"]))

    def test_unsupported_condition_is_not_stripped_or_guessed(self):
        body = ("<p>OREGON LAWS 2023 Chap. 12</p><p>HB 2001</p>"
                "<p>SECTION 1. If House Bill 2002 becomes law before the next special session, "
                "ORS 161.005 is amended to read:</p><p>161.005. Text.</p>")
        result = parse_session(html_document(body), "fixture", 2023)
        self.assertEqual(result["actions"], [])
        self.assertTrue(any(classify(d)["disposition"] == "review_required" for d in result["diagnostics"]))


if __name__ == "__main__":
    unittest.main()
