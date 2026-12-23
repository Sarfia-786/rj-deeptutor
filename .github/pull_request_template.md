<!-- Use main unless this is a dependent PR. Link its parent and integration plan.
Follow https://github.com/Sarfia-786/rj-deeptutor/blob/main/docs-for-dev/VERIFICATION.md -->
## Issue and scope

<!-- Link #number. Use Closes #number only for a complete standalone issue.
For a tracker, name the item. Describe dependencies and migrations. Never auto-close a tracker. For R42, include the feature ID and link to the relevant specification. -->

## Acceptance evidence

<!-- Map each criterion to an observable result, a test name or a reproduction.
Include a failure before the fix and the passing result. Name any simulated boundary. -->

## Commands and results

<!-- Paste commands, tested revision/environment, pass/fail/skip counts and sanitized results.
Include screenshots, traces or links for UI changes. For R42 include migration, isolation, session, rollback and concurrent write evidence. Do not paste credentials or private data. -->

## Risks and exclusions

<!-- Describe security, compatibility, performance, rollback and remaining gaps.
For every inapplicable test category, give a specific reason. -->

## Mandatory verification

- [ ] **Criteria** Every issue requirement is mapped to working behavior and evidence.
- [ ] **Regression** The tests detect the original failure and cover negative paths.
- [ ] **Risk** Security, isolation, concurrency, performance and compatibility were evaluated.
- [ ] **Evidence** The relevant unit, API, integration, end-to-end, build and static checks ran.
- [ ] **Review** I checked the actual diff, documentation, skips, placeholders and remaining risks.
