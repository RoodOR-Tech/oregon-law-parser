import json
from collections import Counter
from pathlib import Path
import tempfile
import unittest

from summarize_portable_campaign import summarize, markdown


class CampaignSummaryTests(unittest.TestCase):
    def setUp(self):
        t = tempfile.TemporaryDirectory()
        self.addCleanup(t.cleanup)
        self.root = Path(t.name)

    def report(self, year, statuses, fingerprint="fixed", **overrides):
        documents = [dict(status=s, record=dict(source_url=f"file://law{year}-{i}", kind="session",
                                                 session_year=year), parser_fingerprint=fingerprint,
                          sha256="fixture", summary=dict(diagnostics=[])) for i,s in enumerate(statuses)]
        acquired = len(documents) - statuses.count("acquisition_failed")
        parsed = sum(s in ("parsed","review_required","expectation_mismatch") for s in statuses)
        operational = parsed == acquired == len(documents)
        report = dict(edition_year=year, expected_documents=len(documents), acquired_documents=acquired,
                      parsed_documents=parsed, statuses=dict(Counter(statuses)), documents=documents,
                      parser_fingerprint=fingerprint, duplicate_identities=[], zero_action_documents=[],
                      operational_gate_passed=operational, certification_claim=False,
                      review_gate_passed=operational and all(s=="parsed" for s in statuses))
        report.update(overrides)
        path = self.root/f"portable-validation-{year}"/"batch"/"report.json"
        path.parent.mkdir(parents=True)
        path.write_text(json.dumps(report), encoding="utf-8")

    def test_pass_and_review_hold_are_distinct(self):
        self.report(2016, ["parsed", "review_required"])
        self.report(2017, ["parsed"])
        result = summarize(self.root, {2016:2, 2017:1})
        self.assertTrue(result["operational_gate_passed"])
        self.assertFalse(result["review_gate_passed"])
        self.assertEqual(result["parsed_documents"], 3)
        self.assertEqual(result["unresolved"][0]["status"], "review_required")
        self.assertFalse(result["certification_claim"])

    def test_missing_year_is_not_silently_counted_as_success(self):
        self.report(2016, ["parsed"])
        result = summarize(self.root, {2016:1, 2017:2})
        self.assertEqual(result["reported_documents"], 1)
        self.assertFalse(result["operational_gate_passed"])
        self.assertFalse(result["all_reports_received"])
        self.assertIn("2017", markdown(result))

    def test_inconsistent_count_and_mixed_runtime_fail_closed(self):
        self.report(2016, ["parsed"], parsed_documents=0)
        self.report(2017, ["parsed"], fingerprint="other")
        self.report(2018, ["parsed"])
        result = summarize(self.root, {2016:1, 2017:1, 2018:1})
        self.assertEqual(len(result["report_integrity_errors"]), 2)
        self.assertFalse(result["operational_gate_passed"])

    def test_complete_campaign_with_no_reviews_passes_both_gates(self):
        self.report(2016, ["parsed"])
        self.report(2017, ["parsed"])
        result = summarize(self.root, {2016:1, 2017:1})
        self.assertTrue(result["all_reports_received"])
        self.assertTrue(result["operational_gate_passed"])
        self.assertTrue(result["review_gate_passed"])


if __name__ == "__main__":
    unittest.main()
