"""R42-F44: R22 ReBAC Edge-Filtered Graph Walk adapter.

Provides tenant-isolated CRUD persistence via ``SQLiteR42FeatureRepository``
plus bounded BFS edge-filtered traversal with fail-closed degradation when
R22 is degraded, audit logging into ``r42_f44_walk_audits``, and <10ms SLA tracking.
"""

from __future__ import annotations

from collections import deque
from collections.abc import Iterator
import threading
import time
from typing import Any
import uuid

from pydantic import BaseModel, Field

from core.r42_prod_runtime import (
    R42DomainError,
    SQLiteR42FeatureRepository,
    StoredResource,
)

FEATURE_ID = "R42-F44"
STATE_TABLE = "rj_deeptutor_rebac_walks_f44"
LEDGER_TABLE = "rj_deeptutor_rebac_f44_usage_ledger"
EVENT_TYPE = "com.strataiq.r42.r22_rebac_edge_filtered_graph_walk.v1"
SOURCE_URI = "/api/v2/rj_deeptutor/r22-rebac-edge-filtered-graph-walk"

_DEGRADED_ALLOWED_ROLES = frozenset({"public", "member"})
_SLA_BUDGET_MS = 10.0


class GraphEdgeInput(BaseModel):
    src: str
    dst: str
    required_role: str = "member"


class RebacWalkCreateRequest(BaseModel):
    graph_name: str
    max_hops: int = Field(default=3, ge=1, le=3)
    degree_cap: int = Field(default=25, ge=1, le=100)
    edges: list[GraphEdgeInput] = Field(min_length=1)


class RebacWalkUpdateRequest(BaseModel):
    expected_version: int
    max_hops: int | None = None
    degree_cap: int | None = None
    status: str | None = None


class RebacWalkResponse(BaseModel):
    resource_id: str
    tenant_id: str
    actor_id: str
    version: int
    status: str
    graph_name: str
    max_hops: int
    degree_cap: int
    edge_count: int
    config_sha256: str
    created_at: float
    updated_at: float


class TraverseRequest(BaseModel):
    start_node: str
    caller_roles: list[str] = Field(default_factory=lambda: ["member"])
    zed_token: str = "zt_default"
    simulate_r22_degraded: bool = False


class TraverseResponse(BaseModel):
    walk_id: str
    resource_id: str
    tenant_id: str
    zed_token: str
    reachable_nodes: list[str]
    pruned_edges: int
    overhead_ms: float
    fallback_used: bool
    sla_met: bool


def _to_response(resource: StoredResource) -> RebacWalkResponse:
    payload = resource.payload
    edges = payload.get("edges", [])
    return RebacWalkResponse(
        resource_id=resource.resource_id,
        tenant_id=resource.tenant_id,
        actor_id=resource.actor_id,
        version=resource.version,
        status=resource.status,
        graph_name=str(payload["graph_name"]),
        max_hops=int(payload["max_hops"]),
        degree_cap=int(payload["degree_cap"]),
        edge_count=len(edges),
        config_sha256=resource.payload_sha256,
        created_at=resource.created_at,
        updated_at=resource.updated_at,
    )


