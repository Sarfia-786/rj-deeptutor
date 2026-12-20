"""Layer 2 canonical adapter for R42-F79 (Open-Weight AI Model Research)."""

from __future__ import annotations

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

FEATURE_ID = "R42-F79"
STATE_TABLE = "r42_f79_open_weight_models_state"
LEDGER_TABLE = "r42_f79_usage_ledger"
DOMAIN_TABLE = "r42_f79_model_audits"
SOURCE_URI = "/r42/f79/open-weight-models"

APPROVED_MODELS: dict[str, dict[str, Any]] = {
    "Qwen3-30B-A3B": {
        "license": "Apache-2.0",
        "modality": "STEM Reasoning MoE",
        "vram_gb": 36,
    },
    "Qwen3.5-4B": {
        "license": "Apache-2.0",
        "modality": "LightRAG Extractor",
        "vram_gb": 4,
    },
    "Qwen3.5-9B": {
        "license": "Apache-2.0",
        "modality": "LightRAG Extractor",
        "vram_gb": 10,
    },
    "Qwen3-Coder-30B-A3B": {
        "license": "Apache-2.0",
        "modality": "Math/Code Verifier",
        "vram_gb": 36,
    },
    "DeepSeek-V4-Flash": {
        "license": "MIT",
        "modality": "Frontier STEM MoE",
        "vram_gb": 320,
    },
    "Qwen3-Embedding-0.6B": {
        "license": "Apache-2.0",
        "modality": "GraphRAG Retrieval",
        "vram_gb": 3,
    },
    "Qwen3-Embedding-4B": {
        "license": "Apache-2.0",
        "modality": "GraphRAG Retrieval",
        "vram_gb": 10,
    },
    "Qwen3-VL-8B": {
        "license": "Apache-2.0",
        "modality": "Homework/Diagram VLM",
        "vram_gb": 16,
    },
}

_APPROVED_BY_LOWER: dict[str, tuple[str, dict[str, Any]]] = {
    name.lower(): (name, meta) for name, meta in APPROVED_MODELS.items()
}

QUARANTINED_TRAPS = {
    "qwen3.8-max",
    "qwen3.8-flash-next",
    "kimi k3.1 pro",
    "gemma 3",
}

TIER_COMBOS: dict[str, dict[str, Any]] = {
    "budget": {
        "gpu": "L4",
        "hourly_usd": 0.69,
        "models": ["Qwen3.5-9B", "Qwen3-VL-8B", "Qwen3-Embedding-0.6B"],
        "est_cost_per_1k_pages_usd": 0.35,
        "gross_margin_pct": 97.0,
    },
    "balanced": {
        "gpu": "L40S",
        "hourly_usd": 1.09,
        "models": ["Qwen3-30B-A3B", "Qwen3.5-4B", "Qwen3-VL-8B"],
        "est_cost_per_1k_pages_usd": 0.58,
        "gross_margin_pct": 95.5,
    },
    "enterprise": {
        "gpu": "H100 PCIe",
        "hourly_usd": 2.89,
        "models": ["Qwen3-30B-A3B", "Qwen3-Coder-30B-A3B", "DeepSeek-V4-Flash"],
        "est_cost_per_1k_pages_usd": 0.80,
        "gross_margin_pct": 94.0,
    },
}


class OpenWeightModelsCreateRequest(BaseModel):
    name: str = Field(min_length=1, max_length=120)
    default_tier: str = Field(default="balanced")
    enforce_commercial_safe_only: bool = True


class OpenWeightModelsUpdateRequest(BaseModel):
    expected_version: int = Field(ge=1)
    default_tier: str | None = None
    enforce_commercial_safe_only: bool | None = None
    status: str | None = None


class OpenWeightModelsResponse(BaseModel):
    resource_id: str
    tenant_id: str
    actor_id: str
    version: int
    status: str
    payload: dict[str, Any]
    payload_sha256: str
    created_at: float
    updated_at: float


class SelectComboRequest(BaseModel):
    tier: str
    monthly_pages_k: float = Field(default=1.0, gt=0.0, le=100000.0)


class SelectComboResponse(BaseModel):
    audit_id: str
    resource_id: str
    tier: str
    gpu: str
    hourly_usd: float
    models: list[str]
    est_monthly_compute_usd: float
    gross_margin_pct: float
    all_licenses_commercial_safe: bool
    latency_ms: float


class AuditLicenseRequest(BaseModel):
    model_name: str = Field(min_length=1, max_length=120)


