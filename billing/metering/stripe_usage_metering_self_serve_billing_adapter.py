"""R42-F20: Stripe/Usage Metering & Self-Serve Billing production adapter."""

from __future__ import annotations

import hashlib
import hmac
import json
import os
import threading
import time
from typing import Any, Literal

from pydantic import BaseModel, Field

from core.r42_prod_runtime import (
    R42DomainError,
    SQLiteR42FeatureRepository,
    StoredResource,
    compute_sha256_hex,
)

FEATURE_ID = "R42-F20"
STATE_TABLE = "rj_deeptutor_billing_entitlements_f20"
LEDGER_TABLE = "rj_deeptutor_billing_f20_usage_ledger"
EVENT_TYPE = "com.strataiq.r42.stripe_usage_metering_self_serve_billing.v1"
SOURCE_URI = "/api/v2/rj_deeptutor/stripe-usage-metering-self-serve-billing"

VALID_PLAN_TIERS = frozenset({"free", "pro", "enterprise"})
DEFAULT_CACHE_TTL_SECONDS = 30.0


class BillingPlanCreateRequest(BaseModel):
    plan_tier: Literal["free", "pro", "enterprise"] = "free"
    monthly_unit_quota: int = Field(default=10000, ge=0)
    stripe_customer_id: str = Field(..., min_length=1, max_length=128)


class BillingPlanUpdateRequest(BaseModel):
    expected_version: int = Field(..., ge=1)
    plan_tier: Literal["free", "pro", "enterprise"] | None = None
    monthly_unit_quota: int | None = Field(default=None, ge=0)
    status: str | None = None


class BillingPlanResponse(BaseModel):
    resource_id: str
    tenant_id: str
    actor_id: str
    version: int
    status: str
    plan_tier: str
    monthly_unit_quota: int
    stripe_customer_id: str
    audit_checksum: str
    created_at: str | float
    updated_at: str | float


class UsageMeterRequest(BaseModel):
    event_key: str = Field(..., min_length=1, max_length=256)
    metric_name: str = Field(..., min_length=1, max_length=128)
    window_bucket: str = Field(..., min_length=1, max_length=64)
    quantity: int = Field(..., ge=1)


class UsageMeterResponse(BaseModel):
    resource_id: str
    tenant_id: str
    event_key: str
    metric_name: str
    window_bucket: str
    deduplicated: bool
    window_total: int
    remaining_quota: int


class EntitlementCheckRequest(BaseModel):
    metric_name: str = Field(..., min_length=1, max_length=128)
    window_bucket: str = Field(..., min_length=1, max_length=64)
    requested_units: int = Field(default=1, ge=0)
    simulate_billing_outage: bool = False


class EntitlementCheckResponse(BaseModel):
    resource_id: str
    tenant_id: str
    plan_tier: str
    allowed: bool
    used_units: int
    quota: int
    cache_hit: bool
    fallback_used: bool
    check_latency_ms: float


class StripeWebhookRequest(BaseModel):
    stripe_signature: str = Field(..., min_length=1)
    payload_raw: str = Field(..., min_length=1)
    webhook_secret_env: str = Field(
        default="DEEPTUTOR_STRIPE_WEBHOOK_SECRET",
        min_length=1,
    )


class StripeWebhookResponse(BaseModel):
    resource_id: str
    tenant_id: str
    verified: bool
    event_type: str
    payload_sha256: str


def _parse_stripe_signature(header_value: str) -> tuple[str | None, list[str]]:
    """Parse a Stripe-Signature header formatted as `t=<ts>,v1=<hex>`."""
    timestamp: str | None = None
    v1_signatures: list[str] = []
    for raw_part in header_value.split(","):
        part = raw_part.strip()
        if not part or "=" not in part:
            continue
        key, value = part.split("=", 1)
        key = key.strip()
        value = value.strip()
        if key == "t" and value:
            timestamp = value
        elif key == "v1" and value:
            v1_signatures.append(value)
    return timestamp, v1_signatures


