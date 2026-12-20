<!-- Use main unless this is a dependent PR. Keep incomplete PRs in Draft.
Follow docs/engineering/verification.md and docs-for-dev/VERIFICATION.md.
NEVER use Closes/Fixes/Resolves on master tracker issues #28, #29, or #32 — always use Part of #<tracker>. -->
## Issue and scope

- Tracker reference: `Part of #<tracker> (<FEATURE_IDs>)`
- Scope, DB migrations, and dependencies:

## Acceptance evidence

| Requirement / FR | Observable Result | Positive & Negative Test / Before-Fix Proof |
| :--- | :--- | :--- |
| FR01 | | |
| FR02 | | |
| FR03 | | |

## Commands and results

- Commands executed, revision/environment, pass/fail/skip counts, and `verify_pr_evidence.py --test-report` result:

## Risks and exclusions

- Security, tenant isolation, concurrency, rollback, and external staging dependencies:

## Mandatory verification

- [ ] **Criteria** Every issue requirement is mapped to working 4-layer production behavior and evidence.
- [ ] **Persistence** Real SQL migrations and live SQL repositories wired (zero volatile in-memory runtime adapters).
- [ ] **Security & Auth** Real server-side auth guard enforced (zero spoofable identity/role headers, zero hardcoded secrets, real HMAC-SHA256/SHA-256 crypto).
- [ ] **Regression** Positive and negative tests (400/401/403/409/429/200/201) detect the original failure with 0 skips.
- [ ] **UI Wiring** Interactive UI page mounted in Next.js App Router with authenticated `fetch()`.
- [ ] **Static Checks** Formatter, linter, architecture boundaries, import-linter, and router index all pass with 0 errors.
- [ ] **Tracker Safety** Uses `Part of #<tracker>` only (never `Closes #28`, `Fixes #29`, or `Closes #32`).
- [ ] **Review** Diff inspected for clean formatting, zero placeholders, and honest gap disclosure.
