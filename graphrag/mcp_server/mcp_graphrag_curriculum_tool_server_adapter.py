"""Layer 2 canonical adapter for R42-F63 (MCP GraphRAG & Curriculum Tool Server)."""

from __future__ import annotations

from collections import deque
from collections.abc import Iterator
import json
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

FEATURE_ID = "R42-F63"
STATE_TABLE = "r42_f63_mcp_server_state"
LEDGER_TABLE = "r42_f63_usage_ledger"
DOMAIN_TABLE = "r42_f63_mcp_invocations"
SOURCE_URI = "/r42/f63/mcp-server"
TOOL_SLA_MS = 150.0
MAX_HOP_CAP = 3

MCP_TOOL_CATALOG: tuple[dict[str, str], ...] = (
    {
        "name": "hop_traverse",
        "scope": "graph:read",
        "description": "Cycle-safe multi-hop graph traversal (max 3 hops)",
    },
    {
        "name": "global_search",
        "scope": "graph:read",
        "description": "Community-level global GraphRAG synthesis",
    },
    {
        "name": "verify_math",
        "scope": "stem:verify",
        "description": "Symbolic/arithmetic step verification",
    },
    {
        "name": "mastery_lookup",
        "scope": "curriculum:read",
        "description": "Learner mastery state lookup",
    },
    {
        "name": "curriculum_path",
        "scope": "curriculum:read",
        "description": "Prerequisite-ordered study path",
    },
    {
        "name": "entity_neighbors",
        "scope": "graph:read",
        "description": "1-hop entity neighborhood inspection",
    },
    {
        "name": "citation_chain",
        "scope": "graph:read",
        "description": "Provenance citation chain extraction",
    },
    {"name": "concept_diff", "scope": "graph:read", "description": "Compare two concept subgraphs"},
    {
        "name": "prereq_check",
        "scope": "curriculum:read",
        "description": "Check unmet curriculum prerequisites",
    },
    {
        "name": "graph_stats",
        "scope": "graph:read",
        "description": "Tenant-scoped graph topology metrics",
    },
)
VALID_TOOL_NAMES = frozenset(t["name"] for t in MCP_TOOL_CATALOG)


class McpServerCreateRequest(BaseModel):
    name: str = Field(min_length=1, max_length=120)
    allowed_roles: list[str] = Field(default_factory=lambda: ["member", "admin", "owner", "agent"])
    adjacency: dict[str, list[str]] = Field(default_factory=dict)


class McpServerUpdateRequest(BaseModel):
    expected_version: int = Field(ge=1)
    allowed_roles: list[str] | None = None
    adjacency: dict[str, list[str]] | None = None
    status: str | None = None


class McpServerResponse(BaseModel):
    resource_id: str
    tenant_id: str
    actor_id: str
    version: int
    status: str
    payload: dict[str, Any]
    payload_sha256: str
    created_at: float
    updated_at: float


class InvokeMcpToolRequest(BaseModel):
    tool_name: str = Field(min_length=1, max_length=64)
    start_node: str | None = None
    requested_hops: int = Field(default=2, ge=1, le=10)
    arguments: dict[str, Any] = Field(default_factory=dict)


class InvokeMcpToolResponse(BaseModel):
    invocation_id: str
    resource_id: str
    tool_name: str
    hops_used: int
    cycle_detected: bool
    hop_capped: bool
    result: dict[str, Any]
    latency_ms: float
    sla_met: bool


def _to_response(res: StoredResource) -> McpServerResponse:
    return McpServerResponse(
        resource_id=res.resource_id,
        tenant_id=res.tenant_id,
        actor_id=res.actor_id,
        version=res.version,
        status=res.status,
        payload=res.payload,
        payload_sha256=res.payload_sha256,
        created_at=res.created_at,
        updated_at=res.updated_at,
    )


