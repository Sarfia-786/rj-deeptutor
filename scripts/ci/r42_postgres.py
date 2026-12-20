"""Exercise real tenant roles, locks and RLS on a throwaway PostgreSQL service."""

from concurrent.futures import ThreadPoolExecutor
import os
import secrets
import uuid

import psycopg
from psycopg import sql
from psycopg.conninfo import make_conninfo

from core.r42_database import migrate_postgres
from core.r42_features import FEATURES
from core.r42_prod_runtime import R42DomainError, SQLiteR42FeatureRepository


def run():
    dsn = os.environ["R42_PG_TEST_ADMIN"]
    password = secrets.token_urlsafe(32)
    role = "ci_" + uuid.uuid4().hex
    with psycopg.connect(dsn) as owner:
        owner.execute(
            sql.SQL("CREATE ROLE {} LOGIN PASSWORD {}").format(
                sql.Identifier(role), sql.Literal(password)
            )
        )
    migrate_postgres(dsn, role)
    migrate_postgres(dsn, role)
    os.environ["R42_DATABASE_URL"] = make_conninfo(dsn, user=role, password=password)
    os.environ["R42_EVENT_SIGNING_SECRET"] = secrets.token_hex(32)
    feature = FEATURES["R42-F01"]
    store = SQLiteR42FeatureRepository(
        feature_id="R42-F01",
        state_table=feature.state,
        ledger_table=feature.ledger,
        event_type="test",
        source_uri=feature.path,
    )
    tenant = uuid.uuid4().hex
    who = dict(tenant_id=tenant, actor_id="teacher")

    def create(_):
        return store.create(**who, idempotency_key="chapter", payload={"subject": "optics"})

    with ThreadPoolExecutor(8) as workers:
        results = list(workers.map(create, range(16)))
        assert sum(made for _, made in results) == 1
        rid = results[0][0].resource_id

        def change(n):
            try:
                return store.update(
                    **who, resource_id=rid, expected_version=1, payload_updates={"page": n}
                ).version
            except R42DomainError as exc:
                return exc.status_code

        assert sorted(workers.map(change, range(8))) == [2] + [409] * 7
    assert store.ledger_summary(tenant_id=tenant)["entry_count"] == 2
    for other in (tenant + "-other", tenant):
        with store.transaction(other) as conn:
            ids = conn.execute(f"SELECT resource_id FROM {feature.state}").fetchall()
            assert [r["resource_id"] for r in ids] == ([rid] if other == tenant else [])
    try:
        with store.transaction(tenant, write=True) as conn:
            conn.execute(f"UPDATE {feature.state} SET tenant_id=?", ("another",))
    except psycopg.errors.InsufficientPrivilege:
        pass
    else:
        raise AssertionError("RLS allowed a tenant transfer")
    try:
        with store.transaction(tenant, write=True) as conn:
            conn.execute(f"DELETE FROM {feature.ledger}")
    except psycopg.errors.InsufficientPrivilege:
        pass
    else:
        raise AssertionError("Ledger mutation permitted")
    assert store.soft_delete(**who, resource_id=rid)["status"] == "deleted"
    assert not store.list_active(tenant_id=tenant)
    assert store.ledger_summary(tenant_id=tenant)["entry_count"] == 3
    print(
        "Passed PostgreSQL migrations twice, tenant RLS, 16 creates, 8 updates, ledger and deletion"
    )


if __name__ == "__main__":
    run()
