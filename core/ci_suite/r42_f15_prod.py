"""R42-F15: Automated Contract, Load & Regression CI Suite production service."""

from __future__ import annotations

from collections.abc import Iterator
from typing import Any

from pydantic import BaseModel, Field

from core.r42_prod_runtime import (
    SQLiteR42FeatureRepository,
    StoredResource,
    compute_sha256_hex,
)

FEATURE_ID = "R42-F15"
STATE_TABLE = "rj_deeptutor_ci_quality_snapshots_f15"
LEDGER_TABLE = "rj_deeptutor_ci_f15_usage_ledger"
EVENT_TYPE = "com.strataiq.r42.automated_contract_load_regression_ci_suite.v1"
SOURCE_URI = "/api/v2/rj_deeptutor/automated-contract-load-regression-ci-suite"


class CiQualityCreateRequest(BaseModel):
    pipeline_name: str = Field(min_length=1, max_length=160)
    baseline_schema_sha256: str = Field(min_length=16, max_length=64)
    current_schema_sha256: str = Field(min_length=16, max_length=64)
    idor_checks_passed: int = Field(ge=0)
    idor_checks_total: int = Field(ge=1)
    p95_load_ms: float = Field(ge=0.0, le=60000.0)


class CiQualityUpdateRequest(BaseModel):
    expected_version: int = Field(ge=1)
    current_schema_sha256: str | None = Field(default=None, min_length=16, max_length=64)
    idor_checks_passed: int | None = Field(default=None, ge=0)
    p95_load_ms: float | None = Field(default=None, ge=0.0, le=60000.0)
    status: str | None = Field(default=None, pattern="^(passed|failed|drift_detected)$")


class CiQualityResponse(BaseModel):
    resource_id: str
    tenant_id: str
    actor_id: str
    version: int
    status: str
    pipeline_name: str
    schema_drift: bool
    idor_pass_rate: float
    p95_load_ms: float
    audit_checksum: str
    created_at: float
    updated_at: float


def _evaluate_ci_gate(
    *,
    baseline_sha: str,
    current_sha: str,
    idor_passed: int,
    idor_total: int,
) -> tuple[bool, float, str]:
    drift = baseline_sha != current_sha
    pass_rate = round(min(idor_passed, idor_total) / max(1, idor_total), 4)
    if drift:
        return True, pass_rate, "drift_detected"
    if pass_rate < 1.0:
        return False, pass_rate, "failed"
    return False, pass_rate, "passed"


