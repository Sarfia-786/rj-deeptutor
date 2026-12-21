"""Shared 4-layer production runtime primitives for R42 features (SQLite/SQL persistence).

Provides:
- Standard cryptography (SHA-256, HMAC-SHA256, hmac.compare_digest)
- CloudEvents 1.0 builder + SSE streaming generator
- Kahn's algorithm DAG cycle detection
- Per-tenant sliding-window circuit breaker (5 failures / 30s)
- Per-tenant sliding-window rate limiter (429)
- Real SQLite repository with idempotency deduplication, tenant isolation,
  optimistic locking, soft-delete non-resurrection, and immutable usage ledgers.
"""

from __future__ import annotations

from collections import deque
from collections.abc import Iterator
from dataclasses import dataclass
from datetime import datetime, timezone
import hashlib
import hmac
import json
import os
import re
import sqlite3
import time
from typing import Any, LiteralString
import uuid

from core.r42_database import Database, database_path
from core.r42_features import FEATURES


class R42DomainError(Exception):
    """Structured domain exception mapped to HTTP status codes by FastAPI routers."""

    def __init__(self, status_code: int, code: str, message: str) -> None:
        super().__init__(message)
        self.status_code = status_code
        self.code = code
        self.message = message


def canonical_json(data: Any) -> str:
    return json.dumps(
        data, sort_keys=True, separators=(",", ":"), ensure_ascii=True, allow_nan=False
    )


def compute_sha256_hex(data: Any) -> str:
    raw = data if isinstance(data, bytes) else canonical_json(data).encode("utf-8")
    return hashlib.sha256(raw).hexdigest()


def get_event_signing_secret() -> str:
    secret = os.getenv("R42_EVENT_SIGNING_SECRET", "").strip()
    if not secret or len(secret.encode()) < 32 or secret == os.getenv("R42_AUTH_SECRET"):
        raise R42DomainError(
            503,
            "SIGNING_SECRET_UNCONFIGURED",
            "Set an independent R42_EVENT_SIGNING_SECRET (at least 32 bytes).",
        )
    return secret


def compute_hmac_sha256(payload: str, secret: str | None = None) -> str:
    key = (secret if secret is not None else get_event_signing_secret()).encode("utf-8")
    return hmac.new(key, payload.encode("utf-8"), hashlib.sha256).hexdigest()


def verify_hmac_sha256(payload: str, signature: str, secret: str | None = None) -> bool:
    expected = compute_hmac_sha256(payload, secret=secret)
    return signature.isascii() and hmac.compare_digest(expected, signature)


def validate_dag_kahn(nodes: list[str], edges: list[tuple[str, str]]) -> list[str]:
    """Validate a directed graph is acyclic via Kahn's algorithm; return topological order."""
    node_set = set(nodes)
    if len(nodes) != len(node_set):
        raise R42DomainError(400, "DUPLICATE_NODE", "Node IDs must be unique")
    indegree: dict[str, int] = {n: 0 for n in node_set}
    adj: dict[str, list[str]] = {n: [] for n in node_set}
    for src, dst in edges:
        if src not in node_set or dst not in node_set:
            raise R42DomainError(
                400,
                "INVALID_DAG_EDGE",
                f"Edge ({src} -> {dst}) references unknown node.",
            )
        if src == dst:
            raise R42DomainError(
                400,
                "CYCLE_DETECTED",
                f"Self-loop detected on node '{src}'.",
            )
        adj[src].append(dst)
        indegree[dst] += 1

    queue = deque(sorted(n for n, deg in indegree.items() if deg == 0))
    order: list[str] = []
    while queue:
        cur = queue.popleft()
        order.append(cur)
        for nxt in sorted(adj[cur]):
            indegree[nxt] -= 1
            if indegree[nxt] == 0:
                queue.append(nxt)

    if len(order) != len(node_set):
        raise R42DomainError(
            400,
            "CYCLE_DETECTED",
            "Directed graph contains a cycle and failed Kahn topological validation.",
        )
    return order


