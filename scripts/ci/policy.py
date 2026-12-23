"""Inspect proposed changes with the target branch's policy, before executing project code."""

from __future__ import annotations

import ast
from collections import Counter
import difflib
import json
import os
from pathlib import Path
import re
import subprocess
import sys

CHECKS = ("criteria", "regression", "risk", "evidence", "review")
CODE = (".py", ".ts", ".tsx", ".js", ".jsx", ".mjs", ".cjs")
TEST = re.compile(r"(^|/)(tests?|__tests__)/|\.(?:spec|audit|test)\.")
SKIP = re.compile(
    r"\b(?:pytest\.(?:mark\.)?(?:skip(?:if)?|xfail|importorskip)|(?:it|test|describe)(?:\.describe)?\.(?:only|skip|todo|fixme|fail)|(?:xit|xdescribe|fit|fdescribe)|unittest\.skip\w*)\b"
)
JS_TEST = re.compile(r"""(?:^|\s)(?:test|it)\(\s*['"\x60]([^'"\x60\n]+)""")
JS_ASSERTION = re.compile(r"\b(?:expect(?:\.poll|\.soft)?\s*\(|(?:assert|ok)\s*[.(])")
STUB = re.compile(
    r"""(?:throw new Error\(\s*['"](?:not implemented|todo|placeholder)|\b(?:NotImplementedError|TODO_IMPLEMENT)\b|=>\s*\{\s*/[/*]\s*TODO)""",
    re.I,
)
SUPPRESS = re.compile(
    r"(?:#\s*(?:pragma:\s*no (?:cover|branch)|noqa|nosec|type:\s*ignore)|//\s*(?:@ts-(?:ignore|nocheck)|eslint-disable)|(?:istanbul|v8) ignore|gitleaks:\s*allow)"
)
GUARDED = (
    ".github/workflows/",
    ".github/actions/",
    "scripts/ci/",
    ".github/CODEOWNERS",
    ".github/pull_request_template.md",
    "scripts/check_",
    "web/scripts/",
    "web/vitest.config.",
    "web/playwright.config.",
    ".gitleaks",
    "ci/",
    "tests/ci/",
    ".coveragerc",
    "pytest.ini",
    "conftest.py",
    "tests/conftest.py",
    "web/tests/setup/",
    "web/eslint.config.",
    "web/.dependency-cruiser",
    "web/tsconfig",
    "ruff.toml",
    ".ruff.toml",
    "tests/test_ci_verification.py",
    "CODEOWNERS",
)


def evidence(body):
    problems = []
    body = re.sub(r"<!--.*?-->", "", body, flags=re.S)
    if not re.search(r"(?:^|\s)#\d+\b|github\.com/[\w.-]+/[\w.-]+/issues/\d+", body):
        problems.append("Link the issue or tracker item")
    for name in CHECKS:
        if not re.search(rf"^- \[[xX]\] \*\*{name}\*\*", body, re.I | re.M):
            problems.append(f"Complete the {name} checkbox in the PR template")
    for heading in ("Acceptance evidence", "Commands and results", "Risks and exclusions"):
        section = re.search(rf"^## {heading}\s*\n(.*?)(?=^## |\Z)", body, re.M | re.S | re.I)
        value = section[1].strip() if section else ""
        if len(value) < 24 or re.search(r"\b(TODO|TBD|FIXME)\b", value, re.I):
            problems.append(f"Provide concrete evidence under {heading}")
    return problems


def changed_lines(before, after):
    return [
        line[1:]
        for line in difflib.unified_diff(before.splitlines(), after.splitlines(), n=0)
        if line.startswith("+") and not line.startswith("+++")
    ]


def python_tests(text):
    signatures = Counter()
    for node in ast.walk(ast.parse(text)):
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)) and node.name.startswith(
            "test_"
        ):
            signatures["test " + node.name] += 1
            for check in ast.walk(node):
                if isinstance(check, ast.Assert):
                    signatures["assertion in " + node.name] += 1
                    if isinstance(check.test, ast.Compare):
                        signatures["comparison in " + node.name] += 1
                if isinstance(check, ast.Call):
                    name = ast.unparse(check.func).split(".")[-1]
                    if name.startswith("assert") or name in {"raises", "warns"}:
                        signatures["assertion in " + node.name] += 1
    return signatures


def js_tests(text):
    signatures = Counter()
    tests = list(JS_TEST.finditer(text))
    for index, match in enumerate(tests):
        title = match[1]
        end = tests[index + 1].start() if index + 1 < len(tests) else len(text)
        body = text[match.end() : end]
        signatures["test " + title] += 1
        signatures["assertions in " + title] += len(JS_ASSERTION.findall(body))
        signatures["exact matches in " + title] += len(
            re.findall(
                r"\.(?:toBe|toEqual|toStrictEqual|toHaveBeenCalledWith|strictEqual|deepStrictEqual|equal|deepEqual)\s*\(",
                body,
            )
        )
    return signatures


def changes_test_config(path, before, after):
    if not before or not after:
        return True
    if path.endswith("package.json"):
        return json.loads(before).get("scripts") != json.loads(after).get("scripts")
    if path == "pyproject.toml":
        import tomllib

        old = tomllib.loads(before).get("tool", {})
        new = tomllib.loads(after).get("tool", {})
        return any(old.get(k) != new.get(k) for k in ("pytest", "coverage", "ruff", "bandit"))
    return False