def _extract_stripe_event_type(payload_raw: str) -> str:
    """Extract the Stripe event `type` field when payload_raw is JSON."""
    try:
        parsed = json.loads(payload_raw)
    except (ValueError, TypeError):
        return "stripe.event.raw"
    if isinstance(parsed, dict):
        event_type = parsed.get("type")
        if isinstance(event_type, str) and event_type.strip():
            return event_type.strip()
    return "stripe.event.unknown"


def _hash_payload_sha256(payload_raw: str) -> str:
    """Compute SHA-256 hex digest using runtime helper with str/bytes compatibility."""
    try:
        return compute_sha256_hex(payload_raw)
    except TypeError:
        return compute_sha256_hex(payload_raw.encode("utf-8"))


def _to_plan_response(resource: StoredResource) -> BillingPlanResponse:
    payload = resource.payload or {}
    return BillingPlanResponse(
        resource_id=resource.resource_id,
        tenant_id=resource.tenant_id,
        actor_id=resource.actor_id,
        version=resource.version,
        status=resource.status,
        plan_tier=str(payload.get("plan_tier", "free")),
        monthly_unit_quota=int(payload.get("monthly_unit_quota", 0)),
        stripe_customer_id=str(payload.get("stripe_customer_id", "")),
        audit_checksum=resource.payload_sha256,
        created_at=resource.created_at,
        updated_at=resource.updated_at,
    )