def build_cloudevent_v1(
    *,
    event_type: str,
    source: str,
    subject: str,
    tenant_id: str,
    data: dict[str, Any],
) -> tuple[dict[str, Any], str]:
    event = {
        "specversion": "1.0",
        "id": f"evt_{uuid.uuid4().hex}",
        "type": event_type,
        "source": source,
        "subject": subject,
        "tenantid": tenant_id,
        "time": datetime.now(timezone.utc).isoformat(),
        "datacontenttype": "application/json",
        "data": data,
    }
    serialized = canonical_json(event)
    signature = compute_hmac_sha256(serialized)
    return event, signature


class _Window:
    """Use the same database across workers. Serialize admission and window pruning."""

    def __init__(self, db: Database, kind: str, limit: int, seconds: float):
        if seconds <= 0 or limit <= 0:
            raise ValueError("Window and limit must be positive")
        self.db, self.kind, self.limit, self.window_seconds = db, kind, limit, seconds

    def _count(self, tenant_id, *, append=False, clear=False):
        with self.db.transaction(tenant_id, write=True) as conn:
            now = time.time()
            key = self.db.feature_id, tenant_id, self.kind
            conn.execute(
                "DELETE FROM r42_guard_windows WHERE feature_id=? AND tenant_id=? AND kind=? AND observed_at <= ?",
                (*key, now - self.window_seconds),
            )
            if clear:
                conn.execute(
                    "DELETE FROM r42_guard_windows WHERE feature_id=? AND tenant_id=? AND kind=?",
                    key,
                )
                return 0
            count = conn.execute(
                "SELECT COUNT(*) AS n FROM r42_guard_windows WHERE feature_id=? AND tenant_id=? AND kind=?",
                key,
            ).fetchone()["n"]
            if append:
                if count >= self.limit and self.kind == "rate":
                    raise R42DomainError(429, "RATE_LIMITED", "Request window exhausted")
                conn.execute("INSERT INTO r42_guard_windows VALUES (?,?,?,?)", (*key, now))
                count += 1
            return count


class PerTenantCircuitBreaker(_Window):
    def __init__(
        self,
        failure_threshold: int = 5,
        window_seconds: float = 30.0,
        *,
        db: Database | None = None,
    ):
        super().__init__(
            db or Database("circuit", None), "failure", failure_threshold, window_seconds
        )
        self.failure_threshold = failure_threshold

    def check(self, tenant_id: str) -> None:
        if self._count(tenant_id) >= self.limit:
            raise R42DomainError(503, "CIRCUIT_OPEN", "Service temporarily unavailable")

    def record_failure(self, tenant_id: str) -> int:
        return self._count(tenant_id, append=True)

    def record_success(self, tenant_id: str) -> None:
        self._count(tenant_id, clear=True)

    def state(self, tenant_id: str) -> dict[str, Any]:
        n = self._count(tenant_id)
        return {
            "open": n >= self.limit,
            "recent_failures": n,
            "threshold": self.limit,
            "window_seconds": self.window_seconds,
        }


class PerTenantRateLimiter(_Window):
    def __init__(
        self, max_requests: int = 120, window_seconds: float = 60.0, *, db: Database | None = None
    ):
        super().__init__(db or Database("rate", None), "rate", max_requests, window_seconds)
        self.max_requests = max_requests

    def consume(self, tenant_id: str) -> int:
        return self.limit - self._count(tenant_id, append=True)


@dataclass(frozen=True)
class StoredResource:
    resource_id: str
    tenant_id: str
    actor_id: str
    version: int
    status: str
    payload: dict[str, Any]
    payload_sha256: str
    created_at: float
    updated_at: float


