"""Layer 2 canonical adapter for R42-F71 (Automated Knowledge-Decay & Contradiction)."""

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

FEATURE_ID = "R42-F71"
STATE_TABLE = "r42_f71_knowledge_decay_state"
LEDGER_TABLE = "r42_f71_usage_ledger"
DOMAIN_TABLE = "r42_f71_decay_audits"
SOURCE_URI = "/r42/f71/knowledge-decay"
DEPRECATION_ROLES = frozenset({"admin", "reviewer"})


class KnowledgeDecayCreateRequest(BaseModel):
    name: str = Field(min_length=1, max_length=120)
    max_age_days: int = Field(default=90, ge=1, le=3650)
    require_newer_source_cite: bool = True


class KnowledgeDecayUpdateRequest(BaseModel):
    expected_version: int = Field(ge=1)
    max_age_days: int | None = Field(default=None, ge=1, le=3650)
    require_newer_source_cite: bool | None = None
    status: str | None = None


class KnowledgeDecayResponse(BaseModel):
    resource_id: str
    tenant_id: str
    actor_id: str
    version: int
    status: str
    payload: dict[str, Any]
    payload_sha256: str
    created_at: float
    updated_at: float


class GraphEdgeInput(BaseModel):
    edge_id: str = Field(min_length=1, max_length=80)
    subject: str = Field(min_length=1, max_length=120)
    predicate: str = Field(min_length=1, max_length=120)
    object_value: str = Field(min_length=1, max_length=240)
    source_cite: str = Field(min_length=1, max_length=200)
    age_days: float = Field(ge=0.0, le=36500.0)


class AuditFreshnessRequest(BaseModel):
    edges: list[GraphEdgeInput] = Field(min_length=1, max_length=500)


class AuditFreshnessResponse(BaseModel):
    audit_id: str
    resource_id: str
    stale_edge_ids: list[str]
    contradictions: list[dict[str, Any]]
    stale_ratio_pct: float
    human_review_required: bool
    latency_ms: float


class DeprecateEdgeRequest(BaseModel):
    edge_id: str = Field(min_length=1, max_length=80)
    edge_timestamp: float = Field(gt=0.0)
    newer_source_cite: str | None = None
    newer_source_timestamp: float | None = None
    reason: str = Field(min_length=1, max_length=300)


class DeprecateEdgeResponse(BaseModel):
    audit_id: str
    resource_id: str
    edge_id: str
    deprecated: bool
    approved_by: str
    newer_source_cite: str | None
    latency_ms: float


