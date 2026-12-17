# Mandatory Feature Implementation, Testing & Verification Guide

This standard applies to every issue, contributor and AI agent in **RJ DeepTutor**. A passing check shows what ran at one revision. The reviewer must still compare the integrated behavior with every acceptance criterion.

## 1. Before coding

1. Read the entire issue, follow linked specifications, then read the parent tracker and review comments. Record the affected users, roles, supported platforms, inputs, observable outcomes, error behavior, constraints and explicit exclusions. Resolve contradictions before declaring completion.
2. Start from the current target. Use `main` for independent work. For a dependent PR record its parent, target branch, prerequisites and order of integration. Use a separate branch or worktree. Preserve other contributors' edits.
3. Trace one real request through the UI, API or CLI, authentication, router, service, storage and response. Check the module manifest, generated contracts, public SDK, runtime settings, existing fixtures and tests. Reuse the existing authorization, persistence and error boundaries. Identify migrations, dependencies and failure modes.
4. Make a table in the PR. Split compound criteria. Each row needs a reproducible assertion and a reviewer who can repeat it. Mark uncertainty as open.

| Requirement | Starting state and action | Expected evidence | Negative or recovery case |
| --- | --- | --- | --- |
| Enforce daily limits | A learner with 25 of 25 turns sends another request | HTTP 429, `quota_exceeded`, UTC reset and billing link, no provider call or extra charge | Refresh the meter, retry after midnight, verify another user is unaffected |
| Publish a study guide | An owner previews, approves and shares a notebook | A signed-out browser sees the approved text, metadata and signup link | A different user cannot revoke it. Owner revocation gives 404 on both the API and a fresh page load |

## 2. What escaped the earlier reviews

