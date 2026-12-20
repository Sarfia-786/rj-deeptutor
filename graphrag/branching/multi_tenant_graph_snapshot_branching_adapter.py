"""Layer 2 canonical adapter for R42-F59: Multi-Tenant Graph Snapshot & Branching.

Provides tenant-isolated graph snapshot lifecycle management, copy-on-write
branch cloning with delta compaction fallback, optimistic locking, immutable
usage ledger accounting, and CloudEvents SSE streaming backed by SQLite.
"""

from __future__ import annotations

from collections.abc import Iterator
import json
import threading
import time
from typing import Any
import uuid

from pydantic import BaseModel, Field

from core.r42_prod_runtime import R42DomainError, SQLiteR42FeatureRepository, StoredResource

FEATURE_ID = "R42-F59"
STATE_TABLE = "r42_f59_graph_branching_state"
LEDGER_TABLE = "r42_f59_graph_branching_usage_ledger"
DOMAIN_TABLE = "r42_f59_graph_branches"
EVENT_TYPE = "com.deeptutor.r42.f59.graph_branching"
SOURCE_URI = "urn:deeptutor:r42:f59:graph-branching"
BRANCH_CLONE_SLA_MS = 10000.0


class GraphBranchCreateRequest(BaseModel):
    """Request payload for creating a versioned graph snapshot resource."""

    graph_name: str
    default_branch: str = "main"
    base_nodes: list[str] = Field(default_factory=list)
    max_delta_layers: int = Field(default=5, ge=1, le=50)


class GraphBranchUpdateRequest(BaseModel):
    """Request payload for updating a graph snapshot configuration."""

    expected_version: int = Field(ge=1)
    max_delta_layers: int | None = None
    status: str | None = None


class GraphBranchResponse(BaseModel):
    """Serialized representation of a graph snapshot resource."""

    resource_id: str
    tenant_id: str
    actor_id: str
    version: int
    status: str
    payload_sha256: str
    graph_name: str
    default_branch: str
    base_nodes: list[str]
    max_delta_layers: int
    created_at: float
    updated_at: float


class BranchCloneRequest(BaseModel):
    """Request payload for cloning a branch with optional delta operations."""

    branch_name: str
    parent_branch: str = "main"
    delta_ops: list[dict[str, Any]] = Field(default_factory=list)
    compact_deltas: bool = False


class BranchCloneResponse(BaseModel):
    """Result payload returned after cloning a graph branch."""

    branch_id: str
    resource_id: str
    tenant_id: str
    branch_name: str
    parent_branch: str
    delta_count: int
    compacted: bool
    clone_ms: float
    sla_met: bool
    fallback_used: bool


