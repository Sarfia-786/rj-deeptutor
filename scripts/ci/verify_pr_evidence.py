#!/usr/bin/env python3
"""Fail-closed PR evidence, diff security, and JSON test report validator for rj-deeptutor."""

from __future__ import annotations

import argparse
import json
from pathlib import Path
import re
import sys

MASTER_TRACKER_ISSUES = {"4", "28", "29", "32", "116", "117"}

REQUIRED_PR_SECTIONS = (
    "## Issue and scope",
    "## Acceptance evidence",
    "## Commands and results",
    "## Risks and exclusions",
    "## Mandatory verification",
)

AUTO_CLOSE_RE = re.compile(
    r"\b(?:close|closes|closed|fix|fixes|fixed|resolve|resolves|resolved)\s+#(\d+)\b",
    re.IGNORECASE,
)

NEGATIVE_PROOF_RE = re.compile(
    r"\b(negative|before[- ]fix|regression|fail(?:ed|ure)?|401|403|409|429|reject(?:ed)?)\b",
    re.IGNORECASE,
)

FORBIDDEN_DIFF_PATTERNS: tuple[tuple[str, re.Pattern[str]], ...] = (
    (
        "skipped_or_focused_test",
        re.compile(
            r"\b(?:pytest\.mark\.skip|it\.skip|test\.skip|describe\.skip|it\.only|test\.only)\b"
        ),
    ),
    (
        "continue_on_error_true",
        re.compile(r"continue-on-error\s*:\s*true", re.IGNORECASE),
    ),
    (
        "unresolved_todo_fixme",
        re.compile(r"\b(?:TODO|FIXME)\b"),
    ),
    (
        "non_crypto_placeholder_hash",
        re.compile(r"\b(?:fnv1a|hashlib\.md5)\b", re.IGNORECASE),
    ),
)

SPOOFABLE_HEADER_RE = re.compile(
    r"""headers\.get\(\s*["']x-(?:actor-roles|actor-permissions|actor-id)["']""",
    re.IGNORECASE,
)


def validate_pr_body(text: str) -> list[str]:
    errors: list[str] = []
    for section in REQUIRED_PR_SECTIONS:
        if section not in text:
            errors.append(f"Missing required PR section: {section}")

    unchecked = re.findall(r"^\s*-\s*\[\s\]\s+.+$", text, re.MULTILINE)
    if unchecked:
        errors.append(f"Found {len(unchecked)} unchecked checklist item(s) in PR body.")

    for m in AUTO_CLOSE_RE.finditer(text):
        issue_num = m.group(1)
        if issue_num in MASTER_TRACKER_ISSUES:
            errors.append(
                f"Forbidden auto-close keyword '{m.group(0)}' on master tracker issue #{issue_num}; use 'Part of #{issue_num}'."
            )

    if not NEGATIVE_PROOF_RE.search(text):
        errors.append("PR body missing negative-case or before-fix verification proof.")

    return errors


def validate_diff(diff_text: str) -> list[str]:
    errors: list[str] = []
    current_file = ""
    for line in diff_text.splitlines():
        if line.startswith("+++ b/"):
            current_file = line[6:].strip()
            continue
        if not line.startswith("+") or line.startswith("+++"):
            continue
        added = line[1:]
        is_test_or_validator = (
            current_file.startswith("tests/")
            or current_file.endswith("_test.py")
            or current_file.endswith(".test.ts")
            or current_file.endswith("verify_pr_evidence.py")
            or current_file.startswith("docs/")
            or current_file.endswith(".md")
        )
        if is_test_or_validator:
            continue

        for name, pat in FORBIDDEN_DIFF_PATTERNS:
            if pat.search(added):
                errors.append(
                    f"{current_file}: forbidden pattern '{name}' in added line: {added.strip()[:100]}"
                )

        if current_file.startswith("deeptutor/api/routers/") and SPOOFABLE_HEADER_RE.search(added):
            errors.append(
                f"{current_file}: spoofable raw identity/role header read in API router: {added.strip()[:100]}"
            )
    return errors


def validate_test_report(report_path: Path) -> list[str]:
    errors: list[str] = []
    if not report_path.exists():
        return [f"Test report file not found: {report_path}"]
    try:
        data = json.loads(report_path.read_text(encoding="utf-8"))
    except Exception as exc:
        return [f"Invalid JSON test report: {exc}"]

    summary = data.get("summary", data)
    total = int(summary.get("total", summary.get("numTotalTests", 0)))
    passed = int(summary.get("passed", summary.get("numPassedTests", 0)))
    failed = int(summary.get("failed", summary.get("numFailedTests", 0)))
    skipped = int(summary.get("skipped", summary.get("numPendingTests", 0)))
    errored = int(summary.get("error", summary.get("errors", 0)))

    if (
        min(total, passed, failed, skipped, errored) < 0
        or total != passed + failed + skipped + errored
    ):
        errors.append("Inconsistent test counts.")
    if total <= 0 or passed <= 0:
        errors.append(
            f"Test report must contain >=1 executed passing test (total={total}, passed={passed})."
        )
    if failed > 0:
        errors.append(f"Test report contains {failed} failed test(s).")
    if errored > 0:
        errors.append(f"Test report contains {errored} errored test(s).")
    if skipped > 0:
        errors.append(f"Test report contains {skipped} skipped test(s); skips are forbidden.")
    return errors


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Fail-closed PR evidence and test report validator."
    )
    parser.add_argument("--pr-body", type=Path, help="Path to PR body Markdown file")
    parser.add_argument("--diff", type=Path, help="Path to unified git diff file")
    parser.add_argument("--test-report", type=Path, help="Path to JSON test report file")
    args = parser.parse_args(argv)

    if not args.pr_body and not args.diff and not args.test_report:
        print(
            "ERROR: At least one of --pr-body, --diff, or --test-report must be provided.",
            file=sys.stderr,
        )
        return 2

    errors: list[str] = []
    if args.pr_body:
        if not args.pr_body.exists():
            errors.append(f"PR body file not found: {args.pr_body}")
        else:
            errors.extend(validate_pr_body(args.pr_body.read_text(encoding="utf-8")))
    if args.diff:
        if not args.diff.exists():
            errors.append(f"Diff file not found: {args.diff}")
        else:
            errors.extend(validate_diff(args.diff.read_text(encoding="utf-8")))
    if args.test_report:
        errors.extend(validate_test_report(args.test_report))

    if errors:
        for err in errors:
            print(f"FAILED: {err}", file=sys.stderr)
        return 1

    print("PASSED: PR evidence, diff security, and test report checks all green.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
