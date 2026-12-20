"""R42-F47: Adaptive Query-Complexity Router canonical adapter & service.

Implements:
- Deterministic lexical/structural complexity scorer routing queries across
  r24_hybrid (simple FAQ), hipporag2_ppr (multi-hop), and lazygraphrag_global (corpus synthesis)
- Strict <25ms routing latency SLA and ~65% LLM cost savings estimation
- Persisted routing telemetry in r42_f47_route_decisions
- [SES-2] confidence-gated fallback to r24_hybrid when classifier degrades or confidence < threshold
"""

from __future__ import annotations

from collections.abc import Iterator
import hashlib
import re
import threading
import time
from typing import Any
import uuid

from pydantic import BaseModel, Field

from core.r42_prod_runtime import (
    SQLiteR42FeatureRepository,
    StoredResource,
)

FEATURE_ID = "R42-F47"
STATE_TABLE = "rj_deeptutor_query_routers_f47"
LEDGER_TABLE = "rj_deeptutor_router_f47_usage_ledger"
EVENT_TYPE = "com.strataiq.r42.adaptive_query_complexity_router.v1"
SOURCE_URI = "/api/v2/rj_deeptutor/adaptive-query-complexity-router"

_SLA_BUDGET_MS = 25.0
_GLOBAL_CUES = frozenset(
    {
        "summarize",
        "overview",
        "across",
        "themes",
        "corpus",
        "all",
        "trends",
        "compare",
        "synthesize",
    }
)
_MULTIHOP_CUES = frozenset(
    {
        "relate",
        "connect",
        "causes",
        "impact",
        "depend",
        "chain",
        "between",
        "through",
        "leads",
        "via",
    }
)
_WORD_RE = re.compile(r"[a-z0-9]+")


class QueryRouterCreateRequest(BaseModel):
    router_name: str = Field(min_length=2, max_length=128)
    confidence_threshold: float = Field(default=0.72, ge=0.4, le=0.98)
    default_fallback_tier: str = Field(
        default="r24_hybrid", pattern="^(r24_hybrid|hipporag2_ppr|lazygraphrag_global)$"
    )


class QueryRouterUpdateRequest(BaseModel):
    expected_version: int = Field(ge=1)
    confidence_threshold: float | None = Field(default=None, ge=0.4, le=0.98)
    status: str | None = Field(default=None, pattern="^(active|paused|retired)$")


class QueryRouterResponse(BaseModel):
    resource_id: str
    tenant_id: str
    actor_id: str
    version: int
    status: str
    router_name: str
    confidence_threshold: float
    default_fallback_tier: str
    config_sha256: str
    created_at: float
    updated_at: float


class RouteQueryRequest(BaseModel):
    query: str = Field(min_length=2, max_length=1000)
    simulate_classifier_degraded: bool = False


class RouteQueryResponse(BaseModel):
    decision_id: str
    resource_id: str
    tenant_id: str
    selected_tier: str
    confidence: float
    estimated_cost_savings_pct: float
    route_latency_ms: float
    fallback_used: bool
    sla_met: bool