class SQLiteR42FeatureRepository:
    """Transactional repository for one registered R42 feature on SQLite or PostgreSQL."""

    def __init__(
        self,
        *,
        feature_id: str,
        state_table: str,
        ledger_table: str,
        event_type: str,
        source_uri: str,
        db_path: str | None = None,
        rate_limit_max: int = 120,
        cb_threshold: int = 5,
    ) -> None:
        self.feature_id = feature_id
        self.event_type = event_type
        self.source_uri = source_uri
        feature = FEATURES.get(feature_id)
        if not feature or (feature.state, feature.ledger) != (state_table, ledger_table):
            raise ValueError("Unregistered state or usage table for R42 feature")
        if any(
            not re.fullmatch(r"[a-z][a-z0-9_]{0,62}", name)
            for name in (feature.state, feature.ledger)
        ):
            raise ValueError("Invalid R42 database identifier")
        self._feature = feature
        self._database = Database(feature_id, db_path)
        self._path = (
            database_path("R42_PROD_DB_PATH", db_path)
            if self._database.sqlite is not None
            else None
        )
        self._lock = self._database.lock
        self.circuit_breaker = PerTenantCircuitBreaker(
            failure_threshold=cb_threshold, db=self._database
        )
        self.rate_limiter = PerTenantRateLimiter(max_requests=rate_limit_max, db=self._database)

    @property
    def state_table(self) -> str:
        return self._feature.state

    @property
    def ledger_table(self) -> str:
        return self._feature.ledger

    def _sql(self, statement: LiteralString, *, lock_row: bool = False) -> str:
        """Bind only quoted, immutable identifiers. All data stays in driver parameters."""
        query = statement.format(
            state=f'"{self._feature.state}"', ledger=f'"{self._feature.ledger}"'
        )
        if lock_row and self._database.pool is not None:
            return query + " FOR UPDATE"
        return query

    @property
    def db_path(self) -> str:
        if self._database.sqlite is None:
            raise RuntimeError("No SQLite file exists for PostgreSQL storage")
        return self._path

    @property
    def _conn(self):
        # Legacy SQLite-only adapters use auxiliary tables. A production adapter
        # must request a tenant transaction rather than borrowing this handle.
        if self._database.sqlite is None:
            raise RuntimeError("Use a tenant transaction for PostgreSQL")
        return self._database.sqlite

    def close(self) -> None:
        with self._lock:
            if self._database.sqlite is not None:
                self._database.sqlite.close()

    def transaction(self, tenant_id: str, *, write: bool = False):
        return self._database.transaction(tenant_id, write=write)

    def _row_to_resource(self, row: sqlite3.Row) -> StoredResource:
        return StoredResource(
            resource_id=str(row["resource_id"]),
            tenant_id=str(row["tenant_id"]),
            actor_id=str(row["actor_id"]),
            version=int(row["version"]),
            status=str(row["status"]),
            payload=json.loads(str(row["payload_json"])),
            payload_sha256=str(row["payload_sha256"]),
            created_at=float(row["created_at"]),
            updated_at=float(row["updated_at"]),
        )

    def _emit_outbox_locked(
        self,
        conn,
        *,
        tenant_id: str,
        resource_id: str,
        action: str,
        data: dict[str, Any],
    ) -> None:
        event, sig = build_cloudevent_v1(
            event_type=self.event_type,
            source=self.source_uri,
            subject=f"{resource_id}:{action}",
            tenant_id=tenant_id,
            data={"action": action, "resource_id": resource_id, **data},
        )
        conn.execute(
            """
            INSERT INTO r42_outbox_events (
                event_id, feature_id, tenant_id, resource_id, event_type,
                cloudevent_json, signature_hmac, created_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                event["id"],
                self.feature_id,
                tenant_id,
                resource_id,
                self.event_type,
                canonical_json(event),
                sig,
                time.time(),
            ),
        )

    def _append_ledger_locked(
        self,
        conn,
        *,
        tenant_id: str,
        actor_id: str,
        resource_id: str,
        operation: str,
        units: int,
        cost_micro_usd: int,
    ) -> None:
        if units < 0 or cost_micro_usd < 0:
            raise R42DomainError(
                400, "NEGATIVE_LEDGER_ENTRY", "Usage ledger is immutable and non-negative."
            )
        conn.execute(
            self._sql("""
            INSERT INTO {ledger} (
                ledger_id, tenant_id, actor_id, resource_id, operation,
                units, cost_micro_usd, created_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?)
            """),
            (
                f"ldg_{uuid.uuid4().hex}",
                tenant_id,
                actor_id,
                resource_id,
                operation,
                units,
                cost_micro_usd,
                time.time(),
            ),
        )

    def create(
        self,
        *,
        tenant_id: str,
        actor_id: str,
        idempotency_key: str,
        payload: dict[str, Any],
        units: int = 1,
        cost_micro_usd: int = 100,
        status: str = "active",
    ) -> tuple[StoredResource, bool]:
        self.circuit_breaker.check(tenant_id)
        self.rate_limiter.consume(tenant_id)
        if not idempotency_key.strip() or len(idempotency_key) > 255:
            raise R42DomainError(
                400, "INVALID_KEY", "Idempotency-Key must contain 1–255 characters"
            )
        payload_hash = compute_sha256_hex(payload)
        now = time.time()

        with self.transaction(tenant_id, write=True) as conn:
            existing_idem = conn.execute(
                """
                SELECT payload_sha256, resource_id
                FROM r42_idempotency_keys
                WHERE feature_id = ? AND tenant_id = ? AND idempotency_key = ?
                """,
                (self.feature_id, tenant_id, idempotency_key),
            ).fetchone()
            if existing_idem is not None:
                if str(existing_idem["payload_sha256"]) != payload_hash:
                    raise R42DomainError(
                        409,
                        "IDEMPOTENCY_CONFLICT",
                        "Idempotency-Key already used with a different request payload.",
                    )
                row = conn.execute(
                    self._sql("SELECT * FROM {state} WHERE resource_id = ?"),
                    (str(existing_idem["resource_id"]),),
                ).fetchone()
                if row is None or row["deleted_at"] is not None:
                    raise R42DomainError(
                        410, "RESOURCE_DELETED", "Previously created resource was soft-deleted."
                    )
                if row["actor_id"] != actor_id or row["tenant_id"] != tenant_id:
                    raise R42DomainError(
                        409, "IDEMPOTENCY_CONFLICT", "Key belongs to a different principal"
                    )
                return self._row_to_resource(row), False

            resource_id = f"{self.feature_id.lower().replace('-', '_')}_{uuid.uuid4().hex[:12]}"
            conn.execute(
                self._sql("""
                INSERT INTO {state} (
                    resource_id, tenant_id, actor_id, version, status,
                    payload_json, payload_sha256, deleted_at, created_at, updated_at
                ) VALUES (?, ?, ?, 1, ?, ?, ?, NULL, ?, ?)
                """),
                (
                    resource_id,
                    tenant_id,
                    actor_id,
                    status,
                    canonical_json(payload),
                    payload_hash,
                    now,
                    now,
                ),
            )
            conn.execute(
                """
                INSERT INTO r42_idempotency_keys (
                    feature_id, tenant_id, idempotency_key, payload_sha256, resource_id, created_at
                ) VALUES (?, ?, ?, ?, ?, ?)
                """,
                (self.feature_id, tenant_id, idempotency_key, payload_hash, resource_id, now),
            )
            self._append_ledger_locked(
                conn,
                tenant_id=tenant_id,
                actor_id=actor_id,
                resource_id=resource_id,
                operation="create",
                units=units,
                cost_micro_usd=cost_micro_usd,
            )
            self._emit_outbox_locked(
                conn,
                tenant_id=tenant_id,
                resource_id=resource_id,
                action="created",
                data={"version": 1, "status": status, "payload_sha256": payload_hash},
            )
            row = conn.execute(
                self._sql("SELECT * FROM {state} WHERE resource_id = ?", lock_row=True),
                (resource_id,),
            ).fetchone()
            return self._row_to_resource(row), True

    def get(self, *, tenant_id: str, resource_id: str) -> StoredResource:
        self.circuit_breaker.check(tenant_id)
        self.rate_limiter.consume(tenant_id)
        with self.transaction(tenant_id) as conn:
            row = conn.execute(
                self._sql("SELECT * FROM {state} WHERE resource_id = ?"),
                (resource_id,),
            ).fetchone()
            if row is None:
                raise R42DomainError(404, "NOT_FOUND", f"Resource '{resource_id}' not found.")
            if str(row["tenant_id"]) != tenant_id:
                raise R42DomainError(403, "TENANT_MISMATCH", "Cross-tenant resource access denied.")
            if row["deleted_at"] is not None:
                raise R42DomainError(
                    410, "RESOURCE_DELETED", f"Resource '{resource_id}' was soft-deleted."
                )
            return self._row_to_resource(row)

    def list_active(self, *, tenant_id: str) -> list[StoredResource]:
        self.circuit_breaker.check(tenant_id)
        self.rate_limiter.consume(tenant_id)
        with self.transaction(tenant_id) as conn:
            rows = conn.execute(
                self._sql("""
                SELECT * FROM {state}
                WHERE tenant_id = ? AND deleted_at IS NULL
                ORDER BY created_at DESC
                """),
                (tenant_id,),
            ).fetchall()
            return [self._row_to_resource(r) for r in rows]

    def update(
        self,
        *,
        tenant_id: str,
        actor_id: str,
        resource_id: str,
        expected_version: int,
        payload_updates: dict[str, Any],
        status: str | None = None,
        units: int = 1,
        cost_micro_usd: int = 50,
    ) -> StoredResource:
        self.circuit_breaker.check(tenant_id)
        self.rate_limiter.consume(tenant_id)
        with self.transaction(tenant_id, write=True) as conn:
            row = conn.execute(
                self._sql("SELECT * FROM {state} WHERE resource_id = ?", lock_row=True),
                (resource_id,),
            ).fetchone()
            if row is None:
                raise R42DomainError(404, "NOT_FOUND", f"Resource '{resource_id}' not found.")
            if str(row["tenant_id"]) != tenant_id:
                raise R42DomainError(403, "TENANT_MISMATCH", "Cross-tenant update denied.")
            if row["deleted_at"] is not None:
                raise R42DomainError(
                    410,
                    "RESOURCE_DELETED",
                    "Soft-deleted resources cannot be resurrected or modified.",
                )
            current_version = int(row["version"])
            if current_version != expected_version:
                raise R42DomainError(
                    409,
                    "VERSION_CONFLICT",
                    f"Optimistic lock failed: expected version {expected_version}, found {current_version}.",
                )
            merged = json.loads(str(row["payload_json"]))
            merged.update(payload_updates)
            new_status = status if status is not None else str(row["status"])
            new_version = current_version + 1
            payload_hash = compute_sha256_hex(merged)
            now = time.time()
            cursor = conn.execute(
                self._sql("""
                UPDATE {state}
                SET version = ?, status = ?, payload_json = ?, payload_sha256 = ?, updated_at = ?
                WHERE resource_id = ? AND tenant_id = ? AND version = ?
                """),
                (
                    new_version,
                    new_status,
                    canonical_json(merged),
                    payload_hash,
                    now,
                    resource_id,
                    tenant_id,
                    expected_version,
                ),
            )
            if cursor.rowcount != 1:
                raise R42DomainError(409, "VERSION_CONFLICT", "Resource changed during write")
            self._append_ledger_locked(
                conn,
                tenant_id=tenant_id,
                actor_id=actor_id,
                resource_id=resource_id,
                operation="update",
                units=units,
                cost_micro_usd=cost_micro_usd,
            )
            self._emit_outbox_locked(
                conn,
                tenant_id=tenant_id,
                resource_id=resource_id,
                action="updated",
                data={"version": new_version, "status": new_status, "payload_sha256": payload_hash},
            )
            updated = conn.execute(
                self._sql("SELECT * FROM {state} WHERE resource_id = ?", lock_row=True),
                (resource_id,),
            ).fetchone()
            return self._row_to_resource(updated)

    def soft_delete(
        self,
        *,
        tenant_id: str,
        actor_id: str,
        resource_id: str,
    ) -> dict[str, Any]:
        self.circuit_breaker.check(tenant_id)
        self.rate_limiter.consume(tenant_id)
        now = time.time()
        with self.transaction(tenant_id, write=True) as conn:
            row = conn.execute(
                self._sql("SELECT * FROM {state} WHERE resource_id = ?", lock_row=True),
                (resource_id,),
            ).fetchone()
            if row is None:
                raise R42DomainError(404, "NOT_FOUND", f"Resource '{resource_id}' not found.")
            if str(row["tenant_id"]) != tenant_id:
                raise R42DomainError(403, "TENANT_MISMATCH", "Cross-tenant delete denied.")
            if row["deleted_at"] is not None:
                raise R42DomainError(410, "RESOURCE_DELETED", "Resource is already soft-deleted.")

            cursor = conn.execute(
                self._sql("""
                UPDATE {state}
                SET status = 'deleted', version = version + 1, deleted_at = ?, updated_at = ?
                WHERE resource_id = ? AND tenant_id = ? AND deleted_at IS NULL
                """),
                (now, now, resource_id, tenant_id),
            )
            # Immutable ledger: soft delete records 0 units/cost and NEVER refunds prior rows.
            if cursor.rowcount != 1:
                raise R42DomainError(409, "VERSION_CONFLICT", "Resource changed during write")
            self._append_ledger_locked(
                conn,
                tenant_id=tenant_id,
                actor_id=actor_id,
                resource_id=resource_id,
                operation="delete_soft",
                units=0,
                cost_micro_usd=0,
            )
            self._emit_outbox_locked(
                conn,
                tenant_id=tenant_id,
                resource_id=resource_id,
                action="deleted",
                data={"deleted_at": now, "ledger_refunded": False},
            )
            return {
                "resource_id": resource_id,
                "tenant_id": tenant_id,
                "status": "deleted",
                "deleted_at": now,
                "ledger_refunded": False,
            }

    def ledger_summary(self, *, tenant_id: str) -> dict[str, Any]:
        with self.transaction(tenant_id) as conn:
            row = conn.execute(
                self._sql("""
                SELECT COUNT(*) AS entry_count,
                       COALESCE(SUM(units), 0) AS total_units,
                       COALESCE(SUM(cost_micro_usd), 0) AS total_cost_micro_usd
                FROM {ledger}
                WHERE tenant_id = ?
                """),
                (tenant_id,),
            ).fetchone()
            return {
                "feature_id": self.feature_id,
                "tenant_id": tenant_id,
                "entry_count": int(row["entry_count"]),
                "total_units": int(row["total_units"]),
                "total_cost_micro_usd": int(row["total_cost_micro_usd"]),
            }

    def healthz(self, *, tenant_id: str) -> dict[str, Any]:
        with self.transaction(tenant_id) as conn:
            row = conn.execute(
                self._sql(
                    "SELECT COUNT(*) AS cnt FROM {state} WHERE tenant_id = ? AND deleted_at IS NULL"
                ),
                (tenant_id,),
            ).fetchone()
        return {
            "status": "ok",
            "feature_id": self.feature_id,
            "tenant_id": tenant_id,
            "active_resources": int(row["cnt"]),
            "circuit_breaker": self.circuit_breaker.state(tenant_id),
        }

    def stream_events(self, *, tenant_id: str, resource_id: str) -> Iterator[str]:
        # Validate ownership/existence before opening SSE stream
        self.get(tenant_id=tenant_id, resource_id=resource_id)
        with self.transaction(tenant_id) as conn:
            rows = conn.execute(
                """
                SELECT event_id, event_type, cloudevent_json, signature_hmac
                FROM r42_outbox_events
                WHERE feature_id = ? AND tenant_id = ? AND resource_id = ?
                ORDER BY created_at ASC
                """,
                (self.feature_id, tenant_id, resource_id),
            ).fetchall()

        def _gen() -> Iterator[str]:
            for r in rows:
                if not verify_hmac_sha256(str(r["cloudevent_json"]), str(r["signature_hmac"])):
                    raise R42DomainError(500, "EVENT_INTEGRITY", "Invalid event signature")
                frame = {
                    "event": json.loads(str(r["cloudevent_json"])),
                    "signature_hmac": str(r["signature_hmac"]),
                }
                yield (
                    f"id: {r['event_id']}\n"
                    f"event: {r['event_type']}\n"
                    f"data: {canonical_json(frame)}\n\n"
                )

        return _gen()
