"""R42-F65 R32 UBO & Supply-Chain Graph Resolver canonical adapter."""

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

FEATURE_ID = "R42-F65"
STATE_TABLE = "r42_f65_ubo_resolver_state"
LEDGER_TABLE = "r42_f65_usage_ledger"
DOMAIN_TABLE = "r42_f65_ubo_traces"
EVENT_TYPE = "com.strataiq.r42.ubo_resolver.v1"
SOURCE_URI = "/r42/f65/ubo-resolver"
SLA_MS_THRESHOLD = 1000.0
SPARSE_CONFIDENCE_THRESHOLD = 0.6


class UboEdgeInput(BaseModel):
    source: str = Field(min_length=1, max_length=128)
    target: str = Field(min_length=1, max_length=128)
    ownership_pct: float = Field(ge=0.0, le=100.0)
    registry: str = Field(default="corporate", min_length=1, max_length=64)
    filing_confidence: float = Field(default=1.0, ge=0.0, le=1.0)


class UboResolverCreateRequest(BaseModel):
    name: str = Field(min_length=1, max_length=128)
    allowed_intel_roles: list[str] = Field(
        default_factory=lambda: ["intel_analyst", "admin", "owner"]
    )
    damping_factor: float = Field(default=0.85, ge=0.1, le=0.99)


class UboResolverUpdateRequest(BaseModel):
    expected_version: int = Field(ge=1)
    damping_factor: float | None = Field(default=None, ge=0.1, le=0.99)
    status: str | None = None


class UboResolverResponse(BaseModel):
    resource_id: str
    tenant_id: str
    actor_id: str
    version: int
    status: str
    payload_sha256: str
    name: str
    allowed_intel_roles: list[str]
    damping_factor: float
    created_at: float
    updated_at: float


class ResolveUboRequest(BaseModel):
    root_entity: str = Field(min_length=1, max_length=128)
    edges: list[UboEdgeInput] = Field(default_factory=list)
    sanctioned_entities: list[str] = Field(default_factory=list)
    max_hops: int = Field(default=3, ge=1, le=3)


class ResolveUboResponse(BaseModel):
    trace_id: str
    resource_id: str
    tenant_id: str
    actor_id: str
    root_entity: str
    hops_explored: int
    ubo_scores: dict[str, float]
    risk_score: float
    sparse_filing_fallback: bool
    latency_ms: float
    sla_met: bool
    created_at: float


def _to_response(res: StoredResource) -> UboResolverResponse:
    p = res.payload
    return UboResolverResponse(
        resource_id=res.resource_id,
        tenant_id=res.tenant_id,
        actor_id=res.actor_id,
        version=res.version,
        status=res.status,
        payload_sha256=res.payload_sha256,
        name=str(p["name"]),
        allowed_intel_roles=list(p.get("allowed_intel_roles", [])),
        damping_factor=float(p.get("damping_factor", 0.85)),
        created_at=res.created_at,
        updated_at=res.updated_at,
    )


