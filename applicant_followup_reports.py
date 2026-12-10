"""Write a local HTML bundle from a completed applicant follow-up run."""

import re
from collections import defaultdict
from collections.abc import Iterable
from datetime import date
from html import escape
from os.path import lexists
from pathlib import Path
from tempfile import TemporaryDirectory

from applicant_followup import FollowUp, ProcessingResult, Thresholds


_OFFICE_CSS = """
* { box-sizing: border-box; }
body {
  margin: 0; background: #f4f6f9; color: #182538;
  font: 1rem/1.55 system-ui, sans-serif;
}
main { max-width: 70rem; margin: 0 auto; padding: clamp(1rem, 4vw, 3rem); }
h1, h2, p { margin: 0 0 .75rem; }
h1 { font-size: clamp(1.75rem, 5vw, 2.35rem); line-height: 1.15; }
h2 { font-size: 1.25rem; line-height: 1.3; }
a { color: #164a83; text-underline-offset: .16em; overflow-wrap: anywhere; }
a:focus-visible, [tabindex]:focus-visible { outline: 3px solid #164a83; outline-offset: 3px; }
.card {
  background: #fff; border: 1px solid #d5dee8; border-radius: .5rem;
  margin-block: 1.25rem; padding: clamp(1rem, 3vw, 1.5rem);
}
.brand { color: #164a83; font-weight: 750; letter-spacing: .02em; }
.metrics, .draft-links {
  display: grid; grid-template-columns: repeat(auto-fit, minmax(min(100%, 13rem), 1fr));
  gap: .75rem; padding: 0; margin: 1.25rem 0; list-style: none;
}
.metrics li, .draft-links a, .review-link {
  display: block; background: #fff; border: 1px solid #c6d0dc; border-radius: .5rem; padding: .85rem 1rem;
}
.metrics strong { display: block; color: #14375c; font-size: 1.8rem; line-height: 1.2; }
.draft-links a, .review-link { font-weight: 700; }
.draft-links span, .review-link span { display: block; font-weight: 400; }
.private-note { border-left: 4px solid #a65b1c; background: #fff5e8; padding: .65rem .85rem; }
.issue-summary details { border-top: 1px solid #d5dee8; padding: .6rem 0; }
.issue-summary summary { cursor: pointer; font-weight: 700; }
.issue-summary ul { margin-block: .5rem; }
.issues { padding-left: 1.25rem; }
.issues li + li { margin-top: .4rem; }
.issues + .table-scroll { margin-top: 1rem; }
article:target { outline: 3px solid #164a83; scroll-margin-top: 1rem; }
.rules { display: flex; flex-wrap: wrap; gap: .75rem 2rem; margin: 0; }
.rules dt { font-weight: 650; }
.rules dd { margin: .15rem 0 0; }
.table-scroll { overflow-x: auto; }
table { border-collapse: collapse; width: 100%; }
td, th {
  border-bottom: 1px solid #d5dee8; padding: .5rem .65rem;
  text-align: left; vertical-align: top; overflow-wrap: anywhere;
}
th { background: #eaf0f7; }
.reconciliation td:last-child, .reconciliation th:last-child {
  text-align: right; font-variant-numeric: tabular-nums;
}
"""

_EMAIL_FONT = "font-family:Arial,Helvetica,sans-serif;font-size:14px;line-height:1.5;color:#182538;"
_EMAIL_CELL = (
    "border:1px solid #c6d0dc;padding:10px;vertical-align:top;text-align:left;"
    "word-wrap:break-word;overflow-wrap:anywhere;"
)
_DRAFT_CSS = """
body { background: #f4f6f9; }
.brand { color: #164a83; font-weight: 750; }
.controls { margin: 1rem 0; display: flex; flex-wrap: wrap; gap: .6rem; }
button {
  color: #fff; background: #164a83; border: 1px solid #164a83;
  border-radius: .35rem; padding: .5rem .9rem; font: inherit; font-weight: 700; cursor: pointer;
}
button:focus-visible, [tabindex]:focus-visible { outline: 3px solid #164a83; outline-offset: 3px; }
#email-body table { min-width: 48rem; }
"""