def _to_response(res: StoredResource) -> KnowledgeDecayResponse:
    return KnowledgeDecayResponse(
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


class KnowledgeDecayService:
    def __init__(self, db_path: str | None = None) -> None:
        self.repo = SQLiteR42FeatureRepository(
            feature_id=FEATURE_ID,
            state_table=STATE_TABLE,
            ledger_table=LEDGER_TABLE,
            event_type="com.strataiq.r42.knowledge_decay.v1",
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
                    stale_edges_json TEXT NOT NULL,
                    contradictions_json TEXT NOT NULL,
                    deprecated_edge_id TEXT,
                    newer_source_cite TEXT,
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
        request: KnowledgeDecayCreateRequest,
    ) -> tuple[KnowledgeDecayResponse, bool]:
        res, created = self.repo.create(
            tenant_id=tenant_id,
            actor_id=actor_id,
            idempotency_key=idempotency_key,
            payload=request.model_dump(),
            units=1,
            cost_micro_usd=25,
        )
        return _to_response(res), created

    def list_active(self, *, tenant_id: str) -> list[KnowledgeDecayResponse]:
        return [_to_response(r) for r in self.repo.list_active(tenant_id=tenant_id)]

    def get(self, *, tenant_id: str, resource_id: str) -> KnowledgeDecayResponse:
        return _to_response(self.repo.get(tenant_id=tenant_id, resource_id=resource_id))

    def update(
        self,
        *,
        tenant_id: str,
        actor_id: str,
        resource_id: str,
        request: KnowledgeDecayUpdateRequest,
    ) -> KnowledgeDecayResponse:
        current = self.repo.get(tenant_id=tenant_id, resource_id=resource_id)
        payload = dict(current.payload)
        if request.max_age_days is not None:
            payload["max_age_days"] = request.max_age_days
        if request.require_newer_source_cite is not None:
            payload["require_newer_source_cite"] = request.require_newer_source_cite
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

    def audit_freshness(
        self,
        *,
        tenant_id: str,
        actor_id: str,
        resource_id: str,
        request: AuditFreshnessRequest,
    ) -> AuditFreshnessResponse:
        t0 = time.perf_counter()
        res = self.repo.get(tenant_id=tenant_id, resource_id=resource_id)
        max_age = float(res.payload.get("max_age_days", 90))

        stale_ids: list[str] = []
        by_sp: dict[tuple[str, str], list[GraphEdgeInput]] = {}
        for edge in request.edges:
            if edge.age_days > max_age:
                stale_ids.append(edge.edge_id)
            by_sp.setdefault(
                (edge.subject.strip().lower(), edge.predicate.strip().lower()), []
            ).append(edge)

        contradictions: list[dict[str, Any]] = []
        for (subj, pred), group in sorted(by_sp.items()):
            distinct_vals = sorted({e.object_value.strip() for e in group})
            if len(distinct_vals) > 1:
                contradictions.append(
                    {
                        "subject": subj,
                        "predicate": pred,
                        "conflicting_values": distinct_vals,
                        "edge_ids": [e.edge_id for e in group],
                    }
                )

        stale_ratio = round((len(stale_ids) / len(request.edges)) * 100.0, 2)
        latency_ms = round((time.perf_counter() - t0) * 1000.0, 3)
        audit_id = f"dec_{uuid.uuid4().hex[:12]}"

        with self.repo._lock:
            self.repo._conn.execute(
                f"""
                INSERT INTO {DOMAIN_TABLE} (
                    audit_id, tenant_id, resource_id, actor_id, stale_edges_json,
                    contradictions_json, deprecated_edge_id, newer_source_cite,
                    latency_ms, created_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    audit_id,
                    tenant_id,
                    resource_id,
                    actor_id,
                    json.dumps(stale_ids),
                    json.dumps(contradictions, sort_keys=True),
                    None,
                    None,
                    latency_ms,
                    time.time(),
                ),
            )
            self.repo._conn.commit()

        return AuditFreshnessResponse(
            audit_id=audit_id,
            resource_id=resource_id,
            stale_edge_ids=stale_ids,
            contradictions=contradictions,
            stale_ratio_pct=stale_ratio,
            human_review_required=bool(stale_ids or contradictions),
            latency_ms=latency_ms,
        )

    def deprecate_edge(
        self,
        *,
        tenant_id: str,
        actor_id: str,
        actor_roles: set[str],
        resource_id: str,
        request: DeprecateEdgeRequest,
    ) -> DeprecateEdgeResponse:
        t0 = time.perf_counter()
        res = self.repo.get(tenant_id=tenant_id, resource_id=resource_id)
        if not ({r.lower() for r in actor_roles} & DEPRECATION_ROLES):
            raise R42DomainError(
                status_code=403,
                code="DEPRECATION_APPROVAL_REQUIRED",
                message="Human-in-loop deprecation requires admin or reviewer role",
            )
        require_cite = bool(res.payload.get("require_newer_source_cite", True))
        if require_cite:
            if (
                not request.newer_source_cite
                or not request.newer_source_cite.strip()
                or request.newer_source_timestamp is None
                or request.newer_source_timestamp <= request.edge_timestamp
            ):
                raise R42DomainError(
                    status_code=400,
                    code="NEWER_SOURCE_CITE_REQUIRED",
                    message=(
                        "Deprecating a policy edge requires a newer_source_cite "
                        "with newer_source_timestamp > edge_timestamp"
                    ),
                )

        latency_ms = round((time.perf_counter() - t0) * 1000.0, 3)
        audit_id = f"dep_{uuid.uuid4().hex[:12]}"
        with self.repo._lock:
            self.repo._conn.execute(
                f"""
                INSERT INTO {DOMAIN_TABLE} (
                    audit_id, tenant_id, resource_id, actor_id, stale_edges_json,
                    contradictions_json, deprecated_edge_id, newer_source_cite,
                    latency_ms, created_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    audit_id,
                    tenant_id,
                    resource_id,
                    actor_id,
                    json.dumps([request.edge_id]),
                    "[]",
                    request.edge_id,
                    request.newer_source_cite,
                    latency_ms,
                    time.time(),
                ),
            )
            self.repo._conn.commit()

        return DeprecateEdgeResponse(
            audit_id=audit_id,
            resource_id=resource_id,
            edge_id=request.edge_id,
            deprecated=True,
            approved_by=actor_id,
            newer_source_cite=request.newer_source_cite,
            latency_ms=latency_ms,
        )

    def stream_events(self, *, tenant_id: str, resource_id: str) -> Iterator[str]:
        yield from self.repo.stream_events(tenant_id=tenant_id, resource_id=resource_id)


_SERVICE_LOCK = threading.Lock()
_SERVICE_INSTANCE: KnowledgeDecayService | None = None


def get_f71_service() -> KnowledgeDecayService:
    global _SERVICE_INSTANCE
    with _SERVICE_LOCK:
        if _SERVICE_INSTANCE is None:
            _SERVICE_INSTANCE = KnowledgeDecayService()
        return _SERVICE_INSTANCE


def reset_f71_service(db_path: str | None = None) -> KnowledgeDecayService:
    global _SERVICE_INSTANCE
    with _SERVICE_LOCK:
        _SERVICE_INSTANCE = KnowledgeDecayService(db_path=db_path)
        return _SERVICE_INSTANCE
