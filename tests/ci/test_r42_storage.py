"""Check the real R42 schema and independent connections, including interrupted writes."""

from concurrent.futures import ThreadPoolExecutor
import json
import secrets
import sqlite3

import pytest

from core.r42_features import FEATURES
from core.r42_prod_runtime import (
    R42DomainError,
    SQLiteR42FeatureRepository,
    canonical_json,
    validate_dag_kahn,
    verify_hmac_sha256,
)


@pytest.fixture(autouse=True)
def local(monkeypatch):
    monkeypatch.delenv("R42_DATABASE_URL", raising=False)
    monkeypatch.setenv("R42_EVENT_SIGNING_SECRET", secrets.token_hex(32))


def repository(path, key="R42-F01", **options):
    feature = FEATURES[key]
    return SQLiteR42FeatureRepository(
        feature_id=key,
        state_table=feature.state,
        ledger_table=feature.ledger,
        event_type="test.resource",
        source_uri=feature.path,
        db_path=str(path),
        **options,
    )


CREATE = dict(
    tenant_id="school", actor_id="teacher", idempotency_key="algebra", payload={"name": "Algebra"}
)
WHO = dict(tenant_id="school", actor_id="teacher")


def test_all_eighty_schemas_and_restart(tmp_path):
    path = tmp_path / "nested" / "store.db"
    assert len(FEATURES) == 80
    for key in FEATURES:
        repo = repository(path, key)
        item, created = repo.create(**CREATE)
        assert created
        assert (
            repo.get(tenant_id="school", resource_id=item.resource_id).payload == CREATE["payload"]
        )
        assert repo.ledger_summary(tenant_id="school")["total_units"] == 1
        repo.close()
    repo = repository(path)
    assert repo.create(**CREATE)[1] is False
    with repo.transaction("school") as conn:
        assert conn.execute("SELECT count(*) FROM r42_schema").fetchone()[0] == 19
        assert conn.execute("SELECT count(*) FROM r42_outbox_events").fetchone()[0] == 80
    with repo.transaction("school", write=True) as conn:
        conn.execute("UPDATE r42_schema SET digest='invalid'")
    repo.close()
    with pytest.raises(RuntimeError, match="Modified R42 migration"):
        repository(path)


def test_failed_write_and_missing_signature_never_leave_partial_state(tmp_path, monkeypatch):
    repo = repository(tmp_path / "state")
    with pytest.raises(R42DomainError, match="non-negative"):
        repo.create(**CREATE, units=-1)
    monkeypatch.delenv("R42_EVENT_SIGNING_SECRET")
    with pytest.raises(R42DomainError, match="independent"):
        repo.create(**CREATE)
    assert not repo.list_active(tenant_id="school")
    assert repo.ledger_summary(tenant_id="school")["entry_count"] == 0
    with repo.transaction("school") as conn:
        assert conn.execute("SELECT COUNT(*) FROM r42_idempotency_keys").fetchone()[0] == 0
    repo.close()


def test_replay_conflict_tenant_delete_and_ledger_integrity(tmp_path):
    repo = repository(tmp_path / "state")
    with pytest.raises(R42DomainError, match="Idempotency-Key"):
        repo.create(**(CREATE | {"idempotency_key": " "}))
    item, _ = repo.create(**CREATE)
    rid = item.resource_id
    for patch in ({"actor_id": "other"}, {"payload": {"name": "Other"}}):
        with pytest.raises(R42DomainError) as exc:
            repo.create(**(CREATE | patch))
        assert exc.value.status_code == 409
    assert repo.create(**(CREATE | {"tenant_id": "second"}))[1]
    for op, kw in (
        (repo.get, {}),
        (repo.update, dict(actor_id="teacher", expected_version=1, payload_updates={})),
        (repo.soft_delete, dict(actor_id="teacher")),
    ):
        with pytest.raises(R42DomainError) as exc:
            op(tenant_id="second", resource_id=rid, **kw)
        assert exc.value.status_code == 403
    updated = repo.update(**WHO, resource_id=rid, expected_version=1, payload_updates={"n": 1})
    assert updated.version == 2
    events = list(repo.stream_events(tenant_id="school", resource_id=rid))
    assert len(events) == 2
    for frame in events:
        record = json.loads(frame.split("data: ")[1])
        assert verify_hmac_sha256(canonical_json(record["event"]), record["signature_hmac"])
        assert record["event"]["tenantid"] == "school"
    assert repo.soft_delete(**WHO, resource_id=rid)["ledger_refunded"] is False
    for op, kw in (
        (repo.get, dict(tenant_id="school", resource_id=rid)),
        (repo.create, CREATE),
        (repo.update, dict(**WHO, resource_id=rid, expected_version=3, payload_updates={})),
        (repo.soft_delete, dict(**WHO, resource_id=rid)),
    ):
        with pytest.raises(R42DomainError) as exc:
            op(**kw)
        assert exc.value.status_code == 410
    assert repo.ledger_summary(tenant_id="school") == dict(
        feature_id="R42-F01",
        tenant_id="school",
        entry_count=3,
        total_units=2,
        total_cost_micro_usd=150,
    )
    for change in (
        "DELETE FROM " + repo.ledger_table,
        "UPDATE " + repo.ledger_table + " SET units=0",
    ):
        with (
            pytest.raises(sqlite3.IntegrityError, match="append only"),
            repo.transaction("school", write=True) as conn,
        ):
            conn.execute(change)
    repo.close()


