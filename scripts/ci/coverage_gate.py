"""Check executable lines from coverage.py against the actual proposed merge tree."""

import json
import os
from pathlib import Path
import re
import subprocess
import sys

PROTECTED = (
    "deeptutor/multi_user/plans.py",
    "deeptutor/multi_user/usage_metering.py",
    "deeptutor/multi_user/referrals.py",
    "deeptutor/multi_user/workspaces.py",
    "deeptutor/services/billing/license_keys.py",
    "deeptutor/services/billing/stripe_client.py",
    "deeptutor/services/byok.py",
    "deeptutor/services/shares/snapshots.py",
)


def changed_lines(diff):
    paths = {}
    path = None
    for line in diff.splitlines():
        if line.startswith("diff --git "):
            path = None
        if line.startswith("+++ b/") and path is None:
            path = line[6:]
            paths[path] = set()
        hunk = re.match(r"^@@ -[0-9,]+ \+(\d+)(?:,(\d+))? @@", line)
        if hunk and path:
            start, count = hunk.groups()
            paths[path].update(range(int(start), int(start) + int(count or 1)))
    return paths


def measure(files, changes):
    hits = total = 0
    for path, numbers in changes.items():
        if path not in files:
            if numbers and path.endswith(".py"):
                raise ValueError(f"No coverage data for {path}")
            continue
        file = files[path]
        for key in ("executed_lines", "missing_lines"):
            lines = set(file[key])
            n = len(lines if numbers is None else lines.intersection(numbers))
            total += n
            if key == "executed_lines":
                hits += n
    return hits, total


def require(label, counts, floor):
    hits, total = counts
    message = f"{label} covered {hits} of {total} executable lines (minimum {floor}%)"
    print(message)
    if summary := os.getenv("GITHUB_STEP_SUMMARY"):
        with Path(summary).open("a", encoding="utf-8") as out:
            print(f"- {message}", file=out)
    if hits * 100 < floor * total:
        raise SystemExit(f"{label} is below the coverage threshold")


if __name__ == "__main__":
    files = json.loads(Path(sys.argv[1]).read_text())["files"]
    base = os.environ.get("CI_BASE", "origin/main")
    diff = subprocess.check_output(
        [
            "git",
            "diff",
            "--no-color",
            "--unified=0",
            "--diff-filter=ACMR",
            base,
            "--",
            "deeptutor/**/*.py",
            "deeptutor_cli/**/*.py",
            "deeptutor/*.py",
            "deeptutor_cli/*.py",
            "core/*.py",
            ":(exclude)deeptutor/learning/tests/**",
        ],
        text=True,
    )
    if set(PROTECTED) - set(files):
        raise SystemExit("Missing protected module coverage")
    require("Account and billing modules", measure(files, dict.fromkeys(PROTECTED)), 90)
    require("Changed Python", measure(files, changed_lines(diff)), 85)
