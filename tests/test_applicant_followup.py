import csv
import unittest
from collections import Counter
from datetime import date, timedelta
from pathlib import Path
from tempfile import TemporaryDirectory

from applicant_followup import CSVInputError, Thresholds, process_csv


HEADERS = (
    "Candidate Name",
    "Email",
    "Job Title",
    "Hiring Manager",
    "Status",
    "Status Date",
)
REPORT_DATE = date(2026, 12, 7)
IDENTITY_HEADERS = (*HEADERS, "Hiring Manager ID", "Hiring Manager Email")
SAMPLE = Path(__file__).resolve().parents[1] / "data" / "sample.csv"


def application(
    name,
    *,
    email=None,
    job="Technician",
    manager="Dana",
    status="New candidate",
    status_date="2026-11-12",
):
    return {
        "Candidate Name": name,
        "Email": f"{name}@example.com" if email is None else email,
        "Job Title": job,
        "Hiring Manager": manager,
        "Status": status,
        "Status Date": status_date,
    }


class ApplicantFollowupTests(unittest.TestCase):
    def setUp(self):
        directory = TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.export = Path(directory.name) / "applicants.csv"

    def write_export(self, records, headers=HEADERS):
        with self.export.open("w", encoding="utf-8-sig", newline="") as stream:
            writer = csv.DictWriter(stream, fieldnames=headers)
            writer.writeheader()
            writer.writerows(records)

    def assert_reconciles(self, result):
        counts = result.counts
        self.assertEqual(
            counts.source_rows,
            counts.application_groups
            + counts.suppressed_duplicates
            + counts.additional_distinct_rows,
        )
        self.assertEqual(
            counts.application_groups,
            counts.eligible_applications
            + counts.exception_applications
            + counts.rejected_applications
            + counts.no_follow_up_applications,
        )
        self.assertEqual(
            counts.eligible_applications,
            sum(len(entries) for entries in result.by_manager.values()),
        )
        self.assertEqual(counts.exception_applications, len(result.exceptions))
        self.assertEqual(
            counts.exception_occurrences,
            sum(len(group.issues) for group in result.exceptions),
        )

    def test_same_manager_name_with_conflicting_ids_holds_all_affected_rows(self):
        self.write_export([
            application("One", manager="Pat Lee") | {"Hiring Manager ID": "M-1"},
            application("Two", manager=" Pat Lee ", status="Rejected") | {"Hiring Manager ID": "M-2"},
            application("Three", manager="Pat Lee"),
            application("Unrelated", manager="Dana") | {"Hiring Manager ID": "M-1"},
        ], IDENTITY_HEADERS)
        result = process_csv(self.export, REPORT_DATE)
        self.assertEqual(list(result.by_manager), ["Dana"])
        self.assertEqual(result.counts.exception_applications, 3)
        self.assertEqual(result.counts.exception_occurrences, 3)
        self.assertEqual(
            {issue.source_rows for group in result.exceptions for issue in group.issues},
            {(2,), (3,), (4,)},
        )
        for group in result.exceptions:
            issue, = group.issues
            self.assertEqual(issue.code, "ambiguous_manager_identity")
            self.assertIn("Hiring Manager ID", issue.message)
        self.assert_reconciles(result)

    def test_same_manager_name_with_conflicting_emails_is_held(self):
        self.write_export([
            application("One", manager="Pat Lee") | {
                "Hiring Manager ID": "M-1", "Hiring Manager Email": "pat1@example.test",
            },
            application("Two", manager="Pat Lee") | {
                "Hiring Manager ID": "M-1", "Hiring Manager Email": "pat2@example.test",
            },
        ], IDENTITY_HEADERS)
        result = process_csv(self.export, REPORT_DATE)
        self.assertEqual(result.by_manager, {})
        self.assertEqual(result.counts.exception_applications, 2)
        for group in result.exceptions:
            issue, = group.issues
            self.assertEqual(issue.code, "ambiguous_manager_identity")
            self.assertIn("Hiring Manager Email", issue.message)
        self.assert_reconciles(result)

    def test_consistent_optional_manager_identity_keeps_existing_grouping(self):
        self.write_export([
            application("One") | {"Hiring Manager ID": " M-1 ", "Hiring Manager Email": "dana@example.test"},
            application("Two") | {"Hiring Manager ID": "M-1", "Hiring Manager Email": "dana@example.test"},
            application("Three") | {"Hiring Manager Email": "dana@example.test"},
        ], IDENTITY_HEADERS)
        result = process_csv(self.export, REPORT_DATE)
        self.assertEqual({app.candidate_name for app in result.by_manager["Dana"]}, {"One", "Two", "Three"})
        self.assertEqual(result.exceptions, ())
        self.assert_reconciles(result)

    def test_optional_manager_identity_can_be_absent_and_never_supplies_a_missing_name(self):
        for headers in (HEADERS, IDENTITY_HEADERS):
            with self.subTest(headers=headers):
                self.write_export([application("One"), application("Two")], headers)
                result = process_csv(self.export, REPORT_DATE)
                self.assertEqual(len(result.by_manager["Dana"]), 2)
                self.assertEqual(result.exceptions, ())

        self.write_export([application("No owner", manager="") | {
            "Hiring Manager ID": "M-1", "Hiring Manager Email": "dana@example.test",
        }], IDENTITY_HEADERS)
        result = process_csv(self.export, REPORT_DATE)
        self.assertEqual(result.by_manager, {})
        self.assertEqual(result.exceptions[0].issues[0].code, "missing_manager")
        self.assert_reconciles(result)

    def test_sample_matches_approved_baseline(self):
        result = process_csv(SAMPLE, REPORT_DATE)

        self.assertEqual(
            {
                manager: Counter(entry.status for entry in entries)
                for manager, entries in result.by_manager.items()
            },
            {
                "Dana Wu": {
                    "Assessment Completed": 4,
                    "New candidate": 1,
                    "Send Assessment": 4,
                    "Interview Scheduled": 5,
                    "Offer Sent": 3,
                },
                "Mike Torres": {
                    "Assessment Completed": 2,
                    "Interview Requested": 2,
                    "Send Assessment": 2,
                    "Interview Scheduled": 1,
                },
            },
        )
        follow_ups = [
            entry for entries in result.by_manager.values() for entry in entries
        ]
        self.assertTrue(all(entry.days_in_status > 7 for entry in follow_ups))
        self.assertEqual(sum(len(entry.reasons) == 2 for entry in follow_ups), 8)
        self.assertEqual(
            Counter(issue.code for group in result.exceptions for issue in group.issues),
            {"missing_manager": 10, "missing_status_date": 5, "conflicting_records": 2},
        )
        conflict_lines = {
            issue.source_rows
            for group in result.exceptions
            for issue in group.issues
            if issue.code == "conflicting_records"
        }
        self.assertEqual(conflict_lines, {(6, 48), (24, 25)})
        self.assertEqual(result.counts.source_rows, 47)
        self.assertEqual(result.counts.application_groups, 44)
        self.assertEqual(result.counts.suppressed_duplicates, 1)
        self.assertEqual(result.counts.additional_distinct_rows, 2)
        self.assertEqual(result.counts.eligible_applications, 24)
        self.assertEqual(result.counts.exception_applications, 16)
        self.assertEqual(result.counts.exception_occurrences, 17)
        self.assertEqual(result.counts.rejected_applications, 4)
        self.assertEqual(result.counts.no_follow_up_applications, 0)
        self.assert_reconciles(result)

    def test_default_threshold_boundaries_and_combined_reasons(self):
        stages = (
            ("assessment", "Assessment Completed", (1, 2, 3, 8)),
            ("request", "Interview Requested", (1, 2, 3)),
            ("scheduled", "Interview Scheduled", (6, 7, 8)),
            ("rejected", "Rejected", (25,)),
        )
        self.write_export(
            application(
                f"{label}-{age}",
                status=status,
                status_date=(REPORT_DATE - timedelta(days=age)).isoformat(),
            )
            for label, status, ages in stages
            for age in ages
        )

        result = process_csv(self.export, REPORT_DATE)
        entries = {entry.candidate_name: entry for entry in result.by_manager["Dana"]}
        self.assertEqual(
            {name: entry.days_in_status for name, entry in entries.items()},
            {
                "assessment-2": 2,
                "assessment-3": 3,
                "assessment-8": 8,
                "request-2": 2,
                "request-3": 3,
                "scheduled-8": 8,
            },
        )
        self.assertEqual(len(entries["assessment-8"].reasons), 2)
        self.assertIn("verify", entries["assessment-8"].suggested_action.lower())
        self.assertIn("booking", entries["request-2"].suggested_action.lower())
        self.assertIn("verify", entries["scheduled-8"].suggested_action.lower())
        self.assertNotIn("missed", entries["scheduled-8"].suggested_action.lower())
        self.assertEqual(result.counts.no_follow_up_applications, 4)
        self.assertEqual(result.counts.rejected_applications, 1)
        self.assertEqual(result.exceptions, ())
        self.assert_reconciles(result)

    def test_targeted_thresholds_can_change_independently(self):
        self.write_export(
            [
                application(
                    "assessment", status="Assessment Completed", status_date="2026-12-04"
                ),
                application("request", status="Interview Requested", status_date="2026-12-04"),
            ]
        )

        for assessment_days, interview_days, expected in (
            (3, 4, "assessment"),
            (4, 3, "request"),
        ):
            with self.subTest(assessment_days=assessment_days, interview_days=interview_days):
                result = process_csv(
                    self.export,
                    REPORT_DATE,
                    thresholds=Thresholds(
                        assessment_days=assessment_days,
                        interview_days=interview_days,
                    ),
                )
                self.assertEqual(
                    [entry.candidate_name for entry in result.by_manager["Dana"]],
                    [expected],
                )
        with self.assertRaises(ValueError):
            Thresholds(assessment_days=-1)

    def test_conflicts_never_route_and_different_jobs_stay_separate(self):
        self.write_export(
            [
                application("Multi", email=" multi@example.com ", job="Installer"),
                application(
                    "Multi", email="MULTI@example.com", job="Dispatcher", manager="Mike"
                ),
                application("Conflict", job="Installer", manager="Dana"),
                application("Conflict", job=" installer ", manager="Mike"),
                application("Mapped", job="Dispatcher", manager=" "),
            ]
        )

        result = process_csv(
            self.export,
            REPORT_DATE,
            manager_by_job={" installer ": "Backup", "DISPATCHER": "Relief"},
        )
        self.assertEqual(
            {
                manager: [(entry.candidate_name, entry.job_title) for entry in entries]
                for manager, entries in result.by_manager.items()
            },
            {
                "Dana": [("Multi", "Installer")],
                "Mike": [("Multi", "Dispatcher")],
                "Relief": [("Mapped", "Dispatcher")],
            },
        )
        (conflict,) = result.exceptions
        (issue,) = conflict.issues
        self.assertEqual(issue.code, "conflicting_records")
        self.assertEqual(issue.source_rows, (4, 5))
        self.assertEqual(
            {record.hiring_manager for record in conflict.records}, {"Dana", "Mike"}
        )
        self.assert_reconciles(result)

    def test_application_ids_distinguish_repeat_applications(self):
        record = application("Repeat")
        self.write_export(
            [
                record | {"Application ID": " AP-1 "},
                record | {"Application ID": "AP-2"},
                record | {"Application ID": "AP-1", "Hiring Manager": "Mike"},
            ],
            (*HEADERS, "Application ID"),
        )

        result = process_csv(self.export, REPORT_DATE)
        self.assertEqual(result.counts.application_groups, 2)
        (entry,) = result.by_manager["Dana"]
        self.assertEqual(entry.source_rows, (3,))
        (conflict,) = result.exceptions
        self.assertEqual({record.application_id for record in conflict.records}, {"AP-1"})
        self.assertEqual(conflict.issues[0].source_rows, (2, 4))
        self.assert_reconciles(result)

    def test_reused_application_id_across_jobs_is_held(self):
        record = application("Multi", job="Installer") | {"Application ID": "AP-1"}
        self.write_export(
            [record, record | {"Job Title": "Dispatcher"}],
            (*HEADERS, "Application ID"),
        )

        result = process_csv(self.export, REPORT_DATE)
        self.assertEqual(result.by_manager, {})
        (conflict,) = result.exceptions
        (issue,) = conflict.issues
        self.assertEqual(issue.code, "conflicting_records")
        self.assertIn("Job Title", issue.message)
        self.assertEqual(issue.source_rows, (2, 3))
        self.assertEqual(
            {record.job_title for record in conflict.records}, {"Installer", "Dispatcher"}
        )
        self.assert_reconciles(result)

    def test_blank_manager_is_only_resolved_by_approved_mapping(self):
        record = application("Unassigned")
        self.write_export([record, record | {"Hiring Manager": ""}])

        result = process_csv(self.export, REPORT_DATE)
        self.assertEqual(result.by_manager, {})
        (exception,) = result.exceptions
        (issue,) = exception.issues
        self.assertEqual((issue.code, issue.source_rows), ("missing_manager", (3,)))
        self.assert_reconciles(result)

        result = process_csv(self.export, REPORT_DATE, manager_by_job={"Technician": "Dana"})
        (entry,) = result.by_manager["Dana"]
        self.assertEqual(entry.source_rows, (2, 3))
        self.assertEqual(result.exceptions, ())
        self.assert_reconciles(result)

    def test_mixed_identity_does_not_guess_which_application_to_route(self):
        record = application("Ambiguous")
        self.write_export(
            [
                record | {"Application ID": "AP-1"},
                record | {"Application ID": "", "Hiring Manager": "Mike"},
            ],
            (*HEADERS, "Application ID"),
        )

        result = process_csv(self.export, REPORT_DATE)
        self.assertEqual(result.by_manager, {})
        self.assertEqual(result.counts.exception_applications, 2)
        self.assertEqual(
            {issue.code for group in result.exceptions for issue in group.issues},
            {"ambiguous_application_identity"},
        )
        self.assert_reconciles(result)

    def test_normalized_outcomes_are_independent_of_row_and_column_order(self):
        original = application("First", email=" FIRST@example.com ")
        original["Assessment Score"] = "95"
        variant = original | {
            "Email": "first@example.com",
            "Job Title": " technician ",
            "Status": " new CANDIDATE ",
            "Status Date": "12 Nov 2026",
            "Assessment Score": "",
        }
        slash = application("Second", status_date="11/12/2026") | {"Custom Column": "ignored"}
        records = [slash, variant, original, original]
        headers = (*HEADERS, "Assessment Score", "Custom Column")

        self.write_export(records, headers)
        first = process_csv(self.export, REPORT_DATE)
        self.write_export(reversed(records), tuple(reversed(headers)))
        # A valid final record may end at EOF instead of with a line terminator.
        self.export.write_bytes(self.export.read_bytes().removesuffix(b"\r\n"))
        second = process_csv(self.export, REPORT_DATE)

        def details(result):
            return [
                (
                    manager,
                    [
                        (
                            entry.candidate_name,
                            entry.email,
                            entry.job_title,
                            entry.status,
                            entry.status_date,
                        )
                        for entry in entries
                    ],
                )
                for manager, entries in result.by_manager.items()
            ]

        self.assertEqual(details(first), details(second))
        self.assertEqual(first.counts, second.counts)
        self.assertEqual(first.counts.suppressed_duplicates, 1)
        self.assertEqual(first.counts.additional_distinct_rows, 1)
        self.assertEqual(first.counts.eligible_applications, 2)
        self.assertTrue(
            all(entry.status_date == date(2026, 11, 12) for entry in first.by_manager["Dana"])
        )
        self.assert_reconciles(first)

    def test_row_issues_keep_original_line_numbers_and_allow_valid_rows(self):
        missing = application("Missing", manager=" ", status_date="")
        incomplete = application("", email="", job="", status="")
        self.write_export(
            [
                application("Comma,\r\nName", email="good@example.com"),
                missing,
                missing,
                application("Future", status_date="2026-12-08"),
                application("Invalid", status_date="23/11/2026"),
                application("Unknown", status="Archived"),
                incomplete,
            ]
        )

        result = process_csv(self.export, REPORT_DATE)
        (valid,) = result.by_manager["Dana"]
        self.assertEqual(valid.email, "good@example.com")
        self.assertEqual(valid.source_rows, (2,))
        self.assertEqual(
            {
                issue.code: issue.source_rows
                for group in result.exceptions
                for issue in group.issues
            },
            {
                "missing_manager": (4, 5),
                "missing_status_date": (4, 5),
                "future_status_date": (6,),
                "invalid_status_date": (7,),
                "unknown_status": (8,),
                "missing_candidate_name": (9,),
                "missing_email": (9,),
                "missing_job_title": (9,),
                "missing_status": (9,),
            },
        )
        self.assertEqual(result.counts.source_rows, 7)
        self.assertEqual(result.counts.exception_applications, 5)
        self.assertEqual(result.counts.exception_occurrences, 9)
        self.assertEqual(result.counts.suppressed_duplicates, 1)
        self.assert_reconciles(result)

    def test_header_only_is_empty_and_structural_errors_fail(self):
        self.write_export([])
        result = process_csv(self.export, REPORT_DATE)
        self.assertEqual(result.counts.source_rows, 0)
        self.assertEqual(result.by_manager, {})
        self.assertEqual(result.exceptions, ())
        self.assert_reconciles(result)

        header = ",".join(HEADERS)
        for title, content, diagnostic in (
            ("zero bytes", "", "(?i)empty"),
            ("missing header", ",".join(HEADERS[:-1]), "(?i)missing.*status date"),
            ("duplicate header", f"{header},Status Date", "(?i)duplicate.*status date"),
            ("malformed quote", f'{header}\n"unclosed', "(?i)line 2"),
            ("wrong record width", f"{header}\nName,only-two-values", "(?i)line 2"),
        ):
            with self.subTest(title=title):
                self.export.write_text(content, encoding="utf-8", newline="")
                with self.assertRaisesRegex(CSVInputError, diagnostic):
                    process_csv(self.export, REPORT_DATE)


if __name__ == "__main__":
    unittest.main()
