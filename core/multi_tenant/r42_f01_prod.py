"""R42-F01: Multi-Tenant LightRAG 2.0 Graph Core production service."""

from __future__ import annotations

from collections.abc import Iterator
from typing import Any

from pydantic import BaseModel, Field

from core.r42_prod_runtime import (
    SQLiteR42FeatureRepository,
    StoredResource,
    compute_sha256_hex,
    validate_dag_kahn,
)

FEATURE_ID = "R42-F01"
STATE_TABLE = "rj_deeptutor_core_f01_state_f01"
LEDGER_TABLE = "rj_deeptutor_core_f01_usage_ledger"
EVENT_TYPE = "com.strataiq.r42.multi_tenant_lightrag_2_0_graph_core.v1"
SOURCE_URI = "/api/v2/rj_deeptutor/multi-tenant-lightrag-2-0-graph-core"


class GraphEdgeInput(BaseModel):
    source: str = Field(min_length=1, max_length=128)
    target: str = Field(min_length=1, max_length=128)
    relation: str = Field(default="related_to", min_length=1, max_length=64)


class GraphCoreCreateRequest(BaseModel):
    graph_name: str = Field(min_length=1, max_length=160)
    nodes: list[str] = Field(min_length=1, max_length=256)
    edges: list[GraphEdgeInput] = Field(default_factory=list)
    embedding_model: str = Field(default="text-embedding-3-large", min_length=1, max_length=128)


class GraphCoreUpdateRequest(BaseModel):
    expected_version: int = Field(ge=1)
    graph_name: str | None = Field(default=None, min_length=1, max_length=160)
    nodes: list[str] | None = Field(default=None, min_length=1, max_length=256)
    edges: list[GraphEdgeInput] | None = None
    status: str | None = Field(default=None, pattern="^(active|indexing|archived)$")


class GraphCoreResponse(BaseModel):
    resource_id: str
    tenant_id: str
    actor_id: str
    version: int
    status: str
    graph_name: str
    nodes: list[str]
    edges: list[dict[str, str]]
    topological_order: list[str]
    graph_digest_sha256: str
    embedding_model: str
    created_at: float
    updated_at: float


class F01GraphCoreService:
    def __init__(self, repo: SQLiteR42FeatureRepository | None = None) -> None:
        self.repo = repo or SQLiteR42FeatureRepository(
            feature_id=FEATURE_ID,
            state_table=STATE_TABLE,
            ledger_table=LEDGER_TABLE,
            event_type=EVENT_TYPE,
            source_uri=SOURCE_URI,
        )

    @staticmethod
    def _to_response(res: StoredResource) -> GraphCoreResponse:
        p = res.payload
        return GraphCoreResponse(
            resource_id=res.resource_id,
            tenant_id=res.tenant_id,
            actor_id=res.actor_id,
            version=res.version,
            status=res.status,
            graph_name=str(p["graph_name"]),
            nodes=list(p["nodes"]),
            edges=list(p["edges"]),
            topological_order=list(p["topological_order"]),
            graph_digest_sha256=str(p["graph_digest_sha256"]),
            embedding_model=str(p["embedding_model"]),
            created_at=res.created_at,
            updated_at=res.updated_at,
        )

    def create_graph(
        self,
        *,
        tenant_id: str,
        actor_id: str,
        idempotency_key: str,
        request: GraphCoreCreateRequest,
    ) -> tuple[GraphCoreResponse, bool]:
        edge_pairs = [(e.source, e.target) for e in request.edges]
        topo = validate_dag_kahn(request.nodes, edge_pairs)
        edge_dicts = [e.model_dump() for e in request.edges]
        digest = compute_sha256_hex({"nodes": topo, "edges": edge_dicts, "tenant_id": tenant_id})
        payload = {
            "graph_name": request.graph_name,
            "nodes": request.nodes,
            "edges": edge_dicts,
            "topological_order": topo,
            "graph_digest_sha256": digest,
            "embedding_model": request.embedding_model,
        }
        units = max(1, len(request.nodes) + len(request.edges))
        res, created = self.repo.create(
            tenant_id=tenant_id,
            actor_id=actor_id,
            idempotency_key=idempotency_key,
            payload=payload,
            units=units,
            cost_micro_usd=units * 120,
        )
        return self._to_response(res), created

    def list_graphs(self, *, tenant_id: str) -> list[GraphCoreResponse]:
        return [self._to_response(r) for r in self.repo.list_active(tenant_id=tenant_id)]

    def get_graph(self, *, tenant_id: str, resource_id: str) -> GraphCoreResponse:
        return self._to_response(self.repo.get(tenant_id=tenant_id, resource_id=resource_id))

    def update_graph(
        self,
        *,
        tenant_id: str,
        actor_id: str,
        resource_id: str,
        request: GraphCoreUpdateRequest,
    ) -> GraphCoreResponse:
        current = self.repo.get(tenant_id=tenant_id, resource_id=resource_id)
        nodes = request.nodes if request.nodes is not None else list(current.payload["nodes"])
        edges = (
            [e.model_dump() for e in request.edges]
            if request.edges is not None
            else list(current.payload["edges"])
        )
        topo = validate_dag_kahn(nodes, [(e["source"], e["target"]) for e in edges])
        updates: dict[str, Any] = {
            "nodes": nodes,
            "edges": edges,
            "topological_order": topo,
            "graph_digest_sha256": compute_sha256_hex(
                {"nodes": topo, "edges": edges, "tenant_id": tenant_id}
            ),
        }
        if request.graph_name is not None:
            updates["graph_name"] = request.graph_name
        res = self.repo.update(
            tenant_id=tenant_id,
            actor_id=actor_id,
            resource_id=resource_id,
            expected_version=request.expected_version,
            payload_updates=updates,
            status=request.status,
            units=max(1, len(nodes)),
            cost_micro_usd=max(1, len(nodes)) * 60,
        )
        return self._to_response(res)

    def delete_graph(self, *, tenant_id: str, actor_id: str, resource_id: str) -> dict[str, Any]:
        return self.repo.soft_delete(
            tenant_id=tenant_id, actor_id=actor_id, resource_id=resource_id
        )

    def healthz(self, *, tenant_id: str) -> dict[str, Any]:
        return self.repo.healthz(tenant_id=tenant_id)

    def get_ledger_summary(self, *, tenant_id: str) -> dict[str, Any]:
        return self.repo.ledger_summary(tenant_id=tenant_id)

    def stream_graph_events(self, *, tenant_id: str, resource_id: str) -> Iterator[str]:
        return self.repo.stream_events(tenant_id=tenant_id, resource_id=resource_id)


_DEFAULT_SERVICE: F01GraphCoreService | None = None


def get_f01_service() -> F01GraphCoreService:
    global _DEFAULT_SERVICE
    if _DEFAULT_SERVICE is None:
        _DEFAULT_SERVICE = F01GraphCoreService()
    return _DEFAULT_SERVICE


def reset_f01_service(
    db_path: str | None = None, *, rate_limit_max: int = 120
) -> F01GraphCoreService:
    global _DEFAULT_SERVICE
    _DEFAULT_SERVICE = F01GraphCoreService(
        SQLiteR42FeatureRepository(
            feature_id=FEATURE_ID,
            state_table=STATE_TABLE,
            ledger_table=LEDGER_TABLE,
            event_type=EVENT_TYPE,
            source_uri=SOURCE_URI,
            db_path=db_path,
            rate_limit_max=rate_limit_max,
        )
    )
    return _DEFAULT_SERVICE
