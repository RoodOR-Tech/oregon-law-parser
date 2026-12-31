"""Reject mismatched fixture bytes without contaminating the trusted corpus."""
import hashlib
import json
import tempfile
import unittest
from contextlib import redirect_stdout
from io import StringIO
from pathlib import Path
from unittest.mock import patch

import acquire_gold_fixtures as acquire


class GoldAcquisitionTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name)
        self.fixture = self.root / "fixtures/law.pdf"
        self.report = self.root / "report.json"
        self.manifest = self.root / "manifest.json"
        self.good = b"%PDF-1.4\nreviewed fixture"
        self.changed = b"%PDF-1.4\nchanged fixture"
        self.expected = hashlib.sha256(self.good).hexdigest()

    def run_acquire(self, downloaded, expected=None):
        item = dict(id="law", fixture="fixtures/law.pdf",
                    sourceUrl="https://www.oregonlegislature.gov/example.pdf",
                    sourceSha256=self.expected if expected is None else expected)
        self.manifest.write_text(json.dumps({"documents": [item]}))
        argv = ["acquire_gold_fixtures.py", "--manifest", str(self.manifest),
                "--repo-root", str(self.root), "--report", str(self.report),
                "--quarantine-dir", str(self.root / "quarantine")]
        with patch("sys.argv", argv), patch.object(acquire, "download_source", return_value=(downloaded, 1)) as mock, redirect_stdout(StringIO()):
            code = acquire.main()
        return code, json.loads(self.report.read_text()), mock.call_count

    def test_mismatch_does_not_create_trusted_fixture(self):
        code, report, calls = self.run_acquire(self.changed)
        self.assertEqual((code, calls), (1, 1))
        self.assertFalse(self.fixture.exists())
        row, = report["documents"]
        self.assertEqual(row["status"], "hash_mismatch")
        self.assertFalse(row["hashMatches"])
        self.assertEqual(row["expectedSha256"], self.expected)
        self.assertEqual(Path(row["quarantinePath"]).read_bytes(), self.changed)
        self.assertFalse(report["valid"])

    def test_verified_fixture_is_published_and_reused(self):
        code, report, calls = self.run_acquire(self.good)
        self.assertEqual((code, calls), (0, 1))
        self.assertEqual(self.fixture.read_bytes(), self.good)
        self.assertTrue(report["documents"][0]["hashMatches"])
        code, report, calls = self.run_acquire(self.changed)
        self.assertEqual((code, calls), (0, 0))
        self.assertEqual(report["documents"][0]["status"], "existing")

    def test_existing_mismatched_fixture_is_not_modified(self):
        self.fixture.parent.mkdir()
        self.fixture.write_bytes(self.changed)
        code, report, calls = self.run_acquire(self.good)
        self.assertEqual((code, calls), (1, 0))
        self.assertEqual(self.fixture.read_bytes(), self.changed)
        self.assertIsNone(report["documents"][0]["quarantinePath"])

    def test_unpinned_source_is_rejected_before_download(self):
        code, report, calls = self.run_acquire(self.good, expected="")
        self.assertEqual((code, calls), (1, 0))
        self.assertFalse(self.fixture.exists())
        self.assertIn("invalid pinned", report["errors"][0])


if __name__ == "__main__":
    unittest.main()
