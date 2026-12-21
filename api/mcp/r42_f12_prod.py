"""R42-F12: Typed MCP Server & Tool-Schema Contract production service (OWN-20)."""

from __future__ import annotations

from collections.abc import Iterator
from typing import Any

from pydantic import BaseModel, Field

from core.r42_prod_runtime import (
    R42DomainError,
    SQLiteR42FeatureRepository,
    StoredResource,
    compute_hmac_sha256,
    compute_sha256_hex,
)

FEATURE_ID = "R42-F12"
STATE_TABLE = "rj_deeptutor_mcp_tool_invocations_f12"
LEDGER_TABLE = "rj_deeptutor_mcp_f12_usage_ledger"
EVENT_TYPE = "com.strataiq.r42.typed_mcp_server_tool_schema_contract.v1"
SOURCE_URI = "/api/v2/rj_deeptutor/typed-mcp-server-tool-schema-contract"


class McpInvocationCreateRequest(BaseModel):
    tool_name: str = Field(min_length=1, max_length=128)
    schema_version: str = Field(default="1.0.0", pattern=r"^\d+\.\d+\.\d+$")
    risk_tier: str = Field(default="read_only", pattern="^(read_only|mutating|privileged)$")
    arguments: dict[str, Any] = Field(default_factory=dict)
    required_keys: list[str] = Field(default_factory=list)


class McpInvocationUpdateRequest(BaseModel):
    expected_version: int = Field(ge=1)
    approval_decision: str | None = Field(default=None, pattern="^(approved|rejected)$")
    status: str | None = Field(
        default=None, pattern="^(pending_approval|approved|rejected|executed)$"
    )


class McpInvocationResponse(BaseModel):
    resource_id: str
    tenant_id: str
    actor_id: str
    version: int
    status: str
    tool_name: str
    schema_version: str
    risk_tier: str
    approval_required: bool
    capability_hmac: str
    audit_checksum: str
    created_at: float
    updated_at: float


class F12McpGatewayService:
    def __init__(self, repo: SQLiteR42FeatureRepository | None = None) -> None:
        self.repo = repo or SQLiteR42FeatureRepository(
            feature_id=FEATURE_ID,
            state_table=STATE_TABLE,
            ledger_table=LEDGER_TABLE,
            event_type=EVENT_TYPE,
            source_uri=SOURCE_URI,
        )

    @staticmethod
    def _to_response(res: StoredResource) -> McpInvocationResponse:
        p = res.payload
        return McpInvocationResponse(
            resource_id=res.resource_id,
            tenant_id=res.tenant_id,
            actor_id=res.actor_id,
            version=res.version,
            status=res.status,
            tool_name=str(p["tool_name"]),
            schema_version=str(p["schema_version"]),
            risk_tier=str(p["risk_tier"]),
            approval_required=bool(p["approval_required"]),
            capability_hmac=str(p["capability_hmac"]),
            audit_checksum=str(p["audit_checksum"]),
            created_at=res.created_at,
            updated_at=res.updated_at,
        )

    def create_invocation(
        self,
        *,
        tenant_id: str,
        actor_id: str,
        idempotency_key: str,
        request: McpInvocationCreateRequest,
    ) -> tuple[McpInvocationResponse, bool]:
        missing = [k for k in request.required_keys if k not in request.arguments]
        if missing:
            raise R42DomainError(
                400,
                "SCHEMA_REQUIRED_KEYS_MISSING",
                f"Missing required MCP tool argument(s): {', '.join(missing)}.",
            )
        approval_required = request.risk_tier in {"mutating", "privileged"}
        status_val = "pending_approval" if approval_required else "approved"
        cap_hmac = compute_hmac_sha256(
            f"{tenant_id}:{actor_id}:{request.tool_name}:{request.risk_tier}"
        )
        checksum = compute_sha256_hex(
            {
                "tenant_id": tenant_id,
                "tool_name": request.tool_name,
                "schema_version": request.schema_version,
                "arguments_sha256": compute_sha256_hex(request.arguments),
                "capability_hmac": cap_hmac,
            }
        )
        payload = {
            "tool_name": request.tool_name,
            "schema_version": request.schema_version,
            "risk_tier": request.risk_tier,
            "approval_required": approval_required,
            "capability_hmac": cap_hmac,
            "audit_checksum": checksum,
        }
        res, created = self.repo.create(
            tenant_id=tenant_id,
            actor_id=actor_id,
            idempotency_key=idempotency_key,
            payload=payload,
            units=2 if approval_required else 1,
            cost_micro_usd=200 if approval_required else 90,
            status=status_val,
        )
        return self._to_response(res), created

    def list_invocations(self, *, tenant_id: str) -> list[McpInvocationResponse]:
        return [self._to_response(r) for r in self.repo.list_active(tenant_id=tenant_id)]

    def get_invocation(self, *, tenant_id: str, resource_id: str) -> McpInvocationResponse:
        return self._to_response(self.repo.get(tenant_id=tenant_id, resource_id=resource_id))

    def update_invocation(
        self,
        *,
        tenant_id: str,
        actor_id: str,
        resource_id: str,
        request: McpInvocationUpdateRequest,
    ) -> McpInvocationResponse:
        current = self.repo.get(tenant_id=tenant_id, resource_id=resource_id)
        new_status = request.approval_decision or request.status or current.status
        checksum = compute_sha256_hex(
            {
                "tenant_id": tenant_id,
                "tool_name": current.payload["tool_name"],
                "new_status": new_status,
                "prev_checksum": current.payload["audit_checksum"],
            }
        )
        res = self.repo.update(
            tenant_id=tenant_id,
            actor_id=actor_id,
            resource_id=resource_id,
            expected_version=request.expected_version,
            payload_updates={"audit_checksum": checksum},
            status=new_status,
            units=1,
            cost_micro_usd=50,
        )
        return self._to_response(res)

    def delete_invocation(
        self, *, tenant_id: str, actor_id: str, resource_id: str
    ) -> dict[str, Any]:
        return self.repo.soft_delete(
            tenant_id=tenant_id, actor_id=actor_id, resource_id=resource_id
        )

    def healthz(self, *, tenant_id: str) -> dict[str, Any]:
        return self.repo.healthz(tenant_id=tenant_id)

    def get_ledger_summary(self, *, tenant_id: str) -> dict[str, Any]:
        return self.repo.ledger_summary(tenant_id=tenant_id)

    def stream_invocation_events(self, *, tenant_id: str, resource_id: str) -> Iterator[str]:
        return self.repo.stream_events(tenant_id=tenant_id, resource_id=resource_id)


_DEFAULT_SERVICE: F12McpGatewayService | None = None


def get_f12_service() -> F12McpGatewayService:
    global _DEFAULT_SERVICE
    if _DEFAULT_SERVICE is None:
        _DEFAULT_SERVICE = F12McpGatewayService()
    return _DEFAULT_SERVICE


def reset_f12_service(
    db_path: str | None = None, *, rate_limit_max: int = 120
) -> F12McpGatewayService:
    global _DEFAULT_SERVICE
    _DEFAULT_SERVICE = F12McpGatewayService(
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
