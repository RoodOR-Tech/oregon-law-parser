"""Offline regression coverage for parser fidelity and resumable batch validation."""
import hashlib
import json
from contextlib import closing
import sqlite3
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from parser.amendments import parse_session
from parser.cache import Cache
from parser.cli import main
from parser.discovery import load_manifest
from parser.extract import html_document, pdf_document
from parser.pipeline import build
from parser.validation import gold_manifests, plans_for_years, summarize_document, validate_batch, validate_many

ROOT = Path(__file__).resolve().parents[1]


class BatchValidationTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.cache = Cache(self.root / "cache")

    def law(self, name, chapter=12, instruction="This Act takes effect on passage.", **record):
        source = self.root / name
        source.write_text(f"<p>OREGON LAWS 2023 Chap. {chapter}</p><p>HB 2001</p>"
                          f"<p>SECTION 1. {instruction}</p>", encoding="utf-8")
        return dict(kind="session", source_url=source.as_uri(), session_year=2023, **record)

    def manifest(self, *records):
        return dict(schema_version=1, edition_year=2023, scope="selected", documents=list(records))

    def test_case_variation_and_unrecognized_instruction(self):
        body = "<p>OREGON LAWS 2023 Chap. 12</p><p>HB 2001</p><p>SECTION 1. "
        parsed = parse_session(html_document(body + "ORS 161.005 is AMENDED TO READ:</p><p>161.005. Text.</p>"), "fixture", 2023)
        self.assertEqual([a["affected_ors_section"] for a in parsed["actions"]], ["161.005"])
        parsed = parse_session(html_document(body + "ORS 161.005 is amended.</p>"), "fixture", 2023)
        self.assertEqual(parsed["actions"], [])
        self.assertEqual(len(parsed["diagnostics"]), 1)

    def test_direct_reference_inventory_retains_repeated_ors_amendments(self):
        record = dict(kind="session", source_url="file:///fixture.html", session_year=2023)
        data = ("<p>OREGON LAWS 2023 Chap. 12</p><p>HB 2001</p>"
                "<p>SECTION 1. ORS 161.005 is amended to read:</p><p>161.005. First.</p>"
                "<p>SECTION 2. ORS 161.005, as amended by section 1 of this 2023 Act, is amended to read:</p>"
                "<p>161.005. Second.</p><p>SECTION 3. ORS 161.010 is repealed.</p>").encode()
        summary = summarize_document(record, data, 2023, self.root / "extracted")
        self.assertEqual(summary["amended"], ["161.005"])
        self.assertEqual(summary["repealed"], ["161.010"])
        self.assertEqual([(a["session_law_section"], a["action_type"], a["affected_ors_section"])
                          for a in summary["direct_action_references"]],
                         [("1", "AMEND", "161.005"), ("2", "AMEND", "161.005"), ("3", "REPEAL", "161.010")])

    def test_chapter_identity_mismatch_and_duplicate_zero_action_laws(self):
        a = self.law("law1.html", session_law_chapter=1)
        b = self.law("law2.html")
        report = validate_batch(self.manifest(a, b), self.cache, self.root / "validate")
        self.assertEqual(report["statuses"], {"parse_failed": 1, "parsed": 1})
        self.assertFalse(report["operational_gate_passed"])
        a.pop("session_law_chapter")
        report = validate_batch(self.manifest(a, b), self.cache, self.root / "duplicates")
        self.assertEqual(len(report["duplicate_identities"]), 1)
        self.assertFalse(report["operational_gate_passed"])

    def test_lettered_add_range_and_mixed_repeal(self):
        doc = html_document("<p>OREGON LAWS 2023 Chap. 12</p><p>HB 2001</p>"
                            "<p>SECTION 1. Sections 4 to 5a of this 2023 Act are added to and made a part of ORS chapter 161.</p>"
                            "<p>SECTION 2. ORS 87.059 and 701.144 and section 73, chapter 630, Oregon Laws 2011, are repealed.</p>"
                            "<p>SECTION 4. New body.</p><p>SECTION 4a. New body.</p>"
                            "<p>SECTION 5. New body.</p><p>SECTION 5a. New body.</p>")
        result = parse_session(doc, "fixture", 2023)
        self.assertEqual([a["session_law_section"] for a in result["actions"] if a["action_type"] == "ADD"],
                         ["4", "4a", "5", "5a"])
        self.assertEqual([a["affected_ors_section"] for a in result["actions"] if a["action_type"] == "REPEAL"],
                         ["87.059", "701.144"])
        self.assertEqual(result["diagnostics"][0]["reason"], "mixed repeal includes session-law provisions")

    def test_2017_deleted_section_list_real_source(self):
        pdf = (ROOT / "fixtures/2017orlaw0728.pdf").read_bytes()
        self.assertEqual(hashlib.sha256(pdf).hexdigest(),
                         "cf9fe8f5a7781357fba0198b7099ab63b4c8cf6b24c48ce5da291b6f83e2884d")
        result = parse_session(pdf_document(pdf), "fixture", 2017, expected_chapter=728)
        self.assertEqual(result["bill_number"], "SB 106")
        self.assertEqual(result["clause_count"], 18)
        self.assertEqual([(a["session_law_section"], a["action_type"], a["affected_ors_section"])
                          for a in result["actions"]],
                         [("7", "AMEND", "36.238")] +
                         [(n, "ADD", None) for n in ("1", "2", "3", "4", "5", "6", "8", "10")])
        self.assertEqual([d["deleted_section"] for d in result["diagnostics"]
                          if d["reason"] == "documented deleted act section"], ["11"])

    def test_voter_enacted_whole_act_real_source(self):
        pdf = (ROOT / "fixtures/2017orlaw0002.pdf").read_bytes()
        self.assertEqual(hashlib.sha256(pdf).hexdigest(),
                         "23f0de9aeaacdf24df04a6c8b5d947ccdde821b48d748efd3059b83c30cf8153")
        result = parse_session(pdf_document(pdf), "fixture", 2017, expected_chapter=2)
        self.assertEqual(result["bill_number"], "Ballot Measure 99")
        self.assertEqual(result["clause_count"], 4)
        self.assertEqual([(a["session_law_section"], a["action_type"], a["affected_ors_section"])
                          for a in result["actions"]],
                         [(n, "ADD", None) for n in ("1", "2", "3", "4")])
        for a in result["actions"]:
            self.assertIn("Chapter 461", a["operative_text"])
            self.assertNotIn("Act set forth above", a["raw_diff_text"])
            self.assertTrue(all(t["operation"] == "ADD" for t in a["tokens"]))

    def test_initiative_requires_explicit_membership_and_complete_roster(self):
        title = ("<p>OREGON LAWS 2023 Chap. 12</p><p>CHAPTER 12</p>"
                 "<p>The people of the State of Oregon adopt this ACT</p>"
                 "<p>TO CREATE A FUND, to be made a part of the Oregon Revised Statutes, Chapter 461.</p>")
        bodies = "<p>Section 1. Findings</p><p>Section 2. Fund</p>"
        footer = ("<p>The Act set forth above (Ballot Measure No. 99) was proposed by initiative petition "
                  "and was approved by the voters at the general election.</p>")
        result = parse_session(html_document(title + bodies + footer), "fixture", 2023, expected_chapter=12)
        self.assertEqual(len(result["actions"]), 2)
        with self.assertRaisesRegex(ValueError, "nonconsecutive whole-act initiative"):
            parse_session(html_document(title + bodies.replace("Section 2", "Section 3") + footer), "fixture", 2023)
        result = parse_session(html_document(title.replace("to be made a part of", "concerning") + bodies + footer),
                               "fixture", 2023)
        self.assertEqual(result["actions"], [])
        self.assertEqual(result["diagnostics"][0]["reason"], "voter-enacted initiative scope requires review")

    def test_documented_deleted_section_real_source(self):
        pdf = (ROOT / "fixtures/2018orlaw0109.pdf").read_bytes()
        self.assertEqual(hashlib.sha256(pdf).hexdigest(),
                         "b609464a3098b21055c0657743266d5880724c325cc6872a00b3d0e9e862957a")
        result = parse_session(pdf_document(pdf), "fixture", 2018, expected_chapter=109)
        self.assertEqual(result["bill_number"], "HB 4007")
        self.assertEqual(result["clause_count"], 15)
        self.assertEqual([(a["session_law_section"], a["action_type"], a["affected_ors_section"])
                          for a in result["actions"]],
                         [(n, "ADD", None) for n in ("2", "3", "4", "6", "7", "8")]
                         + [("10", "AMEND", "205.323"), ("11", "AMEND", "306.815"),
                            ("12", "AMEND", "458.655")])
        diagnostic, = result["diagnostics"]
        self.assertEqual(diagnostic["deleted_section"], "5")
        self.assertIn("Section 5 was deleted by amendment", diagnostic["text"])

    def test_undocumented_or_misplaced_deleted_sections_fail_closed(self):
        opening = ("<p>OREGON LAWS 2023 Chap. 12</p><p>HB 2001</p>"
                   "<p>SECTION 1. Sections 2 to 4 of this 2023 Act are added to and made a part of ORS chapter 161.</p>"
                   "<p>SECTION 2. New body.</p>")
        note = "<p>NOTE: Section 3 was deleted by amendment. Subsequent sections were not renumbered.</p>"
        tail = "<p>SECTION 4. New body.</p>"
        result = parse_session(html_document(opening + note + tail), "fixture", 2023)
        self.assertEqual([a["session_law_section"] for a in result["actions"]], ["2", "4"])
        for invalid in ("", note.replace("Section 3", "Section 5"),
                        note.replace("was deleted by amendment.", "might be missing."),
                        note + "<p>More enacted text.</p>"):
            with self.assertRaisesRegex(ValueError, "ADD range missing numeric section"):
                parse_session(html_document(opening + invalid + tail), "fixture", 2023)

    def test_ratified_compact_real_source_preserves_outer_actions(self):
        # Public Oregon Laws 2016 ch. 13 (SB 1504), retrieved during
        # historical validation; do not silently replace its source bytes.
        pdf = (ROOT / "fixtures/2016orlaw0013.pdf").read_bytes()
        self.assertEqual(hashlib.sha256(pdf).hexdigest(),
                         "09b288205f5308a26830582b755e6e4cf702aa06c2f1b1002b012f1d0218a7bd")
        result = parse_session(pdf_document(pdf), "fixture", 2016, expected_chapter=13)
        self.assertEqual(result["bill_number"], "SB 1504")
        self.assertEqual(result["clause_count"], 10)
        self.assertEqual([(a["session_law_section"], a["action_type"], a["affected_ors_section"])
                          for a in result["actions"]],
                         [("3", "AMEND", "676.177"), ("4", "AMEND", "688.020"),
                          ("5", "AMEND", "688.110"), ("6", "AMEND", "688.160"),
                          ("7", "AMEND", "688.201"), ("8", "AMEND", "688.201")])
        diagnostic, = result["diagnostics"]
        self.assertEqual(diagnostic["reason"], "embedded ratified compact")
        self.assertIn("SECTION 12. CONSTRUCTION AND SEVERABILITY", diagnostic["text"])

    def test_compact_missing_or_mismatched_ratification_fails_closed(self):
        opening = ("<p>OREGON LAWS 2023 Chap. 12</p><p>HB 2001</p>"
                   "<p>SECTION 1. The provisions of the Example Compact are as follows:</p>"
                   "<p>EXAMPLE COMPACT</p><p>SECTION 1. PURPOSE</p>"
                   "<p>Purpose text.</p><p>SECTION 2. DEFINITIONS</p>"
                   "<p>Definition text.</p>")
        closing = ("<p>SECTION 2. The Legislative Assembly of the State of Oregon hereby ratifies the "
                   "Example Compact set forth in section 1 of this 2023 Act.</p>")
        tail = "<p>SECTION 3. ORS 161.005 is amended to read:</p><p>161.005. Text.</p>"
        result = parse_session(html_document(opening + closing + tail), "fixture", 2023)
        self.assertEqual(result["clause_count"], 3)
        self.assertEqual([a["affected_ors_section"] for a in result["actions"]], ["161.005"])
        for invalid in (closing.replace("Example Compact", "Other Compact"),
                        "<p>SECTION 2. Ordinary operative text.</p>",
                        closing.replace("section 1 of", "section 5 of")):
            with self.assertRaisesRegex(ValueError, "duplicate operative SECTION"):
                parse_session(html_document(opening + invalid + tail), "fixture", 2023)

    def test_title_case_form_heading_does_not_become_operative_section(self):
        doc = html_document("<p>OREGON LAWS 2023 Chap. 12</p><p>HB 2001</p>"
                            "<p>SECTION 1. ORS 161.005 is amended to read:</p>"
                            "<p>161.005. Use the following form:</p><p>Section 1. Form heading.</p>")
        result = parse_session(doc, "fixture", 2023)
        self.assertEqual(result["clause_count"], 1)
        self.assertIn("Section 1. Form heading.", result["actions"][0]["raw_diff_text"])

    def test_visible_hyphen_preserved(self):
        self.assertIn("cost-effective", html_document("<p>cost-<br>effective</p>").text)
        self.assertIn("repealed", html_document("<p>re-<br>pealed</p>").text)

    def test_zero_actions_get_session_law_record(self):
        manifest = load_manifest(ROOT / "tests/fixtures/manifest.json")
        manifest["documents"][1] = self.law("law.html", session_law_chapter=12)
        path = self.root / "db.sqlite"
        report = build(manifest, self.cache, path)
        self.assertEqual(report["row_counts"]["session_laws"], 1)
        with closing(sqlite3.connect(path)) as db:
            self.assertEqual(db.execute("SELECT session_year,session_law_chapter,action_count FROM session_laws").fetchall(), [(2023, 12, 0)])
        manifest["documents"].append(self.law("duplicate.html"))
        with self.assertRaisesRegex(ValueError, "duplicate printed session-law"):
            build(manifest, self.cache, path)

    def test_resume_failure_isolation_and_code_invalidation(self):
        good = self.law("good.html", 12, session_law_chapter=12)
        missing = dict(kind="session", session_year=2023, session_law_chapter=13,
                       source_url=(self.root/"missing.html").as_uri())
        malformed = self.law("wrong.html", 14, session_law_chapter=15)
        manifest = self.manifest(good, missing, malformed)
        out = self.root / "validate"
        report = validate_batch(manifest, self.cache, out, fingerprint="first")
        self.assertEqual(report["statuses"], {"parsed": 1, "acquisition_failed": 1, "parse_failed": 1})
        self.assertEqual(report["parsed_documents"], 1)
        self.law("missing.html", 13)
        with patch("parser.validation.summarize_document", wraps=__import__("parser.validation", fromlist=["summarize_document"]).summarize_document) as parse:
            report = validate_batch(manifest, self.cache, out, fingerprint="first")
            self.assertEqual(parse.call_count, 2)  # newly acquired + retry of failure
        self.assertEqual(report["statuses"], {"parsed": 2, "parse_failed": 1})
        with patch("parser.validation.summarize_document", wraps=__import__("parser.validation", fromlist=["summarize_document"]).summarize_document) as parse:
            validate_batch(manifest, self.cache, out, fingerprint="new-code")
            self.assertEqual(parse.call_count, 3)

    def test_export_failure_preserves_published_database(self):
        output = self.root / "db.sqlite"
        output.write_bytes(b"previous")
        output.with_suffix(".manifest.json").write_bytes(b"previous manifest")
        output.with_suffix(".report.json").write_bytes(b"previous report")
        with patch.dict("sys.modules", {"duckdb": object()}), patch("parser.cli.export_parquet", side_effect=OSError("export failed")):
            code = main(["run", "--year", "2023", "--manifest", str(ROOT / "tests/fixtures/manifest.json"),
                         "--output", str(output), "--cache", str(self.cache.root),
                         "--parquet-dir", str(self.root / "parquet"), "--quiet"])
        self.assertEqual(code, 1)
        self.assertEqual(output.read_bytes(), b"previous")
        self.assertEqual(output.with_suffix(".manifest.json").read_bytes(), b"previous manifest")
        self.assertEqual(output.with_suffix(".report.json").read_bytes(), b"previous report")

    def test_expected_action_mismatch_blocks_review_gate(self):
        record = self.law("gold.html", session_law_chapter=12,
                          expectation={"amended": ["161.005"], "repealed": [], "bill_number": "HB 2001"})
        report = validate_batch(self.manifest(record), self.cache, self.root / "gold")
        self.assertTrue(report["operational_gate_passed"])
        self.assertFalse(report["review_gate_passed"])
        self.assertEqual(report["statuses"], {"expectation_mismatch": 1})

    def test_invalid_expectation_cannot_pass_operational_gate(self):
        record = self.law("malformed-control.html", session_law_chapter=12,
                          expectation={"amended": None})
        report = validate_batch(self.manifest(record), self.cache, self.root / "invalid-control")
        self.assertEqual(report["statuses"], {"parse_failed": 1})
        self.assertEqual(report["parsed_documents"], 0)
        self.assertFalse(report["operational_gate_passed"])
        self.assertFalse(report["review_gate_passed"])

    def test_legacy_plan_rosters_and_two_real_reviewed_laws(self):
        plans = plans_for_years(ROOT / "operations", 2016, 2025)
        self.assertEqual(len(plans), 10)
        self.assertGreater(sum(len(p["documents"]) for p in plans), 3000)
        gold = gold_manifests(ROOT / "gold/manifest.json")
        bundled = [r for m in gold for r in m["documents"]
                   if r["source_url"].startswith("file:") and r["session_year"] == 2022]
        self.assertEqual(len(bundled), 2)
        manifest = dict(schema_version=1, edition_year=2022, scope="reviewed-direct-action-subset",
                        documents=bundled)
        report = validate_many([manifest], self.cache, self.root / "gold")
        self.assertTrue(report["operational_gate_passed"])
        self.assertEqual(report["parsed_documents"], 2)
        batch = json.loads(Path(report["batches"][0]["report"]).read_text())
        self.assertFalse(any(r.get("mismatches") for r in batch["documents"]))
        self.assertFalse(report["certification_claim"])


if __name__ == "__main__":
    unittest.main()