_COPY_SCRIPT = """
(() => {
  const subject = document.getElementById("email-subject");
  const body = document.getElementById("email-body");
  const status = document.getElementById("copy-status");

  async function copy(element, rich, label) {
    status.textContent = "";
    const text = element.innerText.trim();
    if (rich && navigator.clipboard?.write && typeof ClipboardItem !== "undefined") {
      try {
        await navigator.clipboard.write([new ClipboardItem({
          "text/html": new Blob([element.outerHTML], {type: "text/html"}),
          "text/plain": new Blob([text], {type: "text/plain"})
        })]);
        status.textContent = "Email body copied with formatting.";
        return;
      } catch {
        // A local file or browser policy may block formatted clipboard access.
      }
    }
    if (navigator.clipboard?.writeText) {
      try {
        await navigator.clipboard.writeText(text);
        status.textContent = label + (rich ? " copied as plain text." : " copied.");
        return;
      } catch {
        // Leave the text available to copy with the browser's Copy command.
      }
    }
    const selection = window.getSelection();
    if (selection) {
      const range = document.createRange();
      range.selectNodeContents(element);
      selection.removeAllRanges();
      selection.addRange(range);
      status.textContent = label + " selected. Use your browser’s Copy command, then paste into your email.";
    } else {
      status.textContent = "Select the " + label.toLowerCase() + " manually, then use your browser’s Copy command.";
    }
  }

  const subjectButton = document.getElementById("copy-subject");
  subjectButton.addEventListener("click", () => copy(subject, false, "Subject"));
  subjectButton.hidden = false;
  const bodyButton = document.getElementById("copy-body");
  bodyButton.addEventListener("click", () => copy(body, true, "Email body"));
  bodyButton.hidden = false;
})();
"""

_ISSUE_LABELS = {
    "missing_candidate_name": "Missing candidate name",
    "missing_email": "Missing candidate email",
    "missing_job_title": "Missing job title",
    "missing_manager": "Missing hiring manager",
    "missing_status": "Missing current status",
    "unknown_status": "Unrecognized current status",
    "missing_status_date": "Missing status date",
    "invalid_status_date": "Invalid status date",
    "future_status_date": "Future status date",
    "conflicting_records": "Conflicting records",
    "ambiguous_application_identity": "Application ID needs verification",
    "ambiguous_manager_identity": "Hiring manager identity conflict",
}


def _document(title: str, content: str, *, css: str = "") -> str:
    styles = f"<style>{css}</style>" if css else ""
    return f"""<!doctype html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>{escape(title)}</title>
{styles}
</head>
<body>
{content}
</body>
</html>
"""


def _table(
    headers: tuple[str, ...], rows: Iterable[tuple[str, ...]], *, email: bool = False,
) -> str:
    table_style = ' style="width:100%;border-collapse:collapse;"' if email else ""
    header_style = f' style="{_EMAIL_FONT}{_EMAIL_CELL}background:#eaf0f7;"' if email else ""
    cell_style = f' style="{_EMAIL_FONT}{_EMAIL_CELL}"' if email else ""
    widths = (24, 13, 13, 20, 8, 22)
    columns = ""
    if email:
        columns = "<colgroup>" + "".join(f'<col style="width:{width}%;">' for width in widths) + "</colgroup>"
    heading = "".join(f'<th scope="col"{header_style}>{escape(label)}</th>' for label in headers)
    body_rows = []
    for row in rows:
        cells = []
        for value in row:
            content = escape(value).replace("\n", "<br>")
            cells.append(f"<td{cell_style}>{content}</td>")
        body_rows.append(f"<tr>{''.join(cells)}</tr>")
    body = "\n".join(body_rows)
    return f"<table{table_style}>{columns}<thead><tr>{heading}</tr></thead><tbody>\n{body}\n</tbody></table>"


