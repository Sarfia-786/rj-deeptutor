"""SQLite durable queue & per-target circuit-breaker adapter for R42-F07."""

from __future__ import annotations

import time
from typing import Any

from core.r42_prod_runtime import (
    PerTenantCircuitBreaker,
    SQLiteR42FeatureRepository,
)

FEATURE_ID = "R42-F07"
STATE_TABLE = "rj_deeptutor_core_f07_state_f07"
LEDGER_TABLE = "rj_deeptutor_core_f07_usage_ledger"
EVENT_TYPE = "com.strataiq.r42.r10_r02_socratic_voice_tutoring_loop.v1"
SOURCE_URI = "/api/v2/rj_deeptutor/r10-r02-socratic-voice-tutoring-loop"


class SocraticVoiceDispatchAdapter:
    """Persists idempotent dispatch records and isolates circuit breakers per downstream target."""

    def __init__(self, repo: SQLiteR42FeatureRepository | None = None) -> None:
        self.repo = repo or SQLiteR42FeatureRepository(
            feature_id=FEATURE_ID,
            state_table=STATE_TABLE,
            ledger_table=LEDGER_TABLE,
            event_type=EVENT_TYPE,
            source_uri=SOURCE_URI,
        )
        self.target_breaker = PerTenantCircuitBreaker(failure_threshold=5, window_seconds=30.0)

    def target_key(self, tenant_id: str, target_pool: str) -> str:
        return f"{tenant_id}::{target_pool}"

    def lookup_dispatch(
        self, *, tenant_id: str, resource_id: str, dispatch_key: str
    ) -> dict[str, Any] | None:
        with self.repo._lock:
            row = self.repo._conn.execute(
                """
                SELECT * FROM r42_f07_dispatch_deliveries
                WHERE tenant_id = ? AND resource_id = ? AND dispatch_key = ?
                """,
                (tenant_id, resource_id, dispatch_key),
            ).fetchone()
        return dict(row) if row is not None else None

    def record_dispatch(
        self,
        *,
        tenant_id: str,
        resource_id: str,
        dispatch_key: str,
        target_pool: str,
        delivery_status: str,
        fallback_used: bool,
        socratic_prompt: str,
        signature_hmac: str,
    ) -> None:
        with self.repo._lock:
            self.repo._conn.execute(
                """
                INSERT INTO r42_f07_dispatch_deliveries (
                    tenant_id, resource_id, dispatch_key, target_pool, attempt_count,
                    delivery_status, fallback_used, socratic_prompt, signature_hmac, created_at
                ) VALUES (?, ?, ?, ?, 1, ?, ?, ?, ?, ?)
                """,
                (
                    tenant_id,
                    resource_id,
                    dispatch_key,
                    target_pool,
                    delivery_status,
                    1 if fallback_used else 0,
                    socratic_prompt,
                    signature_hmac,
                    time.time(),
                ),
            )
            self.repo._conn.commit()
