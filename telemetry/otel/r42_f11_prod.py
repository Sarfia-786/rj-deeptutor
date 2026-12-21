"""R42-F11: R07 Telemetry, Error & Usage Metering Hook production service (OWN-14)."""

from __future__ import annotations

from collections.abc import Iterator
from typing import Any

from pydantic import BaseModel, Field

from core.r42_prod_runtime import (
    SQLiteR42FeatureRepository,
    StoredResource,
    compute_sha256_hex,
)

FEATURE_ID = "R42-F11"
STATE_TABLE = "rj_deeptutor_telemetry_slo_windows_f11"
LEDGER_TABLE = "rj_deeptutor_telemetry_f11_usage_ledger"
EVENT_TYPE = "com.strataiq.r42.r07_telemetry_error_usage_metering_hook.v1"
SOURCE_URI = "/api/v2/rj_deeptutor/r07-telemetry-error-usage-metering-hook"


class SloWindowCreateRequest(BaseModel):
    service_name: str = Field(min_length=1, max_length=128)
    window_minutes: int = Field(default=5, ge=1, le=1440)
    p99_latency_ms: float = Field(ge=0.0, le=600000.0)
    slo_p99_budget_ms: float = Field(default=250.0, gt=0.0, le=600000.0)
    error_count: int = Field(default=0, ge=0)
    cost_anomaly_ratio: float = Field(default=1.0, ge=0.0, le=100.0)
    base_sample_rate: float = Field(default=0.1, ge=0.0, le=1.0)


class SloWindowUpdateRequest(BaseModel):
    expected_version: int = Field(ge=1)
    p99_latency_ms: float | None = Field(default=None, ge=0.0, le=600000.0)
    error_count: int | None = Field(default=None, ge=0)
    cost_anomaly_ratio: float | None = Field(default=None, ge=0.0, le=100.0)
    status: str | None = Field(default=None, pattern="^(healthy|degraded|alerting)$")


class SloWindowResponse(BaseModel):
    resource_id: str
    tenant_id: str
    actor_id: str
    version: int
    status: str
    service_name: str
    window_minutes: int
    p99_latency_ms: float
    slo_p99_budget_ms: float
    error_count: int
    cost_anomaly_ratio: float
    effective_sample_rate: float
    tail_preserved: bool
    audit_checksum: str
    created_at: float
    updated_at: float


def _evaluate_sampling(
    *,
    p99_ms: float,
    budget_ms: float,
    error_count: int,
    cost_ratio: float,
    base_rate: float,
) -> tuple[float, bool, str]:
    tail_trigger = error_count > 0 or p99_ms > budget_ms or cost_ratio >= 1.5
    if tail_trigger:
        return 1.0, True, "alerting" if error_count > 0 or cost_ratio >= 2.0 else "degraded"
    return base_rate, False, "healthy"