class AuditLicenseResponse(BaseModel):
    audit_id: str
    resource_id: str
    model_name: str
    approved: bool
    weight_license: str
    reason: str
    latency_ms: float


def _to_response(res: StoredResource) -> OpenWeightModelsResponse:
    return OpenWeightModelsResponse(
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


class OpenWeightModelsService:
    def __init__(self, db_path: str | None = None) -> None:
        self.repo = SQLiteR42FeatureRepository(
            feature_id=FEATURE_ID,
            state_table=STATE_TABLE,
            ledger_table=LEDGER_TABLE,
            event_type="com.strataiq.r42.open_weight_models.v1",
            source_uri=SOURCE_URI,
            db_path=db_path,
        )
        self._ensure_domain_table()

    def _ensure_domain_table(self) -> None:
        with self.repo._lock:
            self.repo._conn.execute(
                f"""
                CREATE TABLE IF NOT EXISTS {DOMAIN_TABLE} (
                    audit_id TEXT PRIMARY KEY,
                    tenant_id TEXT NOT NULL,
                    resource_id TEXT NOT NULL,
                    actor_id TEXT NOT NULL,
                    tier_or_model TEXT NOT NULL,
                    decision TEXT NOT NULL,
                    result_json TEXT NOT NULL,
                    latency_ms REAL NOT NULL,
                    created_at REAL NOT NULL
                )
                """
            )
            self.repo._conn.commit()

    def _record_audit(
        self,
        *,
        audit_id: str,
        tenant_id: str,
        resource_id: str,
        actor_id: str,
        tier_or_model: str,
        decision: str,
        result: dict[str, Any],
        latency_ms: float,
    ) -> None:
        with self.repo._lock:
            self.repo._conn.execute(
                f"""
                INSERT INTO {DOMAIN_TABLE} (
                    audit_id, tenant_id, resource_id, actor_id, tier_or_model,
                    decision, result_json, latency_ms, created_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    audit_id,
                    tenant_id,
                    resource_id,
                    actor_id,
                    tier_or_model,
                    decision,
                    json.dumps(result, sort_keys=True),
                    latency_ms,
                    time.time(),
                ),
            )
            self.repo._conn.commit()

    def create(
        self,
        *,
        tenant_id: str,
        actor_id: str,
        idempotency_key: str,
        request: OpenWeightModelsCreateRequest,
    ) -> tuple[OpenWeightModelsResponse, bool]:
        res, created = self.repo.create(
            tenant_id=tenant_id,
            actor_id=actor_id,
            idempotency_key=idempotency_key,
            payload=request.model_dump(),
            units=1,
            cost_micro_usd=25,
        )
        return _to_response(res), created

    def list_active(self, *, tenant_id: str) -> list[OpenWeightModelsResponse]:
        return [_to_response(r) for r in self.repo.list_active(tenant_id=tenant_id)]

    def get(self, *, tenant_id: str, resource_id: str) -> OpenWeightModelsResponse:
        return _to_response(self.repo.get(tenant_id=tenant_id, resource_id=resource_id))

    def update(
        self,
        *,
        tenant_id: str,
        actor_id: str,
        resource_id: str,
        request: OpenWeightModelsUpdateRequest,
    ) -> OpenWeightModelsResponse:
        current = self.repo.get(tenant_id=tenant_id, resource_id=resource_id)
        payload = dict(current.payload)
        if request.default_tier is not None:
            payload["default_tier"] = request.default_tier
        if request.enforce_commercial_safe_only is not None:
            payload["enforce_commercial_safe_only"] = request.enforce_commercial_safe_only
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

    def select_combo(
        self,
        *,
        tenant_id: str,
        actor_id: str,
        resource_id: str,
        request: SelectComboRequest,
    ) -> SelectComboResponse:
        t0 = time.perf_counter()
        self.repo.get(tenant_id=tenant_id, resource_id=resource_id)
        tier_key = request.tier.strip().lower()
        if tier_key not in TIER_COMBOS:
            raise R42DomainError(
                status_code=400,
                code="INVALID_GPU_TIER",
                message=(
                    f"Unsupported GPU tier '{request.tier}'; "
                    "expected one of: budget, balanced, enterprise"
                ),
            )

        combo = TIER_COMBOS[tier_key]
        models: list[str] = list(combo["models"])
        est_monthly = round(combo["est_cost_per_1k_pages_usd"] * request.monthly_pages_k, 2)
        all_safe = all(m in APPROVED_MODELS for m in models)
        latency_ms = round((time.perf_counter() - t0) * 1000.0, 3)
        audit_id = f"sel_{uuid.uuid4().hex[:12]}"

        result = {
            "tier": tier_key,
            "gpu": combo["gpu"],
            "hourly_usd": combo["hourly_usd"],
            "models": models,
            "monthly_pages_k": request.monthly_pages_k,
            "est_monthly_compute_usd": est_monthly,
            "gross_margin_pct": combo["gross_margin_pct"],
            "all_licenses_commercial_safe": all_safe,
        }
        self._record_audit(
            audit_id=audit_id,
            tenant_id=tenant_id,
            resource_id=resource_id,
            actor_id=actor_id,
            tier_or_model=tier_key,
            decision="selected",
            result=result,
            latency_ms=latency_ms,
        )

        return SelectComboResponse(
            audit_id=audit_id,
            resource_id=resource_id,
            tier=tier_key,
            gpu=combo["gpu"],
            hourly_usd=combo["hourly_usd"],
            models=models,
            est_monthly_compute_usd=est_monthly,
            gross_margin_pct=combo["gross_margin_pct"],
            all_licenses_commercial_safe=all_safe,
            latency_ms=latency_ms,
        )

    def audit_license(
        self,
        *,
        tenant_id: str,
        actor_id: str,
        resource_id: str,
        request: AuditLicenseRequest,
    ) -> AuditLicenseResponse:
        t0 = time.perf_counter()
        self.repo.get(tenant_id=tenant_id, resource_id=resource_id)
        raw_name = request.model_name.strip()
        norm = raw_name.lower()
        latency_ms = round((time.perf_counter() - t0) * 1000.0, 3)
        audit_id = f"lic_{uuid.uuid4().hex[:12]}"

        if norm in QUARANTINED_TRAPS:
            self._record_audit(
                audit_id=audit_id,
                tenant_id=tenant_id,
                resource_id=resource_id,
                actor_id=actor_id,
                tier_or_model=raw_name,
                decision="quarantined",
                result={"model_name": raw_name, "approved": False},
                latency_ms=latency_ms,
            )
            raise R42DomainError(
                status_code=403,
                code="QUARANTINED_MODEL_LICENSE",
                message=(
                    f"Model '{request.model_name}' is quarantined due to "
                    "non-permissive MaaS/custom terms"
                ),
            )

        matched = _APPROVED_BY_LOWER.get(norm)
        if matched is not None:
            canonical_name, meta = matched
            reason = (
                f"Verified {meta['license']} commercial-safe weights "
                f"({meta['modality']}, {meta['vram_gb']} GB VRAM)"
            )
            self._record_audit(
                audit_id=audit_id,
                tenant_id=tenant_id,
                resource_id=resource_id,
                actor_id=actor_id,
                tier_or_model=canonical_name,
                decision="approved",
                result={
                    "model_name": canonical_name,
                    "approved": True,
                    "weight_license": meta["license"],
                    "reason": reason,
                },
                latency_ms=latency_ms,
            )
            return AuditLicenseResponse(
                audit_id=audit_id,
                resource_id=resource_id,
                model_name=canonical_name,
                approved=True,
                weight_license=meta["license"],
                reason=reason,
                latency_ms=latency_ms,
            )

        self._record_audit(
            audit_id=audit_id,
            tenant_id=tenant_id,
            resource_id=resource_id,
            actor_id=actor_id,
            tier_or_model=raw_name,
            decision="unverified",
            result={"model_name": raw_name, "approved": False},
            latency_ms=latency_ms,
        )
        raise R42DomainError(
            status_code=400,
            code="UNAUDITED_MODEL",
            message=f"Model '{request.model_name}' is not in the approved commercial-safe catalog",
        )

    def stream_events(self, *, tenant_id: str, resource_id: str) -> Iterator[str]:
        yield from self.repo.stream_events(tenant_id=tenant_id, resource_id=resource_id)


_SERVICE_LOCK = threading.Lock()
_SERVICE_INSTANCE: OpenWeightModelsService | None = None


def get_f79_service() -> OpenWeightModelsService:
    global _SERVICE_INSTANCE
    with _SERVICE_LOCK:
        if _SERVICE_INSTANCE is None:
            _SERVICE_INSTANCE = OpenWeightModelsService()
        return _SERVICE_INSTANCE


def reset_f79_service(db_path: str | None = None) -> OpenWeightModelsService:
    global _SERVICE_INSTANCE
    with _SERVICE_LOCK:
        _SERVICE_INSTANCE = OpenWeightModelsService(db_path=db_path)
        return _SERVICE_INSTANCE
