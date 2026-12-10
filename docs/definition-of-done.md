# Definition of done

## Customer problem and scope

The office manager at a 60-person home services company spends about two hours each Monday reviewing an applicant export and preparing separate emails for hiring managers. The tool turns that export into drafts for manual review and sending, and gives the office manager a private report for records needing correction or verification.

## Customer-confirmed requirements

Accept a weekly CSV, identify candidates who may need follow-up after assessment or interview invitation, and flag applications that have stayed in the same status for more than a week. Provide a separate, review-ready report per manager with candidate details, reason, elapsed days, and a suggested action. Handle incomplete, duplicate, conflicting, empty, and large exports with clear feedback. A new user should be able to run the tool within 10 minutes.

## Approved Version 1 rules

| Trigger | Suggested action |
| --- | --- |
| `Assessment Completed` reaches its configured threshold | Verify contact and follow up if needed. |
| `Interview Requested` reaches its configured threshold | Verify booking and send a reminder if still unbooked. |
| A recognized active status is more than seven calendar days old | Review the current stage and take the appropriate action. For `Interview Scheduled`, verify the scheduled date or outcome. |
| `Rejected` | Exclude from follow-up. |

Keep one draft entry per application and include every applicable reason. Preserve applications to different jobs, consolidate exact duplicates, and hold conflicting records for manual review. Describe contact and booking as checks unless the source establishes the outcome.

The [decision record](decisions.md#approved-provisional-assumptions) defines the provisional thresholds, active-status list, date interpretation, and application identity strategy for Version 1.

## Expected deliverables

- A local standard-library Python runner that accepts the CSV, a reporting date, and configurable thresholds.
- A separate HTML email draft for each manager with qualifying entries. Include a subject, candidate name and email, job title, reason, days in status, and suggested next action.
- A private office-manager exception report with actionable reasons, source row references, and counts that reconcile to the input.
- A README with setup, a sample run, the weekly workflow, and guidance on reading the outputs.
- Automated tests and recorded verification evidence for the Version 1 acceptance checks.
- A short note on future improvements and what another customer would need to configure or validate before reuse.

## Version 1 acceptance criteria

- **Sample reconciliation.** Match the agreed fixture counts in the [decision record](decisions.md#sample-baseline). Test the day before, on, and after each threshold. The targeted rule includes day two, and the general rule starts on day eight.
- **CSV reliability.** Handle BOM, CRLF, quoted values, reordered headers, extra columns, and missing final newline. Use the supported date formats and report blank, invalid, or future dates. A header-only export reports zero records. A zero-byte file, missing or duplicate required headers, or malformed file produces a clear error. Row-level exceptions allow valid applications to continue. A failed run leaves previous results intact.
- **Identity and privacy.** Verify exact duplicates, conflicting statuses, distinct jobs for the same candidate, unknown statuses, and missing owners. Each draft contains only that manager’s eligible applications. Exception details stay in the private report. Escape input text in HTML.
- **Performance and setup.** Time a 25,000-row synthetic export through draft generation, targeting 10 seconds or less on the documented test machine. Check that a first-time user can produce and preview a sample draft within 10 minutes using the README.

## Future customer pilot

Compare results with the office manager’s review of two Monday exports and resolve discrepancies. Check runtime on the office computer and verify that drafts paste cleanly into the customer’s email client. Measure weekly review and email preparation against the proposed 15-minute target. Customer testing and time savings remain unverified.