def _overview(
    result: ProcessingResult, reporting_date: date, thresholds: Thresholds, drafts: dict[str, str],
) -> str:
    counts = result.counts
    reconciliation = _table(
        ("Measure", "Count"),
        (
            ("Rows read from the CSV", f"{counts.source_rows:,}"),
            ("Applications reviewed", f"{counts.application_groups:,}"),
            ("Identical extra rows skipped", f"{counts.suppressed_duplicates:,}"),
            ("Other rows grouped under an existing application", f"{counts.additional_distinct_rows:,}"),
            ("Applications eligible for follow-up", f"{counts.eligible_applications:,}"),
            ("Application groups for office review", f"{counts.exception_applications:,}"),
            ("Exception occurrences", f"{counts.exception_occurrences:,}"),
            ("Rejected applications", f"{counts.rejected_applications:,}"),
            ("Applications requiring no follow-up", f"{counts.no_follow_up_applications:,}"),
        ),
    )
    if drafts:
        links = "".join(
            f'<li><a href="{escape(filename)}">{escape(manager)}'
            f'<span>{len(result.by_manager[manager]):,} follow-ups</span></a></li>\n'
            for manager, filename in drafts.items()
        )
        draft_links = f'<ul class="draft-links" role="list">{links}</ul>'
    else:
        draft_links = "<p>This run has zero eligible applications.</p>"

    return _document("Hiring Pulse | Weekly overview", f"""
<main>
  <p class="brand">Hiring Pulse</p>
  <h1>Weekly applicant follow-up</h1>
  <p>Reporting date <time datetime="{reporting_date.isoformat()}">{reporting_date.isoformat()}</time></p>
  <ul class="metrics" role="list" aria-label="Weekly summary">
    <li><strong>{counts.application_groups:,}</strong> Applications reviewed</li>
    <li><strong>{counts.eligible_applications:,}</strong> Eligible follow-ups</li>
    <li><strong>{counts.exception_applications:,}</strong> Applications requiring office review</li>
    <li><strong>{len(drafts):,}</strong> Hiring managers with follow-ups</li>
  </ul>
  <section class="card">
    <h2>Office review</h2>
    <a class="review-link" href="office-review.html">Open private office review
      <span>{counts.exception_applications:,} applications to review</span>
    </a>
  </section>
  <section class="card">
    <h2>Hiring-manager email drafts</h2>
    <ol>
      <li>Review the office items and check each hiring manager’s draft.</li>
      <li>Copy the subject and email body into a new email.</li>
      <li>Check the recipient and pasted content, then send the email from your email app.</li>
    </ol>
    <p>Keep this overview and the office-review report private.</p>
    {draft_links}
  </section>
  <section class="card">
    <h2>Applied follow-up thresholds</h2>
    <dl class="rules">
      <div><dt>Assessment completed</dt><dd>At least {thresholds.assessment_days:,} calendar days</dd></div>
      <div><dt>Interview requested</dt><dd>At least {thresholds.interview_days:,} calendar days</dd></div>
      <div><dt>Recognized active status</dt><dd>More than 7 calendar days</dd></div>
    </dl>
  </section>
  <section class="card reconciliation">
    <h2>Reconciliation</h2>
    {reconciliation}
    <p>An application group can have more than one exception.</p>
  </section>
</main>""", css=_OFFICE_CSS)


def _manager_draft(manager: str, entries: tuple[FollowUp, ...], reporting_date: date) -> str:
    date_text = reporting_date.isoformat()
    subject = f"Applicant follow-up for {manager} ({date_text})"
    ordered = sorted(entries, key=lambda entry: (
        -entry.days_in_status,
        entry.candidate_name.casefold(),
        entry.job_title.casefold(),
        entry.email.casefold(),
        entry.application_key,
    ))
    applications = _table(
        ("Candidate and email", "Job title", "Current status", "Follow-up reasons", "Days in status",
         "Suggested next action"),
        (
            (f"{entry.candidate_name}\n{entry.email}", entry.job_title, entry.status,
             "\n".join(entry.reasons), str(entry.days_in_status), entry.suggested_action)
            for entry in ordered
        ),
        email=True,
    )
    return _document(f"Hiring Pulse | {subject}", f"""
<main style="{_EMAIL_FONT}max-width:76rem;margin:24px auto;padding:0 12px;overflow-wrap:anywhere;">
  <p class="brand" style="margin:0 0 6px;">Hiring Pulse</p>
  <h1 style="font-size:26px;margin:0 0 8px;">Email draft for {escape(manager)}</h1>
  <p style="margin:0 0 8px;"><strong>{len(entries):,}</strong> applications requiring follow-up</p>
  <p style="margin:0 0 8px;"><strong>Subject</strong> <span id="email-subject">{escape(subject)}</span></p>
  <div class="controls">
    <button type="button" id="copy-subject" hidden>Copy Subject</button>
    <button type="button" id="copy-body" hidden>Copy Email Body</button>
  </div>
  <p style="margin:0 0 12px;">Paste the subject and body separately. You can also select each manually and use your browser’s Copy command.</p>
  <p id="copy-status" role="status" style="margin:0 0 12px;"></p>
  <section id="email-body" aria-label="Email body" style="{_EMAIL_FONT}background:#fff;padding:16px;border:1px solid #c6d0dc;">
    <p style="margin:0 0 12px;">Hi {escape(manager)},</p>
    <p style="margin:0 0 12px;">Please review the {len(entries):,} applications below for the {date_text} reporting date, starting with the longest wait in the current status.</p>
    <div style="overflow-x:auto;" role="region" aria-label="Applications for follow-up" tabindex="0">
      {applications}
    </div>
  </section>
</main>
<script>{_COPY_SCRIPT}</script>""", css=_DRAFT_CSS)


def _csv_lines(lines: tuple[int, ...]) -> str:
    return ", ".join(str(line) for line in lines)