def check_file(path, before, after):
    problems = []
    added = "\n".join(changed_lines(before, after))
    testing = bool(TEST.search(path))
    if path.endswith(CODE) and SUPPRESS.search(added):
        problems.append("new suppression directive")
    if path.startswith(".github/") and path.endswith((".yml", ".yaml")):
        if re.search(
            r"continue-on-error:\s*true|(?:pytest|npm (?:test|run)|ruff).*(?:\|\|\s*true|;\s*exit 0)",
            added,
        ):
            problems.append("check failure suppressed")
    if not path.endswith(CODE):
        return problems
    if testing:
        if before and not after:
            return problems + ["test file removed"]
        if SKIP.search(added):
            problems.append("new skipped, expected-failure, or focused test")
        if re.search(
            r"(?m)^\s*assert\s+(?:True|1)\s*$|expect\((?:true|1)\)\.toBe\((?:true|1)\)|\.not\.toBeUndefined\(\)\s*//\s*placeholder",
            added,
        ):
            problems.append("vacuous assertion")
        if path.endswith(".py"):
            old_assertions = {
                ast.dump(n.test) for n in ast.walk(ast.parse(before)) if isinstance(n, ast.Assert)
            }
            for node in ast.walk(ast.parse(after)):
                if not isinstance(node, ast.Assert) or ast.dump(node.test) in old_assertions:
                    continue
                expr = node.test
                if isinstance(expr, ast.Constant) and bool(expr.value):
                    problems.append("constant assertion")
                if (
                    isinstance(expr, ast.Compare)
                    and len(expr.ops) == 1
                    and isinstance(expr.ops[0], (ast.Eq, ast.Is))
                    and isinstance(expr.left, (ast.Name, ast.Constant))
                    and ast.dump(expr.left) == ast.dump(expr.comparators[0])
                ):
                    problems.append("self-comparison assertion")
            if python_tests(before) - python_tests(after):
                problems.append("removed test or reduced per-test assertions")
        elif js_tests(before) - js_tests(after) or len(JS_ASSERTION.findall(after)) < len(
            JS_ASSERTION.findall(before)
        ):
            problems.append("removed test or reduced assertions")
    elif path.startswith(("deeptutor/", "deeptutor_cli/", "web/", "packages/", "apps/")):
        if STUB.search(added):
            problems.append("unfinished implementation")
        if path.endswith(".py"):
            old = {
                ast.dump(node)
                for node in ast.walk(ast.parse(before))
                if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef))
            }
            for node in ast.walk(ast.parse(after)):
                if (
                    not isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef))
                    or ast.dump(node) in old
                ):
                    continue
                statements = node.body[1:] if ast.get_docstring(node) is not None else node.body
                if all(
                    isinstance(x, ast.Pass)
                    or (
                        isinstance(x, ast.Expr)
                        and isinstance(x.value, ast.Constant)
                        and x.value.value is Ellipsis
                    )
                    for x in statements
                ):
                    problems.append(f"empty implementation of {node.name}")
    return problems


def git(*args):
    return subprocess.check_output(["git", *args])


def main():
    base = os.environ.get("CI_BASE", "origin/main")
    paths = git("diff", "--no-renames", "--name-only", "-z", base, "--").decode().split("\0")
    issues = []
    owner_change = True
    if os.environ.get("GITHUB_EVENT_NAME") == "pull_request":
        event = json.loads(Path(os.environ["GITHUB_EVENT_PATH"]).read_text())
        issues.extend(evidence(event["pull_request"].get("body") or ""))
        owner_change = (
            event["pull_request"]["user"]["login"] == event["repository"]["owner"]["login"]
        )
        if not owner_change and any(path.startswith(GUARDED) for path in paths):
            issues.append(
                "Ask the repository owner to submit verification-policy changes separately"
            )
    product = tests = False
    for path in paths:
        if (
            not path
            or path.startswith("vendor/")
            or not path.endswith((*CODE, ".yml", ".yaml", "package.json", "pyproject.toml"))
        ):
            continue
        file = Path(path)
        if file.is_symlink():
            issues.append("Unexpected code symlink")
            continue
        before = (
            git("show", f"{base}:{path}").decode()
            if git("ls-tree", base, "--", ":(literal)" + path)
            else ""
        )
        after = file.read_text() if file.exists() else ""
        if (
            not owner_change
            and path.endswith(("package.json", "pyproject.toml"))
            and changes_test_config(path, before, after)
        ):
            issues.append(f"{path!r} — test configuration requires a separate owner change")
        if path.endswith(CODE):
            if TEST.search(path):
                added = "\n".join(changed_lines(before, after))
                tests = tests or bool(
                    re.search(
                        r"(?m)^\s*(?:assert\s+|with pytest\.(?:raises|warns)\b|self\.assert\w+\()",
                        added,
                    )
                    if path.endswith(".py")
                    else JS_ASSERTION.search(added)
                )
            elif path.startswith(
                (
                    "deeptutor/",
                    "deeptutor_cli/",
                    "core/",
                    "web/app/",
                    "web/features/",
                    "web/components/",
                    "web/lib/",
                    "web/shared/",
                    "packages/chat-engine/src/",
                    "apps/desktop/src/",
                )
            ):
                product = True
        issues.extend(f"{path!r} — {message}" for message in check_file(path, before, after))
    if product and not tests:
        issues.append("Include a regression assertion for changed product code")
    if issues:
        if os.environ.get("GITHUB_ACTIONS"):
            for problem in issues[:10]:
                print(
                    "::error::"
                    + problem.replace("%", "%25").replace("\r", "%0D").replace("\n", "%0A")
                )
        sys.exit("\n".join(issues))
    print("Diff and evidence checks passed. Review behavior against the issue before merging.")


if __name__ == "__main__":
    main()
