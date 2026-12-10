"""Process an applicant CSV into manager follow-ups and private exceptions."""

import csv
import re
from collections import defaultdict
from collections.abc import Mapping
from dataclasses import dataclass
from datetime import date, datetime
from pathlib import Path


_REQUIRED_HEADERS = (
    "Candidate Name", "Email", "Job Title", "Hiring Manager", "Status", "Status Date",
)
_MANAGER_IDENTITY_HEADERS = ("Hiring Manager ID", "Hiring Manager Email")
_RECOGNIZED_HEADERS = {
    name.casefold(): name
    for name in (*_REQUIRED_HEADERS, "Application ID", *_MANAGER_IDENTITY_HEADERS)
}

_ACTIONS = {
    "New candidate": "Review the application and decide the next step.",
    "Send Assessment": "Check whether the assessment was sent and send it if needed.",
    "Assessment Completed": "Verify contact and follow up if needed.",
    "Interview Requested": "Verify booking and send a reminder if still unbooked.",
    "Interview Scheduled": "Verify the scheduled interview date or outcome.",
    "Offer Sent": "Check the offer response and follow up if needed.",
}
_REJECTED = "Rejected"
_STATUS_LABELS = {status.casefold(): status for status in (*_ACTIONS, _REJECTED)}

_ISO_DATE = re.compile(r"([0-9]{4})-([0-9]{2})-([0-9]{2})")
_SLASH_DATE = re.compile(r"([0-9]{1,2})/([0-9]{1,2})/([0-9]{4})")
_MONTH_NAME_DATE = re.compile(r"([0-9]{1,2})\s+([A-Za-z]{3})\s+([0-9]{4})")
_MONTH_NUMBERS = {
    name: number
    for number, name in enumerate("jan feb mar apr may jun jul aug sep oct nov dec".split(), 1)
}

_ISSUE_MESSAGES = {
    "missing_candidate_name": "Supply the candidate name.",
    "missing_email": "Supply the candidate email.",
    "missing_job_title": "Supply the job title.",
    "missing_manager": "Confirm which hiring manager owns the application.",
    "missing_status": "Supply the current application status.",
    "unknown_status": "Confirm how to handle the unrecognized application status.",
    "missing_status_date": "Confirm the status date. Days in status are unknown.",
    "invalid_status_date": "Correct the status date. Days in status are unknown.",
    "future_status_date": "Check the status date and reporting date. Days in status are unknown.",
    "ambiguous_application_identity": (
        "Verify the application ID. The same email and job appear with and without an ID."
    ),
}

ApplicationKey = tuple[str, ...]


class CSVInputError(ValueError):
    """The file could not be read as a complete applicant export."""


@dataclass(frozen=True)
class Thresholds:
    """Calendar days at which the targeted follow-up rules start."""

    assessment_days: int = 2
    interview_days: int = 2

    def __post_init__(self) -> None:
        for name in ("assessment_days", "interview_days"):
            days = getattr(self, name)
            if type(days) is not int or days < 0:
                raise ValueError(f"{name} must be a nonnegative integer.")


@dataclass(frozen=True)
class SourceRecord:
    """A distinct CSV record and the starting line of each exact copy."""

    source_rows: tuple[int, ...]
    candidate_name: str
    email: str
    job_title: str
    hiring_manager: str
    status: str
    status_date: str
    parsed_status_date: date | None
    application_id: str
    hiring_manager_id: str = ""
    hiring_manager_email: str = ""


@dataclass(frozen=True)
class Issue:
    code: str
    message: str
    source_rows: tuple[int, ...]


@dataclass(frozen=True)
class ApplicationException:
    application_key: ApplicationKey | None
    records: tuple[SourceRecord, ...]
    issues: tuple[Issue, ...]


@dataclass(frozen=True)
class FollowUp:
    application_key: ApplicationKey
    candidate_name: str
    email: str
    job_title: str
    status: str
    status_date: date
    days_in_status: int
    reasons: tuple[str, ...]
    suggested_action: str
    source_rows: tuple[int, ...]


