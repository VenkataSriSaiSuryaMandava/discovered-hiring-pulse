"""Reproduce the sample, messy-input and performance checks from the project folder."""

import argparse
import csv
import platform
import subprocess
import sys
from html.parser import HTMLParser
from pathlib import Path
from tempfile import TemporaryDirectory
from time import perf_counter


ROOT = Path(__file__).resolve().parents[1]
SAMPLE = ROOT / "data/sample.csv"
DATE = "2026-12-07"
HEADERS = ("Candidate Name", "Email", "Job Title", "Hiring Manager", "Status", "Status Date")


class PageCounts(HTMLParser):
    def __init__(self, path):
        super().__init__()
        self.rows = self.groups = self.issues = 0
        self.in_table_body = self.in_issues = False
        self.feed(path.read_text(encoding="utf-8"))
        self.close()

    def handle_starttag(self, tag, attrs):
        if tag == "tbody":
            self.in_table_body = True
        if tag == "tr" and self.in_table_body:
            self.rows += 1
        if tag == "article":
            self.groups += 1
        if tag == "ul" and dict(attrs).get("class") == "issues":
            self.in_issues = True
        if tag == "li" and self.in_issues:
            self.issues += 1

    def handle_endtag(self, tag):
        if tag == "tbody":
            self.in_table_body = False
        if tag == "ul":
            self.in_issues = False


def run_cli(source, output):
    return subprocess.run(
        [sys.executable, "-m", "applicant_followup_cli", str(source),
         "--reporting-date", DATE, "--output-dir", str(output)],
        cwd=ROOT, capture_output=True, text=True,
    )


def check_bundle(output, drafts, groups, issues):
    actual = {
        path.name: PageCounts(path).rows for path in (output / "manager-drafts").glob("*.html")
    }
    review = PageCounts(output / "office-review.html")
    assert (output / "index.html").is_file()
    assert actual == drafts, actual
    assert (review.groups, review.issues) == (groups, issues), (review.groups, review.issues)
    for name, count in sorted(actual.items()):
        print(f"  {name} — {count:,} application rows")
    print(f"  Office review — {review.groups:,} groups, {review.issues:,} issues")


def write_csv(path, rows, headers=HEADERS):
    with path.open("w", encoding="utf-8-sig", newline="") as stream:
        writer = csv.writer(stream)
        writer.writerow(headers)
        writer.writerows(rows)


def check_sample(work):
    original = SAMPLE.read_bytes()
    output = work / "sample"
    run = run_cli(SAMPLE, output)
    run.check_returncode()
    assert SAMPLE.read_bytes() == original
    print(run.stdout, end="")
    check_bundle(output, {"001-dana-wu.html": 17, "002-mike-torres.html": 7}, 16, 17)
    overview = (output / "index.html").read_text(encoding="utf-8")
    for label, value in (
        ("Rows read from the CSV", 47), ("Applications reviewed", 44),
        ("Identical extra rows skipped", 1), ("Other rows grouped under an existing application", 2),
        ("Rejected applications", 4), ("Applications requiring no follow-up", 0),
    ):
        assert f"<td>{label}</td><td>{value}</td>" in overview, label
        print(f"  {label} — {value}")
    review = (output / "office-review.html").read_text(encoding="utf-8")
    for label, count in (
        ("Missing hiring manager", 10), ("Missing status date", 5), ("Conflicting records", 2),
    ):
        assert f"<summary>{label} <span>({count})</span></summary>" in review, label
        print(f"  {label} — {count}")
    print("  Source sample bytes preserved.")


def check_messy(work):
    source = work / "messy.csv"
    row = ("Casey, <b>Applicant</b>", "casey@example.test", "Plumber", "Dana",
           "Interview Requested", "11/29/2026", "extra", "")
    write_csv(source, [
        row, row, (*row[:2], "Installer", "Mike", "Assessment Completed", "5 Dec 2026", "extra", ""),
        ("Unknown", "unknown@example.test", "Plumber", "", "Archived", "", "", ""),
        ("Conflict", "conflict@example.test", "Plumber", "Dana", "Offer Sent", "2026-11-20", "", ""),
        ("Conflict", "conflict@example.test", "Plumber", "Mike", "Offer Sent", "2026-11-20", "", ""),
        ("Held A", "held-a@example.test", "Plumber", "Pat Lee", "Offer Sent", "2026-11-20", "", "M-1"),
        ("Held B", "held-b@example.test", "Plumber", "Pat Lee", "Offer Sent", "2026-11-20", "", "M-2"),
    ], (*HEADERS, "Unused", "Hiring Manager ID"))
    output = work / "messy"
    run = run_cli(source, output)
    run.check_returncode()
    print(run.stdout, end="")
    check_bundle(output, {"001-dana.html": 1, "002-mike.html": 1}, 4, 6)
    dana = (output / "manager-drafts/001-dana.html").read_text(encoding="utf-8")
    assert "&lt;b&gt;Applicant&lt;/b&gt;" in dana and "Installer" not in dana
    assert "conflict@example.test" not in dana
    review = (output / "office-review.html").read_text(encoding="utf-8")
    assert "<summary>Hiring manager identity conflict <span>(2)</span></summary>" in review
    for line in (8, 9):
        assert f"<strong>CSV lines</strong> {line}" in review
    print("  Both applications under the ambiguous manager name were held for private review.")
    saved = {path: path.read_bytes() for path in output.rglob("*.html")}
    assert run_cli(source, output).returncode == 1
    assert {path: path.read_bytes() for path in output.rglob("*.html")} == saved
    source.write_text(",".join(HEADERS) + "\n\"unterminated", encoding="utf-8")
    bad_output = work / "malformed"
    invalid = run_cli(source, bad_output)
    assert invalid.returncode == 1 and not bad_output.exists(), invalid.stderr
    print(invalid.stderr, end="")
    print("  Escaping, manager separation, and preservation of the earlier bundle verified.")


def benchmark(work):
    source = work / "large.csv"
    output = work / "large"
    write_csv(source, (
        (f"Applicant {index}", f"synth{index}@example.test", "Technician",
         f"Manager {index % 8 + 1}", "Assessment Completed", "2026-11-20")
        for index in range(25000)
    ))
    start = perf_counter()
    run = run_cli(source, output)
    elapsed = perf_counter() - start
    run.check_returncode()
    print(f"Machine — {platform.system()} {platform.release()} {platform.machine()}")
    print(f"Python — {platform.python_version()}")
    print(run.stdout, end="")
    assert "Read 25,000 CSV records and found 25,000 application groups." in run.stdout
    check_bundle(output, {f"{num:03d}-manager-{num}.html": 3125 for num in range(1, 9)}, 0, 0)
    print(f"Elapsed CLI and HTML generation — {elapsed:.3f} seconds")
    assert elapsed <= 10, "Generation exceeded the local 10-second target"


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("check", choices=("sample", "performance"))
    args = parser.parse_args()
    print(f"Command — python3 evidence/verify.py {args.check}")
    with TemporaryDirectory() as directory:
        work = Path(directory)
        if args.check == "sample":
            print(f"Python — {platform.python_version()}")
            print("Sample input")
            check_sample(work)
            print("\nMessy synthetic input")
            check_messy(work)
        else:
            benchmark(work)


if __name__ == "__main__":
    main()