class AdaptiveQueryComplexityRouterService:
    """Production service for R42-F47."""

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
    def _to_response(res: StoredResource) -> QueryRouterResponse:
        p = res.payload
        return QueryRouterResponse(
            resource_id=res.resource_id,
            tenant_id=res.tenant_id,
            actor_id=res.actor_id,
            version=res.version,
            status=res.status,
            router_name=str(p["router_name"]),
            confidence_threshold=float(p["confidence_threshold"]),
            default_fallback_tier=str(p["default_fallback_tier"]),
            config_sha256=res.payload_sha256,
            created_at=res.created_at,
            updated_at=res.updated_at,
        )

    def create(
        self,
        *,
        tenant_id: str,
        actor_id: str,
        idempotency_key: str,
        request: QueryRouterCreateRequest,
    ) -> tuple[QueryRouterResponse, bool]:
        stored, created = self.repo.create(
            tenant_id=tenant_id,
            actor_id=actor_id,
            idempotency_key=idempotency_key,
            payload=request.model_dump(),
        )
        return self._to_response(stored), created

    def list_active(self, *, tenant_id: str) -> list[QueryRouterResponse]:
        return [self._to_response(r) for r in self.repo.list_active(tenant_id=tenant_id)]

    def get(self, *, tenant_id: str, resource_id: str) -> QueryRouterResponse:
        return self._to_response(self.repo.get(tenant_id=tenant_id, resource_id=resource_id))

    def update(
        self,
        *,
        tenant_id: str,
        actor_id: str,
        resource_id: str,
        request: QueryRouterUpdateRequest,
    ) -> QueryRouterResponse:
        updates: dict[str, Any] = {}
        if request.confidence_threshold is not None:
            updates["confidence_threshold"] = request.confidence_threshold
        stored = self.repo.update(
            tenant_id=tenant_id,
            actor_id=actor_id,
            resource_id=resource_id,
            expected_version=request.expected_version,
            payload_updates=updates,
            status=request.status,
        )
        return self._to_response(stored)

    def soft_delete(self, *, tenant_id: str, actor_id: str, resource_id: str) -> dict[str, Any]:
        return self.repo.soft_delete(
            tenant_id=tenant_id, actor_id=actor_id, resource_id=resource_id
        )

    def route_query(
        self,
        *,
        tenant_id: str,
        resource_id: str,
        request: RouteQueryRequest,
    ) -> RouteQueryResponse:
        stored = self.repo.get(tenant_id=tenant_id, resource_id=resource_id)
        p = stored.payload
        threshold = float(p.get("confidence_threshold", 0.72))
        fallback_tier = str(p.get("default_fallback_tier", "r24_hybrid"))

        t0 = time.perf_counter()
        tokens = _WORD_RE.findall(request.query.lower())
        token_set = set(tokens)
        global_hits = len(token_set & _GLOBAL_CUES)
        hop_hits = len(token_set & _MULTIHOP_CUES)

        fallback_used = False
        if request.simulate_classifier_degraded:
            selected_tier = fallback_tier
            confidence = 0.50
            fallback_used = True
        elif global_hits >= 2 or (global_hits >= 1 and len(tokens) >= 10):
            selected_tier = "lazygraphrag_global"
            confidence = min(0.96, 0.80 + 0.05 * global_hits)
        elif hop_hits >= 1 or len(tokens) >= 12:
            selected_tier = "hipporag2_ppr"
            confidence = min(0.94, 0.78 + 0.05 * hop_hits)
        else:
            selected_tier = "r24_hybrid"
            confidence = 0.88 if len(tokens) <= 7 else 0.68

        if confidence < threshold and not fallback_used:
            selected_tier = fallback_tier
            fallback_used = True

        savings_map = {
            "r24_hybrid": 85.0,
            "hipporag2_ppr": 65.0,
            "lazygraphrag_global": 40.0,
        }
        estimated_savings = savings_map.get(selected_tier, 65.0)
        elapsed_ms = (time.perf_counter() - t0) * 1000.0
        sla_met = elapsed_ms < _SLA_BUDGET_MS
        decision_id = f"rt_{uuid.uuid4().hex[:12]}"
        query_sha = hashlib.sha256(request.query.encode("utf-8")).hexdigest()

        with self.repo._lock:
            conn = self.repo._conn
            conn.execute(
                """
                INSERT INTO r42_f47_route_decisions (
                    decision_id, tenant_id, resource_id, query_sha256,
                    selected_tier, confidence, route_latency_ms, fallback_used, created_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    decision_id,
                    tenant_id,
                    resource_id,
                    query_sha,
                    selected_tier,
                    confidence,
                    elapsed_ms,
                    1 if fallback_used else 0,
                    time.time(),
                ),
            )
            conn.commit()

        return RouteQueryResponse(
            decision_id=decision_id,
            resource_id=resource_id,
            tenant_id=tenant_id,
            selected_tier=selected_tier,
            confidence=round(confidence, 4),
            estimated_cost_savings_pct=estimated_savings,
            route_latency_ms=round(elapsed_ms, 3),
            fallback_used=fallback_used,
            sla_met=sla_met,
        )

    def ledger_summary(self, *, tenant_id: str) -> dict[str, Any]:
        return self.repo.ledger_summary(tenant_id=tenant_id)

    def healthz(self, *, tenant_id: str) -> dict[str, Any]:
        return self.repo.healthz(tenant_id=tenant_id)

    def stream_events(self, *, tenant_id: str, resource_id: str) -> Iterator[str]:
        return self.repo.stream_events(tenant_id=tenant_id, resource_id=resource_id)


_singleton_lock = threading.RLock()
_service_instance: AdaptiveQueryComplexityRouterService | None = None


def get_f47_service(db_path: str | None = None) -> AdaptiveQueryComplexityRouterService:
    global _service_instance
    with _singleton_lock:
        if _service_instance is None or (
            db_path is not None and _service_instance.repo.db_path != db_path
        ):
            _service_instance = AdaptiveQueryComplexityRouterService(db_path=db_path)
        return _service_instance


def reset_f47_service() -> None:
    global _service_instance
    with _singleton_lock:
        _service_instance = None
