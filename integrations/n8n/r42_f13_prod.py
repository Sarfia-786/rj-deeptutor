"""R42-F13: R03 CloudEvents & Durable Workflow Bridge production service (OWN-05)."""

from __future__ import annotations

from collections.abc import Iterator
import ipaddress
from typing import Any
from urllib.parse import urlparse

from pydantic import BaseModel, Field

from core.r42_prod_runtime import (
    R42DomainError,
    SQLiteR42FeatureRepository,
    StoredResource,
    compute_hmac_sha256,
    compute_sha256_hex,
    validate_dag_kahn,
)


def _validate_webhook_url_ssrf(url: str) -> str:
    parsed = urlparse(url.strip())
    if parsed.scheme not in {"http", "https"} or not parsed.hostname:
        raise R42DomainError(
            422, "INVALID_WEBHOOK_URL", "Webhook URL must use http or https with a valid host."
        )
    host = parsed.hostname.lower().strip(".")
    if host in {"localhost", "metadata.google.internal"} or host.endswith(".local"):
        raise R42DomainError(422, "SSRF_BLOCKED", f"Blocked internal webhook host '{host}'.")
    try:
        ip = ipaddress.ip_address(host)
        if ip.is_private or ip.is_loopback or ip.is_link_local or ip.is_multicast or ip.is_reserved:
            raise R42DomainError(422, "SSRF_BLOCKED", f"Blocked non-public webhook IP '{host}'.")
    except ValueError:
        pass
    return url.strip()


FEATURE_ID = "R42-F13"
STATE_TABLE = "rj_deeptutor_cloudevents_outbox_f13"
LEDGER_TABLE = "rj_deeptutor_cloudevents_f13_usage_ledger"
EVENT_TYPE = "com.strataiq.r42.r03_cloudevents_durable_workflow_bridge.v1"
SOURCE_URI = "/api/v2/rj_deeptutor/r03-cloudevents-durable-workflow-bridge"


class WorkflowStepInput(BaseModel):
    step_id: str = Field(min_length=1, max_length=64)
    action: str = Field(min_length=1, max_length=128)
    depends_on: list[str] = Field(default_factory=list)


class WorkflowBridgeCreateRequest(BaseModel):
    workflow_name: str = Field(min_length=1, max_length=160)
    target_webhook_url: str = Field(min_length=8, max_length=256)
    steps: list[WorkflowStepInput] = Field(min_length=1, max_length=64)


class WorkflowBridgeUpdateRequest(BaseModel):
    expected_version: int = Field(ge=1)
    steps: list[WorkflowStepInput] | None = Field(default=None, min_length=1, max_length=64)
    status: str | None = Field(
        default=None, pattern="^(enqueued|dispatched|completed|dead_letter)$"
    )


class WorkflowBridgeResponse(BaseModel):
    resource_id: str
    tenant_id: str
    actor_id: str
    version: int
    status: str
    workflow_name: str
    target_webhook_url: str
    execution_order: list[str]
    webhook_hmac: str
    audit_checksum: str
    created_at: float
    updated_at: float


def _plan_workflow(steps: list[dict[str, Any]]) -> list[str]:
    ids = [str(s["step_id"]) for s in steps]
    edges = [(str(dep), str(s["step_id"])) for s in steps for dep in s.get("depends_on", [])]
    return validate_dag_kahn(ids, edges)


