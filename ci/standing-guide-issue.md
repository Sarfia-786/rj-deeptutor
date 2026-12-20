# Standing Engineering Governance & 4-Layer 100% Production Verification Guide

All Pull Requests targeting `main` in `Sarfia-786/rj-deeptutor` MUST satisfy:
1. **Layer 1:** Real normalized SQL schema + `IF NOT EXISTS` SQL migration + live SQL repository (zero volatile in-memory runtime adapters).
2. **Layer 2:** Real standard cryptography (HMAC-SHA256 / AES-256-GCM / SHA-256; zero FNV-1a/MD5), strict per-tenant isolation, sliding-window circuit breakers, rate limiters, idempotency, optimistic locking (`409`), immutable usage ledgers, and cascading deletes.
3. **Layer 3:** Fail-closed server-side auth via `deeptutor/api/r42_auth_guard.py` (zero spoofable identity/role headers, validated `R42_AUTH_SECRET`, `Cache-Control: no-store`) + dedicated Pydantic FastAPI router per feature + exact roadmap slug aliases.
4. **Layer 4:** Mounted Next.js App Router CRUD workspace page in `web/app/(workspace)/` + positive/negative pytest suite emitting a JSON report validated by `scripts/ci/verify_pr_evidence.py`.
5. **Tracker Safety:** Always use `Part of #28` or `Part of #29` — NEVER `Closes #28`, `Fixes #28`, `Closes #29`, `Fixes #29`, or `Closes #32`.
