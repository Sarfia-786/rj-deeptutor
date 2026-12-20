"""R42-F38 Standalone Web Application production adapter.

Provides tenant-isolated web workspace session management, resilient route
bootstrapping, Core Web Vitals & WCAG auditing, immutable usage ledger
accounting, and HMAC-signed CloudEvents streaming.
"""

from __future__ import annotations

from collections.abc import Iterator
import sqlite3
import threading
import time
from typing import Any
import uuid

from pydantic import BaseModel, Field

from core.r42_prod_runtime import (
    R42DomainError,
    SQLiteR42FeatureRepository,
    StoredResource,
    compute_sha256_hex,
)

FEATURE_ID = "R42-F38"
STATE_TABLE = "rj_deeptutor_web_workspace_sessions_f38"
LEDGER_TABLE = "rj_deeptutor_web_f38_usage_ledger"
EVENT_TYPE = "com.strataiq.r42.standalone_web_application.v1"
SOURCE_URI = "/api/v2/rj_deeptutor/standalone-web-application"
PRIMARY_ROUTES = ("/graphs", "/explorer", "/tutor", "/evals", "/mcp")


class WebSessionCreateRequest(BaseModel):
    user_display_name: str = Field(..., min_length=1, max_length=128)
    theme: str = Field(default="system", min_length=1, max_length=32)
    locale: str = Field(default="en-US", min_length=2, max_length=32)
    enabled_flags: list[str] = Field(default_factory=lambda: ["graph_explorer", "socratic_tutor"])


class WebSessionUpdateRequest(BaseModel):
    expected_version: int = Field(..., ge=1)
    theme: str | None = Field(default=None, min_length=1, max_length=32)
    locale: str | None = Field(default=None, min_length=2, max_length=32)
    status: str | None = Field(default=None, min_length=1, max_length=32)


class WebSessionResponse(BaseModel):
    resource_id: str
    tenant_id: str
    actor_id: str
    version: int
    status: str
    user_display_name: str
    theme: str
    locale: str
    enabled_flags: list[str]
    config_sha256: str
    created_at: float
    updated_at: float


class BootstrapRequest(BaseModel):
    simulate_siblings_offline: bool = False


class BootstrapResponse(BaseModel):
    resource_id: str
    tenant_id: str
    routes: list[str]
    feature_flags: list[str]
    degraded_banner: str | None
    siblings_online: bool
    fallback_used: bool


class VitalsAuditRequest(BaseModel):
    route_path: str = Field(..., min_length=1, max_length=128)
    lcp_ms: float = Field(..., ge=0.0)
    cls_score: float = Field(..., ge=0.0)
    inp_ms: float = Field(..., ge=0.0)
    wcag_critical_count: int = Field(default=0, ge=0)


class VitalsAuditResponse(BaseModel):
    audit_id: str
    resource_id: str
    tenant_id: str
    route_path: str
    lcp_ms: float
    cls_score: float
    inp_ms: float
    wcag_critical_count: int
    sla_met: bool


