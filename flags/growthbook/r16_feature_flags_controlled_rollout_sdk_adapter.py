"""R42-F25: R16 Feature Flags & Controlled Rollout SDK canonical adapter & service.

Implements:
- Pure-Python 32-bit x86 MurmurHash3 deterministic sticky bucketing (0..9999 bps)
- Variant weight validation (sum of weight_bps == 10000)
- Evaluation precedence: kill_switch -> targeting_rules -> rollout_holdout -> sticky_bucket
- Sub-2.0ms local evaluation SLA measurement persisted to r42_f25_flag_evaluations
- [SES-2] local snapshot cache fallback when control plane is degraded
- CloudEvents SSE event streaming and SQLite ledger/state persistence
"""

from __future__ import annotations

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
    compute_sha256_hex,
)

FEATURE_ID = "R42-F25"
STATE_TABLE = "rj_deeptutor_experiment_assignments_f25"
LEDGER_TABLE = "rj_deeptutor_flags_f25_usage_ledger"
EVENT_TYPE = "com.strataiq.r42.r16_feature_flags_controlled_rollout_sdk.v1"
SOURCE_URI = "/api/v2/rj_deeptutor/r16-feature-flags-controlled-rollout-sdk"
EVAL_SLA_MS = 2.0


def murmurhash3_x86_32(key: bytes, seed: int = 0) -> int:
    """Compute unsigned 32-bit x86 MurmurHash3 digest."""
    c1 = 0xCC9E2D51
    c2 = 0x1B873593
    mask = 0xFFFFFFFF
    h1 = seed & mask
    length = len(key)
    n_blocks = length // 4

    for i in range(0, n_blocks * 4, 4):
        k1 = int.from_bytes(key[i : i + 4], "little")
        k1 = (k1 * c1) & mask
        k1 = ((k1 << 15) | (k1 >> 17)) & mask
        k1 = (k1 * c2) & mask

        h1 ^= k1
        h1 = ((h1 << 13) | (h1 >> 19)) & mask
        h1 = (h1 * 5 + 0xE6546B64) & mask

    tail = key[n_blocks * 4 :]
    k1 = 0
    if len(tail) >= 3:
        k1 ^= tail[2] << 16
    if len(tail) >= 2:
        k1 ^= tail[1] << 8
    if len(tail) >= 1:
        k1 ^= tail[0]
        k1 = (k1 * c1) & mask
        k1 = ((k1 << 15) | (k1 >> 17)) & mask
        k1 = (k1 * c2) & mask
        h1 ^= k1

    h1 ^= length
    h1 ^= h1 >> 16
    h1 = (h1 * 0x85EBCA6B) & mask
    h1 ^= h1 >> 13
    h1 = (h1 * 0xC2B2AE35) & mask
    h1 ^= h1 >> 16
    return h1 & mask


class FlagVariantSpec(BaseModel):
    name: str = Field(min_length=1, max_length=64)
    weight_bps: int = Field(ge=0, le=10000)


class FeatureFlagCreateRequest(BaseModel):
    flag_key: str = Field(min_length=1, max_length=128)
    description: str = ""
    rollout_bps: int = Field(default=10000, ge=0, le=10000)
    kill_switch: bool = False
    default_variant: str = "control"
    variants: list[FlagVariantSpec] = Field(min_length=1, max_length=32)
    targeting_rules: dict[str, list[str]] = Field(default_factory=dict)
    hash_seed: int = Field(default=1337, ge=0)


class FeatureFlagUpdateRequest(BaseModel):
    expected_version: int = Field(ge=1)
    rollout_bps: int | None = Field(default=None, ge=0, le=10000)
    kill_switch: bool | None = None
    targeting_rules: dict[str, list[str]] | None = None
    status: str | None = None