class RebacGraphWalkService:
    """Service layer for R42-F44 R22 ReBAC edge-filtered graph walks."""

    def __init__(self, db_path: str | None = None) -> None:
        self.repo = SQLiteR42FeatureRepository(
            feature_id=FEATURE_ID,
            state_table=STATE_TABLE,
            ledger_table=LEDGER_TABLE,
            event_type=EVENT_TYPE,
            source_uri=SOURCE_URI,
            db_path=db_path,
        )

    def create(
        self,
        *,
        tenant_id: str,
        actor_id: str,
        idempotency_key: str,
        request: RebacWalkCreateRequest,
    ) -> tuple[RebacWalkResponse, bool]:
        payload = {
            "graph_name": request.graph_name,
            "max_hops": request.max_hops,
            "degree_cap": request.degree_cap,
            "edges": [edge.model_dump() for edge in request.edges],
        }
        stored, created = self.repo.create(
            tenant_id=tenant_id,
            actor_id=actor_id,
            idempotency_key=idempotency_key,
            payload=payload,
        )
        return _to_response(stored), created

    def get(self, *, tenant_id: str, resource_id: str) -> RebacWalkResponse:
        stored = self.repo.get(tenant_id=tenant_id, resource_id=resource_id)
        return _to_response(stored)

    def list_active(self, *, tenant_id: str) -> list[RebacWalkResponse]:
        items = self.repo.list_active(tenant_id=tenant_id)
        return [_to_response(item) for item in items]

    def update(
        self,
        *,
        tenant_id: str,
        actor_id: str,
        resource_id: str,
        request: RebacWalkUpdateRequest,
    ) -> RebacWalkResponse:
        payload_updates: dict[str, Any] = {}
        if request.max_hops is not None:
            if not (1 <= request.max_hops <= 3):
                raise R42DomainError(
                    400,
                    "INVALID_MAX_HOPS",
                    "max_hops must be between 1 and 3.",
                )
            payload_updates["max_hops"] = request.max_hops
        if request.degree_cap is not None:
            if not (1 <= request.degree_cap <= 100):
                raise R42DomainError(
                    400,
                    "INVALID_DEGREE_CAP",
                    "degree_cap must be between 1 and 100.",
                )
            payload_updates["degree_cap"] = request.degree_cap
        stored = self.repo.update(
            tenant_id=tenant_id,
            actor_id=actor_id,
            resource_id=resource_id,
            expected_version=request.expected_version,
            payload_updates=payload_updates,
            status=request.status,
        )
        return _to_response(stored)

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

    def traverse(
        self,
        *,
        tenant_id: str,
        resource_id: str,
        request: TraverseRequest,
        principal_roles: tuple[str, ...] | None = None,
    ) -> TraverseResponse:
        stored = self.repo.get(tenant_id=tenant_id, resource_id=resource_id)
        payload = stored.payload
        max_hops = min(int(payload.get("max_hops", 3)), 3)
        degree_cap = int(payload.get("degree_cap", 25))
        edges: list[dict[str, Any]] = payload.get("edges", [])

        adjacency: dict[str, list[dict[str, Any]]] = {}
        for edge in edges:
            src = str(edge["src"])
            adjacency.setdefault(src, []).append(edge)

        if principal_roles is not None:
            auth_roles = set(principal_roles)
            req_roles = set(request.caller_roles)
            caller_role_set = auth_roles.intersection(req_roles) if req_roles else auth_roles
        else:
            caller_role_set = set(request.caller_roles)
        fallback_used = bool(request.simulate_r22_degraded)
        effective_roles = (
            caller_role_set & _DEGRADED_ALLOWED_ROLES if fallback_used else caller_role_set
        )

        t0 = time.perf_counter()
        visited: set[str] = {request.start_node}
        reachable_nodes: list[str] = [request.start_node]
        pruned_edges = 0

        queue: deque[tuple[str, int]] = deque([(request.start_node, 0)])
        while queue:
            node, depth = queue.popleft()
            if depth >= max_hops:
                continue
            neighbors = adjacency.get(node, [])
            expanded = 0
            for edge in neighbors:
                if expanded >= degree_cap:
                    pruned_edges += 1
                    continue
                required_role = str(edge.get("required_role", "member"))
                if required_role not in effective_roles:
                    pruned_edges += 1
                    continue
                expanded += 1
                dst = str(edge["dst"])
                if dst not in visited:
                    visited.add(dst)
                    reachable_nodes.append(dst)
                    queue.append((dst, depth + 1))

        overhead_ms = (time.perf_counter() - t0) * 1000.0
        sla_met = overhead_ms < _SLA_BUDGET_MS
        walk_id = f"wlk_{uuid.uuid4().hex[:12]}"
        created_at = time.time()

        with self.repo._lock:
            conn = self.repo._conn
            conn.execute(
                """
                INSERT INTO r42_f44_walk_audits (
                    walk_id, tenant_id, resource_id, zed_token,
                    visited_count, pruned_count, overhead_ms, created_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    walk_id,
                    tenant_id,
                    resource_id,
                    request.zed_token,
                    len(reachable_nodes),
                    pruned_edges,
                    overhead_ms,
                    created_at,
                ),
            )
            conn.commit()

        return TraverseResponse(
            walk_id=walk_id,
            resource_id=resource_id,
            tenant_id=tenant_id,
            zed_token=request.zed_token,
            reachable_nodes=reachable_nodes,
            pruned_edges=pruned_edges,
            overhead_ms=overhead_ms,
            fallback_used=fallback_used,
            sla_met=sla_met,
        )

    def ledger_summary(self, *, tenant_id: str) -> dict[str, Any]:
        return self.repo.ledger_summary(tenant_id=tenant_id)

    def healthz(self, *, tenant_id: str) -> dict[str, Any]:
        return self.repo.healthz(tenant_id=tenant_id)

    def stream_events(self, *, tenant_id: str, resource_id: str) -> Iterator[str]:
        return self.repo.stream_events(tenant_id=tenant_id, resource_id=resource_id)


_singleton_lock = threading.RLock()
_service_instance: RebacGraphWalkService | None = None


def get_f44_service(db_path: str | None = None) -> RebacGraphWalkService:
    """Return the process-wide ``RebacGraphWalkService`` singleton."""
    global _service_instance
    with _singleton_lock:
        if _service_instance is None or (
            db_path is not None and _service_instance.repo.db_path != db_path
        ):
            _service_instance = RebacGraphWalkService(db_path=db_path)
        return _service_instance


def reset_f44_service() -> None:
    """Clear the cached ``RebacGraphWalkService`` singleton."""
    global _service_instance
    with _singleton_lock:
        _service_instance = None