class UboResolverService:
    def __init__(self, db_path: str | None = None) -> None:
        self.repo = SQLiteR42FeatureRepository(
            feature_id=FEATURE_ID,
            state_table=STATE_TABLE,
            ledger_table=LEDGER_TABLE,
            event_type=EVENT_TYPE,
            source_uri=SOURCE_URI,
            db_path=db_path,
        )
        self._ensure_domain_table()

    def _ensure_domain_table(self) -> None:
        with self.repo._lock:
            self.repo._conn.execute(
                f"""
                CREATE TABLE IF NOT EXISTS {DOMAIN_TABLE} (
                    trace_id TEXT PRIMARY KEY,
                    tenant_id TEXT NOT NULL,
                    resource_id TEXT NOT NULL,
                    actor_id TEXT NOT NULL,
                    root_entity TEXT NOT NULL,
                    hops_explored INTEGER NOT NULL,
                    ubo_scores_json TEXT NOT NULL,
                    risk_score REAL NOT NULL,
                    sparse_filing_fallback INTEGER NOT NULL DEFAULT 0,
                    latency_ms REAL NOT NULL,
                    created_at REAL NOT NULL
                )
                """
            )
            self.repo._conn.commit()

    def create(
        self,
        *,
        tenant_id: str,
        actor_id: str,
        idempotency_key: str,
        request: UboResolverCreateRequest,
    ) -> tuple[UboResolverResponse, bool]:
        payload = {
            "name": request.name,
            "allowed_intel_roles": list(request.allowed_intel_roles),
            "damping_factor": request.damping_factor,
        }
        res, created = self.repo.create(
            tenant_id=tenant_id,
            actor_id=actor_id,
            idempotency_key=idempotency_key,
            payload=payload,
            units=1,
            cost_micro_usd=50,
        )
        return _to_response(res), created

    def list_active(self, *, tenant_id: str) -> list[UboResolverResponse]:
        return [_to_response(r) for r in self.repo.list_active(tenant_id=tenant_id)]

    def get(self, *, tenant_id: str, resource_id: str) -> UboResolverResponse:
        return _to_response(self.repo.get(tenant_id=tenant_id, resource_id=resource_id))

    def update(
        self,
        *,
        tenant_id: str,
        actor_id: str,
        resource_id: str,
        request: UboResolverUpdateRequest,
    ) -> UboResolverResponse:
        current = self.repo.get(tenant_id=tenant_id, resource_id=resource_id)
        payload = dict(current.payload)
        if request.damping_factor is not None:
            payload["damping_factor"] = request.damping_factor
        updated = self.repo.update(
            tenant_id=tenant_id,
            actor_id=actor_id,
            resource_id=resource_id,
            expected_version=request.expected_version,
            payload_updates=payload,
            status=request.status,
            units=1,
            cost_micro_usd=25,
        )
        return _to_response(updated)

    def soft_delete(self, *, tenant_id: str, actor_id: str, resource_id: str) -> dict[str, Any]:
        return self.repo.soft_delete(
            tenant_id=tenant_id, actor_id=actor_id, resource_id=resource_id
        )

    def resolve_ubo(
        self,
        *,
        tenant_id: str,
        actor_id: str,
        actor_roles: tuple[str, ...] | list[str],
        resource_id: str,
        request: ResolveUboRequest,
    ) -> ResolveUboResponse:
        started = time.perf_counter()
        res = self.repo.get(tenant_id=tenant_id, resource_id=resource_id)

        allowed_intel_roles = set(res.payload.get("allowed_intel_roles", []))
        if not (set(actor_roles) & allowed_intel_roles):
            raise R42DomainError(
                status_code=403,
                code="INTEL_ACL_DENIED",
                message="Restricted intel role required",
            )

        damping = float(res.payload.get("damping_factor", 0.85))
        root = request.root_entity.strip()
        sparse_filing_fallback = any(
            edge.filing_confidence < SPARSE_CONFIDENCE_THRESHOLD for edge in request.edges
        )

        # Build weighted directed adjacency list: source -> [(target, effective_weight)]
        adj: dict[str, list[tuple[str, float]]] = {}
        for edge in request.edges:
            src = edge.source.strip()
            dst = edge.target.strip()
            weight = (edge.ownership_pct / 100.0) * edge.filing_confidence
            if src and dst and weight > 0.0:
                adj.setdefault(src, []).append((dst, weight))

        # Bounded damped Personalized PageRank / ownership propagation up to max_hops
        scores: dict[str, float] = {root: 1.0}
        current_wave: dict[str, float] = {root: 1.0}
        hops_explored = 0
        for _ in range(request.max_hops):
            next_wave: dict[str, float] = {}
            for node, mass in current_wave.items():
                if mass <= 0.0:
                    continue
                for target, weight in adj.get(node, []):
                    propagated = mass * damping * weight
                    if propagated > 0.0:
                        next_wave[target] = next_wave.get(target, 0.0) + propagated
            if not next_wave:
                break
            hops_explored += 1
            for entity, val in next_wave.items():
                if entity == root:
                    scores[entity] = 1.0
                else:
                    scores[entity] = min(1.0, scores.get(entity, 0.0) + val)
            current_wave = {k: min(1.0, v) for k, v in next_wave.items()}

        ubo_scores = {
            entity: round(min(1.0, max(0.0, score)), 4) for entity, score in scores.items()
        }

        sanctioned_norm = {s.strip().lower() for s in request.sanctioned_entities if s.strip()}
        raw_risk = sum(
            score for entity, score in ubo_scores.items() if entity.lower() in sanctioned_norm
        )
        risk_score = round(min(1.0, max(0.0, raw_risk)), 4)

        latency_ms = round((time.perf_counter() - started) * 1000.0, 3)
        sla_met = latency_ms < SLA_MS_THRESHOLD
        trace_id = f"ubo_{uuid.uuid4().hex[:16]}"
        created_at = time.time()

        with self.repo._lock:
            self.repo._conn.execute(
                f"""
                INSERT INTO {DOMAIN_TABLE} (
                    trace_id, tenant_id, resource_id, actor_id, root_entity,
                    hops_explored, ubo_scores_json, risk_score,
                    sparse_filing_fallback, latency_ms, created_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    trace_id,
                    tenant_id,
                    resource_id,
                    actor_id,
                    root,
                    hops_explored,
                    json.dumps(ubo_scores, sort_keys=True),
                    risk_score,
                    1 if sparse_filing_fallback else 0,
                    latency_ms,
                    created_at,
                ),
            )
            self.repo._conn.commit()

        return ResolveUboResponse(
            trace_id=trace_id,
            resource_id=resource_id,
            tenant_id=tenant_id,
            actor_id=actor_id,
            root_entity=root,
            hops_explored=hops_explored,
            ubo_scores=ubo_scores,
            risk_score=risk_score,
            sparse_filing_fallback=sparse_filing_fallback,
            latency_ms=latency_ms,
            sla_met=sla_met,
            created_at=created_at,
        )

    def ledger_summary(self, *, tenant_id: str) -> dict[str, Any]:
        return self.repo.ledger_summary(tenant_id=tenant_id)

    def healthz(self, *, tenant_id: str) -> dict[str, Any]:
        return self.repo.healthz(tenant_id=tenant_id)

    def stream_events(self, *, tenant_id: str, resource_id: str) -> Iterator[str]:
        return self.repo.stream_events(tenant_id=tenant_id, resource_id=resource_id)


_SERVICE_LOCK = threading.Lock()
_SERVICE: UboResolverService | None = None


def get_f65_service(db_path: str | None = None) -> UboResolverService:
    global _SERVICE
    with _SERVICE_LOCK:
        if _SERVICE is None or (db_path is not None and _SERVICE.repo.db_path != db_path):
            _SERVICE = UboResolverService(db_path=db_path)
        return _SERVICE


def reset_f65_service() -> None:
    global _SERVICE
    with _SERVICE_LOCK:
        _SERVICE = None