def test_concurrent_connections_have_one_winner_and_one_debit_per_write(tmp_path):
    stores = [repository(tmp_path / "state") for _ in range(6)]
    with ThreadPoolExecutor(6) as pool:
        writes = list(pool.map(lambda repo: repo.create(**CREATE), stores))
        assert sum(created for _, created in writes) == 1
        assert len({obj.resource_id for obj, _ in writes}) == 1
        rid = writes[0][0].resource_id

        def update(store):
            try:
                return store.update(
                    **WHO, resource_id=rid, expected_version=1, payload_updates={"subject": "Math"}
                ).version
            except R42DomainError as error:
                return error.status_code

        assert sorted(pool.map(update, stores)) == [2, 409, 409, 409, 409, 409]
    assert stores[0].ledger_summary(tenant_id="school")["entry_count"] == 2
    for store in stores:
        store.close()


def test_quota_and_breaker_are_shared_and_isolated(tmp_path):
    a, b = (repository(tmp_path / "state", rate_limit_max=1, cb_threshold=2) for _ in range(2))
    a.list_active(tenant_id="school")
    with pytest.raises(R42DomainError) as limit:
        b.list_active(tenant_id="school")
    assert limit.value.status_code == 429
    assert b.list_active(tenant_id="other") == []
    a.circuit_breaker.record_failure("school")
    b.circuit_breaker.record_failure("school")
    with pytest.raises(R42DomainError) as unavailable:
        a.list_active(tenant_id="school")
    assert unavailable.value.status_code == 503
    a.circuit_breaker.record_success("school")
    assert not b.healthz(tenant_id="school")["circuit_breaker"]["open"]
    a.close()
    b.close()


def test_reject_invalid_edges_tables_and_duplicate_nodes():
    assert validate_dag_kahn(["b", "a"], [("a", "b")]) == ["a", "b"]
    for nodes, edges in [
        (["n", "n"], []),
        (["a"], [("a", "b")]),
        (["a"], [("a", "a")]),
        (["a", "b"], [("a", "b"), ("b", "a")]),
    ]:
        with pytest.raises(R42DomainError):
            validate_dag_kahn(nodes, edges)
    with pytest.raises(ValueError, match="Unregistered"):
        SQLiteR42FeatureRepository(
            feature_id="R42-F01",
            state_table="r42_api_keys",
            ledger_table="invalid",
            event_type="create",
            source_uri="/",
        )


def test_migrations_fail_closed_and_roll_back_partial_schema(monkeypatch, tmp_path):
    from core import r42_database as db

    with pytest.raises(RuntimeError, match="Incomplete R42"):
        monkeypatch.setattr(db, "MIGRATIONS_DIR", tmp_path)
        repository(tmp_path / "missing.db")
    for n in range(1, 20):
        (tmp_path / f"step_{n:04d}_tables.sql").write_text(f"CREATE TABLE t{n} (id TEXT);")
    last = tmp_path / "step_0019_tables.sql"
    last.write_text("CREATE TABLE unfinished (id")
    path = tmp_path / "interrupted.db"
    with pytest.raises(RuntimeError, match="Incomplete SQL"):
        repository(path)
    with sqlite3.connect(path) as read:
        assert read.execute("SELECT name FROM sqlite_master WHERE type='table'").fetchall() == []
    last.rename(tmp_path / "step_0020_tables.sql")
    with pytest.raises(RuntimeError, match="Unexpected migration sequence"):
        repository(path)


def test_migration_history_rejects_drift_and_unknown_versions(tmp_path):
    path = tmp_path / "db.sqlite"
    repo = repository(path)
    assert repo.db_path == str(path)
    with pytest.raises(ValueError, match="Tenant"):
        with repo.transaction(" "):
            pytest.fail("A transaction needs a tenant")
    repo.close()
    with sqlite3.connect(path) as writer:
        writer.execute("UPDATE r42_schema SET digest='modified'")
    with pytest.raises(RuntimeError, match="Modified R42"):
        repository(path)
    with sqlite3.connect(path) as writer:
        writer.execute("INSERT INTO r42_schema VALUES ('future.sql','future')")
    with pytest.raises(RuntimeError, match="unknown R42"):
        repository(path)


def test_registry_owns_identifiers_and_values_remain_data(tmp_path, monkeypatch):
    name = "O'Brien — {state} (unit ?)"
    repo = repository(tmp_path / "values.sqlite")
    try:
        with pytest.raises(AttributeError):
            repo.state_table = FEATURES["R42-F02"].state
        with pytest.raises(AttributeError):
            repo.ledger_table = FEATURES["R42-F02"].ledger
        row, created = repo.create(**(CREATE | {"payload": {"name": name}}))
        assert created and repo.get(tenant_id="school", resource_id=row.resource_id).payload == {
            "name": name
        }
        assert repo.ledger_summary(tenant_id="school")["entry_count"] == 1
    finally:
        repo.close()

    feature = FEATURES["R42-F01"]
    for fields in ({"state": 'wrong"table'}, {"ledger": "y" * 64}):
        monkeypatch.setitem(FEATURES, "R42-F01", feature._replace(**fields))
        with pytest.raises(ValueError, match="Invalid R42 database identifier"):
            repository(tmp_path / "invalid.sqlite")
        assert not (tmp_path / "invalid.sqlite").exists()