The historical evidence comes from [the stacked quota PR](https://github.com/Sarfia-786/rj-deeptutor/pull/13), [the integration run](https://github.com/Sarfia-786/rj-deeptutor/actions/runs/49810800366), [the previous workflow](https://github.com/Sarfia-786/rj-deeptutor/blob/74a9965f7e821db90c62074ed15b8a537188cde9/.github/workflows/tests.yml) and [the ten-feature tracker](https://github.com/Sarfia-786/rj-deeptutor/issues/4).

The main test workflow filtered PRs by target branch and changed path. The quota PR ran only two wheel checks. The integration run skipped seven jobs. Production build and browser steps were also gated inside a successful web job. The old summary rejected explicit failures but accepted skipped dependencies. Standalone verification ran after a push. A local focused run could pass without proving the assembled product. Historical logs do not establish exactly which commands each author ran.

| Failure or gap | How it was found and addressed | Regression protection |
| --- | --- | --- |
| Concurrent plan updates, quota admission and replay | Compared persisted state across users, HTTP and WebSocket start/regenerate paths. Unified denial handling and protected writes. Tested retries without a second charge. | Plan enforcement, turn admission, Redis stress and independent process tests |
| Two payable Stripe sessions for one account | Concurrent initial checkouts reproduced duplicate creation. Persist the customer first, serialize by account, reuse an open session and expire it before a tier switch. Reconcile overlapping subscriptions. | Parallel checkout, failed expiry, out-of-order events, raw HMAC, duplicate delivery and portal checks |
| Billing response crashed unrelated screens | An empty usage response crashed navigation despite successful component tests with complete fixtures. Validate response shapes and retain the last good meter on refresh failure. | Billing component tests and production browser matrix across locales, themes and viewport sizes |
| Public snapshots leaked hidden content and pasted credentials | Checked text before publication and previously stored snapshots. Sanitize both paths and verify anonymous access and revocation. | Public share API tests, browser HTML and private-value absence checks |
| Paid keys, seats and referral credits could diverge across entry points | Exercised real settings and provider resolution after downgrade, shared capacity across rooms, independent accounts, duplicate rewards and retries. | Key rotation after 429, four-process admission, classroom permissions and referral persistence |
| Integration defects survived isolated branches | Compared the merged tree with the tracker. Reconciled router and handler conflicts, verified five export formats, translation parity and all production size budgets. | Generated API and router checks, wheel installation, offline file reopening, build and browser checks |
| Machine-specific failures and misleading tests | Clean homes exposed undeclared agent settings, host proxy assumptions and a missing license handbook link. Release assertions had missed two publishing conditions. Fixed the fixtures and asserted the actual guards. | Isolated runtime homes, native engine tests, docs contracts and release guard tests |
| Browser timing hid defects | Settings redirected after a fixed delay. The audit now waits for the actual settings view and requires keyboard focus. An EPUB spread timer could restore the previous position after a chapter jump. A failing timer test reproduced both display calls. Cancel stale navigation work. | Settings matrix, EPUB fake-timer regression and real uploaded EPUB navigation |
| Dependency updates broke the production build and exceeded the shared JavaScript budget | A patched ZIP dependency introduced a server-only AWS import. Load the ExcelJS browser bundle directly. Defer the billing modal until first use while keeping the event listener active. The shared shell fell from 391 KB to 389 KB under the same 390 KB limit. | Real workbook and sheet switching, dialog keyboard focus and reopening, production build and route budgets |

## 3. Mandatory for every feature

- **Complete the path.** Implement all UI states, API behavior, persistence, permissions, configuration and documentation that the issue requires. Verify success, empty, loading, invalid, unauthorized, unavailable and recovery states. A button, route registration, generated file, constant response or placeholder alone does not satisfy the feature.
- **Write a regression first.** Reproduce the failure on the base revision or before the fix. For new behavior demonstrate a missing contract. Re-run unchanged assertions after implementation. Show which observable result changes. A safe local mutation is another way to prove sensitivity. Never submit a deliberate defect to production.
- **Test multiple levels.** Exercise the smallest changed rules, a real integration boundary and a complete user journey from the public entry point. A CLI or library feature can use a clean subprocess or installed-package round trip. Assert returned content, state changes and forbidden side effects. Reload or restart to verify persistence. Include an unaffected control case.
- **Inspect test quality.** Stub only the external boundary that cannot run deterministically. Keep actual routing, validation, authorization and persistence. Reject assertions on mocks alone, tautologies, blanket exception handling, always-success responses, silent fallbacks and stale snapshots. Inspect test collection, skips, retries, coverage and the exact commit tested. Repeat a flaky scenario and fix its cause.
- **Review security and resources.** Check trust boundaries, data isolation, injection risks, credential handling, logs and dependency changes. Exercise safe local fixtures only. Compare latency, memory, payloads, files, abandoned tasks or network calls against a baseline appropriate to the feature. Record the environment and measurement.
- **Protect compatibility.** Test the existing public contract, older saved data, default settings and a fresh install. Check upgrades, disabled options and rollback. Update the handbook, examples, translations and generated interfaces together. Run lint, format, type, architecture, test and production gates on the assembled tree.
- **Provide evidence before review.** Complete every PR checkbox truthfully. Include criterion-by-criterion results, commands, revision, environment, pass/fail/skip counts, failure-before/fix-after evidence and sanitized screenshots or traces when useful. Label all simulations and remaining gaps. Explain any inapplicable category. An unverified applicable requirement stays open.

## 4. Additional checks by feature

| Change | Required verification |
| --- | --- |
| API, streaming, WebSocket or CLI | Test real entry points, generated schema, status, headers, error shape, invalid input, cancellation, replay, reconnect, pagination and old clients. Check HTTP and stream parity. |
| Authentication, billing or offline licenses | Exercise unauthenticated, Free, Pro, Team, owner, member and admin roles. Test expired, canceled, tampered, wrong-user and revoked grants. Verify raw signed payloads and idempotency. Never send real charges from PR CI. |
| Shared state, credits, quotas or workers | Start concurrent processes against one disposable store. Check exactly-once effects, atomic limits, isolation, time boundaries, ordering, crash recovery, refunds and duplicate submissions. Include real Redis when applicable. |
| UI or reader | Run production pages, role-based keyboard interactions, mobile and desktop, light and dark themes, supported languages, zoom, loading, failed refresh and offline recovery. Verify redirects, back navigation, focus and console errors. Use state-based waits. |
| Sharing, secrets, uploads or exports | Test cross-account denial, hidden and malicious input, metadata redaction, path traversal, revocation and stale links. Reopen downloaded documents and check content, structure, multilingual text and fidelity. |
| SDKs, packaging or dependencies | Test imports from outside the checkout, install, uninstall, reinstall, retained data, supported operating systems and interpreter versions. Check lockfiles and advisories. Verify the local LightRAG distribution and both Compose files. |
| Infrastructure, CI or release | Validate syntax, least privilege and untrusted PR handling. Prove missing, skipped, canceled and failed jobs are rejected. Test the release opt-ins without publishing. Never expose secrets to untrusted code. |
| Optional external systems | Use a controlled offline adapter in PR CI. Require a separate authorized staging exercise before enabling a live integration. Record unavailable environments, platform skips and manual results. |
| Documentation only | Check links, handbook reachability, command examples and any changed workflow examples. Record why runtime-specific checks do not apply. |

## 5. Run locally from the repository root

Use Python 3.12, Node 22 LTS, Git LFS, Docker Compose, Bash, FFmpeg and a disposable Redis 7 instance. Install FFmpeg with MP3 support before the backend run (on Ubuntu, `sudo apt-get update && sudo apt-get install -y ffmpeg`). The audio test must encode, join and decode a playable file. Use separate virtual environments for simultaneous server and module-lifecycle tests. Never use a learner's home or a shared Redis database. Ensure that `origin/main` or the actual parent branch is available locally.

```bash
git fetch origin main
git diff --check origin/main
ffmpeg -version
python3.12 -m venv .venv
source .venv/bin/activate
python -m pip install --upgrade pip==26.3.1 uv==0.13.9
uv pip install -r scripts/ci/requirements.txt ruff==0.16.0 import-linter==2.11
python -m pip check
export PYTHONPATH="$PWD"
export DEEPTUTOR_HOME="$(mktemp -d)"
export CI_BASE="$(git rev-parse origin/main)"
ruff check .
ruff format --check .
lint-imports
python scripts/check_architecture.py
python scripts/check_repo_hygiene.py
python scripts/check_standalone.py
python scripts/sync_module_requirements.py --check
python -m deeptutor.api.router_index
git lfs fsck
docker compose -f compose.yaml config --quiet
docker compose -f docker-compose.yml config --quiet
python -I scripts/ci/policy.py
python -m pytest -q tests/test_ci_verification.py tests/cli/test_docs_contract.py
bash scripts/ci/security.sh
```

Stage new files before running the diff guard. Run `python scripts/check_workspace_hygiene.py` once the changes are committed and Git reports a clean tree. Replace the base with the parent for stacked work. Run the relevant focused suites first, then the full backend suite with a new empty home. The example starts Redis on port 16379 and stops only the container it created.

```bash
python -m pytest -q tests/multi_user tests/api/test_pro_exports.py tests/api/test_public_shares.py tests/services/test_keypool_pro_gating.py
(
  set -e
  redis_id=$(docker run --rm -d -p 127.0.0.1:16379:6379 redis:7.4-alpine)
  trap 'docker stop "$redis_id" >/dev/null' EXIT
  export DEEPTUTOR_TEST_REDIS_URL=redis://127.0.0.1:16379/0
  export DEEPTUTOR_HOME="$(mktemp -d)"
  bash scripts/ci/backend.sh
)
(cd packages/chat-engine && npm ci && npm run check && npm test)
(cd apps/desktop && ELECTRON_SKIP_BINARY_DOWNLOAD=1 npm ci && npm run check && npm test)
```

Run web tests and the production build sequentially. Next rewrites generated type inputs during the build. The browser scripts use loopback ports 3782 and 8002, fresh data and synthetic accounts. Override `PORT` and `BACKEND_PORT` together when needed. Do not set authentication flags at build time for the public route-size probe.

```bash
(
  set -e
  cd web
  npm ci --legacy-peer-deps
  export CI=true CI_COVERAGE=1 CI_REPORTS="$(mktemp -d)"
  npm run check:fast
  node scripts/ci-coverage.mjs
  npm run build:perf
  npx playwright install --with-deps chromium
)
bash scripts/ci/browser.sh audit
bash scripts/ci/browser.sh accounts
```

Use a separate environment for the optional SDK dependency graph. The CI integration job runs this profile on every PR.

```bash
(
  set -e
  work="$(mktemp -d)"
  python3.12 -m venv "$work/venv"
  source "$work/venv/bin/activate"
  uv pip install --python "$VIRTUAL_ENV/bin/python" -r scripts/ci/integrations.txt
  python -m pip check
  export DEEPTUTOR_HOME="$work/home"
  bash scripts/ci/integrations.sh
)
(cd deeptutor/agents/video_lesson/remotion && npm ci)
export DEEPTUTOR_REMOTION_RUNTIME="$PWD/deeptutor/agents/video_lesson/remotion"
DEEPTUTOR_TEST_VIDEO_SANDBOX=1 python -m pytest -q tests/agents/video_lesson tests/services/sandbox/test_process_cancellation.py
node --test tests/services/sandbox/javascript.test.mjs
python scripts/build_modules.py --output dist/modules --module core --module solve --module parsing --module research --module calendar
python scripts/check_module_install.py --wheelhouse dist/modules --extended
```

Run the video checks with Chrome installed. Follow the job matrix in [Tests](https://github.com/Sarfia-786/rj-deeptutor/blob/main/.github/workflows/tests.yml) for extended platforms and external fixture variables. Check workflow changes with `actionlint`. Use a fresh working copy when validating a clean installation.

## 6. Merge policy

1. The default workflow covers every PR target, the proposed merge tree, merge queues and pushes to main. The required summary expects the exact job set. A missing, canceled, unexpectedly skipped or unsuccessful required job blocks a passing result. Additional platform matrices and the externally controlled four-worker browser fixture have explicit conditions. Explain every skip relevant to the issue.
2. Coverage measures executable lines. The floor is 90% on the protected Python account and billing modules and 85% on changed Python application lines. Web billing and sharing require 90% lines, 88% statements, 80% functions and 75% branches. These are minimums. Review uncovered error and authorization paths even when the percentage passes.
3. Keep all nine production JS budgets. Do not remove tests, reduce assertions, add skips or suppression comments, raise budgets or lower thresholds to pass. New npm high/critical failures, new Python audit findings and reported source or credential violations must be resolved. Review the exact inherited findings below and in the job summary. No inherited exception applies to an added package version.
4. The review guard checks the PR template, test changes and common placeholder patterns. These checks cannot prove intent, detect all weakened assertions, or decide whether a specification is complete. Review the diff for hardcoded answers, dead controls, mocks in production, swallowed errors and bypasses. Escalate policy changes to the owner. Never approve on the basis of a badge alone.
5. Review the current revision after rebases and conflict resolution. Re-run affected cross-feature paths, confirm required green checks and verify the merged tree. Close standalone issues with PR evidence. Check only the completed item in a master tracker. Close the tracker after all items are verified.

## 7. Administrator verification

The [main ruleset](https://github.com/Sarfia-786/rj-deeptutor/blob/main/scripts/ci/main-ruleset.json) describes the intended GitHub configuration. Its presence in the tree does not activate protection. After a verified push, use a trusted checkout of current main and an interactive GitHub CLI session with repository administration write access. Never put an administrator token in a PR job.

```bash
python scripts/ci/protect_main.py
python scripts/ci/protect_main.py --apply
gh api repos/Sarfia-786/rj-deeptutor/rules/branches/main
```

The dry run compares all 17 contexts with successful GitHub Actions checks on the current main revision. Applying creates an additive ruleset if missing, then verifies the live settings. It refuses to overwrite existing rules. Require pull requests with resolved conversations, an up-to-date branch, all 16 individual checks and the aggregate summary, no force pushes, no deletion and no listed bypass actors. This repository currently has one maintainer. The ruleset does not require a second human approval. Use the PR evidence and review the actual behavior before clicking Merge.

Keep security checks, workflow definitions, test runners, coverage settings, budgets and the PR template under maintainer control. The diff validator reads the target branch's policy and requires the repository owner to submit changes to that infrastructure. It detects reduced test and assertion counts, some weaker comparisons, new skips, focus markers, suppressions and empty implementations. Require independent review for changes to enforcement when another maintainer is available. When renaming a check, stage the new check before changing live requirements. Verify the replacement on main before retiring an old context.

A skip in the default backend job must fit the recorded per-module bounds for optional SDKs, platforms and live services. The dedicated SDK and video suites must run without skips. Inspect every skip that overlaps the issue. Keep the pinned copy synchronized after changes with `gh issue edit 32 --body-file docs-for-dev/VERIFICATION.md`. This is an evergreen guide. Leave it open and pinned.

## 8. Dependency review and inherited risk

The GitHub dependency comparison endpoint returned HTTP 403 for this repository. The security job compares the proposed `uv.lock` directly against the target revision. It scans the installed runtime and all locked registry packages, including mutually exclusive Python versions. It validates npm registries and SHA-512 integrity and runs `npm audit --audit-level=high` on all four application lockfiles. The required check fails on invalid dependency sources, an incomplete scan, a new Python advisory, a vulnerable added Python version or a high or critical npm result. Keep these checks independent of a contributor's report.

The initial audit of 74a9965 found the following inherited Python risks. The status of a warning remains unresolved until the underlying dependency is fixed. Inspect the advisory IDs in [the runtime scanner](https://github.com/Sarfia-786/rj-deeptutor/blob/main/scripts/ci/advisories.py) and [the optional version inventory](https://github.com/Sarfia-786/rj-deeptutor/blob/main/scripts/ci/optional-lock-findings.json). Each entry matches an exact package, version and advisory. Review them again before deploying or enabling an affected integration.

| Scope | Finding | Required follow-up |
| --- | --- | --- |
| Installed environment | Three IDs across ecdsa 0.19.2, python-jose 3.5.0 and PyPDF2 3.0.1 | Review token algorithms, replace the obsolete PDF dependency through PageIndex, and rerun authentication and upload regression tests on a compatible fix. |
| Existing lock only | GraphRAG 3.3.0 constrains NLTK to 3.9.x and its LLM package pins LiteLLM 1.100.1. Those versions have 56 and one unique IDs respectively. The orjson 3.13.0 pin has four. | Upgrade or isolate the optional SDK once compatible fixes are available. Test offline completion, parsing, authorization and ingestion. Do not expose the optional proxy based on a green PR check. |
| Existing lock only | Three Soup Sieve 2.10 IDs for Python earlier than 3.11.5 | Use a current Python patch release. Revisit the minimum supported patch when updating the platform matrix. |

Only the unchanged lock profile can report the 64 additional identifiers as inherited. A new identifier on the same version fails. A reintroduced vulnerable version also fails. Never add a finding to a baseline to get a PR through. Remove resolved entries when upgrading the locked packages. Validate any new dependency, including its license and source, before approving it.