class F15CiSuiteService:
    def __init__(self, repo: SQLiteR42FeatureRepository | None = None) -> None:
        self.repo = repo or SQLiteR42FeatureRepository(
            feature_id=FEATURE_ID,
            state_table=STATE_TABLE,
            ledger_table=LEDGER_TABLE,
            event_type=EVENT_TYPE,
            source_uri=SOURCE_URI,
        )

    @staticmethod
    def _to_response(res: StoredResource) -> CiQualityResponse:
        p = res.payload
        return CiQualityResponse(
            resource_id=res.resource_id,
            tenant_id=res.tenant_id,
            actor_id=res.actor_id,
            version=res.version,
            status=res.status,
            pipeline_name=str(p["pipeline_name"]),
            schema_drift=bool(p["schema_drift"]),
            idor_pass_rate=float(p["idor_pass_rate"]),
            p95_load_ms=float(p["p95_load_ms"]),
            audit_checksum=str(p["audit_checksum"]),
            created_at=res.created_at,
            updated_at=res.updated_at,
        )

    def create_snapshot(
        self,
        *,
        tenant_id: str,
        actor_id: str,
        idempotency_key: str,
        request: CiQualityCreateRequest,
    ) -> tuple[CiQualityResponse, bool]:
        drift, pass_rate, gate_status = _evaluate_ci_gate(
            baseline_sha=request.baseline_schema_sha256,
            current_sha=request.current_schema_sha256,
            idor_passed=request.idor_checks_passed,
            idor_total=request.idor_checks_total,
        )
        checksum = compute_sha256_hex(
            {
                "tenant_id": tenant_id,
                "pipeline_name": request.pipeline_name,
                "drift": drift,
                "idor_pass_rate": pass_rate,
                "p95_load_ms": request.p95_load_ms,
            }
        )
        payload = {
            "pipeline_name": request.pipeline_name,
            "baseline_schema_sha256": request.baseline_schema_sha256,
            "current_schema_sha256": request.current_schema_sha256,
            "idor_checks_passed": request.idor_checks_passed,
            "idor_checks_total": request.idor_checks_total,
            "schema_drift": drift,
            "idor_pass_rate": pass_rate,
            "p95_load_ms": request.p95_load_ms,
            "audit_checksum": checksum,
        }
        res, created = self.repo.create(
            tenant_id=tenant_id,
            actor_id=actor_id,
            idempotency_key=idempotency_key,
            payload=payload,
            units=max(1, request.idor_checks_total),
            cost_micro_usd=max(1, request.idor_checks_total) * 55,
            status=gate_status,
        )
        return self._to_response(res), created

    def list_snapshots(self, *, tenant_id: str) -> list[CiQualityResponse]:
        return [self._to_response(r) for r in self.repo.list_active(tenant_id=tenant_id)]

    def get_snapshot(self, *, tenant_id: str, resource_id: str) -> CiQualityResponse:
        return self._to_response(self.repo.get(tenant_id=tenant_id, resource_id=resource_id))

    def update_snapshot(
        self,
        *,
        tenant_id: str,
        actor_id: str,
        resource_id: str,
        request: CiQualityUpdateRequest,
    ) -> CiQualityResponse:
        current = self.repo.get(tenant_id=tenant_id, resource_id=resource_id)
        cur_sha = (
            request.current_schema_sha256
            if request.current_schema_sha256 is not None
            else str(current.payload["current_schema_sha256"])
        )
        passed = (
            request.idor_checks_passed
            if request.idor_checks_passed is not None
            else int(current.payload["idor_checks_passed"])
        )
        p95 = (
            request.p95_load_ms
            if request.p95_load_ms is not None
            else float(current.payload["p95_load_ms"])
        )
        drift, pass_rate, gate_status = _evaluate_ci_gate(
            baseline_sha=str(current.payload["baseline_schema_sha256"]),
            current_sha=cur_sha,
            idor_passed=passed,
            idor_total=int(current.payload["idor_checks_total"]),
        )
        checksum = compute_sha256_hex(
            {
                "tenant_id": tenant_id,
                "pipeline_name": current.payload["pipeline_name"],
                "drift": drift,
                "idor_pass_rate": pass_rate,
                "p95_load_ms": p95,
            }
        )
        res = self.repo.update(
            tenant_id=tenant_id,
            actor_id=actor_id,
            resource_id=resource_id,
            expected_version=request.expected_version,
            payload_updates={
                "current_schema_sha256": cur_sha,
                "idor_checks_passed": passed,
                "schema_drift": drift,
                "idor_pass_rate": pass_rate,
                "p95_load_ms": p95,
                "audit_checksum": checksum,
            },
            status=request.status or gate_status,
            units=1,
            cost_micro_usd=55,
        )
        return self._to_response(res)

    def delete_snapshot(self, *, tenant_id: str, actor_id: str, resource_id: str) -> dict[str, Any]:
        return self.repo.soft_delete(
            tenant_id=tenant_id, actor_id=actor_id, resource_id=resource_id
        )

    def healthz(self, *, tenant_id: str) -> dict[str, Any]:
        return self.repo.healthz(tenant_id=tenant_id)

    def get_ledger_summary(self, *, tenant_id: str) -> dict[str, Any]:
        return self.repo.ledger_summary(tenant_id=tenant_id)

    def stream_snapshot_events(self, *, tenant_id: str, resource_id: str) -> Iterator[str]:
        return self.repo.stream_events(tenant_id=tenant_id, resource_id=resource_id)


_DEFAULT_SERVICE: F15CiSuiteService | None = None


def get_f15_service() -> F15CiSuiteService:
    global _DEFAULT_SERVICE
    if _DEFAULT_SERVICE is None:
        _DEFAULT_SERVICE = F15CiSuiteService()
    return _DEFAULT_SERVICE


def reset_f15_service(
    db_path: str | None = None, *, rate_limit_max: int = 120
) -> F15CiSuiteService:
    global _DEFAULT_SERVICE
    _DEFAULT_SERVICE = F15CiSuiteService(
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
