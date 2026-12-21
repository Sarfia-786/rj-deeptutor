"""Exercise fail-closed CI decisions, including the false green from the original stack."""

from pathlib import Path
import re
from xml.etree import ElementTree

import pytest
import yaml

from scripts.ci import advisories, coverage_gate, dependency_review, policy, verify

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
            assert "if" not in step
    assert jobs["security"]["steps"][-1]["run"] == "bash scripts/ci/security.sh"
    security = (ROOT / "scripts/ci/security.sh").read_text()
    assert 'python scripts/ci/dependency_review.py "$reports"' in security
    assert "uv lock --check" in security
    assert "bandit --quiet -c pyproject.toml -r deeptutor deeptutor_cli core" in security
    for filename in (
        "tests",
        "modules",
        "ci-standalone-verify",
        "repository-hygiene",
        "rj-deeptutor-verification-gate",
    ):
        source = (ROOT / f".github/workflows/{filename}.yml").read_text()
        for ref in re.findall(r"uses: (actions/[^\s]+)", source):
            assert re.fullmatch(r"actions/[a-z-]+@[0-9a-f]{40}", ref)
    assert "scripts/ci/verify.py jobs" in gate["steps"][-1]["run"]


def test_backend_requires_ffmpeg_before_starting_the_suite(tmp_path):
    import shutil
    import subprocess

    steps = workflow()["jobs"]["python-tests"]["steps"]
    commands = [step.get("run", "") for step in steps]
    backend = commands.index("bash scripts/ci/backend.sh")
    assert any(
        "apt-get" in run and "install" in run and "ffmpeg" in run for run in commands[:backend]
    )
    assert "tests.capabilities.test_audio_overview" in verify.SUITES["backend"]
    result = subprocess.run(
        [shutil.which("bash"), "scripts/ci/backend.sh"],
        cwd=ROOT,
        env={"PATH": str(tmp_path), "DEEPTUTOR_TEST_REDIS_URL": "redis://127.0.0.1:1"},
        capture_output=True,
        text=True,
    )
    assert result.returncode != 0
    assert "FFmpeg is required" in result.stderr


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


def test_skips_have_per_module_limits_and_cannot_shift_to_another_suite():
    root = ElementTree.Element("testsuite")
    for module in verify.SUITES["backend"]:
        ElementTree.SubElement(root, "testcase", classname=module, name="test_run")
    known = "tests.integration.test_prompt_cache"
    live = ElementTree.SubElement(root, "testcase", classname=known, name="test_live")
    ElementTree.SubElement(live, "skipped")
    assert verify.check_tests(root, "backend") == []
    extra = ElementTree.SubElement(root, "testcase", classname=known, name="test_extra")
    ElementTree.SubElement(extra, "skipped")
    assert verify.check_tests(root, "backend") == [f"Skipped {known}.test_extra"]
    extra.set("classname", "tests.another_suite")
    assert verify.check_tests(root, "backend") == ["Skipped tests.another_suite.test_extra"]


def test_replacing_specific_comparisons_with_truthiness_is_detected():
    original = "def test_denied():\n    assert result.status_code == 403\n"
    assert policy.check_file("tests/test_api.py", original, original.replace(" == 403", ""))
    for tautology in ("result == result", "'ok'", "1 == 1"):
        assert policy.check_file(
            "tests/test_api.py", original, original.replace("result.status_code == 403", tautology)
        )
    js = "it('denied', () => { expect(response.status).toBe(403) })"
    weaker = js.replace("toBe(403)", "toBeTruthy()")
    assert policy.check_file("web/tests/api.spec.ts", js, weaker)
    assert not policy.check_file("web/tests/api.spec.ts", js, js + "\n" + weaker)


def test_protection_requires_the_right_app_and_all_passing_contexts():
    import json

    from scripts.ci import protect_main

    spec = json.loads(protect_main.RULESET.read_text())
    assert spec["conditions"]["ref_name"] == {"include": ["refs/heads/main"], "exclude": []}
    assert spec["bypass_actors"] == [] and spec["enforcement"] == "active"
    rules = {rule["type"]: rule.get("parameters", {}) for rule in spec["rules"]}
    assert "pull_request" in rules and "non_fast_forward" in rules and "deletion" in rules
    required = rules["required_status_checks"]
    assert required["strict_required_status_checks_policy"]
    contexts = {c["context"] for c in required["required_status_checks"]}
    assert len(contexts) == 18
    assert "r42 / R42 PostgreSQL integration" in contexts
    for key, job in workflow()["jobs"].items():
        if key not in verify.OPTIONAL and "name" in job and "matrix" not in job["name"]:
            assert job["name"] in contexts
    checks = [
        {"app": {"id": 15368}, "status": "completed", "conclusion": "success", "name": name}
        for name in contexts
    ]
    protect_main.check_contexts(spec, checks)
    protect_main.verify_active(spec, spec)
    for change in ({"conclusion": "failure"}, {"status": "queued"}, {"app": {"id": 1}}):
        with pytest.raises(SystemExit, match="Missing"):
            protect_main.check_contexts(spec, [checks[0] | change, *checks[1:]])
    with pytest.raises(SystemExit, match="mismatch"):
        protect_main.verify_active(spec, spec | {"enforcement": "disabled"})


def test_dependency_review_catches_new_platform_versions_and_registry_changes():
    from base64 import b64encode

    registry = {"registry": "https://pypi.org/simple"}
    package = {"name": "library", "version": "1.0", "source": registry}
    before = dependency_review.packages({"package": [package]})
    after = dependency_review.packages(
        {"package": [package, package | {"version": "2.0"}, package | {"version": "3.0"}]}
    )
    assert dependency_review.requirements(after - before) == ["library==2.0\n", "library==3.0\n"]
    with pytest.raises(ValueError, match="source"):
        dependency_review.packages({"package": [package | {"source": {"git": "untrusted"}}]})
    with pytest.raises(ValueError, match="identifier"):
        dependency_review.packages({"package": [package | {"version": "1.0\n-r other.txt"}]})
    entry = {
        "resolved": "https://registry.npmjs.org/library/-/library-1.tgz",
        "integrity": "sha512-" + b64encode(bytes(64)).decode(),
    }
    dependency_review.check_npm({"packages": {"node_modules/library": entry}})
    with pytest.raises(ValueError, match="integrity"):
        dependency_review.check_npm(
            {"packages": {"node_modules/library": entry | {"integrity": ""}}}
        )
    with pytest.raises(ValueError, match="registry"):
        dependency_review.check_npm(
            {"packages": {"node_modules/library": entry | {"resolved": "file:local"}}}
        )


def test_optional_advisories_cannot_exempt_the_runtime_or_a_reintroduced_version():
    known = ("litellm", "1.100.1", "CVE-2026-114612")
    assert known in advisories.inherited("unchanged")
    assert known not in advisories.inherited("installed")
    assert not advisories.inherited("added")
    assert ("litellm", "1.100.1", "new-advisory") not in advisories.inherited("unchanged")
    with pytest.raises(ValueError, match="Incomplete"):
        advisories.check({"dependencies": []})