def _compact_delta_ops(delta_ops: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Deduplicate delta operations by key, keeping the latest op per key."""
    deduped: dict[str, dict[str, Any]] = {}
    for op in delta_ops:
        raw_key = op.get("key") or op.get("node_id") or op.get("id")
        if raw_key is not None:
            key = str(raw_key)
        else:
            key = json.dumps(op, sort_keys=True, separators=(",", ":"), ensure_ascii=True)
        deduped[key] = op
    return list(deduped.values())


class GraphBranchingService:
    """Service layer for multi-tenant graph snapshot and branching operations."""

    def __init__(self, db_path: str | None = None) -> None:
        self.repo = SQLiteR42FeatureRepository(
            feature_id=FEATURE_ID,
            state_table=STATE_TABLE,
            ledger_table=LEDGER_TABLE,
            event_type=EVENT_TYPE,
            source_uri=SOURCE_URI,
            db_path=db_path,
        )
        self._ensure_branch_table()

    def _ensure_branch_table(self) -> None:
        with self.repo._lock:
            self.repo._conn.execute(
                f"""
                CREATE TABLE IF NOT EXISTS {DOMAIN_TABLE} (
                    branch_id TEXT PRIMARY KEY,
                    resource_id TEXT NOT NULL,
                    tenant_id TEXT NOT NULL,
                    actor_id TEXT NOT NULL,
                    branch_name TEXT NOT NULL,
                    parent_branch TEXT NOT NULL,
                    delta_ops_json TEXT NOT NULL,
                    delta_count INTEGER NOT NULL,
                    compacted INTEGER NOT NULL,
                    fallback_used INTEGER NOT NULL,
                    clone_ms REAL NOT NULL,
                    sla_met INTEGER NOT NULL,
                    created_at REAL NOT NULL
                )
                """
            )
            self.repo._conn.execute(
                f"""
                CREATE INDEX IF NOT EXISTS idx_{DOMAIN_TABLE}_resource_tenant
                ON {DOMAIN_TABLE} (resource_id, tenant_id, created_at)
                """
            )
            self.repo._conn.commit()

    @staticmethod
    def _to_response(resource: StoredResource) -> GraphBranchResponse:
        payload = resource.payload
        return GraphBranchResponse(
            resource_id=resource.resource_id,
            tenant_id=resource.tenant_id,
            actor_id=resource.actor_id,
            version=resource.version,
            status=resource.status,
            payload_sha256=resource.payload_sha256,
            graph_name=str(payload["graph_name"]),
            default_branch=str(payload.get("default_branch", "main")),
            base_nodes=[str(node) for node in payload.get("base_nodes", [])],
            max_delta_layers=int(payload.get("max_delta_layers", 5)),
            created_at=resource.created_at,
            updated_at=resource.updated_at,
        )

    def create(
        self,
        *,
        tenant_id: str,
        actor_id: str,
        idempotency_key: str,
        req: GraphBranchCreateRequest,
    ) -> tuple[GraphBranchResponse, bool]:
        if not req.graph_name.strip():
            raise R42DomainError(400, "INVALID_GRAPH_NAME", "graph_name must not be blank.")
        if not req.default_branch.strip():
            raise R42DomainError(400, "INVALID_DEFAULT_BRANCH", "default_branch must not be blank.")
        payload: dict[str, Any] = {
            "graph_name": req.graph_name.strip(),
            "default_branch": req.default_branch.strip(),
            "base_nodes": list(req.base_nodes),
            "max_delta_layers": req.max_delta_layers,
        }
        resource, created = self.repo.create(
            tenant_id=tenant_id,
            actor_id=actor_id,
            idempotency_key=idempotency_key,
            payload=payload,
            units=1,
            cost_micro_usd=150,
        )
        return self._to_response(resource), created

    def list_active(self, *, tenant_id: str) -> list[GraphBranchResponse]:
        return [self._to_response(r) for r in self.repo.list_active(tenant_id=tenant_id)]

    def get(self, *, tenant_id: str, resource_id: str) -> GraphBranchResponse:
        return self._to_response(self.repo.get(tenant_id=tenant_id, resource_id=resource_id))

    def update(
        self,
        *,
        tenant_id: str,
        actor_id: str,
        resource_id: str,
        req: GraphBranchUpdateRequest,
    ) -> GraphBranchResponse:
        updates: dict[str, Any] = {}
        if req.max_delta_layers is not None:
            if not (1 <= req.max_delta_layers <= 50):
                raise R42DomainError(
                    400,
                    "INVALID_MAX_DELTA_LAYERS",
                    "max_delta_layers must be between 1 and 50.",
                )
            updates["max_delta_layers"] = req.max_delta_layers
        resource = self.repo.update(
            tenant_id=tenant_id,
            actor_id=actor_id,
            resource_id=resource_id,
            expected_version=req.expected_version,
            payload_updates=updates,
            status=req.status,
            units=1,
            cost_micro_usd=75,
        )
        return self._to_response(resource)

    def soft_delete(
        self,
        *,
        tenant_id: str,
        actor_id: str,
        resource_id: str,
    ) -> dict[str, Any]:
        return self.repo.soft_delete(
            tenant_id=tenant_id,
            actor_id=actor_id,
            resource_id=resource_id,
        )

    def clone_branch(
        self,
        *,
        tenant_id: str,
        actor_id: str,
        resource_id: str,
        req: BranchCloneRequest,
    ) -> BranchCloneResponse:
        if not req.branch_name.strip():
            raise R42DomainError(400, "INVALID_BRANCH_NAME", "branch_name must not be blank.")
        if not req.parent_branch.strip():
            raise R42DomainError(400, "INVALID_PARENT_BRANCH", "parent_branch must not be blank.")

        resource = self.repo.get(tenant_id=tenant_id, resource_id=resource_id)
        max_delta_layers = int(resource.payload.get("max_delta_layers", 5))

        t0 = time.perf_counter()
        should_compact = req.compact_deltas or len(req.delta_ops) > max_delta_layers
        if should_compact:
            effective_ops = _compact_delta_ops(req.delta_ops)
            compacted = True
            fallback_used = True
        else:
            effective_ops = list(req.delta_ops)
            compacted = False
            fallback_used = False

        branch_id = f"br_{uuid.uuid4().hex[:12]}"
        branch_name = req.branch_name.strip()
        parent_branch = req.parent_branch.strip()
        delta_count = len(effective_ops)
        clone_ms = round((time.perf_counter() - t0) * 1000.0, 3)
        sla_met = clone_ms < BRANCH_CLONE_SLA_MS
        now = time.time()

        with self.repo._lock:
            self.repo._conn.execute(
                f"""
                INSERT INTO {DOMAIN_TABLE} (
                    branch_id, resource_id, tenant_id, actor_id, branch_name,
                    parent_branch, delta_ops_json, delta_count, compacted,
                    fallback_used, clone_ms, sla_met, created_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    branch_id,
                    resource_id,
                    tenant_id,
                    actor_id,
                    branch_name,
                    parent_branch,
                    json.dumps(effective_ops, sort_keys=True, separators=(",", ":")),
                    delta_count,
                    int(compacted),
                    int(fallback_used),
                    clone_ms,
                    int(sla_met),
                    now,
                ),
            )
            self.repo._append_ledger_locked(
                tenant_id=tenant_id,
                actor_id=actor_id,
                resource_id=resource_id,
                operation="clone_branch",
                units=max(1, delta_count),
                cost_micro_usd=100 + (delta_count * 10),
            )
            self.repo._emit_outbox_locked(
                tenant_id=tenant_id,
                resource_id=resource_id,
                action="branch_cloned",
                data={
                    "branch_id": branch_id,
                    "branch_name": branch_name,
                    "parent_branch": parent_branch,
                    "delta_count": delta_count,
                    "compacted": compacted,
                    "clone_ms": clone_ms,
                    "sla_met": sla_met,
                    "fallback_used": fallback_used,
                },
            )
            self.repo._conn.commit()

        return BranchCloneResponse(
            branch_id=branch_id,
            resource_id=resource_id,
            tenant_id=tenant_id,
            branch_name=branch_name,
            parent_branch=parent_branch,
            delta_count=delta_count,
            compacted=compacted,
            clone_ms=clone_ms,
            sla_met=sla_met,
            fallback_used=fallback_used,
        )

    def list_branches(self, *, tenant_id: str, resource_id: str) -> list[dict[str, Any]]:
        self.repo.get(tenant_id=tenant_id, resource_id=resource_id)
        with self.repo._lock:
            rows = self.repo._conn.execute(
                f"""
                SELECT branch_id, resource_id, tenant_id, actor_id, branch_name,
                       parent_branch, delta_ops_json, delta_count, compacted,
                       fallback_used, clone_ms, sla_met, created_at
                FROM {DOMAIN_TABLE}
                WHERE resource_id = ? AND tenant_id = ?
                ORDER BY created_at ASC
                """,
                (resource_id, tenant_id),
            ).fetchall()
        return [
            {
                "branch_id": str(r["branch_id"]),
                "resource_id": str(r["resource_id"]),
                "tenant_id": str(r["tenant_id"]),
                "actor_id": str(r["actor_id"]),
                "branch_name": str(r["branch_name"]),
                "parent_branch": str(r["parent_branch"]),
                "delta_ops": json.loads(str(r["delta_ops_json"])),
                "delta_count": int(r["delta_count"]),
                "compacted": bool(r["compacted"]),
                "fallback_used": bool(r["fallback_used"]),
                "clone_ms": float(r["clone_ms"]),
                "sla_met": bool(r["sla_met"]),
                "created_at": float(r["created_at"]),
            }
            for r in rows
        ]

    def ledger_summary(self, *, tenant_id: str) -> dict[str, Any]:
        return self.repo.ledger_summary(tenant_id=tenant_id)

    def healthz(self, *, tenant_id: str) -> dict[str, Any]:
        return self.repo.healthz(tenant_id=tenant_id)

    def stream_events(self, *, tenant_id: str, resource_id: str) -> Iterator[str]:
        return self.repo.stream_events(tenant_id=tenant_id, resource_id=resource_id)


_SERVICE_LOCK = threading.RLock()
_SERVICE: GraphBranchingService | None = None


def get_f59_service(db_path: str | None = None) -> GraphBranchingService:
    """Return the singleton R42-F59 service, re-initializing if db_path changes."""
    global _SERVICE
    with _SERVICE_LOCK:
        if _SERVICE is None or (db_path is not None and _SERVICE.repo.db_path != db_path):
            _SERVICE = GraphBranchingService(db_path=db_path)
        return _SERVICE


def reset_f59_service() -> None:
    """Clear the singleton R42-F59 service instance (primarily for tests)."""
    global _SERVICE
    with _SERVICE_LOCK:
        _SERVICE = None
