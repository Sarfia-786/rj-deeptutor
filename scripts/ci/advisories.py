"""Reject new Python advisories and report inherited risk in the job summary."""

import json
import os
from pathlib import Path
import sys

# Exact pre-existing findings, no package-wide exceptions. The application uses
# symmetric JWT keys. PageIndex still depends on the discontinued PyPDF2 package.
INHERITED = {
    ("ecdsa", "0.19.2", "PYSEC-2026-1325"),
    ("pypdf2", "3.0.1", "PYSEC-2026-1835"),
    ("python-jose", "3.5.0", "PYSEC-2026-4298"),
}


def check(report):
    if not report.get("dependencies"):
        raise ValueError("Incomplete Python audit: no dependency results")
    found = set()
    for dep in report["dependencies"]:
        if "skip_reason" in dep:
            raise ValueError(f"Incomplete Python audit for {dep['name']}")
        for entry in dep["vulns"]:
            found.add((dep["name"], dep["version"], entry["id"]))
    return found


def inherited(profile):
    if profile == "added":
        return set()
    if profile == "installed":
        return INHERITED
    if profile != "unchanged":
        raise ValueError("Unknown audit profile")
    # Only pre-existing lock entries outside the installed profile can match
    # these optional GraphRAG and pre-3.11.5 pins. Never accept a reintroduction.
    data = json.loads(Path(__file__).with_name("optional-lock-findings.json").read_text())
    return INHERITED | {
        (*pin.split("=="), advisory) for pin, entries in data.items() for advisory in entries
    }


if __name__ == "__main__":
    filename, profile, status = sys.argv[1:]
    findings = check(json.loads(Path(filename).read_text()))
    if status != "0" and not findings:
        raise SystemExit("pip-audit failed without a usable report")
    baseline = inherited(profile)
    for item in sorted(findings):
        level = "warning" if item in baseline else "error"
        message = " ".join(item)
        print(f"::{level}::{profile} {message}")
        if summary := os.environ.get("GITHUB_STEP_SUMMARY"):
            with Path(summary).open("a", encoding="utf-8") as out:
                print(f"- Python advisory ({profile}, {level}) {message}", file=out)
    if findings - baseline:
        raise SystemExit("New Python vulnerabilities detected")
