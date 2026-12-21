"""R42-F02: Ecosystem Graph RAG gRPC/MCP Service production implementation."""

from __future__ import annotations

from collections.abc import Iterator
from typing import Any

from pydantic import BaseModel, Field

from core.r42_prod_runtime import (
    SQLiteR42FeatureRepository,
    StoredResource,
    compute_sha256_hex,
)

FEATURE_ID = "R42-F02"
STATE_TABLE = "rj_deeptutor_core_f02_state_f02"
LEDGER_TABLE = "rj_deeptutor_core_f02_usage_ledger"
EVENT_TYPE = "com.strataiq.r42.ecosystem_graph_rag_grpc_mcp_service.v1"
SOURCE_URI = "/api/v2/rj_deeptutor/ecosystem-graph-rag-grpc-mcp-service"


class EcosystemEndpointCreateRequest(BaseModel):
    service_name: str = Field(min_length=1, max_length=160)
    protocol: str = Field(pattern="^(grpc|mcp|hybrid)$")
    endpoint_uri: str = Field(min_length=5, max_length=256)
    mcp_tools: list[str] = Field(min_length=1, max_length=64)
    max_hops: int = Field(default=3, ge=1, le=8)


class EcosystemEndpointUpdateRequest(BaseModel):
    expected_version: int = Field(ge=1)
    endpoint_uri: str | None = Field(default=None, min_length=5, max_length=256)
    mcp_tools: list[str] | None = Field(default=None, min_length=1, max_length=64)
    max_hops: int | None = Field(default=None, ge=1, le=8)
    status: str | None = Field(default=None, pattern="^(active|draining|disabled)$")


class EcosystemEndpointResponse(BaseModel):
    resource_id: str
    tenant_id: str
    actor_id: str
    version: int
    status: str
    service_name: str
    protocol: str
    endpoint_uri: str
    mcp_tools: list[str]
    max_hops: int
    capability_digest_sha256: str
    created_at: float
    updated_at: float


class F02EcosystemRagService:
    def __init__(self, repo: SQLiteR42FeatureRepository | None = None) -> None:
        self.repo = repo or SQLiteR42FeatureRepository(
            feature_id=FEATURE_ID,
            state_table=STATE_TABLE,
            ledger_table=LEDGER_TABLE,
            event_type=EVENT_TYPE,
            source_uri=SOURCE_URI,
        )

    @staticmethod
    def _to_response(res: StoredResource) -> EcosystemEndpointResponse:
        p = res.payload
        return EcosystemEndpointResponse(
            resource_id=res.resource_id,
            tenant_id=res.tenant_id,
            actor_id=res.actor_id,
            version=res.version,
            status=res.status,
            service_name=str(p["service_name"]),
            protocol=str(p["protocol"]),
            endpoint_uri=str(p["endpoint_uri"]),
            mcp_tools=list(p["mcp_tools"]),
            max_hops=int(p["max_hops"]),
            capability_digest_sha256=str(p["capability_digest_sha256"]),
            created_at=res.created_at,
            updated_at=res.updated_at,
        )

    def create_endpoint(
        self,
        *,
        tenant_id: str,
        actor_id: str,
        idempotency_key: str,
        request: EcosystemEndpointCreateRequest,
    ) -> tuple[EcosystemEndpointResponse, bool]:
        sorted_tools = sorted(set(request.mcp_tools))
        digest = compute_sha256_hex(
            {
                "service_name": request.service_name,
                "protocol": request.protocol,
                "mcp_tools": sorted_tools,
                "tenant_id": tenant_id,
            }
        )
        payload = {
            "service_name": request.service_name,
            "protocol": request.protocol,
            "endpoint_uri": request.endpoint_uri,
            "mcp_tools": sorted_tools,
            "max_hops": request.max_hops,
            "capability_digest_sha256": digest,
        }
        units = max(1, len(sorted_tools) * request.max_hops)
        res, created = self.repo.create(
            tenant_id=tenant_id,
            actor_id=actor_id,
            idempotency_key=idempotency_key,
            payload=payload,
            units=units,
            cost_micro_usd=units * 150,
        )
        return self._to_response(res), created

    def list_endpoints(self, *, tenant_id: str) -> list[EcosystemEndpointResponse]:
        return [self._to_response(r) for r in self.repo.list_active(tenant_id=tenant_id)]

    def get_endpoint(self, *, tenant_id: str, resource_id: str) -> EcosystemEndpointResponse:
        return self._to_response(self.repo.get(tenant_id=tenant_id, resource_id=resource_id))

    def update_endpoint(
        self,
        *,
        tenant_id: str,
        actor_id: str,
        resource_id: str,
        request: EcosystemEndpointUpdateRequest,
    ) -> EcosystemEndpointResponse:
        current = self.repo.get(tenant_id=tenant_id, resource_id=resource_id)
        tools = (
            sorted(set(request.mcp_tools))
            if request.mcp_tools is not None
            else list(current.payload["mcp_tools"])
        )
        updates: dict[str, Any] = {
            "mcp_tools": tools,
            "capability_digest_sha256": compute_sha256_hex(
                {
                    "service_name": current.payload["service_name"],
                    "protocol": current.payload["protocol"],
                    "mcp_tools": tools,
                    "tenant_id": tenant_id,
                }
            ),
        }
        if request.endpoint_uri is not None:
            updates["endpoint_uri"] = request.endpoint_uri
        if request.max_hops is not None:
            updates["max_hops"] = request.max_hops
        res = self.repo.update(
            tenant_id=tenant_id,
            actor_id=actor_id,
            resource_id=resource_id,
            expected_version=request.expected_version,
            payload_updates=updates,
            status=request.status,
            units=max(1, len(tools)),
            cost_micro_usd=max(1, len(tools)) * 75,
        )
        return self._to_response(res)

    def delete_endpoint(self, *, tenant_id: str, actor_id: str, resource_id: str) -> dict[str, Any]:
        return self.repo.soft_delete(
            tenant_id=tenant_id, actor_id=actor_id, resource_id=resource_id
        )

    def healthz(self, *, tenant_id: str) -> dict[str, Any]:
        return self.repo.healthz(tenant_id=tenant_id)

    def get_ledger_summary(self, *, tenant_id: str) -> dict[str, Any]:
        return self.repo.ledger_summary(tenant_id=tenant_id)

    def stream_endpoint_events(self, *, tenant_id: str, resource_id: str) -> Iterator[str]:
        return self.repo.stream_events(tenant_id=tenant_id, resource_id=resource_id)


_DEFAULT_SERVICE: F02EcosystemRagService | None = None


def get_f02_service() -> F02EcosystemRagService:
    global _DEFAULT_SERVICE
    if _DEFAULT_SERVICE is None:
        _DEFAULT_SERVICE = F02EcosystemRagService()
    return _DEFAULT_SERVICE


def reset_f02_service(
    db_path: str | None = None, *, rate_limit_max: int = 120
) -> F02EcosystemRagService:
    global _DEFAULT_SERVICE
    _DEFAULT_SERVICE = F02EcosystemRagService(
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
