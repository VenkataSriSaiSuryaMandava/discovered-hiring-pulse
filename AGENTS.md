# Applicant follow-up

This project turns a weekly applicant CSV into hiring-manager email drafts and a private office-manager exception report.

- The initial Version 1 requirements and baseline are approved. Read [the definition of done](docs/definition-of-done.md) and [the decision record](docs/decisions.md) before implementation. Keep customer-confirmed requirements separate from provisional defaults, and get approval before changing business rules.
- Keep the core local and standard-library Python. Favor explicit rules, reproducible results, clear diagnostics, and minimal setup.
- Preserve applications for distinct jobs, protect manager-level access to applicant information in drafts, and describe only what the export supports.
- Test the agreed sample totals, threshold boundaries, CSV edge cases, routing isolation, and large-file performance. Record Version 1 verification and track customer pilot results separately.