class F20BillingMeteringService:
    """Production service for R42-F20 Stripe usage metering and self-serve billing."""

    def __init__(
        self,
        db_path: str | None = None,
        *,
        rate_limit_max: int = 120,
        cache_ttl_seconds: float = DEFAULT_CACHE_TTL_SECONDS,
    ) -> None:
        self.repo = SQLiteR42FeatureRepository(
            feature_id=FEATURE_ID,
            state_table=STATE_TABLE,
            ledger_table=LEDGER_TABLE,
            event_type=EVENT_TYPE,
            source_uri=SOURCE_URI,
            db_path=db_path,
            rate_limit_max=rate_limit_max,
        )
        self._cache_ttl_seconds = max(0.1, float(cache_ttl_seconds))
        self._cache_lock = threading.RLock()
        # Cache key: (tenant_id, resource_id, metric_name, window_bucket)
        # Value: (expires_at, plan_status, plan_tier, used_units, quota)
        self._entitlement_cache: dict[
            tuple[str, str, str, str],
            tuple[float, str, str, int, int],
        ] = {}
        self._init_usage_events_table()

    def _init_usage_events_table(self) -> None:
        with self.repo._lock:
            conn = self.repo._conn
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS r42_f20_usage_events (
                    tenant_id TEXT NOT NULL,
                    resource_id TEXT NOT NULL,
                    event_key TEXT NOT NULL,
                    metric_name TEXT NOT NULL,
                    window_bucket TEXT NOT NULL,
                    quantity INTEGER NOT NULL,
                    created_at REAL NOT NULL,
                    PRIMARY KEY (tenant_id, resource_id, event_key)
                )
                """
            )
            conn.execute(
                """
                CREATE INDEX IF NOT EXISTS idx_r42_f20_usage_window
                ON r42_f20_usage_events (tenant_id, resource_id, metric_name, window_bucket)
                """
            )
            conn.commit()

    def _invalidate_tenant_cache(
        self,
        tenant_id: str,
        resource_id: str | None = None,
    ) -> None:
        with self._cache_lock:
            keys_to_remove = [
                key
                for key in self._entitlement_cache
                if key[0] == tenant_id and (resource_id is None or key[1] == resource_id)
            ]
            for key in keys_to_remove:
                del self._entitlement_cache[key]

    def _query_window_total(
        self,
        tenant_id: str,
        resource_id: str,
        metric_name: str,
        window_bucket: str,
    ) -> int:
        with self.repo._lock:
            conn = self.repo._conn
            row = conn.execute(
                """
                SELECT COALESCE(SUM(quantity), 0)
                FROM r42_f20_usage_events
                WHERE tenant_id = ?
                  AND resource_id = ?
                  AND metric_name = ?
                  AND window_bucket = ?
                """,
                (tenant_id, resource_id, metric_name, window_bucket),
            ).fetchone()
            return int(row[0]) if row and row[0] is not None else 0

    def create_plan(
        self,
        *,
        tenant_id: str,
        actor_id: str,
        idempotency_key: str,
        request: BillingPlanCreateRequest,
    ) -> tuple[BillingPlanResponse, bool]:
        if request.plan_tier not in VALID_PLAN_TIERS:
            raise R42DomainError(
                400,
                "INVALID_PLAN_TIER",
                f"Unsupported plan_tier '{request.plan_tier}'.",
            )
        resource, created = self.repo.create(
            tenant_id=tenant_id,
            actor_id=actor_id,
            idempotency_key=idempotency_key,
            payload={
                "plan_tier": request.plan_tier,
                "monthly_unit_quota": request.monthly_unit_quota,
                "stripe_customer_id": request.stripe_customer_id,
            },
            status="active",
            units=1,
            cost_micro_usd=100,
        )
        self._invalidate_tenant_cache(tenant_id, resource.resource_id)
        return _to_plan_response(resource), created

    def get_plan(self, tenant_id: str, resource_id: str) -> BillingPlanResponse:
        resource = self.repo.get(tenant_id=tenant_id, resource_id=resource_id)
        return _to_plan_response(resource)

    def list_plans(
        self,
        tenant_id: str,
        limit: int = 50,
        offset: int = 0,
    ) -> list[BillingPlanResponse]:
        resources = self.repo.list_active(tenant_id=tenant_id)
        return [_to_plan_response(item) for item in resources]

    def update_plan(
        self,
        tenant_id: str,
        actor_id: str,
        resource_id: str,
        request: BillingPlanUpdateRequest,
    ) -> BillingPlanResponse:
        payload_updates: dict[str, Any] = {}
        if request.plan_tier is not None:
            if request.plan_tier not in VALID_PLAN_TIERS:
                raise R42DomainError(
                    400,
                    "INVALID_PLAN_TIER",
                    f"Unsupported plan_tier '{request.plan_tier}'.",
                )
            payload_updates["plan_tier"] = request.plan_tier
        if request.monthly_unit_quota is not None:
            payload_updates["monthly_unit_quota"] = request.monthly_unit_quota

        update_kwargs: dict[str, Any] = {
            "tenant_id": tenant_id,
            "actor_id": actor_id,
            "resource_id": resource_id,
            "expected_version": request.expected_version,
            "payload_updates": payload_updates,
        }
        if request.status is not None:
            update_kwargs["status"] = request.status

        resource = self.repo.update(**update_kwargs)
        self._invalidate_tenant_cache(tenant_id, resource_id)
        return _to_plan_response(resource)

    def delete_plan(
        self,
        tenant_id: str,
        actor_id: str,
        resource_id: str,
    ) -> dict[str, Any]:
        result = self.repo.soft_delete(
            tenant_id=tenant_id,
            actor_id=actor_id,
            resource_id=resource_id,
        )
        self._invalidate_tenant_cache(tenant_id, resource_id)
        return result

    def meter_usage(
        self,
        tenant_id: str,
        resource_id: str,
        request: UsageMeterRequest,
        actor_id: str = "system",
    ) -> UsageMeterResponse:
        _ = actor_id
        plan = self.repo.get(tenant_id=tenant_id, resource_id=resource_id)
        if plan.status != "active":
            raise R42DomainError(
                409,
                "BILLING_PLAN_INACTIVE",
                f"Billing plan '{resource_id}' is not active (status={plan.status}).",
            )

        now_ts = time.time()
        with self.repo._lock:
            conn = self.repo._conn
            cursor = conn.execute(
                """
                INSERT OR IGNORE INTO r42_f20_usage_events (
                    tenant_id,
                    resource_id,
                    event_key,
                    metric_name,
                    window_bucket,
                    quantity,
                    created_at
                )
                VALUES (?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    tenant_id,
                    resource_id,
                    request.event_key,
                    request.metric_name,
                    request.window_bucket,
                    request.quantity,
                    now_ts,
                ),
            )
            deduplicated = cursor.rowcount == 0
            if not deduplicated:
                conn.commit()
            row = conn.execute(
                """
                SELECT COALESCE(SUM(quantity), 0)
                FROM r42_f20_usage_events
                WHERE tenant_id = ?
                  AND resource_id = ?
                  AND metric_name = ?
                  AND window_bucket = ?
                """,
                (tenant_id, resource_id, request.metric_name, request.window_bucket),
            ).fetchone()
            window_total = int(row[0]) if row and row[0] is not None else 0

        if not deduplicated:
            self._invalidate_tenant_cache(tenant_id, resource_id)

        quota = int((plan.payload or {}).get("monthly_unit_quota", 0))
        remaining_quota = max(0, quota - window_total)
        return UsageMeterResponse(
            resource_id=resource_id,
            tenant_id=tenant_id,
            event_key=request.event_key,
            metric_name=request.metric_name,
            window_bucket=request.window_bucket,
            deduplicated=deduplicated,
            window_total=window_total,
            remaining_quota=remaining_quota,
        )

    def check_entitlement(
        self,
        tenant_id: str,
        resource_id: str,
        request: EntitlementCheckRequest,
    ) -> EntitlementCheckResponse:
        started_at = time.perf_counter()
        cache_key = (tenant_id, resource_id, request.metric_name, request.window_bucket)
        now_mono = time.monotonic()

        cached_entry: tuple[float, str, str, int, int] | None = None
        with self._cache_lock:
            entry = self._entitlement_cache.get(cache_key)
            if entry is not None and entry[0] > now_mono:
                cached_entry = entry

        if request.simulate_billing_outage:
            # [SES-2] Grace-mode fallback for active tenants during billing outage.
            if cached_entry is not None:
                _, plan_status, plan_tier, used_units, quota = cached_entry
                cache_hit = True
            else:
                plan = self.repo.get(tenant_id=tenant_id, resource_id=resource_id)
                plan_status = plan.status
                plan_tier = str((plan.payload or {}).get("plan_tier", "free"))
                quota = int((plan.payload or {}).get("monthly_unit_quota", 0))
                used_units = 0
                cache_hit = False

            allowed = plan_status == "active"
            latency_ms = round((time.perf_counter() - started_at) * 1000.0, 4)
            return EntitlementCheckResponse(
                resource_id=resource_id,
                tenant_id=tenant_id,
                plan_tier=plan_tier,
                allowed=allowed,
                used_units=used_units,
                quota=quota,
                cache_hit=cache_hit,
                fallback_used=True,
                check_latency_ms=latency_ms,
            )

        if cached_entry is not None:
            _, plan_status, plan_tier, used_units, quota = cached_entry
            cache_hit = True
        else:
            plan = self.repo.get(tenant_id=tenant_id, resource_id=resource_id)
            plan_status = plan.status
            plan_tier = str((plan.payload or {}).get("plan_tier", "free"))
            quota = int((plan.payload or {}).get("monthly_unit_quota", 0))
            used_units = self._query_window_total(
                tenant_id=tenant_id,
                resource_id=resource_id,
                metric_name=request.metric_name,
                window_bucket=request.window_bucket,
            )
            with self._cache_lock:
                self._entitlement_cache[cache_key] = (
                    now_mono + self._cache_ttl_seconds,
                    plan_status,
                    plan_tier,
                    used_units,
                    quota,
                )
            cache_hit = False

        allowed = plan_status == "active" and (used_units + request.requested_units <= quota)
        latency_ms = round((time.perf_counter() - started_at) * 1000.0, 4)
        return EntitlementCheckResponse(
            resource_id=resource_id,
            tenant_id=tenant_id,
            plan_tier=plan_tier,
            allowed=allowed,
            used_units=used_units,
            quota=quota,
            cache_hit=cache_hit,
            fallback_used=False,
            check_latency_ms=latency_ms,
        )

    def verify_stripe_webhook(
        self,
        tenant_id: str,
        resource_id: str,
        request: StripeWebhookRequest,
    ) -> StripeWebhookResponse:
        timestamp, v1_signatures = _parse_stripe_signature(request.stripe_signature)
        if not timestamp or not v1_signatures:
            raise R42DomainError(
                401,
                "INVALID_STRIPE_SIGNATURE",
                "Stripe-Signature header must contain both 't' timestamp and 'v1' signature.",
            )

        secret = (
            os.environ.get(request.webhook_secret_env)
            or os.environ.get("R42_STRIPE_WEBHOOK_SECRET")
            or os.environ.get("R42_AUTH_SECRET")
            or ""
        ).strip()
        if not secret:
            raise R42DomainError(
                503, "STRIPE_WEBHOOK_SECRET_NOT_CONFIGURED", "Stripe webhook secret is not configured."
            )
        signed_payload = f"{timestamp}.{request.payload_raw}".encode()
        expected_signature = hmac.new(
            secret.encode("utf-8"),
            signed_payload,
            hashlib.sha256,
        ).hexdigest()

        verified = any(
            hmac.compare_digest(expected_signature, candidate) for candidate in v1_signatures
        )
        if not verified:
            raise R42DomainError(
                401,
                "INVALID_STRIPE_SIGNATURE",
                "Stripe webhook HMAC-SHA256 signature verification failed.",
            )

        # Ensure the referenced billing plan exists for this tenant.
        self.repo.get(tenant_id=tenant_id, resource_id=resource_id)

        event_type = _extract_stripe_event_type(request.payload_raw)
        payload_sha256 = _hash_payload_sha256(request.payload_raw)
        return StripeWebhookResponse(
            resource_id=resource_id,
            tenant_id=tenant_id,
            verified=True,
            event_type=event_type,
            payload_sha256=payload_sha256,
        )

    def get_ledger_summary(self, tenant_id: str) -> dict[str, Any]:
        return self.repo.ledger_summary(tenant_id=tenant_id)

    def healthz(self, *, tenant_id: str) -> dict[str, Any]:
        return self.repo.healthz(tenant_id=tenant_id)

    def stream_plan_events(self, *, tenant_id: str, resource_id: str) -> Any:
        return self.repo.stream_events(tenant_id=tenant_id, resource_id=resource_id)


_SERVICE_LOCK = threading.Lock()
_SERVICE_INSTANCE: F20BillingMeteringService | None = None


def get_f20_service() -> F20BillingMeteringService:
    """Return the process-wide singleton F20BillingMeteringService instance."""
    global _SERVICE_INSTANCE
    with _SERVICE_LOCK:
        if _SERVICE_INSTANCE is None:
            _SERVICE_INSTANCE = F20BillingMeteringService()
        return _SERVICE_INSTANCE


def reset_f20_service(
    db_path: str | None = None,
    *,
    rate_limit_max: int = 120,
) -> F20BillingMeteringService:
    """Reset and return a fresh F20BillingMeteringService instance."""
    global _SERVICE_INSTANCE
    with _SERVICE_LOCK:
        _SERVICE_INSTANCE = F20BillingMeteringService(
            db_path=db_path,
            rate_limit_max=rate_limit_max,
        )
        return _SERVICE_INSTANCE
