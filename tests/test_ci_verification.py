"""Exercise fail-closed CI decisions, including the false green from the original stack."""

from pathlib import Path
from xml.etree import ElementTree

import pytest
import yaml

from scripts.ci import advisories, coverage_gate, policy, verify

ROOT = Path(__file__).resolve().parents[1]


def workflow():
    return yaml.load((ROOT / ".github/workflows/tests.yml").read_text(), Loader=yaml.BaseLoader)


def test_all_pull_requests_run_the_required_checks():
    config = workflow()
    trigger = config["on"]["pull_request"]
    assert not {"branches", "paths", "branches-ignore", "paths-ignore"} & set(trigger)
    assert {"opened", "synchronize", "reopened", "edited"} <= set(trigger["types"])
    assert "merge_group" in config["on"]
    jobs = config["jobs"]
    gate = jobs["test-summary"]
    assert gate["if"] == "always()"
    assert (
        set(gate["needs"]) == set(jobs) - {"test-summary"} == verify.REQUIRED | set(verify.OPTIONAL)
    )
    for name in verify.REQUIRED:
        job = jobs[name]
        assert "if" not in job
        assert "continue-on-error" not in job
        for step in job.get("steps", []):
            assert "continue-on-error" not in step
            if "if" in step:
                assert step.get("uses") == "actions/dependency-review-action@v4"
    assert "scripts/ci/verify.py jobs" in gate["steps"][-1]["run"]


def test_gate_accepts_only_expected_opt_outs():
    results = dict.fromkeys(verify.REQUIRED, "success") | dict.fromkeys(verify.OPTIONAL, "skipped")
    flags = dict.fromkeys(verify.OPTIONAL.values(), "false")
    assert verify.check_jobs(results, flags) == []
    assert verify.check_jobs(results, flags | {"MULTI_WORKER": "true"})
    assert verify.check_jobs(results | {"multi-worker-web": "failure"}, flags)
    assert verify.check_jobs({k: v for k, v in results.items() if k != "security"}, flags)


@pytest.mark.parametrize("state", ["failure", "skipped", "cancelled", "in_progress", ""])
def test_each_mandatory_job_fails_closed(state):
    green = dict.fromkeys(verify.REQUIRED | set(verify.OPTIONAL), "success")
    for job in verify.REQUIRED:
        assert verify.check_jobs(green | {job: state}, {}) == [f"{job}: {state!r}"]


def test_junit_requires_real_execution_of_each_critical_suite():
    root = ElementTree.Element("testsuite")
    assert verify.check_tests(root, "backend")
    for module in verify.SUITES["backend"]:
        case = ElementTree.SubElement(root, "testcase", classname=module, name="test_contract")
    assert verify.check_tests(root, "backend") == []
    ElementTree.SubElement(case, "skipped")
    assert verify.check_tests(root, "backend") == [f"Skipped {module}.test_contract"]


def test_policy_rejects_removed_tests_assertions_disabling_and_stubs():
    path = "tests/test_example.py"
    original = "def test_owner():\n    assert read('other') == 403\n"
    assert not policy.check_file(path, original, original + "    assert read('owner') == 200\n")
    for change in ("", original.replace("assert ", ""), "@pytest.mark." + "skip\n" + original):
        assert policy.check_file(path, original, change)
    assert policy.check_file("web/tests/foo.spec.ts", "", "it." + "only('case',()=>{})")
    assert policy.check_file("deeptutor/feature.py", "", "def publish():\n    pass")
    assert policy.check_file(
        "deeptutor/feature.py", "", "def publish():\n    raise Not" + "ImplementedError"
    )
    assert policy.check_file(".github/workflows/tests.yml", "", "run: pytest || " + "true")


def test_template_requires_issue_and_real_evidence():
    template = (ROOT / ".github/pull_request_template.md").read_text()
    problems = policy.evidence(template)
    assert any("issue" in p for p in problems)
    for name in policy.CHECKS:
        assert any(name in p for p in problems)
    for heading in ("Acceptance evidence", "Commands and results", "Risks and exclusions"):
        assert "## " + heading in template
        assert any(heading in p for p in problems)


def test_new_advisories_and_unscanned_packages_fail():
    entry = {"name": "fixture", "version": "1", "vulns": [{"id": "fixture-advisory"}]}
    report = {"dependencies": [entry]}
    assert advisories.check(report) - advisories.INHERITED == {("fixture", "1", "fixture-advisory")}
    with pytest.raises(ValueError, match="Incomplete"):
        advisories.check({"dependencies": [{"name": "fixture", "skip_reason": "no version"}]})


def test_coverage_uses_executable_changed_lines_and_rejects_boundary_drop(monkeypatch):
    monkeypatch.delenv("GITHUB_STEP_SUMMARY", raising=False)
    diff = "+++ b/core.py\n@@ -0,0 +1,3 @@\n@@ -20 +23 @@\n"
    changes = coverage_gate.changed_lines(diff)
    assert changes == {"core.py": {1, 2, 3, 23}}
    data = {"core.py": {"executed_lines": [1, 3, 11], "missing_lines": [8, 23]}}
    assert coverage_gate.measure(data, changes) == (2, 3)
    coverage_gate.require("changed", (17, 20), 85)
    with pytest.raises(SystemExit, match="below"):
        coverage_gate.require("changed", (16, 20), 85)
    with pytest.raises(ValueError, match="No coverage"):
        coverage_gate.measure({}, changes)


def test_contributors_and_agents_receive_the_same_mandatory_guide():
    blocks = []
    for name in ("AGENTS.md", "CONTRIBUTING.md"):
        block = (
            (ROOT / name)
            .read_text()
            .split("<!-- verification-standard -->")[1]
            .split("<!-- /verification-standard -->")[0]
        )
        assert "docs-for-dev/VERIFICATION.md" in block
        assert "rj-deeptutor/issues/32" in block
        assert ".github/pull_request_template.md" in block
        blocks.append(block)
    assert blocks[0] == blocks[1]
    for template in ("bug_report", "feature_request"):
        fields = yaml.safe_load((ROOT / f".github/ISSUE_TEMPLATE/{template}.yml").read_text())[
            "body"
        ]
        field = next(item for item in fields if item.get("id") == "acceptance")
        assert field["validations"]["required"] is True


def test_changing_test_scripts_cannot_pass_as_a_dependency_update():
    original = '{"scripts":{"test":"vitest run"}}'
    assert policy.changes_test_config(
        "web/package.json", original, original.replace("vitest run", "echo ok")
    )
    assert not policy.changes_test_config(
        "web/package.json", original, '{"scripts":{"test":"vitest run"}, "version":"1.2.3"}'
    )
    assert policy.changes_test_config(
        "pyproject.toml",
        "[tool.pytest.ini_options]",
        '[tool.pytest.ini_options]\naddopts="-k none"',
    )