@dataclass(frozen=True)
class Reconciliation:
    """Counts for CSV records, application outcomes, and issue occurrences.

    Additional distinct rows are nonduplicate records beyond the first in a
    group. An exception occurrence counts once per issue code per group.
    """

    source_rows: int
    application_groups: int
    suppressed_duplicates: int
    additional_distinct_rows: int
    eligible_applications: int
    exception_applications: int
    exception_occurrences: int
    rejected_applications: int
    no_follow_up_applications: int


@dataclass(frozen=True)
class ProcessingResult:
    by_manager: dict[str, tuple[FollowUp, ...]]
    exceptions: tuple[ApplicationException, ...]
    counts: Reconciliation


def _header_positions(header: list[str]) -> dict[str, int]:
    positions = {}
    for position, value in enumerate(header):
        name = _RECOGNIZED_HEADERS.get(value.strip().casefold())
        if name is None:
            continue
        if name in positions:
            raise CSVInputError(f"Duplicate CSV column {name!r}.")
        positions[name] = position
    missing = [name for name in _REQUIRED_HEADERS if name not in positions]
    if missing:
        raise CSVInputError(f"Missing required CSV columns ({', '.join(missing)}).")
    return positions


def _read_records(path: str | Path) -> list[SourceRecord]:
    lines_by_values: dict[tuple[str, ...], list[int]] = defaultdict(list)
    try:
        with open(path, encoding="utf-8-sig", newline="") as stream:
            reader = csv.reader(stream, strict=True)
            try:
                header = next(reader, None)
                if header is None:
                    raise CSVInputError("The CSV is empty. Export a file with column headers.")
                positions = _header_positions(header)
                line = reader.line_num + 1
                for cells in reader:
                    if cells:
                        if len(cells) != len(header):
                            raise CSVInputError(
                                f"CSV record starting on line {line} has {len(cells)} fields. "
                                f"Expected {len(header)}."
                            )
                        lines_by_values[tuple(cells)].append(line)
                    line = reader.line_num + 1
            except csv.Error as error:
                raise CSVInputError(f"Malformed CSV near line {reader.line_num} ({error}).") from error
    except UnicodeDecodeError as error:
        raise CSVInputError("The export must be a UTF-8 encoded CSV.") from error
    except OSError as error:
        raise CSVInputError(f"Could not read the CSV ({error}).") from error

    records = []
    for cells, lines in lines_by_values.items():
        values = {name: cells[position].strip() for name, position in positions.items()}
        status = values["Status"]
        status_date = values["Status Date"]
        records.append(SourceRecord(
            source_rows=tuple(lines),
            candidate_name=values["Candidate Name"],
            email=values["Email"],
            job_title=values["Job Title"],
            hiring_manager=values["Hiring Manager"],
            status=_STATUS_LABELS.get(status.casefold(), status),
            status_date=status_date,
            parsed_status_date=_parse_date(status_date),
            application_id=values.get("Application ID", ""),
            hiring_manager_id=values.get("Hiring Manager ID", ""),
            hiring_manager_email=values.get("Hiring Manager Email", ""),
        ))
    return records


def _parse_date(value: str) -> date | None:
    if match := _ISO_DATE.fullmatch(value):
        year, month, day = map(int, match.groups())
    elif match := _SLASH_DATE.fullmatch(value):
        month, day, year = map(int, match.groups())
    elif match := _MONTH_NAME_DATE.fullmatch(value):
        day_text, month_text, year_text = match.groups()
        day, month, year = int(day_text), _MONTH_NUMBERS.get(month_text.casefold(), 0), int(year_text)
    else:
        return None
    try:
        return date(year, month, day)
    except ValueError:
        return None


def _fallback_key(record: SourceRecord) -> tuple[str, str] | None:
    if record.email and record.job_title:
        return record.email.casefold(), record.job_title.casefold()
    return None


def _record_order(record: SourceRecord) -> tuple:
    # Display values come before line numbers so the representative survives input reordering.
    return (
        record.candidate_name, record.email, record.job_title, record.hiring_manager,
        record.status, record.status_date, record.hiring_manager_id, record.hiring_manager_email,
        record.source_rows,
    )


