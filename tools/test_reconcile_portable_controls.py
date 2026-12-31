import json
from pathlib import Path
import tempfile
import unittest

from reconcile_portable_controls import reconcile


class PortableControlTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.report = self.root / "2025" / "batch" / "report.json"
        self.report.parent.mkdir(parents=True)
        self.manifest = self.root / "reviewed.json"
        self.pin = "a" * 64
        self.control = dict(id="2025orlaw0001", reviewStatus="independently-reviewed",
                            sourceUrl="https://example.test/2025orLaw0001.pdf",
                            sourceSha256=self.pin,
                            expected=dict(year=2025, chapter=1, bill=dict(billType="HB", billNumber=2001),
                                          affectedSections=dict(amended=["1.010"], repealed=["2.020"])))
        self.doc = dict(sha256=self.pin, status="parsed",
                        record=dict(session_year=2025, special_session=0, session_law_chapter=1,
                                    source_url="https://example.test/2025orlaw0001.pdf"),
                        summary=dict(identity=["session", 2025, 0, 1], bill_number="HB 2001",
                                     amended=["1.010"], repealed=["2.020"]))
        self.campaign = dict(years=[dict(year=2025)], report_integrity_passed=True)

    def run_review(self, controls=None, docs=None):
        self.manifest.write_text(json.dumps(dict(schemaVersion=1, documents=(
            [self.control] if controls is None else controls))))
        self.report.write_text(json.dumps(dict(documents=[self.doc] if docs is None else docs)))
        return reconcile(self.root, self.campaign, [self.manifest])

    def test_case_variant_url_only_with_identical_pinned_bytes(self):
        self.assertTrue(self.run_review()["controls_gate_passed"])
        self.doc["sha256"] = "b" * 64
        result = self.run_review()
        self.assertEqual(result["statuses"], {"source_hash_mismatch": 1})
        self.assertEqual(result["compared"], 0)
        self.assertFalse(result["controls_gate_passed"])

    def test_direct_action_difference_and_bill_identity_are_detected(self):
        self.doc["summary"]["amended"] = ["1.011"]
        self.doc["summary"]["bill_number"] = "HB 2002"
        result = self.run_review()
        self.assertEqual(result["statuses"], {"expectation_mismatch": 1})
        self.assertEqual(result["rows"][0]["differences"]["amended"],
                         {"missing": ["1.010"], "unexpected": ["1.011"]})
        self.assertFalse(result["controls_gate_passed"])

    def test_special_session_id_never_compares_to_regular_chapter(self):
        self.control["id"] = "2025s1orlaw0001"
        self.control["sourceUrl"] = "https://example.test/2025S1OrLaw0001.pdf"
        result = self.run_review()
        self.assertEqual(result["statuses"], {"out_of_scope": 1})
        self.assertFalse(result["controls_gate_passed"])
        self.assertEqual(result["compared"], 0)

    def test_missing_or_duplicate_documents_and_invalid_integrity_fail(self):
        for docs in ([], [self.doc, self.doc]):
            result = self.run_review(docs=docs)
            self.assertEqual(result["statuses"], {"missing_or_ambiguous_document": 1})
            self.assertFalse(result["controls_gate_passed"])
        self.campaign["report_integrity_passed"] = False
        result = self.run_review()
        self.assertTrue(result["errors"])
        self.assertFalse(result["controls_gate_passed"])

    def test_other_url_not_compared_even_with_matching_pin(self):
        self.doc["record"]["source_url"] = "https://other.test/2025orlaw0001.pdf"
        result = self.run_review()
        self.assertEqual(result["statuses"], {"source_url_mismatch": 1})
        self.assertFalse(result["controls_gate_passed"])

    def test_unreviewed_or_contradictory_control_rejected(self):
        self.control["reviewStatus"] = "pending"
        with self.assertRaisesRegex(ValueError, "unreviewed"):
            self.run_review()
        self.control["reviewStatus"] = "independently-reviewed"
        self.control["expected"]["specialSession"] = 1
        with self.assertRaisesRegex(ValueError, "contradictory"):
            self.run_review()


if __name__ == "__main__":
    unittest.main()
