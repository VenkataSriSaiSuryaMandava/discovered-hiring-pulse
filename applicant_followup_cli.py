"""Command-line entry point for the weekly applicant follow-up workflow."""

import argparse
import sys
from collections.abc import Sequence
from datetime import date
from pathlib import Path

from applicant_followup import CSVInputError, Thresholds, process_csv
from applicant_followup_reports import write_report_bundle


def _calendar_date(value: str) -> date:
    try:
        parsed = date.fromisoformat(value)
    except ValueError:
        parsed = None
    if parsed is None or parsed.isoformat() != value:
        raise argparse.ArgumentTypeError("Enter a valid calendar date in YYYY-MM-DD format.")
    return parsed


def main(argv: Sequence[str] | None = None) -> int:
    defaults = Thresholds()
    parser = argparse.ArgumentParser(
        description="Turn a weekly applicant CSV into local HTML email drafts and private office reports.",
        allow_abbrev=False,
    )
    parser.add_argument("csv", type=Path, metavar="CSV", help="Applicant CSV export to process.")
    parser.add_argument(
        "--reporting-date", required=True, type=_calendar_date, metavar="YYYY-MM-DD",
        help="Calendar date to use when calculating days in status.",
    )
    parser.add_argument(
        "--output-dir", required=True, type=Path, metavar="FOLDER",
        help="New folder for this run. Open index.html there after processing.",
    )
    parser.add_argument(
        "--assessment-days", type=int, default=defaults.assessment_days, metavar="DAYS",
        help="Calendar days before assessment follow-up is due (default %(default)s, minimum 0).",
    )
    parser.add_argument(
        "--interview-days", type=int, default=defaults.interview_days, metavar="DAYS",
        help="Calendar days before interview request follow-up is due (default %(default)s, minimum 0).",
    )
    args = parser.parse_args(argv)
    try:
        thresholds = Thresholds(assessment_days=args.assessment_days, interview_days=args.interview_days)
    except ValueError as error:
        parser.error(str(error))

    try:
        result = process_csv(args.csv, args.reporting_date, thresholds=thresholds)
        overview = write_report_bundle(
            result, args.reporting_date, args.output_dir, thresholds=thresholds
        )
    except (CSVInputError, OSError) as error:
        print(f"Error: {error}", file=sys.stderr)
        return 1

    counts = result.counts
    print(f"Results ready for {args.reporting_date.isoformat()}.")
    print(f"Read {counts.source_rows:,} CSV records and found {counts.application_groups:,} application groups.")
    print(f"{counts.eligible_applications:,} follow-ups across {len(result.by_manager):,} manager drafts.")
    print(
        f"{counts.exception_applications:,} application groups for office review "
        f"with {counts.exception_occurrences:,} exception occurrences."
    )
    print(f"Open this file in your browser\n  {overview}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
