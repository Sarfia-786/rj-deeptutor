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
from pathlib import Path
import sqlite3
import threading
import time
from typing import Any
import uuid

MIGRATIONS_DIR = Path(__file__).resolve().parents[1] / "db" / "migrations"


class R42DomainError(Exception):
    """Structured domain exception mapped to HTTP status codes by FastAPI routers."""

    def __init__(self, status_code: int, code: str, message: str) -> None:
        super().__init__(message)
        self.status_code = status_code
        self.code = code
        self.message = message


def canonical_json(data: Any) -> str:
    return json.dumps(data, sort_keys=True, separators=(",", ":"), ensure_ascii=True)


def compute_sha256_hex(data: Any) -> str:
    raw = data if isinstance(data, bytes) else canonical_json(data).encode("utf-8")
    return hashlib.sha256(raw).hexdigest()


def get_event_signing_secret() -> str:
    secret = os.getenv("R42_EVENT_SIGNING_SECRET") or os.getenv("R42_AUTH_SECRET")
    if not secret or len(secret) < 16:
        raise R42DomainError(
            500,
            "SIGNING_SECRET_UNCONFIGURED",
            "R42_EVENT_SIGNING_SECRET or R42_AUTH_SECRET must be configured (>= 16 chars).",
        )
    return secret


def compute_hmac_sha256(payload: str, secret: str | None = None) -> str:
    key = (secret if secret is not None else get_event_signing_secret()).encode("utf-8")
    return hmac.new(key, payload.encode("utf-8"), hashlib.sha256).hexdigest()


def verify_hmac_sha256(payload: str, signature: str, secret: str | None = None) -> bool:
    expected = compute_hmac_sha256(payload, secret=secret)
    return hmac.compare_digest(expected, signature)


def validate_dag_kahn(nodes: list[str], edges: list[tuple[str, str]]) -> list[str]:
    """Validate a directed graph is acyclic via Kahn's algorithm; return topological order."""
    node_set = set(nodes)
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


class PerTenantCircuitBreaker:
    """Sliding-window per-tenant circuit breaker (default: 5 failures in 30s)."""

    def __init__(self, failure_threshold: int = 5, window_seconds: float = 30.0) -> None:
        self.failure_threshold = failure_threshold
        self.window_seconds = window_seconds
        self._lock = threading.RLock()
        self._failures: dict[str, deque[float]] = {}

    def _prune(self, tenant_id: str, now: float) -> deque[float]:
        dq = self._failures.setdefault(tenant_id, deque())
        cutoff = now - self.window_seconds
        while dq and dq[0] < cutoff:
            dq.popleft()
        return dq

    def check(self, tenant_id: str) -> None:
        now = time.monotonic()
        with self._lock:
            dq = self._prune(tenant_id, now)
            if len(dq) >= self.failure_threshold:
                raise R42DomainError(
                    503,
                    "CIRCUIT_OPEN",
                    f"Circuit breaker open for tenant '{tenant_id}' after {len(dq)} failures.",
                )

    def record_failure(self, tenant_id: str) -> int:
        now = time.monotonic()
        with self._lock:
            dq = self._prune(tenant_id, now)
            dq.append(now)
            return len(dq)

    def record_success(self, tenant_id: str) -> None:
        with self._lock:
            self._failures.pop(tenant_id, None)

    def state(self, tenant_id: str) -> dict[str, Any]:
        now = time.monotonic()
        with self._lock:
            dq = self._prune(tenant_id, now)
            return {
                "open": len(dq) >= self.failure_threshold,
                "recent_failures": len(dq),
                "threshold": self.failure_threshold,
                "window_seconds": self.window_seconds,
            }


