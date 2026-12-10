import csv
import subprocess
import sys
import unittest
from html.parser import HTMLParser
from pathlib import Path
from tempfile import TemporaryDirectory


ROOT = Path(__file__).resolve().parents[1]
SAMPLE = ROOT / "data" / "sample.csv"
HEADERS = (
    "Candidate Name", "Email", "Job Title", "Hiring Manager", "Status", "Status Date",
)


class ApplicationRows(HTMLParser):
    def __init__(self):
        super().__init__()
        self.in_table_body = False
        self.count = 0

    def handle_starttag(self, tag, attrs):
        if tag == "tbody":
            self.in_table_body = True
        elif self.in_table_body and tag == "tr":
            self.count += 1

    def handle_endtag(self, tag):
        if tag == "tbody":
            self.in_table_body = False


class ApplicantFollowupCLITests(unittest.TestCase):
    def setUp(self):
        directory = TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.workspace = Path(directory.name).resolve()
        self.output = self.workspace / "weekly results" / "december 7"

    def cli(self, *args):
        return subprocess.run(
            [sys.executable, "-m", "applicant_followup_cli", *map(str, args)],
            cwd=ROOT,
            capture_output=True,
            text=True,
            timeout=10,
        )

    def run_report(self, source=SAMPLE, *extra_args, reporting_date="2026-12-07"):
        return self.cli(
            source, "--reporting-date", reporting_date, "--output-dir", self.output, *extra_args,
        )

    def write_export(self, records):
        source = self.workspace / "weekly export.csv"
        with source.open("w", encoding="utf-8", newline="") as stream:
            writer = csv.writer(stream)
            writer.writerow(HEADERS)
            writer.writerows(records)
        return source

    def snapshot(self):
        return {
            path.relative_to(self.output): path.read_bytes()
            for path in self.output.rglob("*.html")
        }

    def test_help_explains_arguments(self):
        result = self.cli("--help")
        self.assertEqual(result.returncode, 0, result.stderr)
        for flag in ("--reporting-date", "--output-dir", "--assessment-days", "--interview-days"):
            self.assertIn(flag, result.stdout)
        self.assertIn("YYYY-MM-DD", result.stdout)

    def test_sample_bundle_and_existing_output_protection(self):
        result = self.run_report()
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn(str(self.output / "index.html"), result.stdout)
        self.assertRegex(result.stdout, r"\b16 application groups\b.*\b17 exception occurrences\b")
        original = self.snapshot()
        expected_drafts = {
            "manager-drafts/001-dana-wu.html": 17,
            "manager-drafts/002-mike-torres.html": 7,
        }
        self.assertEqual(
            {path.as_posix() for path in original},
            {"index.html", "office-review.html", *expected_drafts},
        )
        overview = original[Path("index.html")].decode("utf-8")
        for count, label in (
            (44, "Applications reviewed"), (24, "Eligible follow-ups"),
            (16, "Applications requiring office review"), (2, "Hiring managers with follow-ups"),
        ):
            self.assertIn(f"<strong>{count}</strong> {label}", overview)
        self.assertIn("Dana Wu<span>17 follow-ups</span>", overview)
        self.assertIn("Mike Torres<span>7 follow-ups</span>", overview)
        self.assertIn("16 applications to review", overview)
        private = original[Path("office-review.html")].decode("utf-8")
        for label, count in (
            ("Missing hiring manager", 10), ("Missing status date", 5), ("Conflicting records", 2),
        ):
            self.assertIn(f"<summary>{label} <span>({count})</span></summary>", private)
        for relative_path, expected in expected_drafts.items():
            with self.subTest(draft=relative_path):
                page = ApplicationRows()
                page.feed(original[Path(relative_path)].decode("utf-8"))
                page.close()
                self.assertEqual(page.count, expected)

        repeated = self.run_report(SAMPLE, "--assessment-days", "5")
        self.assertEqual(repeated.returncode, 1, repeated.stderr)
        self.assertRegex(repeated.stderr, r"(?i)already exists")
        self.assertEqual(self.snapshot(), original)

    def test_targeted_thresholds_change_eligibility_independently(self):
        source = self.write_export([
            ("Assessment at threshold", "at@example.com", "Installer", "Dana",
             "Assessment Completed", "2026-12-04"),
            ("Assessment too recent", "recent@example.com", "Installer", "Dana",
             "Assessment Completed", "2026-12-05"),
            ("Interview too recent", "request@example.com", "Installer", "Dana",
             "Interview Requested", "2026-12-04"),
            ("Scheduled eight days", "scheduled@example.com", "Installer", "Dana",
             "Interview Scheduled", "2026-11-29"),
        ])
        result = self.run_report(source, "--assessment-days", "3", "--interview-days", "4")
        self.assertEqual(result.returncode, 0, result.stderr)
        draft = self.output / "manager-drafts" / "001-dana.html"
        contents = draft.read_text(encoding="utf-8")
        self.assertIn("at@example.com", contents)
        self.assertIn("scheduled@example.com", contents)
        self.assertNotIn("recent@example.com", contents)
        self.assertNotIn("request@example.com", contents)

    def test_header_only_export_creates_office_reports(self):
        result = self.run_report(self.write_export([]))
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(
            {path.as_posix() for path in self.snapshot()},
            {"index.html", "office-review.html"},
        )

    def test_invalid_arguments_fail_before_creating_output(self):
        for reporting_date, threshold_args, diagnostic in (
            ("2026-02-30", (), "YYYY-MM-DD"),
            ("20261207", (), "YYYY-MM-DD"),
            ("2026-12-07", ("--assessment-days", "-1"), "nonnegative"),
        ):
            with self.subTest(reporting_date=reporting_date, threshold_args=threshold_args):
                result = self.run_report(SAMPLE, *threshold_args, reporting_date=reporting_date)
                self.assertEqual(result.returncode, 2)
                self.assertIn(diagnostic, result.stderr)
                self.assertFalse(self.output.exists())

    def test_bad_csv_fails_without_a_report(self):
        source = self.workspace / "empty.csv"
        source.write_bytes(b"")

        result = self.run_report(source)
        self.assertEqual(result.returncode, 1)
        self.assertRegex(result.stderr, r"(?i)CSV.*empty")
        self.assertNotIn("Traceback", result.stderr)
        self.assertFalse(self.output.exists())

    def test_file_as_output_parent_fails_without_a_report(self):
        self.output.parent.write_text("Existing file", encoding="utf-8")

        result = self.run_report()
        self.assertEqual(result.returncode, 1)
        self.assertIn(str(self.output.parent), result.stderr)
        self.assertNotIn("Traceback", result.stderr)
        self.assertEqual(self.output.parent.read_text(encoding="utf-8"), "Existing file")
        self.assertFalse(self.output.exists())