class F11TelemetryService:
    def __init__(self, repo: SQLiteR42FeatureRepository | None = None) -> None:
        self.repo = repo or SQLiteR42FeatureRepository(
            feature_id=FEATURE_ID,
            state_table=STATE_TABLE,
            ledger_table=LEDGER_TABLE,
            event_type=EVENT_TYPE,
            source_uri=SOURCE_URI,
        )

    @staticmethod
    def _to_response(res: StoredResource) -> SloWindowResponse:
        p = res.payload
        return SloWindowResponse(
            resource_id=res.resource_id,
            tenant_id=res.tenant_id,
            actor_id=res.actor_id,
            version=res.version,
            status=res.status,
            service_name=str(p["service_name"]),
            window_minutes=int(p["window_minutes"]),
            p99_latency_ms=float(p["p99_latency_ms"]),
            slo_p99_budget_ms=float(p["slo_p99_budget_ms"]),
            error_count=int(p["error_count"]),
            cost_anomaly_ratio=float(p["cost_anomaly_ratio"]),
            effective_sample_rate=float(p["effective_sample_rate"]),
            tail_preserved=bool(p["tail_preserved"]),
            audit_checksum=str(p["audit_checksum"]),
            created_at=res.created_at,
            updated_at=res.updated_at,
        )

    def create_window(
        self,
        *,
        tenant_id: str,
        actor_id: str,
        idempotency_key: str,
        request: SloWindowCreateRequest,
    ) -> tuple[SloWindowResponse, bool]:
        eff_rate, tail_preserved, status_val = _evaluate_sampling(
            p99_ms=request.p99_latency_ms,
            budget_ms=request.slo_p99_budget_ms,
            error_count=request.error_count,
            cost_ratio=request.cost_anomaly_ratio,
            base_rate=request.base_sample_rate,
        )
        checksum = compute_sha256_hex(
            {
                "tenant_id": tenant_id,
                "service_name": request.service_name,
                "p99": request.p99_latency_ms,
                "errors": request.error_count,
                "eff_rate": eff_rate,
            }
        )
        payload = {
            "service_name": request.service_name,
            "window_minutes": request.window_minutes,
            "p99_latency_ms": request.p99_latency_ms,
            "slo_p99_budget_ms": request.slo_p99_budget_ms,
            "error_count": request.error_count,
            "cost_anomaly_ratio": request.cost_anomaly_ratio,
            "base_sample_rate": request.base_sample_rate,
            "effective_sample_rate": eff_rate,
            "tail_preserved": tail_preserved,
            "audit_checksum": checksum,
        }
        res, created = self.repo.create(
            tenant_id=tenant_id,
            actor_id=actor_id,
            idempotency_key=idempotency_key,
            payload=payload,
            units=max(1, request.window_minutes),
            cost_micro_usd=max(1, request.window_minutes) * 40,
            status=status_val,
        )
        return self._to_response(res), created

    def list_windows(self, *, tenant_id: str) -> list[SloWindowResponse]:
        return [self._to_response(r) for r in self.repo.list_active(tenant_id=tenant_id)]

    def get_window(self, *, tenant_id: str, resource_id: str) -> SloWindowResponse:
        return self._to_response(self.repo.get(tenant_id=tenant_id, resource_id=resource_id))

    def update_window(
        self,
        *,
        tenant_id: str,
        actor_id: str,
        resource_id: str,
        request: SloWindowUpdateRequest,
    ) -> SloWindowResponse:
        current = self.repo.get(tenant_id=tenant_id, resource_id=resource_id)
        p99 = (
            request.p99_latency_ms
            if request.p99_latency_ms is not None
            else float(current.payload["p99_latency_ms"])
        )
        errs = (
            request.error_count
            if request.error_count is not None
            else int(current.payload["error_count"])
        )
        cost_r = (
            request.cost_anomaly_ratio
            if request.cost_anomaly_ratio is not None
            else float(current.payload["cost_anomaly_ratio"])
        )
        eff_rate, tail_preserved, auto_status = _evaluate_sampling(
            p99_ms=p99,
            budget_ms=float(current.payload["slo_p99_budget_ms"]),
            error_count=errs,
            cost_ratio=cost_r,
            base_rate=float(current.payload["base_sample_rate"]),
        )
        checksum = compute_sha256_hex(
            {
                "tenant_id": tenant_id,
                "service_name": current.payload["service_name"],
                "p99": p99,
                "errors": errs,
                "eff_rate": eff_rate,
            }
        )
        res = self.repo.update(
            tenant_id=tenant_id,
            actor_id=actor_id,
            resource_id=resource_id,
            expected_version=request.expected_version,
            payload_updates={
                "p99_latency_ms": p99,
                "error_count": errs,
                "cost_anomaly_ratio": cost_r,
                "effective_sample_rate": eff_rate,
                "tail_preserved": tail_preserved,
                "audit_checksum": checksum,
            },
            status=request.status or auto_status,
            units=1,
            cost_micro_usd=40,
        )
        return self._to_response(res)

    def delete_window(self, *, tenant_id: str, actor_id: str, resource_id: str) -> dict[str, Any]:
        return self.repo.soft_delete(
            tenant_id=tenant_id, actor_id=actor_id, resource_id=resource_id
        )

    def healthz(self, *, tenant_id: str) -> dict[str, Any]:
        return self.repo.healthz(tenant_id=tenant_id)

    def get_ledger_summary(self, *, tenant_id: str) -> dict[str, Any]:
        return self.repo.ledger_summary(tenant_id=tenant_id)

    def stream_window_events(self, *, tenant_id: str, resource_id: str) -> Iterator[str]:
        return self.repo.stream_events(tenant_id=tenant_id, resource_id=resource_id)


_DEFAULT_SERVICE: F11TelemetryService | None = None


def get_f11_service() -> F11TelemetryService:
    global _DEFAULT_SERVICE
    if _DEFAULT_SERVICE is None:
        _DEFAULT_SERVICE = F11TelemetryService()
    return _DEFAULT_SERVICE


def reset_f11_service(
    db_path: str | None = None, *, rate_limit_max: int = 120
) -> F11TelemetryService:
    global _DEFAULT_SERVICE
    _DEFAULT_SERVICE = F11TelemetryService(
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