def _application_groups(
    records: list[SourceRecord],
) -> tuple[
    list[tuple[ApplicationKey | None, tuple[SourceRecord, ...]]],
    set[tuple[str, str]],
]:
    keyed: dict[ApplicationKey, list[SourceRecord]] = defaultdict(list)
    unkeyed = []
    fallback_with_id = set()
    fallback_without_id = set()
    for record in records:
        fallback = _fallback_key(record)
        if record.application_id:
            keyed["id", record.application_id].append(record)
            if fallback is not None:
                fallback_with_id.add(fallback)
        elif fallback is not None:
            keyed[("email_job", *fallback)].append(record)
            fallback_without_id.add(fallback)
        else:
            unkeyed.append(record)

    groups: list[tuple[ApplicationKey | None, tuple[SourceRecord, ...]]] = [
        (key, tuple(sorted(members, key=_record_order))) for key, members in sorted(keyed.items())
    ]
    groups.extend((None, (record,)) for record in sorted(unkeyed, key=_record_order))
    return groups, fallback_with_id & fallback_without_id


def _manager_mapping(manager_by_job: Mapping[str, str] | None) -> dict[str, str]:
    managers = {}
    for job, value in (manager_by_job or {}).items():
        title, manager = job.strip().casefold(), value.strip()
        if not title or not manager:
            raise ValueError("Manager routing requires a nonblank job title and manager.")
        if managers.setdefault(title, manager) != manager:
            raise ValueError(f"Manager routing has conflicting mappings for {job.strip()!r}.")
    return managers


def _manager_identity_conflicts(records: list[SourceRecord]) -> dict[str, tuple[str, ...]]:
    """Find contradictions in the export without assigning ownership from optional fields."""
    values_by_name: dict[str, dict[str, set[str]]] = defaultdict(lambda: defaultdict(set))
    for record in records:
        if not record.hiring_manager:
            continue
        for header, value in zip(
            _MANAGER_IDENTITY_HEADERS, (record.hiring_manager_id, record.hiring_manager_email),
        ):
            if value:
                values_by_name[record.hiring_manager][header].add(value)

    conflicts = {}
    for name, fields in values_by_name.items():
        conflicting_fields = tuple(
            header for header in _MANAGER_IDENTITY_HEADERS if len(fields.get(header, ())) > 1
        )
        if conflicting_fields:
            conflicts[name] = conflicting_fields
    return conflicts


def _record_issues(
    record: SourceRecord, manager: str, reporting_date: date,
) -> list[str]:
    required = (
        ("missing_candidate_name", record.candidate_name),
        ("missing_email", record.email),
        ("missing_job_title", record.job_title),
        ("missing_manager", manager),
        ("missing_status", record.status),
        ("missing_status_date", record.status_date),
    )
    issues = [code for code, value in required if not value]
    if record.status and record.status.casefold() not in _STATUS_LABELS:
        issues.append("unknown_status")
    status_date = record.parsed_status_date
    if record.status_date and status_date is None:
        issues.append("invalid_status_date")
    if status_date is not None and status_date > reporting_date:
        issues.append("future_status_date")
    return issues


def _conflicting_fields(
    records: tuple[SourceRecord, ...], managers: list[str],
) -> tuple[str, ...]:
    if len(records) == 1:
        return ()
    facts = (
        ("Candidate Name", {record.candidate_name.casefold() for record in records} - {""}),
        ("Email", {record.email.casefold() for record in records} - {""}),
        ("Job Title", {record.job_title.casefold() for record in records} - {""}),
        ("Hiring Manager", set(managers) - {""}),
        ("Status", {record.status.casefold() for record in records} - {""}),
        ("Status Date", {record.parsed_status_date for record in records} - {None}),
    )
    return tuple(field for field, values in facts if len(values) > 1)


