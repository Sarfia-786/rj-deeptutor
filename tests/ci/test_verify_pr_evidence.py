"""Positive and negative regression tests for scripts/ci/verify_pr_evidence.py."""

from __future__ import annotations

import json
from pathlib import Path

from scripts.ci.verify_pr_evidence import (
    main,
    validate_diff,
    validate_pr_body,
    validate_test_report,
)

VALID_PR_BODY = """
## Issue and scope
Part of #28 (R42-F01..R42-F05)

## Acceptance evidence
Before-fix negative test failed with 401/403; after fix all positive and negative tests pass.

## Commands and results
pytest tests/ci -q -> 10 passed, 0 failed, 0 skipped.

## Risks and exclusions
No external secrets committed.

## Mandatory verification
- [x] **Criteria** Verified.
- [x] **Regression** Negative paths covered.
"""


def test_valid_pr_body_passes() -> None:
    assert validate_pr_body(VALID_PR_BODY) == []


def test_pr_body_rejects_closes_master_tracker_and_unchecked_items() -> None:
    bad = VALID_PR_BODY.replace("Part of #28", "Closes #28").replace("- [x]", "- [ ]")
    errs = validate_pr_body(bad)
    assert any("Closes #28" in e for e in errs)
    assert any("unchecked checklist" in e for e in errs)


def test_pr_body_preserves_saas_and_split_trackers() -> None:
    for number in (116, 117):
        reference = f"Resolves #{number}"
        errors = validate_pr_body(VALID_PR_BODY.replace("Part of #28", reference))
        assert any(reference in error for error in errors)


def test_pr_body_rejects_missing_negative_proof() -> None:
    bad = """
## Issue and scope
Part of #29
## Acceptance evidence
Works cleanly.
## Commands and results
All green.
## Risks and exclusions
None.
## Mandatory verification
- [x] Done
"""
    errs = validate_pr_body(bad)
    assert any("negative-case" in e for e in errs)


def test_diff_validator_catches_skips_spoofed_headers_and_placeholder_hashes() -> None:
    clean_diff = """
+++ b/deeptutor/api/routers/sample.py
+import hashlib
+digest = hashlib.sha256(b"data").hexdigest()
"""
    assert validate_diff(clean_diff) == []

    bad_diff = """
+++ b/deeptutor/api/routers/sample.py
+roles = request.headers.get("x-actor-roles")
+digest = hashlib.md5(b"weak").hexdigest()
+fnv = fnv1a("bad")
+++ b/.github/workflows/ci.yml
+        continue-on-error: true
"""
    errs = validate_diff(bad_diff)
    assert len(errs) == 4


def test_test_report_validator_enforces_nonzero_pass_zero_fail_zero_skip(tmp_path: Path) -> None:
    good = tmp_path / "good.json"
    good.write_text(
        json.dumps({"summary": {"total": 12, "passed": 12, "failed": 0, "skipped": 0}}),
        encoding="utf-8",
    )
    assert validate_test_report(good) == []
    assert main(["--test-report", str(good)]) == 0

    skipped = tmp_path / "skipped.json"
    skipped.write_text(
        json.dumps({"summary": {"total": 5, "passed": 4, "failed": 0, "skipped": 1}}),
        encoding="utf-8",
    )
    assert any("skipped" in e for e in validate_test_report(skipped))
    assert main(["--test-report", str(skipped)]) == 1

    empty = tmp_path / "empty.json"
    empty.write_text(
        json.dumps({"summary": {"total": 0, "passed": 0, "failed": 0, "skipped": 0}}),
        encoding="utf-8",
    )
    assert any(">=1 executed passing test" in e for e in validate_test_report(empty))
