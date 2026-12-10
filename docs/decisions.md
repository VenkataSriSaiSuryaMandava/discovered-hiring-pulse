# Decision record

## Approved Version 1 decisions

- Use standard-library Python locally to keep setup and maintenance small. Generate HTML drafts and a private exception report. The office manager reviews, addresses, and sends emails.
- Use configurable thresholds and verification language. Hold conflicting records for manual review until the customer confirms the authoritative status policy. The [definition of done](definition-of-done.md) distinguishes customer requirements from Version 1 rules.

## Approved provisional assumptions

These defaults are approved for Version 1 and its synthetic sample baseline. Customer validation is pending.

- Start both targeted follow-up thresholds at two calendar days. Day two qualifies.
- Calculate calendar-day age from the supplied Monday export date and `Status Date`. Support ISO dates, English day–abbreviated-month–year dates, and US month/day/year slash dates. Use one slash convention per export. A blank, invalid, or future date has unknown age and goes to office review.
- Use an application ID if available. For this sample, use trimmed, case-normalized email plus trimmed, case-normalized job title. Repeat applications and different requisitions with the same title can collide under this fallback. Avoid selecting the newest row automatically.
- Treat `New candidate`, `Send Assessment`, `Assessment Completed`, `Interview Requested`, `Interview Scheduled`, and `Offer Sent` as active. Send unknown statuses to office review. Use the manager on the record or a customer-approved mapping. Hold records with missing routing or insufficient identity for office review. Assessment score is optional and omitted from reports.
- Keep reports stateless between runs. Entries still eligible the following week will reappear. Use a fresh results folder to avoid mixing drafts from different runs.

## Source limitations and customer questions

- The export has no contact or booking history. Which source fields or workflow guarantees establish either outcome, including actions taken outside the hiring system?
- Can the export provide stable application and requisition IDs? What does `Status Date` measure, is the slash convention always US, and how are reapplications, reopened applications, and conflicting rows represented?
- Who owns Electrician applications? Every Electrician row in the sample lacks a manager. Confirm routing and how the office manager identifies recipients.
- Confirm the active status list, especially offer follow-up, the handling of repeated weekly entries, and the office computer and email client for the pilot.

## Post-review decisions

- **Manager privacy safeguard.** The optional `Hiring Manager ID` and `Hiring Manager Email` columns can reveal a conflict in a display name. For each trimmed, otherwise exact manager name, compare the nonblank values within each field after trimming surrounding whitespace. Multiple distinct IDs or email addresses hold all applications under that name for private review, including rows with blank identifiers. This deliberately favors review over trusting either field or splitting a draft. Case-only differences in an identifier can trigger review. Optional values never fill a blank owner, establish a recipient, or change grouping for a name without a detectable conflict. Confirm source field semantics before using an identifier for routing. Identical names remain indistinguishable when the export lacks identifying information.
- **Tkinter deferred.** Some installed Python builds could import Tkinter while the default build could not. A desktop launcher would need a compatible interpreter, a reliable launch method, and testing on the customer's operating system. Keep the CLI for this submission and revisit it if the pilot shows that terminal use is a barrier.

## Sample baseline

Expected results for Monday, December 7, 2026, using the above assumptions and the existing manager assignments.

| Draft | Assessment completed | Interview requested | New candidate | Send assessment | Interview scheduled | Offer sent | Applications |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| Dana Wu | 4 | 0 | 1 | 4 | 5 | 3 | 17 |
| Mike Torres | 2 | 2 | 0 | 2 | 1 | 0 | 7 |
| Total | 6 | 2 | 1 | 6 | 6 | 3 | 24 |

All 24 draft applications meet the general age rule. Eight of those also meet a targeted rule and appear once each. The sample contains no application that tests the exact two-day boundary.

The 47 source rows yield 44 application groups. Of those, 24 go to manager drafts, 16 to office review, and 4 are rejected. One extra exact-duplicate row is suppressed, and each of the two conflicting groups contains one additional source row.

The 16 office-review groups contain 17 exception occurrences: 10 missing managers, 5 missing dates, and 2 status conflicts. One application has both a missing manager and a missing date. The duplicate is counted separately as a suppressed source row.