class F13WorkflowBridgeService:
    def __init__(self, repo: SQLiteR42FeatureRepository | None = None) -> None:
        self.repo = repo or SQLiteR42FeatureRepository(
            feature_id=FEATURE_ID,
            state_table=STATE_TABLE,
            ledger_table=LEDGER_TABLE,
            event_type=EVENT_TYPE,
            source_uri=SOURCE_URI,
        )

    @staticmethod
    def _to_response(res: StoredResource) -> WorkflowBridgeResponse:
        p = res.payload
        return WorkflowBridgeResponse(
            resource_id=res.resource_id,
            tenant_id=res.tenant_id,
            actor_id=res.actor_id,
            version=res.version,
            status=res.status,
            workflow_name=str(p["workflow_name"]),
            target_webhook_url=str(p["target_webhook_url"]),
            execution_order=list(p["execution_order"]),
            webhook_hmac=str(p["webhook_hmac"]),
            audit_checksum=str(p["audit_checksum"]),
            created_at=res.created_at,
            updated_at=res.updated_at,
        )

    def create_workflow(
        self,
        *,
        tenant_id: str,
        actor_id: str,
        idempotency_key: str,
        request: WorkflowBridgeCreateRequest,
    ) -> tuple[WorkflowBridgeResponse, bool]:
        step_dicts = [s.model_dump() for s in request.steps]
        order = _plan_workflow(step_dicts)
        checksum = compute_sha256_hex(
            {
                "tenant_id": tenant_id,
                "workflow_name": request.workflow_name,
                "target": request.target_webhook_url,
                "order": order,
            }
        )
        webhook_hmac = compute_hmac_sha256(checksum)
        payload = {
            "workflow_name": request.workflow_name,
            "target_webhook_url": _validate_webhook_url_ssrf(request.target_webhook_url),
            "steps": step_dicts,
            "execution_order": order,
            "webhook_hmac": webhook_hmac,
            "audit_checksum": checksum,
        }
        res, created = self.repo.create(
            tenant_id=tenant_id,
            actor_id=actor_id,
            idempotency_key=idempotency_key,
            payload=payload,
            units=max(1, len(step_dicts)),
            cost_micro_usd=max(1, len(step_dicts)) * 100,
            status="enqueued",
        )
        return self._to_response(res), created

    def list_workflows(self, *, tenant_id: str) -> list[WorkflowBridgeResponse]:
        return [self._to_response(r) for r in self.repo.list_active(tenant_id=tenant_id)]

    def get_workflow(self, *, tenant_id: str, resource_id: str) -> WorkflowBridgeResponse:
        return self._to_response(self.repo.get(tenant_id=tenant_id, resource_id=resource_id))

    def update_workflow(
        self,
        *,
        tenant_id: str,
        actor_id: str,
        resource_id: str,
        request: WorkflowBridgeUpdateRequest,
    ) -> WorkflowBridgeResponse:
        current = self.repo.get(tenant_id=tenant_id, resource_id=resource_id)
        step_dicts = (
            [s.model_dump() for s in request.steps]
            if request.steps is not None
            else list(current.payload["steps"])
        )
        order = _plan_workflow(step_dicts)
        checksum = compute_sha256_hex(
            {
                "tenant_id": tenant_id,
                "workflow_name": current.payload["workflow_name"],
                "target": current.payload["target_webhook_url"],
                "order": order,
            }
        )
        res = self.repo.update(
            tenant_id=tenant_id,
            actor_id=actor_id,
            resource_id=resource_id,
            expected_version=request.expected_version,
            payload_updates={
                "steps": step_dicts,
                "execution_order": order,
                "webhook_hmac": compute_hmac_sha256(checksum),
                "audit_checksum": checksum,
            },
            status=request.status,
            units=max(1, len(step_dicts)),
            cost_micro_usd=max(1, len(step_dicts)) * 50,
        )
        return self._to_response(res)

    def delete_workflow(self, *, tenant_id: str, actor_id: str, resource_id: str) -> dict[str, Any]:
        return self.repo.soft_delete(
            tenant_id=tenant_id, actor_id=actor_id, resource_id=resource_id
        )

    def healthz(self, *, tenant_id: str) -> dict[str, Any]:
        return self.repo.healthz(tenant_id=tenant_id)

    def get_ledger_summary(self, *, tenant_id: str) -> dict[str, Any]:
        return self.repo.ledger_summary(tenant_id=tenant_id)

    def stream_workflow_events(self, *, tenant_id: str, resource_id: str) -> Iterator[str]:
        return self.repo.stream_events(tenant_id=tenant_id, resource_id=resource_id)


_DEFAULT_SERVICE: F13WorkflowBridgeService | None = None


def get_f13_service() -> F13WorkflowBridgeService:
    global _DEFAULT_SERVICE
    if _DEFAULT_SERVICE is None:
        _DEFAULT_SERVICE = F13WorkflowBridgeService()
    return _DEFAULT_SERVICE


def reset_f13_service(
    db_path: str | None = None, *, rate_limit_max: int = 120
) -> F13WorkflowBridgeService:
    global _DEFAULT_SERVICE
    _DEFAULT_SERVICE = F13WorkflowBridgeService(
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
