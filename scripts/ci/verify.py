"""Fail closed on missing CI jobs and skipped critical tests."""

from __future__ import annotations

from collections import Counter
import json
import os
from pathlib import Path
import sys
from xml.etree import ElementTree

REQUIRED = {
    "policy",
    "r42",
    "security",
    "lint",
    "hygiene",
    "modules",
    "standalone",
    "python-tests",
    "web-tests",
    "production",
    "chat-engine",
    "desktop",
    "video-lesson-sandbox",
    "integrations",
}
OPTIONAL = {
    "import-check": "EXTENDED",
    "python-tests-windows-baseline": "WINDOWS_BASELINE",
    "multi-worker-web": "MULTI_WORKER",
}

# Every listed file must contribute passing tests. A missing runtime, deleted
# file, collection filter or module-level skip must not turn the suite green.
SUITES = {
    "backend": (
        "tests.multi_user.test_plans_and_billing",
        "tests.multi_user.test_plan_enforcement",
        "tests.multi_user.test_plan_turn_integration",
        "tests.multi_user.test_usage_metering",
        "tests.multi_user.test_billing_concurrency",
        "tests.multi_user.test_license_keys",
        "tests.multi_user.test_referrals",
        "tests.multi_user.test_stripe_billing",
        "tests.multi_user.test_team_workspaces",
        "tests.capabilities.test_audio_overview",
        "tests.api.test_public_shares",
        "tests.api.test_pro_exports",
        "tests.services.test_keypool_pro_gating",
        "tests.runtime.coordination.test_redis_integration",
        "tests.runtime.coordination.test_redis_stress",
        "tests.runtime.test_native_engine",
        "tests.cli.test_docs_contract",
        "tests.test_release_workflow_guards",
        "tests.test_ci_verification",
        "tests.ci.test_r42_routes",
        "tests.ci.test_r42_auth_guard",
        "tests.ci.test_r42_storage",
        "tests.ci.test_verify_pr_evidence",
    ),
    "integrations": (
        "tests.services.rag.test_lightrag_native_smoke",
        "tests.services.rag.test_graphrag_completion_adapter",
        "tests.services.rag.test_lightrag_roles",
        "tests.services.partners.test_matrix_delivery_retry",
        "tests.services.parsing.test_docling_content_list",
        "tests.services.session.test_token_encoding",
    ),
    "video": (
        "tests.agents.video_lesson.test_isolation",
        "tests.agents.video_lesson.test_layout_check",
    ),
}


# Limits for the default Linux profile. SDK and rendering cases run in
# dedicated jobs with their optional dependencies and no permitted skips.
# A new skipped module must never be absorbed by an unrelated skip disappearing.
BACKEND_SKIP_LIMITS = {
    "tests.agents.video_lesson.test_isolation": 16,
    "tests.agents.math_animator.test_layout_probe": 3,
    "tests.cli.test_chat_terminal": 1,
    "tests.integration.test_prompt_cache": 1,
    "tests.runtime.coordination.test_pocketbase_journal_integration": 1,
    "tests.runtime.test_launcher": 1,
    "tests.services.llm.test_codebuddy_provider": 1,
    "tests.services.parsing.test_docling_content_list": 1,
    "tests.services.parsing.test_mineru_process_lifecycle": 1,
    "tests.services.partners.test_matrix_delivery_retry": 1,
    "tests.services.rag.test_graphrag_completion_adapter": 12,
    "tests.services.rag.test_graphrag_pandas_compat": 2,
    "tests.services.rag.test_graphrag_pipeline": 3,
    "tests.services.rag.test_lightrag_native_smoke": 1,
    "tests.services.rag.test_lightrag_pipeline": 14,
    "tests.services.rag.test_lightrag_settings_wiring": 6,
    "tests.services.rag.test_lightrag_ingress": 5,
    "tests.services.rag.test_lightrag_roles": 2,
    "tests.services.rag.test_lightrag_embedding_compatibility": 1,
    "tests.services.rag.test_llamaindex_rerank": 1,
    "tests.services.rag.test_pipeline_integration.TestPipelineIntegration": 1,
    "tests.services.sandbox.test_sandbox": 1,
    "tests.services.session.test_token_encoding": 1,
}


def check_jobs(results, flags):
    problems = []
    if set(results) != REQUIRED | set(OPTIONAL):
        problems.append(f"Unexpected job set: {sorted(set(results) ^ (REQUIRED | set(OPTIONAL)))}")
    for job, state in results.items():
        if state == "skipped" and job in OPTIONAL and flags.get(OPTIONAL[job]) == "false":
            continue
        if state != "success":
            problems.append(f"{job}: {state!r}")
    return problems


def check_tests(root, suite):
    cases = list(root.iter("testcase"))
    problems = []
    for module in SUITES[suite]:
        found = [
            case
            for case in cases
            if case.get("classname", "") == module
            or case.get("classname", "").startswith(module + ".")
        ]
        if not found:
            problems.append(f"No tests collected for {module}")
    skips = Counter()
    limits = BACKEND_SKIP_LIMITS if suite == "backend" else {}
    for case in cases:
        if case.find("skipped") is not None:
            name = case.get("classname") or case.get("name")
            skips[name] += 1
            if skips[name] > limits.get(name, 0):
                problems.append(f"Skipped {name}.{case.get('name')}")
        if case.find("error") is not None or case.find("failure") is not None:
            problems.append(f"Failed {case.get('classname')}.{case.get('name')}")
    return problems


def report(lines):
    print(lines)
    if path := os.getenv("GITHUB_STEP_SUMMARY"):
        with Path(path).open("a", encoding="utf-8") as out:
            print(lines, file=out)


def main():
    if sys.argv[1:] == ["jobs"]:
        results = {
            job: detail["result"] for job, detail in json.loads(os.environ["NEEDS_JSON"]).items()
        }
        report(
            "| Check | Result |\n| --- | --- |\n"
            + "\n".join(f"| {job} | {result} |" for job, result in sorted(results.items()))
        )
        problems = check_jobs(results, os.environ)
    else:
        suite, path = sys.argv[1:]
        root = ElementTree.parse(path).getroot()
        cases = list(root.iter("testcase"))
        skipped = sum(case.find("skipped") is not None for case in cases)
        report(f"{suite} collected {len(cases)} tests, skipped {skipped}.")
        problems = check_tests(root, suite)
    if problems:
        if os.getenv("GITHUB_ACTIONS"):
            for problem in problems[:10]:
                print(
                    "::error::"
                    + problem.replace("%", "%25").replace("\r", "%0D").replace("\n", "%0A")
                )
        raise SystemExit("\n".join(problems))


if __name__ == "__main__":
    main()
