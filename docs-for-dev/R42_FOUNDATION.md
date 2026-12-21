# Operating the R42 foundation

This is the shared service layer for [#28](https://github.com/Sarfia-786/rj-deeptutor/issues/28) and [#29](https://github.com/Sarfia-786/rj-deeptutor/issues/29). Each feature ships in a separate change. A registry entry describes an expected contract. Only an installed, explicitly enabled router can serve a request. Leave the allowlist empty on a foundation-only deployment.

## Configure and deploy

1. Enable native account authentication, use HTTPS and provision independent random values for `R42_AUTH_SECRET` and `R42_EVENT_SIGNING_SECRET` in the secret manager. Generate at least 32 random bytes for each, for example with `openssl rand -hex 32`. Do not print credentials in CI, ship them to the browser, or reuse a signing key for sessions, events and billing.
2. Set `DEEPTUTOR_ENV=production` and `R42_AUTH_DB_PATH` to an absolute path on a persistent restricted volume. Store R42 key digests and session revocations in this file. All workers need the same revocation state. Keep this deployment on a single host with local durable storage until there is a shared identity service across hosts. Do not put SQLite WAL files on network storage.
3. For local SQLite use a separate `R42_PROD_DB_PATH` on the same kind of volume. Outside production, omitted paths use ephemeral SQLite for tests only. In production a missing, relative or volatile path fails validation. For PostgreSQL install `python -m pip install -r scripts/ci/r42-requirements.txt` in the service and migration environments. Provision a dedicated PostgreSQL 16 database supporting `vector` and `pg_trgm`. Use a migration owner and a different restricted login without ownership, inherited privileged roles, role creation or RLS bypass. Do not grant the login schema creation, membership in the owner role or general table write access.
4. Take a restore-tested backup. Run the following once from the repository root in a deployment job with `MIGRATION_DSN` and `APP_LOGIN` supplied by the platform. The former is the owner's connection string, the latter is the application role name.

```sh
python - <<'PY'
import os
from core.r42_database import migrate_postgres
migrate_postgres(os.environ["MIGRATION_DSN"], os.environ["APP_LOGIN"])
PY
```

5. Supply only the restricted DSN to the API in `R42_DATABASE_URL`. Require verified TLS for remote connections. The pool is per process with up to eight connections per DSN. Size workers against the server connection limit. All adapter data access must use `repo.transaction(tenant_id, write=True)` for writes and the corresponding read transaction for queries. The server binds the tenant from the verified principal. Never expose arbitrary SQL or tenant selection to clients. Adapters accessing a SQLite connection directly require a port and database-specific acceptance tests before enabling them with PostgreSQL.
6. After installing reviewed feature modules, set `R42_ENABLED_FEATURES` to a comma-separated list of unique IDs, for example `R42-F01` only after installing the graph core. Restart the API. Missing routers and invalid route prefixes fail at mount. Leave unproven features disabled. Review primary and alias authorization, operation roles, storage and audit behavior before activation.
7. Sign in, open the R42 sidebar and verify `GET /api/v2/r42/catalog` and the appropriate workspace among `/r42-batch-1` through `/r42-batch-16`. A native account gets a personal tenant with member permissions. Never promote a member based on a request header. Service credentials require a trusted issuer or a provisioned, revocable API key. Browser writes require a matching Origin. If the web proxy runs on another host, configure AUTH_TRUSTED_FRONTEND_PROXY_IPS with the exact proxy peer addresses, constrain the public Host header at ingress and keep the API listener private. The default trusts loopback peers only. Forward the public frontend host through the existing Next proxy and never accept client-supplied forwarding headers. Check empty, forbidden, loading, retry, conflict, successful operation and post-restart behavior. The shared JSON editor is for contract-level operations. Each feature also needs its own typed task experience and user acceptance evidence.

## Verify changes

Use the environment in [VERIFICATION.md](VERIFICATION.md), then run the following from the repository root.

```sh
python -m pytest -q tests/ci tests/test_ci_verification.py tests/test_release_workflow_guards.py
python -m deeptutor.api.router_index
(cd web && npm run check:fast && npm run build:perf)
bash scripts/ci/browser.sh accounts
bash scripts/ci/browser.sh audit
```

Install the CI profile with `python -m pip install -r scripts/ci/r42-integration.txt` in a fresh Python 3.12 environment. Set `R42_PG_TEST_ADMIN` **only to a disposable test database** and run `python -m scripts.ci.r42_postgres`. It creates a fresh restricted test login and objects. Destroy the test database and roles after the run. The CI service is disposable. Test repeat application of migrations, concurrent retries and updates, tenant boundaries and ledger immutability. The gate checks all 80 shared schemas, then discovers the installed `r42_f*` routers. For each installed feature, include `tests/r42_isolated/test_r42_fNN_isolated.py` with the matching two-digit number. On both primary and alias paths, anonymous reads must return 401, conflicting tenant headers must return 403 and signed members from two new tenants must receive empty lists. The gate rejects missing pairs and database errors. Test writes, rollback and domain-specific outcomes separately, including populated cross-tenant cases. A legacy adapter that opens a SQLite file or borrows a connection must move its SQL and auxiliary tables to tenant transactions and reviewed migrations before merge.

## Check the release artifacts

Run the same clean-install check as the Python 3.11 and 3.13 jobs. Use an empty wheel directory.

```sh
python scripts/build_modules.py --output dist/modules --module core --module server --module solve --module parsing --module research --module calendar
python scripts/check_module_install.py --wheelhouse dist/modules --extended --server
```

The isolated interpreter must load the deployed catalog, apply the shipped SQL files and import every feature router from the installed wheels. Put shared adapter modules in a shipped, product-owned package such as `core/r42_adapters/` and update imports in the router and tests together. Avoid top-level package names owned by third-party SDKs. Check the production Docker image separately before enabling a feature.

## Upgrade, rollback and recovery

Migrations in `db/migrations` are sequential, checksummed and applied transactionally. Never edit a recorded migration. Add a new numbered file and test both a fresh installation and a populated upgrade. Verify resource, ledger and outbox counts per tenant before opening traffic. If migration validation fails, leave the prior application running, inspect schema history and repair the migration in a reviewed change. Do not clear the history table.

For a feature regression, remove the affected ID, restart, drain workers and confirm the route disappeared. For incompatible schema changes, freeze writes, preserve the event and metering checkpoints and restore the matched database, auth state, objects and code from the rehearsal snapshot. Reconcile post-snapshot writes before accepting traffic again. Smoke-test a second tenant and a revoked credential after restore. Rotate exposed keys, invalidate old sessions and independently verify any outstanding event signatures before replay.
