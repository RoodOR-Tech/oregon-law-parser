from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from stage_portable_ar_sources import stage, inspect_header


class HeaderPage:
    def __init__(self, header):
        self.header = header

    def extract_text(self):
        return self.header


class FakePDF:
    def __init__(self, header):
        self.pages = [HeaderPage(header)]

    def __enter__(self):
        return self

    def __exit__(self, *args):
        pass


class FakeCache:
    def get(self, url):
        if "2025" in url:
            raise ValueError("missing")
        return b"%PDF test"


class IndependentStageTests(unittest.TestCase):
    header = 'OREGON LAWS 2024 REGULAR SESSION RS24-T-1\nORS SECTIONS AMENDED, REPEALED OR “ADDED TO”'

    def test_accepts_only_printed_identity_and_table_type(self):
        with patch("stage_portable_ar_sources.pdfplumber.open", return_value=FakePDF(self.header)):
            self.assertEqual(inspect_header(b"%PDF test", 2024), 1)
            with self.assertRaisesRegex(ValueError, "regular-session"):
                inspect_header(b"%PDF test", 2025)
            with self.assertRaisesRegex(ValueError, "not a PDF"):
                inspect_header(b"<html>wrong</html>", 2024)

    def test_rejects_special_session_and_wrong_publication(self):
        for header in (self.header.replace("REGULAR", "SPECIAL"),
                       self.header.replace("ORS SECTIONS AMENDED", "BILL TITLES")):
            with patch("stage_portable_ar_sources.pdfplumber.open", return_value=FakePDF(header)):
                with self.assertRaises(ValueError):
                    inspect_header(b"%PDF test", 2024)

    def test_combined_2020_publication_requires_actual_table_heading(self):
        first = "OREGON LAWS 2020 REGULAR SESSION A-1 SENATE AND HOUSE BILLS ENACTED"
        pdf = FakePDF(first)
        pdf.pages.append(HeaderPage(self.header.replace("2024", "2020")))
        with patch("stage_portable_ar_sources.pdfplumber.open", return_value=pdf):
            self.assertEqual(inspect_header(b"%PDF test", 2020), 2)
        pdf.pages[1] = HeaderPage(self.header.replace("2024", "2020").replace("REGULAR", "FIRST SPECIAL"))
        with patch("stage_portable_ar_sources.pdfplumber.open", return_value=pdf):
            with self.assertRaisesRegex(ValueError, "table heading"):
                inspect_header(b"%PDF test", 2020)

    def test_partial_acquisition_preserves_source_and_never_certifies(self):
        with TemporaryDirectory() as directory:
            with patch("stage_portable_ar_sources.pdfplumber.open", return_value=FakePDF(self.header)):
                result = stage([2024, 2025], FakeCache(), directory)
            self.assertEqual(result["staged_tables"], 1)
            self.assertFalse(result["acquisition_complete"])
            self.assertFalse(result["reference_rows_reviewed"])
            self.assertFalse(result["certification_claim"])
            self.assertEqual(result["sources"][1]["status"], "failed")
            self.assertTrue((Path(directory) / "ar-source-manifest.json").is_file())
            self.assertEqual((Path(directory) / result["sources"][0]["file"]).read_bytes(), b"%PDF test")


if __name__ == "__main__":
    unittest.main()