def _review_group(
    records: tuple[SourceRecord, ...],
    managers: list[str],
    reporting_date: date,
    ambiguous_fallbacks: set[tuple[str, str]],
    manager_conflicts: dict[str, tuple[str, ...]],
) -> tuple[Issue, ...]:
    issue_lines: dict[str, list[int]] = defaultdict(list)
    manager_conflict_fields = set()
    manager_conflict_lines = []
    for record, manager in zip(records, managers):
        for code in _record_issues(record, manager, reporting_date):
            issue_lines[code].extend(record.source_rows)
        if _fallback_key(record) in ambiguous_fallbacks:
            issue_lines["ambiguous_application_identity"].extend(record.source_rows)
        if manager in manager_conflicts:
            manager_conflict_fields.update(manager_conflicts[manager])
            manager_conflict_lines.extend(record.source_rows)

    issues = [
        Issue(code, _ISSUE_MESSAGES[code], tuple(sorted(lines))) for code, lines in issue_lines.items()
    ]
    if manager_conflict_fields:
        labels = " and ".join(
            header for header in _MANAGER_IDENTITY_HEADERS if header in manager_conflict_fields
        )
        issues.append(Issue(
            "ambiguous_manager_identity",
            f"The same hiring manager name has conflicting {labels} values in this export. "
            "Confirm ownership in the hiring system before sharing this application.",
            tuple(sorted(manager_conflict_lines)),
        ))
    fields = _conflicting_fields(records, managers)
    if fields:
        issues.append(Issue(
            "conflicting_records",
            f"Review conflicting application values for {', '.join(fields)}.",
            _source_lines(records),
        ))
    return tuple(sorted(issues, key=lambda issue: issue.code))


def _source_lines(records: tuple[SourceRecord, ...]) -> tuple[int, ...]:
    return tuple(sorted(line for record in records for line in record.source_rows))


def _follow_up_reasons(status: str, days: int, thresholds: Thresholds) -> tuple[str, ...]:
    reasons = []
    if status == "Assessment Completed" and days >= thresholds.assessment_days:
        reasons.append("Assessment follow-up is due.")
    if status == "Interview Requested" and days >= thresholds.interview_days:
        reasons.append("Interview request follow-up is due.")
    if days > 7:
        reasons.append("More than seven days in the current status.")
    return tuple(reasons)


def process_csv(
    path: str | Path,
    reporting_date: date,
    *,
    thresholds: Thresholds = Thresholds(),
    manager_by_job: Mapping[str, str] | None = None,
) -> ProcessingResult:
    """Evaluate the export as of reporting_date without writing any output files.

    A supplied job-to-manager mapping fills blank owners only. A CSVInputError
    prevents a partial result. Application-level issues stay in exceptions.
    """
    if not isinstance(reporting_date, date) or isinstance(reporting_date, datetime):
        raise ValueError("The reporting date must be a calendar date.")
    approved_managers = _manager_mapping(manager_by_job)
    records = _read_records(path)
    manager_conflicts = _manager_identity_conflicts(records)
    groups, ambiguous_fallbacks = _application_groups(records)
    follow_ups: dict[str, list[FollowUp]] = defaultdict(list)
    exceptions = []
    rejected = 0
    no_follow_up = 0
    for key, members in groups:
        managers = [
            record.hiring_manager or approved_managers.get(record.job_title.casefold(), "")
            for record in members
        ]
        issues = _review_group(members, managers, reporting_date, ambiguous_fallbacks, manager_conflicts)
        if issues:
            exceptions.append(ApplicationException(key, members, issues))
            continue

        representative = members[0]
        if representative.status == _REJECTED:
            rejected += 1
            continue

        status_date = representative.parsed_status_date
        assert key is not None and status_date is not None
        days = (reporting_date - status_date).days
        reasons = _follow_up_reasons(representative.status, days, thresholds)
        if not reasons:
            no_follow_up += 1
            continue

        follow_ups[managers[0]].append(FollowUp(
            application_key=key,
            candidate_name=representative.candidate_name,
            email=representative.email,
            job_title=representative.job_title,
            status=representative.status,
            status_date=status_date,
            days_in_status=days,
            reasons=reasons,
            suggested_action=_ACTIONS[representative.status],
            source_rows=_source_lines(members),
        ))

    by_manager = {manager: tuple(entries) for manager, entries in sorted(follow_ups.items())}
    source_rows = sum(len(record.source_rows) for record in records)
    counts = Reconciliation(
        source_rows=source_rows,
        application_groups=len(groups),
        suppressed_duplicates=source_rows - len(records),
        additional_distinct_rows=len(records) - len(groups),
        eligible_applications=sum(len(entries) for entries in by_manager.values()),
        exception_applications=len(exceptions),
        exception_occurrences=sum(len(group.issues) for group in exceptions),
        rejected_applications=rejected,
        no_follow_up_applications=no_follow_up,
    )
    return ProcessingResult(by_manager, tuple(exceptions), counts)