class PerTenantRateLimiter:
    """Sliding-window per-tenant rate limiter."""

    def __init__(self, max_requests: int = 120, window_seconds: float = 60.0) -> None:
        self.max_requests = max_requests
        self.window_seconds = window_seconds
        self._lock = threading.RLock()
        self._hits: dict[str, deque[float]] = {}

    def consume(self, tenant_id: str) -> int:
        now = time.monotonic()
        with self._lock:
            dq = self._hits.setdefault(tenant_id, deque())
            cutoff = now - self.window_seconds
            while dq and dq[0] < cutoff:
                dq.popleft()
            if len(dq) >= self.max_requests:
                raise R42DomainError(
                    429,
                    "RATE_LIMITED",
                    f"Rate limit exceeded for tenant '{tenant_id}' ({self.max_requests}/{int(self.window_seconds)}s).",
                )
            dq.append(now)
            return self.max_requests - len(dq)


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
    """SQLite-backed production repository for an R42 feature."""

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
        self.state_table = state_table
        self.ledger_table = ledger_table
        self.event_type = event_type
        self.source_uri = source_uri
        self.db_path = db_path or os.getenv("R42_PROD_DB_PATH", ":memory:")
        self._lock = threading.RLock()
        self._conn = sqlite3.connect(self.db_path, check_same_thread=False)
        self._conn.row_factory = sqlite3.Row
        self.circuit_breaker = PerTenantCircuitBreaker(failure_threshold=cb_threshold)
        self.rate_limiter = PerTenantRateLimiter(max_requests=rate_limit_max)
        with self._lock:
            for sql_file in sorted(MIGRATIONS_DIR.glob("*.sql")):
                self._conn.executescript(sql_file.read_text(encoding="utf-8"))
            self._conn.commit()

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
        self._conn.execute(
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
        self._conn.execute(
            f"""
            INSERT INTO {self.ledger_table} (
                ledger_id, tenant_id, actor_id, resource_id, operation,
                units, cost_micro_usd, created_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?)
            """,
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
        payload_hash = compute_sha256_hex(payload)
        now = time.time()

        with self._lock:
            existing_idem = self._conn.execute(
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
                row = self._conn.execute(
                    f"SELECT * FROM {self.state_table} WHERE resource_id = ?",
                    (str(existing_idem["resource_id"]),),
                ).fetchone()
                if row is None or row["deleted_at"] is not None:
                    raise R42DomainError(
                        410, "RESOURCE_DELETED", "Previously created resource was soft-deleted."
                    )
                return self._row_to_resource(row), False

            resource_id = f"{self.feature_id.lower().replace('-', '_')}_{uuid.uuid4().hex[:12]}"
            self._conn.execute(
                f"""
                INSERT INTO {self.state_table} (
                    resource_id, tenant_id, actor_id, version, status,
                    payload_json, payload_sha256, deleted_at, created_at, updated_at
                ) VALUES (?, ?, ?, 1, ?, ?, ?, NULL, ?, ?)
                """,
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
            self._conn.execute(
                """
                INSERT INTO r42_idempotency_keys (
                    feature_id, tenant_id, idempotency_key, payload_sha256, resource_id, created_at
                ) VALUES (?, ?, ?, ?, ?, ?)
                """,
                (self.feature_id, tenant_id, idempotency_key, payload_hash, resource_id, now),
            )
            self._append_ledger_locked(
                tenant_id=tenant_id,
                actor_id=actor_id,
                resource_id=resource_id,
                operation="create",
                units=units,
                cost_micro_usd=cost_micro_usd,
            )
            self._emit_outbox_locked(
                tenant_id=tenant_id,
                resource_id=resource_id,
                action="created",
                data={"version": 1, "status": status, "payload_sha256": payload_hash},
            )
            self._conn.commit()
            row = self._conn.execute(
                f"SELECT * FROM {self.state_table} WHERE resource_id = ?",
                (resource_id,),
            ).fetchone()
            self.circuit_breaker.record_success(tenant_id)
            return self._row_to_resource(row), True

    def get(self, *, tenant_id: str, resource_id: str) -> StoredResource:
        self.circuit_breaker.check(tenant_id)
        self.rate_limiter.consume(tenant_id)
        with self._lock:
            row = self._conn.execute(
                f"SELECT * FROM {self.state_table} WHERE resource_id = ?",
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
        with self._lock:
            rows = self._conn.execute(
                f"""
                SELECT * FROM {self.state_table}
                WHERE tenant_id = ? AND deleted_at IS NULL
                ORDER BY created_at DESC
                """,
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
        with self._lock:
            row = self._conn.execute(
                f"SELECT * FROM {self.state_table} WHERE resource_id = ?",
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
            self._conn.execute(
                f"""
                UPDATE {self.state_table}
                SET version = ?, status = ?, payload_json = ?, payload_sha256 = ?, updated_at = ?
                WHERE resource_id = ? AND tenant_id = ? AND version = ?
                """,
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
            self._append_ledger_locked(
                tenant_id=tenant_id,
                actor_id=actor_id,
                resource_id=resource_id,
                operation="update",
                units=units,
                cost_micro_usd=cost_micro_usd,
            )
            self._emit_outbox_locked(
                tenant_id=tenant_id,
                resource_id=resource_id,
                action="updated",
                data={"version": new_version, "status": new_status, "payload_sha256": payload_hash},
            )
            self._conn.commit()
            updated = self._conn.execute(
                f"SELECT * FROM {self.state_table} WHERE resource_id = ?",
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
        with self._lock:
            row = self._conn.execute(
                f"SELECT * FROM {self.state_table} WHERE resource_id = ?",
                (resource_id,),
            ).fetchone()
            if row is None:
                raise R42DomainError(404, "NOT_FOUND", f"Resource '{resource_id}' not found.")
            if str(row["tenant_id"]) != tenant_id:
                raise R42DomainError(403, "TENANT_MISMATCH", "Cross-tenant delete denied.")
            if row["deleted_at"] is not None:
                raise R42DomainError(410, "RESOURCE_DELETED", "Resource is already soft-deleted.")

            self._conn.execute(
                f"""
                UPDATE {self.state_table}
                SET status = 'deleted', deleted_at = ?, updated_at = ?
                WHERE resource_id = ? AND tenant_id = ?
                """,
                (now, now, resource_id, tenant_id),
            )
            # Immutable ledger: soft delete records 0 units/cost and NEVER refunds prior rows.
            self._append_ledger_locked(
                tenant_id=tenant_id,
                actor_id=actor_id,
                resource_id=resource_id,
                operation="delete_soft",
                units=0,
                cost_micro_usd=0,
            )
            self._emit_outbox_locked(
                tenant_id=tenant_id,
                resource_id=resource_id,
                action="deleted",
                data={"deleted_at": now, "ledger_refunded": False},
            )
            self._conn.commit()
            return {
                "resource_id": resource_id,
                "tenant_id": tenant_id,
                "status": "deleted",
                "deleted_at": now,
                "ledger_refunded": False,
            }

    def ledger_summary(self, *, tenant_id: str) -> dict[str, Any]:
        with self._lock:
            row = self._conn.execute(
                f"""
                SELECT COUNT(*) AS entry_count,
                       COALESCE(SUM(units), 0) AS total_units,
                       COALESCE(SUM(cost_micro_usd), 0) AS total_cost_micro_usd
                FROM {self.ledger_table}
                WHERE tenant_id = ?
                """,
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
        with self._lock:
            row = self._conn.execute(
                f"SELECT COUNT(*) AS cnt FROM {self.state_table} WHERE tenant_id = ? AND deleted_at IS NULL",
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
        with self._lock:
            rows = self._conn.execute(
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