class StandaloneWebAppService:
    """Domain service backing R42-F38 Standalone Web Application."""

    def __init__(self, db_path: str | None = None) -> None:
        self.repo = SQLiteR42FeatureRepository(
            feature_id=FEATURE_ID,
            state_table=STATE_TABLE,
            ledger_table=LEDGER_TABLE,
            event_type=EVENT_TYPE,
            source_uri=SOURCE_URI,
            db_path=db_path,
        )

    @staticmethod
    def _to_response(resource: StoredResource) -> WebSessionResponse:
        payload = resource.payload
        config_sha256 = str(payload.get("config_sha256") or resource.payload_sha256)
        return WebSessionResponse(
            resource_id=resource.resource_id,
            tenant_id=resource.tenant_id,
            actor_id=resource.actor_id,
            version=resource.version,
            status=resource.status,
            user_display_name=str(payload["user_display_name"]),
            theme=str(payload.get("theme", "system")),
            locale=str(payload.get("locale", "en-US")),
            enabled_flags=list(payload.get("enabled_flags", [])),
            config_sha256=config_sha256,
            created_at=resource.created_at,
            updated_at=resource.updated_at,
        )

    def create(
        self,
        *,
        tenant_id: str,
        actor_id: str,
        idempotency_key: str,
        request: WebSessionCreateRequest,
    ) -> tuple[WebSessionResponse, bool]:
        config_payload = {
            "user_display_name": request.user_display_name,
            "theme": request.theme,
            "locale": request.locale,
            "enabled_flags": list(request.enabled_flags),
        }
        payload = {
            **config_payload,
            "config_sha256": compute_sha256_hex(config_payload),
        }
        resource, created = self.repo.create(
            tenant_id=tenant_id,
            actor_id=actor_id,
            idempotency_key=idempotency_key,
            payload=payload,
            units=1,
            cost_micro_usd=100,
        )
        return self._to_response(resource), created

    def list_active(self, *, tenant_id: str) -> list[WebSessionResponse]:
        return [self._to_response(r) for r in self.repo.list_active(tenant_id=tenant_id)]

    def get(self, *, tenant_id: str, resource_id: str) -> WebSessionResponse:
        return self._to_response(self.repo.get(tenant_id=tenant_id, resource_id=resource_id))

    def update(
        self,
        *,
        tenant_id: str,
        actor_id: str,
        resource_id: str,
        request: WebSessionUpdateRequest,
    ) -> WebSessionResponse:
        existing = self.repo.get(tenant_id=tenant_id, resource_id=resource_id)
        merged_config = {
            "user_display_name": str(existing.payload["user_display_name"]),
            "theme": request.theme
            if request.theme is not None
            else str(existing.payload.get("theme", "system")),
            "locale": request.locale
            if request.locale is not None
            else str(existing.payload.get("locale", "en-US")),
            "enabled_flags": list(existing.payload.get("enabled_flags", [])),
        }
        updates: dict[str, Any] = {
            "theme": merged_config["theme"],
            "locale": merged_config["locale"],
            "config_sha256": compute_sha256_hex(merged_config),
        }
        resource = self.repo.update(
            tenant_id=tenant_id,
            actor_id=actor_id,
            resource_id=resource_id,
            expected_version=request.expected_version,
            payload_updates=updates,
            status=request.status,
            units=1,
            cost_micro_usd=50,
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

    def bootstrap(
        self,
        *,
        tenant_id: str,
        resource_id: str,
        request: BootstrapRequest,
    ) -> BootstrapResponse:
        resource = self.repo.get(tenant_id=tenant_id, resource_id=resource_id)
        siblings_online = not request.simulate_siblings_offline
        fallback_used = not siblings_online
        degraded_banner = (
            "Sibling services offline; running standalone web shell in degraded local mode."
            if fallback_used
            else None
        )
        return BootstrapResponse(
            resource_id=resource.resource_id,
            tenant_id=resource.tenant_id,
            routes=list(PRIMARY_ROUTES),
            feature_flags=list(resource.payload.get("enabled_flags", [])),
            degraded_banner=degraded_banner,
            siblings_online=siblings_online,
            fallback_used=fallback_used,
        )

    def vitals_audit(
        self,
        *,
        tenant_id: str,
        resource_id: str,
        request: VitalsAuditRequest,
    ) -> VitalsAuditResponse:
        if request.route_path not in PRIMARY_ROUTES:
            raise R42DomainError(
                400,
                "INVALID_ROUTE_PATH",
                f"Route '{request.route_path}' is not in primary routes {PRIMARY_ROUTES}.",
            )
        self.repo.get(tenant_id=tenant_id, resource_id=resource_id)

        audit_id = f"aud_{uuid.uuid4().hex[:12]}"
        sla_met = (
            request.lcp_ms < 1200.0
            and request.cls_score < 0.05
            and request.inp_ms < 100.0
            and request.wcag_critical_count == 0
        )
        now = time.time()
        insert_sql = """
            INSERT INTO r42_f38_route_audits (
                audit_id, tenant_id, resource_id, route_path,
                lcp_ms, cls_score, inp_ms, wcag_critical_count, created_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
        """
        params = (
            audit_id,
            tenant_id,
            resource_id,
            request.route_path,
            request.lcp_ms,
            request.cls_score,
            request.inp_ms,
            request.wcag_critical_count,
            now,
        )
        if self.repo.db_path == ":memory:":
            with self.repo._lock:
                self.repo._conn.execute(insert_sql, params)
                self.repo._conn.commit()
        else:
            conn = sqlite3.connect(self.repo.db_path)
            try:
                conn.execute(insert_sql, params)
                conn.commit()
            finally:
                conn.close()

        return VitalsAuditResponse(
            audit_id=audit_id,
            resource_id=resource_id,
            tenant_id=tenant_id,
            route_path=request.route_path,
            lcp_ms=request.lcp_ms,
            cls_score=request.cls_score,
            inp_ms=request.inp_ms,
            wcag_critical_count=request.wcag_critical_count,
            sla_met=sla_met,
        )

    def ledger_summary(self, *, tenant_id: str) -> dict[str, Any]:
        return self.repo.ledger_summary(tenant_id=tenant_id)

    def healthz(self, *, tenant_id: str) -> dict[str, Any]:
        return self.repo.healthz(tenant_id=tenant_id)

    def stream_events(self, *, tenant_id: str, resource_id: str) -> Iterator[str]:
        return self.repo.stream_events(tenant_id=tenant_id, resource_id=resource_id)


_service_lock = threading.RLock()
_service_instance: StandaloneWebAppService | None = None


def get_f38_service(db_path: str | None = None) -> StandaloneWebAppService:
    global _service_instance
    with _service_lock:
        if _service_instance is None or (
            db_path is not None and _service_instance.repo.db_path != db_path
        ):
            _service_instance = StandaloneWebAppService(db_path=db_path)
        return _service_instance


def reset_f38_service() -> None:
    global _service_instance
    with _service_lock:
        _service_instance = None