class FeatureFlagResponse(BaseModel):
    resource_id: str
    tenant_id: str
    actor_id: str
    version: int
    status: str
    flag_key: str
    rollout_bps: int
    kill_switch: bool
    default_variant: str
    variant_count: int
    config_sha256: str
    created_at: float
    updated_at: float


class FlagEvaluateRequest(BaseModel):
    subject_key: str = Field(min_length=1, max_length=256)
    attributes: dict[str, str] = Field(default_factory=dict)
    simulate_control_plane_degraded: bool = False


class FlagEvaluateResponse(BaseModel):
    eval_id: str
    resource_id: str
    tenant_id: str
    flag_key: str
    subject_key: str
    bucket_value: int
    variant: str
    reason: str
    fallback_used: bool
    eval_ms: float
    sla_met: bool


class FlagBulkEvaluateRequest(BaseModel):
    subject_keys: list[str] = Field(min_length=1, max_length=500)
    attributes: dict[str, str] = Field(default_factory=dict)


class FlagBulkEvaluateResponse(BaseModel):
    resource_id: str
    tenant_id: str
    flag_key: str
    evaluations: list[FlagEvaluateResponse]
    avg_eval_ms: float
    sla_met: bool


def _evaluate_local(
    *,
    tenant_id: str,
    payload: dict[str, Any],
    subject_key: str,
    attributes: dict[str, str],
) -> tuple[int, str, str]:
    """Evaluate a feature flag locally using deterministic MurmurHash3 sticky bucketing.

    Returns (bucket_value, variant, reason).
    """
    flag_key = str(payload["flag_key"])
    seed = int(payload.get("hash_seed", 1337))
    hash_input = f"{tenant_id}:{flag_key}:{subject_key}".encode()
    bucket_value = murmurhash3_x86_32(hash_input, seed=seed) % 10000
    default_variant = str(payload.get("default_variant", "control"))

    # (1) Kill switch takes highest precedence.
    if bool(payload.get("kill_switch", False)):
        return bucket_value, default_variant, "kill_switch"

    # (2) Targeting rules mismatch check.
    targeting_rules: dict[str, list[str]] = dict(payload.get("targeting_rules") or {})
    for attr_key, allowed_values in targeting_rules.items():
        if attributes.get(attr_key) not in allowed_values:
            return bucket_value, default_variant, "targeting_mismatch"

    # (3) Rollout holdout gate.
    rollout_bps = int(payload.get("rollout_bps", 10000))
    if bucket_value >= rollout_bps:
        return bucket_value, default_variant, "rollout_holdout"

    # (4) Cumulative variant weight selection.
    variants = list(payload.get("variants") or [])
    cumulative = 0
    for variant_spec in variants:
        cumulative += int(variant_spec["weight_bps"])
        if bucket_value < cumulative:
            return bucket_value, str(variant_spec["name"]), "sticky_bucket"

    fallback_name = str(variants[-1]["name"]) if variants else default_variant
    return bucket_value, fallback_name, "sticky_bucket"


