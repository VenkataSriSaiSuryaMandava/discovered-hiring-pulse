# Hiring Pulse

Hiring Pulse turns a weekly applicant CSV into one email draft per hiring manager and a private list of records the office needs to review. It helps the office manager find applications that may need attention and prepare follow-up emails.

## Set up and try the sample

1. Have Python **3.12 or newer** installed. The tests passed on **3.12.16, 3.13.3, and 3.14.1**. If you need Python installed, ask your IT contact. Hiring Pulse only uses tools included with Python.
2. Unzip or copy the project folder to your computer. Open Terminal or PowerShell in the folder containing this README.
3. Check your Python version and run the example using the included synthetic CSV.

```sh
python3 --version
python3 -m applicant_followup_cli data/sample.csv --reporting-date 2026-12-07 --output-dir output/sample-demo
```

If PowerShell recognizes `py -3` in place of `python3`, check `py -3 --version` and use `py -3` in the commands below. Open `output/sample-demo/index.html` from your file browser. You should see 17 follow-ups for Dana Wu, 7 for Mike Torres, and 16 applications for office review.

## Run the weekly export

1. Export the current applicant list as a UTF-8 CSV. Store it in a private folder outside the project. The example below uses a folder named **Hiring Pulse Private** in your home folder.
2. From the project folder, run this command. Replace the CSV filename, reporting date, and results folder with the values for your weekly export. Keep the quotation marks around paths with spaces.

```sh
python3 -m applicant_followup_cli "$HOME/Hiring Pulse Private/applicants-2026-12-14.csv" --reporting-date 2026-12-14 --output-dir "$HOME/Hiring Pulse Private/results-2026-12-14"
```

3. Open the `index.html` file in the new results folder. Start with **Private office review**. For entries with missing or conflicting information, use the listed CSV lines to find the records and check them in the hiring system. Correct the source, export again, and choose a new results folder if you rerun.
4. Open each manager’s draft. Applications with the most days in their current status appear first. Use **Copy Subject** and **Copy Email Body**, then paste each into a new email. If your browser blocks copying, select the subject or body and use your browser’s Copy command. Check the recipient, content, and formatting before sending.

## Follow-up timing

The default is two calendar days for **Assessment Completed** and **Interview Requested**. To change either timing, add flags such as `--assessment-days 3 --interview-days 4` to your run command. The number is the first day that counts. A separate rule flags recognized active statuses after more than seven calendar days. Drafts ask managers to verify contact, booking, or an interview outcome.

## If something looks wrong

| What you see | What to do |
| --- | --- |
| Python is missing or older than 3.12 | Ask IT to install a supported version. Open a new terminal and check the version again. |
| The output path already exists | Choose a new results folder, such as one ending in `-rerun1`. Previous reports are preserved. |
| The CSV cannot be read | Check that the file is a UTF-8 comma-separated export with its original column headings. Check the error for a CSV line number. |
| A date looks wrong | Check the reporting date and the status date in the export. Slash dates are read as US month/day/year. ISO dates such as `2026-12-07` are also supported. |
| An owner is blank or the report flags a hiring manager identity conflict | Check the listed CSV lines and confirm the owner in the hiring system. Correct the export before rerunning. Leave unknown owners blank so they go to office review. |
| An application appears again next week | Each run reads the current export. Applications that still qualify can reappear. Verify any outreach or booking before acting. |

With manager names alone, Hiring Pulse cannot distinguish two people with the same name. If the export includes optional `Hiring Manager ID` or `Hiring Manager Email` columns, conflicting values under one name send all applications for that name to private office review. Confirm the recipient before sending each draft.

When application IDs are absent, separate applications with the same email and job title can be grouped together. If the CSV reader reports a field-size error, ask for a fresh export without oversized notes or other unused text fields.

Keep real applicant files and complete report bundles in a private folder **outside the source repository**. Share only the draft content intended for the verified recipient. The overview and office-review report are for office staff.

A manual paste check in **Gmail using Chrome on macOS** preserved the table structure, headings, background colors, candidate information, follow-up reasons, elapsed days, and suggested actions. No email was sent. Check the pasted draft in your email client before sending.

## Run the tests

```sh
python3 -m unittest discover -s tests -v
```

For the design decisions and verification evidence, see the [project write-up](docs/write-up.md).
