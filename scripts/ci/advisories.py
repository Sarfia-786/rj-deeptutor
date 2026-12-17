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
    found = set()
    for dep in report["dependencies"]:
        if "skip_reason" in dep:
            raise ValueError(f"Incomplete Python audit for {dep['name']}")
        for entry in dep["vulns"]:
            found.add((dep["name"], dep["version"], entry["id"]))
    return found


if __name__ == "__main__":
    findings = check(json.loads(Path(sys.argv[1]).read_text()))
    if not findings:
        raise SystemExit("pip-audit failed without a usable report")
    for item in sorted(findings):
        level = "warning" if item in INHERITED else "error"
        message = " ".join(item)
        print(f"::{level}::{message}")
        if summary := os.environ.get("GITHUB_STEP_SUMMARY"):
            with Path(summary).open("a", encoding="utf-8") as out:
                print(f"- Python advisory ({level}) {message}", file=out)
    if findings - INHERITED:
        raise SystemExit("New Python vulnerabilities detected")