class FeatureFlagAdapter:
    def __init__(self, repo: SQLiteR42FeatureRepository | None = None) -> None:
        self.repo = repo or SQLiteR42FeatureRepository(
            feature_id=FEATURE_ID,
            state_table=STATE_TABLE,
            ledger_table=LEDGER_TABLE,
            event_type=EVENT_TYPE,
            source_uri=SOURCE_URI,
        )
        self._ensure_aux_tables()

    def _ensure_aux_tables(self) -> None:
        with self.repo._lock:
            conn = self.repo._conn
            conn.executescript(
                """
                CREATE TABLE IF NOT EXISTS r42_f25_flag_evaluations (
                    eval_id TEXT PRIMARY KEY,
                    tenant_id TEXT NOT NULL,
                    resource_id TEXT NOT NULL,
                    subject_key TEXT NOT NULL,
                    bucket_value INTEGER NOT NULL,
                    variant TEXT NOT NULL,
                    eval_ms REAL NOT NULL,
                    created_at REAL NOT NULL
                );
                CREATE INDEX IF NOT EXISTS idx_f25_evals_tenant
                    ON r42_f25_flag_evaluations (tenant_id, resource_id, created_at);
                """
            )
            conn.commit()

    def save_evaluation(
        self,
        *,
        tenant_id: str,
        resource_id: str,
        subject_key: str,
        bucket_value: int,
        variant: str,
        eval_ms: float,
    ) -> str:
        eval_id = f"ev_{uuid.uuid4().hex[:16]}"
        now = time.time()
        with self.repo._lock:
            conn = self.repo._conn
            conn.execute(
                """
                INSERT INTO r42_f25_flag_evaluations (
                    eval_id, tenant_id, resource_id, subject_key,
                    bucket_value, variant, eval_ms, created_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    eval_id,
                    tenant_id,
                    resource_id,
                    subject_key,
                    bucket_value,
                    variant,
                    eval_ms,
                    now,
                ),
            )
            conn.commit()
        return eval_id


class F25FeatureFlagsService:
    def __init__(self, adapter: FeatureFlagAdapter | None = None) -> None:
        self.adapter = adapter or FeatureFlagAdapter()
        self.repo = self.adapter.repo
        self._cache_lock = threading.Lock()
        self._local_cache: dict[tuple[str, str], dict[str, Any]] = {}

    def _cache_snapshot(self, tenant_id: str, resource_id: str, payload: dict[str, Any]) -> None:
        with self._cache_lock:
            self._local_cache[(tenant_id, resource_id)] = dict(payload)

    def _get_cached_snapshot(self, tenant_id: str, resource_id: str) -> dict[str, Any] | None:
        with self._cache_lock:
            snap = self._local_cache.get((tenant_id, resource_id))
            return dict(snap) if snap is not None else None

    @staticmethod
    def _to_response(res: StoredResource) -> FeatureFlagResponse:
        p = res.payload
        variants = list(p.get("variants") or [])
        return FeatureFlagResponse(
            resource_id=res.resource_id,
            tenant_id=res.tenant_id,
            actor_id=res.actor_id,
            version=res.version,
            status=res.status,
            flag_key=str(p["flag_key"]),
            rollout_bps=int(p.get("rollout_bps", 10000)),
            kill_switch=bool(p.get("kill_switch", False)),
            default_variant=str(p.get("default_variant", "control")),
            variant_count=len(variants),
            config_sha256=str(p.get("config_sha256") or res.payload_sha256),
            created_at=res.created_at,
            updated_at=res.updated_at,
        )

    def healthz(self, *, tenant_id: str) -> dict[str, Any]:
        return self.repo.healthz(tenant_id=tenant_id)

    def get_ledger_summary(self, *, tenant_id: str) -> dict[str, Any]:
        return self.repo.ledger_summary(tenant_id=tenant_id)

    def create_flag(
        self,
        *,
        tenant_id: str,
        actor_id: str,
        idempotency_key: str,
        request: FeatureFlagCreateRequest,
    ) -> tuple[FeatureFlagResponse, bool]:
        total_weight = sum(v.weight_bps for v in request.variants)
        if total_weight != 10000:
            raise R42DomainError(
                400,
                "INVALID_VARIANT_WEIGHTS",
                f"Sum of variant weight_bps must equal 10000 (got {total_weight}).",
            )
        variants = [v.model_dump() for v in request.variants]
        config_sha256 = compute_sha256_hex(
            {
                "flag_key": request.flag_key,
                "rollout_bps": request.rollout_bps,
                "kill_switch": request.kill_switch,
                "default_variant": request.default_variant,
                "variants": variants,
                "targeting_rules": request.targeting_rules,
                "hash_seed": request.hash_seed,
            }
        )
        payload: dict[str, Any] = {
            "flag_key": request.flag_key,
            "description": request.description,
            "rollout_bps": request.rollout_bps,
            "kill_switch": request.kill_switch,
            "default_variant": request.default_variant,
            "variants": variants,
            "targeting_rules": request.targeting_rules,
            "hash_seed": request.hash_seed,
            "config_sha256": config_sha256,
        }
        units = max(1, len(variants))
        res, created = self.repo.create(
            tenant_id=tenant_id,
            actor_id=actor_id,
            idempotency_key=idempotency_key,
            payload=payload,
            units=units,
            cost_micro_usd=units * 100,
        )
        self._cache_snapshot(tenant_id, res.resource_id, res.payload)
        return self._to_response(res), created

    def list_flags(self, *, tenant_id: str) -> list[FeatureFlagResponse]:
        return [self._to_response(r) for r in self.repo.list_active(tenant_id=tenant_id)]

    def get_flag(self, *, tenant_id: str, resource_id: str) -> FeatureFlagResponse:
        res = self.repo.get(tenant_id=tenant_id, resource_id=resource_id)
        self._cache_snapshot(tenant_id, resource_id, res.payload)
        return self._to_response(res)

    def update_flag(
        self,
        *,
        tenant_id: str,
        actor_id: str,
        resource_id: str,
        request: FeatureFlagUpdateRequest,
    ) -> FeatureFlagResponse:
        current = self.repo.get(tenant_id=tenant_id, resource_id=resource_id)
        payload = dict(current.payload)
        if request.rollout_bps is not None:
            payload["rollout_bps"] = request.rollout_bps
        if request.kill_switch is not None:
            payload["kill_switch"] = request.kill_switch
        if request.targeting_rules is not None:
            payload["targeting_rules"] = request.targeting_rules
        payload["config_sha256"] = compute_sha256_hex(
            {
                "flag_key": payload["flag_key"],
                "rollout_bps": payload["rollout_bps"],
                "kill_switch": payload["kill_switch"],
                "default_variant": payload["default_variant"],
                "variants": payload["variants"],
                "targeting_rules": payload["targeting_rules"],
                "hash_seed": payload["hash_seed"],
            }
        )
        updated = self.repo.update(
            tenant_id=tenant_id,
            actor_id=actor_id,
            resource_id=resource_id,
            expected_version=request.expected_version,
            payload_updates=payload,
            status=request.status,
            units=max(1, len(list(payload.get("variants") or []))),
            cost_micro_usd=max(1, len(list(payload.get("variants") or []))) * 100,
        )
        self._cache_snapshot(tenant_id, resource_id, updated.payload)
        return self._to_response(updated)

    def delete_flag(self, *, tenant_id: str, actor_id: str, resource_id: str) -> dict[str, Any]:
        result = self.repo.soft_delete(
            tenant_id=tenant_id, actor_id=actor_id, resource_id=resource_id
        )
        with self._cache_lock:
            self._local_cache.pop((tenant_id, resource_id), None)
        return result

    def evaluate_flag(
        self,
        *,
        tenant_id: str,
        resource_id: str,
        request: FlagEvaluateRequest,
    ) -> FlagEvaluateResponse:
        fallback_used = False
        if request.simulate_control_plane_degraded:
            # [SES-2] evaluate from last-known-good local cached snapshot
            payload = self._get_cached_snapshot(tenant_id, resource_id)
            if payload is None:
                raise R42DomainError(
                    503,
                    "LOCAL_CACHE_MISS",
                    "Control plane degraded and no local flag snapshot cached.",
                )
            fallback_used = True
        else:
            res = self.repo.get(tenant_id=tenant_id, resource_id=resource_id)
            payload = res.payload
            self._cache_snapshot(tenant_id, resource_id, payload)

        t0 = time.perf_counter()
        bucket_value, variant, reason = _evaluate_local(
            tenant_id=tenant_id,
            payload=payload,
            subject_key=request.subject_key,
            attributes=request.attributes,
        )
        eval_ms = round((time.perf_counter() - t0) * 1000.0, 4)

        if fallback_used:
            reason = "ses2_local_cache_fallback"

        eval_id = self.adapter.save_evaluation(
            tenant_id=tenant_id,
            resource_id=resource_id,
            subject_key=request.subject_key,
            bucket_value=bucket_value,
            variant=variant,
            eval_ms=eval_ms,
        )
        return FlagEvaluateResponse(
            eval_id=eval_id,
            resource_id=resource_id,
            tenant_id=tenant_id,
            flag_key=str(payload["flag_key"]),
            subject_key=request.subject_key,
            bucket_value=bucket_value,
            variant=variant,
            reason=reason,
            fallback_used=fallback_used,
            eval_ms=eval_ms,
            sla_met=eval_ms < EVAL_SLA_MS,
        )

    def bulk_evaluate(
        self,
        *,
        tenant_id: str,
        resource_id: str,
        request: FlagBulkEvaluateRequest,
    ) -> FlagBulkEvaluateResponse:
        res = self.repo.get(tenant_id=tenant_id, resource_id=resource_id)
        payload = res.payload
        self._cache_snapshot(tenant_id, resource_id, payload)

        evaluations: list[FlagEvaluateResponse] = []
        total_ms = 0.0
        for subject_key in request.subject_keys:
            t0 = time.perf_counter()
            bucket_value, variant, reason = _evaluate_local(
                tenant_id=tenant_id,
                payload=payload,
                subject_key=subject_key,
                attributes=request.attributes,
            )
            eval_ms = round((time.perf_counter() - t0) * 1000.0, 4)
            total_ms += eval_ms
            eval_id = self.adapter.save_evaluation(
                tenant_id=tenant_id,
                resource_id=resource_id,
                subject_key=subject_key,
                bucket_value=bucket_value,
                variant=variant,
                eval_ms=eval_ms,
            )
            evaluations.append(
                FlagEvaluateResponse(
                    eval_id=eval_id,
                    resource_id=resource_id,
                    tenant_id=tenant_id,
                    flag_key=str(payload["flag_key"]),
                    subject_key=subject_key,
                    bucket_value=bucket_value,
                    variant=variant,
                    reason=reason,
                    fallback_used=False,
                    eval_ms=eval_ms,
                    sla_met=eval_ms < EVAL_SLA_MS,
                )
            )
        avg_eval_ms = round(total_ms / len(evaluations), 4) if evaluations else 0.0
        return FlagBulkEvaluateResponse(
            resource_id=resource_id,
            tenant_id=tenant_id,
            flag_key=str(payload["flag_key"]),
            evaluations=evaluations,
            avg_eval_ms=avg_eval_ms,
            sla_met=avg_eval_ms < EVAL_SLA_MS,
        )

    def stream_flag_events(self, *, tenant_id: str, resource_id: str) -> Iterator[str]:
        return self.repo.stream_events(tenant_id=tenant_id, resource_id=resource_id)


_SERVICE: F25FeatureFlagsService | None = None


def get_f25_service(db_path: str | None = None) -> F25FeatureFlagsService:
    global _SERVICE
    if _SERVICE is None:
        if db_path is not None:
            return reset_f25_service(db_path=db_path)
        _SERVICE = F25FeatureFlagsService()
    return _SERVICE


def reset_f25_service(
    db_path: str | None = None, *, rate_limit_max: int = 120
) -> F25FeatureFlagsService:
    global _SERVICE
    repo = SQLiteR42FeatureRepository(
        feature_id=FEATURE_ID,
        state_table=STATE_TABLE,
        ledger_table=LEDGER_TABLE,
        event_type=EVENT_TYPE,
        source_uri=SOURCE_URI,
        db_path=db_path,
        rate_limit_max=rate_limit_max,
    )
    _SERVICE = F25FeatureFlagsService(FeatureFlagAdapter(repo))
    return _SERVICE
