# Using R42 domain operations

Use the [foundation deployment procedure](R42_FOUNDATION.md) before enabling a domain. Each installed feature has its own page in this directory, named after its ID. Keep uninstalled IDs out of `R42_ENABLED_FEATURES`. The server rejects unrecognised IDs at startup.

## Provision and roll back

Back up state and the separate authentication store. Apply migration 0019 alongside all earlier migrations. It adds tenant-scoped, append-only operation receipts. Use the deployment identity for PostgreSQL migrations and the restricted login for requests. SQLite runs migrations on first access. Confirm a second migration pass changes nothing. Keep all workers on the same migration set. Older binaries reject unknown migrations. To roll back, disable affected IDs, drain workers, preserve the new database for reconciliation, then restore the pre-upgrade database and matching binaries together. Reconcile writes after the backup before restoring traffic.

A record holds at most 2,000,000 encoded bytes. Rotate a growing dataset into a new record before it reaches the limit. Plan capacity for the ledger, outbox and receipts independently. Receipts may contain evidence, answers or learner data. Encrypt the database, backups and transport, restrict database access and apply the account retention policy to all copies. Soft deletion removes API access. It does not erase historical rows.

## Call the API

1. Authenticate with a native same-origin session, scoped API key or signed token. Fetch `GET /api/v2/r42/catalog` and use the installed entry's path, actions and views. Never put tenant, actor or roles in the body.
2. Read `GET {path}/contract`. Each input has a stable versioned JSON Schema ID, including references to nested inputs. The web form consumes this contract. Post a create body to the collection and keep the resource ID and version. See the domain's JSON browser scenario for a complete input.
3. For each POST generate an independent `Idempotency-Key`. Reuse it only after an ambiguous network result with the same actor, permissions, revision and body. Action responses are replayable until the record changes. Supply `expected_version` for optimistic concurrency. After a 409, read current state before deciding whether another operation is appropriate.
4. Read a view via `GET {path}/{resource_id}/{view}`. Submit a command via POST to the matching action name. Use PUT with the current version for settings. Paused resources reject new operations. DELETE is restricted to administrators. The signed event stream is restricted to the owner or administrator. Learner-private resources remain scoped to their learner.
5. Treat 401 as an expired or missing identity, 403 as denied, 404 as unavailable, 410 as deleted, 413 as oversized and 422 as invalid input. A failed operation must leave no debit, receipt or event. Treat 503 as unavailable and preserve the request key during recovery.

## Reproduce the gates

From a disposable checkout with the normal CI dependencies, run the following from the root.

```sh
python -m pytest -q tests/ci tests/r42_isolated
ruff check .
ruff format --check .
(cd web && npm ci --legacy-peer-deps && npm run check:fast && npm run build:perf)
bash scripts/ci/browser.sh accounts
```

Set `CI_CHROMIUM_EXECUTABLE` to a local Chrome executable if Playwright has no bundled browser. The accounts run first exercises installed typed features with a real signed session and repeats the original disabled-catalog checks in a fresh environment. Use only unused loopback ports.

For PostgreSQL install `scripts/ci/r42-integration.txt` in a separate Python 3.12 environment. Supply `R42_PG_TEST_ADMIN` for a disposable PostgreSQL 16 database, then run `python -m scripts.ci.r42_postgres`. It provisions a limited role and exercises tenant isolation, conflict recovery, mounted aliases and every installed domain suite. Never point this command at production.
