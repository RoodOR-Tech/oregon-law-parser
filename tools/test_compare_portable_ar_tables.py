import unittest
from pathlib import Path

from compare_portable_ar_tables import normalize_columns, normalize_pdf, reconcile_year


class ReferenceComparisonTests(unittest.TestCase):
    header = "(1) (2) (3) (4) (5)"

    def test_actual_2020_combined_table_has_one_direct_reference(self):
        path = Path(__file__).resolve().parents[1] / "tests" / "fixtures" / "2020Tables.pdf"
        source = dict(year=2020, special_session=0,
                      source_url="https://www.oregonlegislature.gov/bills_laws/lawsstatutes/2020Tables.pdf",
                      sha256="ebcb9fd231ecb5028a304e89616ca031039366c5d9d4ba64f02aaf2d5b9a8791")
        table = normalize_pdf(path, source)
        self.assertEqual(table["unresolved"], [])
        self.assertEqual(len(table["references"]), 1)
        row = table["references"][0]
        self.assertEqual((row["session_law_chapter"], row["session_law_section"],
                          row["affected_ors_section"], row["action_type"]),
                         (1, "1", "805.260", "AMEND"))

    def test_continuation_across_pages_and_add_ranges(self):
        result = normalize_columns([
            (12, 2, [self.header, "508.949 A c.564 §91 (HB 2342)"]),
            (13, 1, [self.header, "A c.564 §93 (HB 2342)", "A c.564 §95 (HB 2342)",
                     "Ch. 731 to)", "Ch. 750 ) Add c.22 §§3,4 (HB 2001)",
                     "508.957 A c.564 §97 (HB 2342)"]),
        ])
        self.assertEqual(result["unresolved"], [])
        self.assertEqual([(r["affected_ors_section"], r["session_law_section"]) for r in result["references"]],
                         [("508.949", "91"), ("508.949", "93"), ("508.949", "95"), ("508.957", "97")])
        self.assertEqual(result["additions"][0]["range_prefix"]["raw_line"], "Ch. 731 to)")

    def test_whole_act_initiative_add_is_not_a_direct_reference(self):
        result = normalize_columns([(13, 2, [self.header, "Ch. 461 Add c.2 (BM 99)"])])
        self.assertEqual(result["references"], [])
        self.assertEqual(result["unresolved"], [])
        self.assertEqual(len(result["additions"]), 1)

    def test_unknown_rows_do_not_inherit_previous_ors(self):
        result = normalize_columns([(1, 1, [self.header, "1.010 A c.3 §1 (HB 2001)",
                                              "unrecognized row", "A c.3 §2 (HB 2001)"])])
        self.assertEqual(len(result["references"]), 1)
        self.assertEqual([r["reason"] for r in result["unresolved"]],
                         ["unsupported table row", "missing continuation target"])

    def test_no_evidence_not_verified_and_repeated_amendment_detected(self):
        table = dict(year=2025, references=[
            dict(session_law_chapter=5, session_law_section=n, action_type="AMEND",
                 affected_ors_section="497.061", bill_number="HB 2342") for n in ("1", "6")],
                     unresolved=[])
        record = dict(session_year=2025, special_session=0, session_law_chapter=5, source_url="fixture")
        doc = dict(record=record, status="parsed", summary=dict(identity=["session", 2025, 0, 5],
                    bill_number="HB 2342", amended=["497.061"], repealed=[],
                    direct_action_references=[dict(session_law_section="1", action_type="AMEND",
                                                   affected_ors_section="497.061")]))
        empty = dict(record=dict(record, session_law_chapter=6), status="parsed",
                     summary=dict(identity=["session", 2025, 0, 6], bill_number="HB 2343",
                                  amended=[], repealed=[], direct_action_references=[]))
        result = reconcile_year(table, dict(documents=[doc, empty]))
        self.assertEqual(result["statuses"], {"reference_difference": 1, "no_direct_table_evidence": 1})
        self.assertEqual(result["issues"][0]["missing"], [("AMEND", "497.061", "6")])
        del doc["summary"]["direct_action_references"]
        result = reconcile_year(table, dict(documents=[doc, empty]))
        self.assertEqual(result["statuses"], {"exact_reference_match": 1, "no_direct_table_evidence": 1})


if __name__ == "__main__":
    unittest.main()