def _office_review(result: ProcessingResult, reporting_date: date) -> str:
    sections = []
    issue_groups = defaultdict(list)
    for index, group in enumerate(result.exceptions, 1):
        names = sorted({record.candidate_name for record in group.records if record.candidate_name})
        jobs = sorted({record.job_title for record in group.records if record.job_title})
        heading = f"{' / '.join(names) or 'Missing candidate name'} — {' / '.join(jobs) or 'Missing job title'}"
        anchor = f"review-{index}"
        for issue in group.issues:
            issue_groups[issue.code].append((anchor, heading))
        issues = "\n".join(
            f"<li><strong>{escape(_ISSUE_LABELS.get(issue.code, 'Application issue'))}</strong> "
            f"{escape(issue.message)} <strong>CSV lines</strong> {_csv_lines(issue.source_rows)}</li>"
            for issue in group.issues
        )
        show_manager_identity = any(issue.code == "ambiguous_manager_identity" for issue in group.issues)
        columns = ("CSV lines", "Candidate and email", "Job title", "Hiring manager", "Current status",
                   "Status date", "Application ID")
        if show_manager_identity:
            columns += ("Hiring Manager ID", "Hiring Manager Email")
        records = _table(
            columns,
            (
                (
                    _csv_lines(record.source_rows),
                    f"{record.candidate_name or 'Missing name'}\n{record.email or 'Missing email'}",
                    record.job_title or "Missing",
                    record.hiring_manager or "Missing",
                    record.status or "Missing",
                    record.status_date or "Missing",
                    record.application_id or "—",
                ) + (
                    (record.hiring_manager_id or "—", record.hiring_manager_email or "—")
                    if show_manager_identity else ()
                )
                for record in group.records
            ),
        )
        sections.append(f"""
<article class="card" id="{anchor}" tabindex="-1">
  <h2>{escape(heading)}</h2>
  <ul class="issues">{issues}</ul>
  <div class="table-scroll" role="region" aria-label="Source records" tabindex="0">{records}</div>
</article>""")
    summaries = []
    for code, affected in sorted(issue_groups.items(), key=lambda item: (-len(item[1]), item[0])):
        label = _ISSUE_LABELS.get(code, "Application issue")
        links = "".join(f'<li><a href="#{anchor}">{escape(heading)}</a></li>' for anchor, heading in affected)
        summaries.append(
            f"<details><summary>{escape(label)} <span>({len(affected):,})</span></summary>"
            f"<ul>{links}</ul></details>"
        )
    summary = "".join(summaries) or "<p>There are no exceptions for this run.</p>"
    groups = result.counts.exception_applications
    occurrences = result.counts.exception_occurrences
    return _document("Hiring Pulse | Private office review", f"""
<main>
  <p class="brand">Hiring Pulse</p>
  <p><a href="index.html">Back to overview</a></p>
  <h1>Private office review</h1>
  <p class="private-note"><strong>Office staff only.</strong> Keep this page private when sharing hiring-manager drafts.</p>
  <p>{groups:,} application groups for review with {occurrences:,} exception occurrences.</p>
  <p>Reporting date {reporting_date.isoformat()}. CSV line numbers include the header and identify the start of each record.</p>
  <section class="card issue-summary">
    <h2>Issues by type</h2>
    <p>Expand a type to jump to an application. Use the source lines to verify the records and correct the export before rerunning.</p>
    {summary}
  </section>
  {''.join(sections)}
</main>""", css=_OFFICE_CSS)


def _require_new_destination(path: Path) -> None:
    if lexists(path):
        raise FileExistsError(f"Output path already exists at {path}. Choose a new output folder.")


def write_report_bundle(
    result: ProcessingResult,
    reporting_date: date,
    output_dir: str | Path,
    *,
    thresholds: Thresholds = Thresholds(),
) -> Path:
    """Publish a new bundle and return its overview path after every page is ready."""
    destination = Path(output_dir).absolute()
    _require_new_destination(destination)
    destination.parent.mkdir(parents=True, exist_ok=True)

    with TemporaryDirectory(prefix=".applicant-followup-", dir=destination.parent) as staging:
        bundle = Path(staging) / "bundle"
        bundle.mkdir(mode=0o700)
        draft_dir = bundle / "manager-drafts"
        draft_dir.mkdir()
        drafts = {}
        for index, (manager, entries) in enumerate(sorted(result.by_manager.items()), 1):
            slug = re.sub(r"[^a-z0-9]+", "-", manager.casefold()).strip("-")[:40].rstrip("-")
            filename = f"{index:03d}-{slug or 'manager'}.html"
            drafts[manager] = f"manager-drafts/{filename}"
            (draft_dir / filename).write_text(
                _manager_draft(manager, entries, reporting_date), encoding="utf-8"
            )
        (bundle / "office-review.html").write_text(
            _office_review(result, reporting_date), encoding="utf-8"
        )
        (bundle / "index.html").write_text(
            _overview(result, reporting_date, thresholds, drafts), encoding="utf-8"
        )

        _require_new_destination(destination)
        # Both paths are on the same filesystem. An existing nonempty bundle cannot be replaced.
        bundle.rename(destination)
    return destination / "index.html"
