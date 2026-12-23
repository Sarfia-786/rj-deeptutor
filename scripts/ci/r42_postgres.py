"""Exercise real tenant roles, locks and RLS on a throwaway PostgreSQL service."""

import asyncio
from concurrent.futures import ThreadPoolExecutor
from importlib import import_module
import json
import os
from pathlib import Path
import secrets
import tempfile
import uuid

from fastapi import FastAPI
import httpx
import psycopg
from psycopg import sql
from psycopg.conninfo import make_conninfo

from core.r42_database import migrate_postgres
from core.r42_features import FEATURES
from core.r42_prod_runtime import (
    R42DomainError,
    SQLiteR42FeatureRepository,
    canonical_json,
    verify_hmac_sha256,
)


def verify_feature_tables() -> None:
    """PostgreSQL must enforce isolation and lifecycle rules on every migrated table."""
    run = secrets.token_hex(10)
    who = dict(tenant_id="school-" + run, actor_id="teacher")
    other = "library-" + run
    for key, spec in FEATURES.items():
        store = SQLiteR42FeatureRepository(
            feature_id=key,
            state_table=spec.state,
            ledger_table=spec.ledger,
            source_uri=spec.path,
            event_type="audit.lifecycle",
        )
        try:
            create = dict(**who, idempotency_key="same-key", payload={"name": key})
            saved, made = store.create(**create)
            assert made
            assert store.create(**create) == (saved, False)
            assert store.list_active(tenant_id=other) == []
            rid = saved.resource_id
            with store.transaction(other) as session:
                assert (
                    session.execute(
                        f"SELECT resource_id FROM {spec.state} WHERE resource_id=?", (rid,)
                    ).fetchall()
                    == []
                )
            update = dict(**who, resource_id=rid, expected_version=1, payload_updates={"step": 2})
            assert store.update(**update).version == 2
            for method, args in [
                (store.update, update),
                (store.create, create | {"actor_id": "other"}),
                (store.create, create | {"payload": {"name": "different"}}),
            ]:
                try:
                    method(**args)
                except R42DomainError as exc:
                    assert exc.status_code == 409
                else:
                    raise AssertionError(f"{key} conflict accepted")
            frames = list(store.stream_events(tenant_id=who["tenant_id"], resource_id=rid))
            assert len(frames) == 2
            for frame in frames:
                row = json.loads(frame.split("data: ")[1])
                assert row["event"]["tenantid"] == who["tenant_id"]
                assert verify_hmac_sha256(canonical_json(row["event"]), row["signature_hmac"])
            store.soft_delete(**who, resource_id=rid)
            assert not store.list_active(tenant_id=who["tenant_id"])
            try:
                store.create(**create)
            except R42DomainError as exc:
                assert exc.status_code == 410
            else:
                raise AssertionError(f"{key} resurrected")
            assert store.ledger_summary(tenant_id=who["tenant_id"])["entry_count"] == 3
            assert store.ledger_summary(tenant_id=other)["entry_count"] == 0
        finally:
            store.close()


async def verify_installed_routes() -> None:
    """A working common store does not prove the installed adapter can use it."""
    from deeptutor.api.r42_auth_guard import mint_hs256_token
    from deeptutor.api.r42_routes import mount_r42_routes

    root = Path(__file__).resolve().parents[2]
    modules = {p.stem for p in (root / "deeptutor/api/routers").glob("r42_f*.py")}
    installed = {key: spec for key, spec in FEATURES.items() if spec.module in modules}
    assert modules == {spec.module for spec in installed.values()}, "Unknown R42 router"
    tests = {p.stem for p in (root / "tests/r42_isolated").glob("test_r42_f??_isolated.py")}
    expected = {f"test_r42_{key[-3:].lower()}_isolated" for key in installed}
    assert tests == expected, f"Unpaired router or isolated test: {tests ^ expected}"

    secret = secrets.token_hex(32)
    os.environ.update(
        DEEPTUTOR_ENV="production",
        R42_AUTH_SECRET=secret,
        R42_ENABLED_FEATURES=",".join(installed),
    )
    failures = []
    with tempfile.TemporaryDirectory() as directory:
        os.environ["R42_AUTH_DB_PATH"] = str(Path(directory) / "sessions.sqlite")
        app = FastAPI()
        mount_r42_routes(app)
        transport = httpx.ASGITransport(app=app, raise_app_exceptions=False)
        async with httpx.AsyncClient(transport=transport, base_url="https://test.invalid") as api:
            catalog = "/api/v2/r42/catalog"
            assert (await api.get(catalog)).status_code == 401
            for tenant in ("school", "library"):
                token = mint_hs256_token(
                    actor_id="student",
                    tenant_id=tenant,
                    roles=("member",),
                    secret=secret.encode(),
                )
                headers = {"Authorization": "Bearer " + token}
                response = await api.get(catalog, headers=headers)
                assert response.status_code == 200 and response.json()["tenant"] == tenant
                paths = {item["id"]: item["path"] for item in response.json()["features"]}
                assert paths == {key: spec.path for key, spec in installed.items()}
                for key, spec in installed.items():
                    module = import_module("deeptutor.api.routers." + spec.module)
                    for path in (spec.path, module.ALIAS_PREFIX):
                        assert (await api.get(path)).status_code == 401, path
                        wrong = headers | {"X-Tenant-Id": "different"}
                        assert (await api.get(path, headers=wrong)).status_code == 403, path
                        result = await api.get(path, headers=headers)
                        if result.status_code != 200 or result.json() != []:
                            failures.append(
                                f"{key} {path} expected empty list, got HTTP {result.status_code}"
                            )
    if failures:
        raise AssertionError("PostgreSQL collection failures:\n" + "\n".join(failures))
    print(f"Verified catalog and {len(installed)} installed routers across two tenants")


def run():
    if not __debug__:
        raise RuntimeError("Database verification requires assertions enabled")

    dsn = os.environ.pop("R42_PG_TEST_ADMIN")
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
    store.close()
    verify_feature_tables()
    asyncio.run(verify_installed_routes())
    print(
        f"Passed PostgreSQL migrations twice, tenant RLS, 16 creates, 8 updates, "
        f"ledger and deletion checks across {len(FEATURES)} features"
    )


if __name__ == "__main__":
    run()

    # Reuse the limited application role after provisioning. Only these tests
    # target a real PostgreSQL instance, each under its own tenant.
    import pytest

    for name in ("R42_AUTH_DB_PATH", "DEEPTUTOR_ENV", "R42_ENABLED_FEATURES"):
        os.environ.pop(name, None)
    directory = Path("tests/r42_isolated")
    expected = {p.stem for p in Path("deeptutor/api/r42_domain").glob("f??.py")}
    cases = sorted(directory.glob("test_f??_domain.py"))
    if not cases or {p.stem.split("_")[1] for p in cases} != expected:
        raise SystemExit("Missing PostgreSQL domain suite")
    raise SystemExit(
        pytest.main(["--confcutdir", str(directory), "-q", "--tb=short", *map(str, cases)])
    )
