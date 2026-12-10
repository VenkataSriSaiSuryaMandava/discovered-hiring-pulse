import csv
import re
import unittest
from datetime import date
from html import unescape
from html.parser import HTMLParser
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from applicant_followup import Thresholds, process_csv
from applicant_followup_reports import write_report_bundle


HEADERS = (
    "Candidate Name",
    "Email",
    "Job Title",
    "Hiring Manager",
    "Status",
    "Status Date",
    "Application ID",
)
REPORT_DATE = date(2026, 12, 7)


class PageLinks(HTMLParser):
    def __init__(self, page):
        super().__init__()
        self.hrefs = set()
        self.feed(page)

    def handle_starttag(self, tag, attrs):
        if tag == "a":
            href = dict(attrs).get("href")
            if href is not None:
                self.hrefs.add(href)


class ReportBundleTests(unittest.TestCase):
    def setUp(self):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.workspace = Path(temp.name)
        self.source = self.workspace / "applicants.csv"

    def process(self, records, thresholds=Thresholds(), *, headers=HEADERS):
        with self.source.open("w", encoding="utf-8", newline="") as stream:
            writer = csv.writer(stream)
            writer.writerow(headers)
            writer.writerows(records)
        return process_csv(self.source, REPORT_DATE, thresholds=thresholds)

    def test_drafts_use_safe_distinct_filenames_and_only_their_manager_data(self):
        first = (
            "Alpha <fixture-tag></script><img src=x onerror=alert(1)> & Name",
            "alpha<fixture-tag>&@example.test",
            "Plumbing <fixture-tag> & Heating",
            "../Manager <fixture-tag>&",
            "Assessment Completed",
            "2026-10-31",
            "",
        )
        second = (
            "Beta Candidate",
            "beta@example.test",
            "Scheduling",
            r"..\Manager <fixture-tag>&",
            "Interview Requested",
            "2026-11-01",
            "",
        )
        private = (
            "Private <fixture-tag> & Applicant",
            "private<fixture-tag>&@example.test",
            "Private <fixture-tag> & Job",
            "Private <fixture-tag> & Owner",
            'Status <fixture-tag> & "Unknown"',
            "Date <fixture-tag> & Unknown",
            "ID <fixture-tag> & Unknown",
        )
        thresholds = Thresholds(assessment_days=13, interview_days=24)
        result = self.process([first, second, private, private], thresholds)
        output = self.workspace / "reports"
        index = write_report_bundle(result, REPORT_DATE, output, thresholds=thresholds)

        self.assertEqual(index, output / "index.html")
        drafts = sorted((output / "manager-drafts").glob("*.html"))
        self.assertEqual(len(drafts), 2)
        self.assertEqual(len({path.name.casefold() for path in drafts}), 2)
        for path in drafts:
            self.assertRegex(path.name, r"^\d{3,}-[a-z0-9-]+\.html$")
        self.assertEqual(
            set(self.workspace.rglob("*.html")),
            {index, output / "office-review.html", *drafts},
        )

        draft_pages = [path.read_text(encoding="utf-8") for path in drafts]
        for owner, other in ((first, second), (second, first)):
            (draft,) = [page for page in draft_pages if owner[0] in unescape(page)]
            visible = unescape(draft)
            with self.subTest(manager=owner[3]):
                self.assertNotIn("<fixture-tag>", draft)
                self.assertNotIn("<img src=x", draft)
                self.assertEqual(draft.count("</script>"), 1)
                for value in (*owner[:5], "Subject", REPORT_DATE.isoformat()):
                    self.assertIn(value, visible)
                for value in (
                    other[0], other[1], other[2], other[3], private[0], private[1], private[6],
                ):
                    self.assertNotIn(value, visible)
                self.assertIn("More than seven days in the current status.", visible)
                (entry,) = result.by_manager[owner[3]]
                for value in (*entry.reasons, entry.suggested_action, str(entry.days_in_status)):
                    self.assertIn(value, visible)
                self.assertFalse(PageLinks(draft).hrefs)

        overview = index.read_text(encoding="utf-8")
        self.assertNotIn("<fixture-tag>", overview)
        visible_overview = unescape(overview)
        for value in (*result.by_manager, REPORT_DATE.isoformat()):
            self.assertIn(value, visible_overview)
        self.assertNotIn(private[0], visible_overview)
        self.assertRegex(visible_overview, r"(?is)assessment.{0,180}\b13\b")
        self.assertRegex(visible_overview, r"(?is)interview.{0,180}\b24\b")
        expected_links = {path.relative_to(output).as_posix() for path in drafts}
        expected_links.add("office-review.html")
        self.assertLessEqual(expected_links, PageLinks(overview).hrefs)

        office_review = (output / "office-review.html").read_text(encoding="utf-8")
        self.assertNotIn("<fixture-tag>", office_review)
        visible_review = unescape(office_review)
        for value in private:
            self.assertIn(value, visible_review)
        self.assertNotIn(first[0], visible_review)
        self.assertNotIn(second[0], visible_review)
        (review_group,) = result.exceptions
        for issue in review_group.issues:
            self.assertIn(issue.message, visible_review)
        self.assertRegex(visible_review, r"\b4,\s*5\b")

    def test_manager_body_sorts_oldest_first_and_keeps_copy_controls_outside(self):
        records = [
            ("Zoe", "zoe@example.test", "Plumber", "Dana", "Offer Sent", "2026-11-26", ""),
            ("Amy", "amy@example.test", "Plumber", "Dana", "Offer Sent", "2026-11-26", ""),
            ("Lee", "lee@example.test", "Plumber", "Dana", "Offer Sent", "2026-11-19", ""),
            ("Amy", "amy@example.test", "Electrician", "Dana", "Offer Sent", "2026-11-26", ""),
        ]
        for index, ordered in enumerate((records, list(reversed(records)))):
            output = self.workspace / f"sort-{index}"
            write_report_bundle(self.process(ordered), REPORT_DATE, output)
            draft = (output / "manager-drafts" / "001-dana.html").read_text(encoding="utf-8")
            before, body = draft.split('<section id="email-body"', 1)
            body = body.split("</section>", 1)[0]
            self.assertIn("Copy Subject", before)
            self.assertIn("Copy Email Body", before)
            self.assertIn('role="status"', before)
            self.assertNotIn("<button", body)
            self.assertNotIn("Copy", body)
            self.assertIn("review the 4 applications below", body)
            rows = re.findall(r"<tr>(.*?)</tr>", body.split("<tbody>", 1)[1])
            self.assertEqual(len(rows), 4)
            for row, fields in zip(rows, (
                ("Lee", "Plumber", "18"), ("Amy", "Electrician", "11"),
                ("Amy", "Plumber", "11"), ("Zoe", "Plumber", "11"),
            )):
                for field in fields:
                    self.assertIn(field, row)

    def test_office_summary_links_to_each_affected_job_and_counts_each_issue(self):
        result = self.process([
            ("Sam", "sam@example.test", "Electrician", "", "Offer Sent", "", ""),
            ("Sam", "sam@example.test", "Plumber", "", "New candidate", "2026-11-10", ""),
            ("Sam", "sam@example.test", "Plumber", "", "Interview Scheduled", "2026-11-20", ""),
        ])
        output = self.workspace / "review"
        write_report_bundle(result, REPORT_DATE, output)
        page = (output / "office-review.html").read_text(encoding="utf-8")
        self.assertIn("Office staff only", page)
        self.assertIn("2 application groups for review with 4 exception occurrences", page)
        for label, expected in (
            ("Missing hiring manager", 2), ("Missing status date", 1), ("Conflicting records", 1),
        ):
            self.assertIn(f"<summary>{label} <span>({expected})</span></summary>", page)
        self.assertIn('href="#review-1">Sam — Electrician</a>', page)
        self.assertIn('href="#review-2">Sam — Plumber</a>', page)
        self.assertIn("<strong>CSV lines</strong> 3, 4", page)

    def test_manager_identity_conflict_is_reported_only_in_private_review(self):
        result = self.process([
            ("Held One", "one@example.test", "Plumber", "Pat", "Offer Sent", "2026-11-20", "",
             "<M-1>", "first-owner@example.test"),
            ("Held Two", "two@example.test", "Installer", "Pat", "Offer Sent", "2026-11-20", "",
             "M-2", "second-owner@example.test"),
            ("Eligible", "eligible@example.test", "Installer", "Dana", "Offer Sent", "2026-11-20", "",
             "M-3", "dana-owner@example.test"),
        ], headers=(*HEADERS, "Hiring Manager ID", "Hiring Manager Email"))
        output = self.workspace / "identity"
        write_report_bundle(result, REPORT_DATE, output)
        draft, = (output / "manager-drafts").glob("*.html")
        self.assertEqual(draft.name, "001-dana.html")
        visible = draft.read_text(encoding="utf-8")
        self.assertIn("eligible@example.test", visible)
        for private_value in ("one@example.test", "two@example.test", "first-owner@example.test",
                              "second-owner@example.test", "dana-owner@example.test", "M-3"):
            self.assertNotIn(private_value, visible)
        review = (output / "office-review.html").read_text(encoding="utf-8")
        self.assertIn("<summary>Hiring manager identity conflict <span>(2)</span></summary>", review)
        self.assertIn("&lt;M-1&gt;", review)
        self.assertIn("second-owner@example.test", review)
        self.assertIn("<strong>CSV lines</strong> 2", review)
        self.assertIn("<strong>CSV lines</strong> 3", review)

    def test_existing_bundle_survives_a_failed_new_bundle_write(self):
        result = self.process([
            ("Candidate", "person@example.test", "Plumber", "Dana", "Offer Sent", "2026-11-20", ""),
        ])
        previous = self.workspace / "previous"
        write_report_bundle(result, REPORT_DATE, previous)
        original = {path: path.read_bytes() for path in previous.rglob("*.html")}

        with self.assertRaises(FileExistsError):
            write_report_bundle(result, REPORT_DATE, previous)
        self.assertEqual({path: path.read_bytes() for path in previous.rglob("*.html")}, original)

        abandoned = self.workspace / "abandoned"
        write_text = Path.write_text
        writes = []

        def fail_second_write(path, *args, **kwargs):
            writes.append(path)
            if len(writes) == 2:
                raise OSError("simulated write failure")
            return write_text(path, *args, **kwargs)

        with patch.object(Path, "write_text", fail_second_write):
            with self.assertRaisesRegex(OSError, "simulated write failure"):
                write_report_bundle(result, REPORT_DATE, abandoned)

        self.assertEqual(len(writes), 2)
        self.assertEqual(set(self.workspace.iterdir()), {self.source, previous})
        self.assertEqual({path: path.read_bytes() for path in previous.rglob("*.html")}, original)


if __name__ == "__main__":
    unittest.main()