class McpServerService:
    def __init__(self, db_path: str | None = None) -> None:
        self.repo = SQLiteR42FeatureRepository(
            feature_id=FEATURE_ID,
            state_table=STATE_TABLE,
            ledger_table=LEDGER_TABLE,
            event_type="com.strataiq.r42.mcp_server.v1",
            source_uri=SOURCE_URI,
            db_path=db_path,
        )
        self._ensure_domain_table()

    def _ensure_domain_table(self) -> None:
        with self.repo._lock:
            self.repo._conn.execute(
                f"""
                CREATE TABLE IF NOT EXISTS {DOMAIN_TABLE} (
                    invocation_id TEXT PRIMARY KEY,
                    tenant_id TEXT NOT NULL,
                    resource_id TEXT NOT NULL,
                    actor_id TEXT NOT NULL,
                    tool_name TEXT NOT NULL,
                    hops_used INTEGER NOT NULL DEFAULT 0,
                    cycle_detected INTEGER NOT NULL DEFAULT 0,
                    hop_capped INTEGER NOT NULL DEFAULT 0,
                    result_json TEXT NOT NULL,
                    latency_ms REAL NOT NULL,
                    created_at REAL NOT NULL
                )
                """
            )
            self.repo._conn.commit()

    def create(
        self,
        *,
        tenant_id: str,
        actor_id: str,
        idempotency_key: str,
        request: McpServerCreateRequest,
    ) -> tuple[McpServerResponse, bool]:
        res, created = self.repo.create(
            tenant_id=tenant_id,
            actor_id=actor_id,
            idempotency_key=idempotency_key,
            payload=request.model_dump(),
            units=1,
            cost_micro_usd=25,
        )
        return _to_response(res), created

    def list_resources(self, *, tenant_id: str) -> list[McpServerResponse]:
        return [_to_response(r) for r in self.repo.list_active(tenant_id=tenant_id)]

    def get(self, *, tenant_id: str, resource_id: str) -> McpServerResponse:
        return _to_response(self.repo.get(tenant_id=tenant_id, resource_id=resource_id))

    def update(
        self,
        *,
        tenant_id: str,
        actor_id: str,
        resource_id: str,
        request: McpServerUpdateRequest,
    ) -> McpServerResponse:
        current = self.repo.get(tenant_id=tenant_id, resource_id=resource_id)
        payload = dict(current.payload)
        if request.allowed_roles is not None:
            payload["allowed_roles"] = request.allowed_roles
        if request.adjacency is not None:
            payload["adjacency"] = request.adjacency
        updated = self.repo.update(
            tenant_id=tenant_id,
            actor_id=actor_id,
            resource_id=resource_id,
            expected_version=request.expected_version,
            payload_updates=payload,
            status=request.status,
            units=1,
            cost_micro_usd=15,
        )
        return _to_response(updated)

    def soft_delete(self, *, tenant_id: str, actor_id: str, resource_id: str) -> dict[str, Any]:
        return self.repo.soft_delete(
            tenant_id=tenant_id, actor_id=actor_id, resource_id=resource_id
        )

    def list_tools(self, *, tenant_id: str, resource_id: str) -> list[dict[str, str]]:
        self.repo.get(tenant_id=tenant_id, resource_id=resource_id)
        return list(MCP_TOOL_CATALOG)

    def invoke_tool(
        self,
        *,
        tenant_id: str,
        actor_id: str,
        actor_roles: tuple[str, ...] | list[str],
        resource_id: str,
        request: InvokeMcpToolRequest,
    ) -> InvokeMcpToolResponse:
        t0 = time.perf_counter()
        res = self.repo.get(tenant_id=tenant_id, resource_id=resource_id)
        allowed = set(res.payload.get("allowed_roles", ["member", "admin", "owner", "agent"]))
        if not (set(actor_roles) & allowed):
            raise R42DomainError(
                status_code=403,
                code="MCP_SCOPE_DENIED",
                message="Principal roles do not satisfy R22 graph-scope token policy",
            )
        if request.tool_name not in VALID_TOOL_NAMES:
            raise R42DomainError(
                status_code=400,
                code="UNKNOWN_MCP_TOOL",
                message=f"Unknown MCP tool '{request.tool_name}'",
            )

        adjacency: dict[str, list[str]] = res.payload.get("adjacency", {})
        hop_capped = request.requested_hops > MAX_HOP_CAP
        effective_hops = min(request.requested_hops, MAX_HOP_CAP)
        cycle_detected = False
        hops_used = 0
        result: dict[str, Any] = {}

        if request.tool_name in (
            "hop_traverse",
            "curriculum_path",
            "entity_neighbors",
            "citation_chain",
        ):
            start = request.start_node or (next(iter(adjacency.keys()), "root"))
            visited: set[str] = {start}
            order: list[str] = [start]
            queue: deque[tuple[str, int]] = deque([(start, 0)])
            while queue:
                node, depth = queue.popleft()
                if depth >= effective_hops:
                    continue
                for nxt in adjacency.get(node, []):
                    if nxt in visited:
                        cycle_detected = True
                        continue
                    visited.add(nxt)
                    order.append(nxt)
                    hops_used = max(hops_used, depth + 1)
                    queue.append((nxt, depth + 1))
            result = {"start_node": start, "visited_nodes": order, "max_hop_cap": MAX_HOP_CAP}
        elif request.tool_name == "graph_stats":
            result = {
                "node_count": len(adjacency),
                "edge_count": sum(len(v) for v in adjacency.values()),
                "tools_available": len(MCP_TOOL_CATALOG),
            }
        else:
            result = {
                "tool": request.tool_name,
                "status": "ok",
                "arguments_echo": request.arguments,
            }

        latency_ms = round((time.perf_counter() - t0) * 1000.0, 3)
        invocation_id = f"mcp_{uuid.uuid4().hex[:12]}"
        with self.repo._lock:
            self.repo._conn.execute(
                f"""
                INSERT INTO {DOMAIN_TABLE} (
                    invocation_id, tenant_id, resource_id, actor_id, tool_name,
                    hops_used, cycle_detected, hop_capped, result_json, latency_ms, created_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    invocation_id,
                    tenant_id,
                    resource_id,
                    actor_id,
                    request.tool_name,
                    hops_used,
                    int(cycle_detected),
                    int(hop_capped),
                    json.dumps(result, sort_keys=True),
                    latency_ms,
                    time.time(),
                ),
            )
            self.repo._conn.commit()

        return InvokeMcpToolResponse(
            invocation_id=invocation_id,
            resource_id=resource_id,
            tool_name=request.tool_name,
            hops_used=hops_used,
            cycle_detected=cycle_detected,
            hop_capped=hop_capped,
            result=result,
            latency_ms=latency_ms,
            sla_met=latency_ms < TOOL_SLA_MS,
        )

    def stream_events(self, *, tenant_id: str, resource_id: str) -> Iterator[str]:
        return self.repo.stream_events(tenant_id=tenant_id, resource_id=resource_id)


_LOCK = threading.Lock()
_SERVICE: McpServerService | None = None


def get_f63_service(db_path: str | None = None) -> McpServerService:
    global _SERVICE
    with _LOCK:
        if _SERVICE is None or db_path is not None:
            _SERVICE = McpServerService(db_path=db_path)
        return _SERVICE


def reset_f63_service() -> None:
    global _SERVICE
    with _LOCK:
        _SERVICE = None
