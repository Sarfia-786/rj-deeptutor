"""R42-F49: Prerequisite-Gap Root-Cause Backtracer canonical adapter & service.

Implements:
- Directed prerequisite DAG validation using Kahn's algorithm on creation
- Backward BFS prerequisite-gap root-cause tracing bounded by max_probes
- 2-strike noisy-quiz confirmation rule with explicit fallback indicator
- Persisted gap trace audit rows in r42_f49_gap_traces
"""

from __future__ import annotations

from collections import deque
from collections.abc import Iterator
import threading
import time
from typing import Any
import uuid

from pydantic import BaseModel, Field, field_validator

from core.r42_prod_runtime import (
    R42DomainError,
    SQLiteR42FeatureRepository,
    StoredResource,
)

FEATURE_ID = "R42-F49"
STATE_TABLE = "rj_deeptutor_gap_backtracers_f49"
LEDGER_TABLE = "rj_deeptutor_gap_f49_usage_ledger"
EVENT_TYPE = "com.strataiq.r42.prerequisite_gap_root_cause_backtracer.v1"
SOURCE_URI = "/api/v2/rj_deeptutor/prerequisite-gap-root-cause-backtracer"

GAP_SCORE_THRESHOLD = 0.65
SLA_MAX_PROBES = 3


class PrereqEdge(BaseModel):
    prerequisite: str = Field(min_length=1, max_length=128)
    concept: str = Field(min_length=1, max_length=128)


class GapBacktracerCreateRequest(BaseModel):
    graph_name: str = Field(min_length=1, max_length=128)
    max_probes: int = Field(default=3, ge=1, le=5)
    confirmation_strikes: int = Field(default=2, ge=1, le=3)
    edges: list[PrereqEdge] = Field(min_length=1)


class GapBacktracerUpdateRequest(BaseModel):
    expected_version: int = Field(ge=1)
    max_probes: int | None = Field(default=None, ge=1, le=5)
    confirmation_strikes: int | None = Field(default=None, ge=1, le=3)
    status: str | None = None


class GapBacktracerResponse(BaseModel):
    resource_id: str
    tenant_id: str
    actor_id: str
    version: int
    status: str
    graph_name: str
    max_probes: int
    confirmation_strikes: int
    edge_count: int
    config_sha256: str
    created_at: float
    updated_at: float


class BacktraceRequest(BaseModel):
    learner_id: str = Field(min_length=1, max_length=128)
    failed_concept: str = Field(min_length=1, max_length=128)
    concept_scores: dict[str, float]
    failure_strikes: dict[str, int] = Field(default_factory=dict)
    simulate_noisy_quiz: bool = False

    @field_validator("concept_scores")
    @classmethod
    def _validate_scores(cls, values: dict[str, float]) -> dict[str, float]:
        for concept, score in values.items():
            if not (0.0 <= score <= 1.0):
                raise ValueError(f"Score for concept '{concept}' must be between 0.0 and 1.0.")
        return values


class BacktraceResponse(BaseModel):
    trace_id: str
    resource_id: str
    tenant_id: str
    learner_id: str
    failed_concept: str
    root_gap_concept: str
    backtrace_path: list[str]
    probes_used: int
    confirmed: bool
    sla_met: bool
    fallback_used: bool


def _validate_acyclic(edges: list[PrereqEdge]) -> None:
    """Validate prerequisite edges form a DAG using Kahn's algorithm."""
    nodes: set[str] = set()
    adj: dict[str, list[str]] = {}
    indegree: dict[str, int] = {}

    for edge in edges:
        src = edge.prerequisite
        dst = edge.concept
        nodes.add(src)
        nodes.add(dst)
        if src == dst:
            raise R42DomainError(
                422,
                "PREREQ_CYCLE_DETECTED",
                "Prerequisite graph contains a cycle.",
            )
        adj.setdefault(src, []).append(dst)
        adj.setdefault(dst, [])
        indegree.setdefault(src, 0)
        indegree[dst] = indegree.get(dst, 0) + 1

    queue = deque(sorted(node for node in nodes if indegree.get(node, 0) == 0))
    visited_count = 0
    while queue:
        current = queue.popleft()
        visited_count += 1
        for nxt in adj.get(current, []):
            indegree[nxt] -= 1
            if indegree[nxt] == 0:
                queue.append(nxt)

    if visited_count != len(nodes):
        raise R42DomainError(
            422,
            "PREREQ_CYCLE_DETECTED",
            "Prerequisite graph contains a cycle.",
        )


class PrerequisiteGapBacktracerService:
    """Production service for R42-F49."""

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
    def _to_response(res: StoredResource) -> GapBacktracerResponse:
        p = res.payload
        edges = p.get("edges", [])
        return GapBacktracerResponse(
            resource_id=res.resource_id,
            tenant_id=res.tenant_id,
            actor_id=res.actor_id,
            version=res.version,
            status=res.status,
            graph_name=str(p["graph_name"]),
            max_probes=int(p["max_probes"]),
            confirmation_strikes=int(p["confirmation_strikes"]),
            edge_count=len(edges),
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
        request: GapBacktracerCreateRequest,
    ) -> tuple[GapBacktracerResponse, bool]:
        _validate_acyclic(request.edges)
        stored, created = self.repo.create(
            tenant_id=tenant_id,
            actor_id=actor_id,
            idempotency_key=idempotency_key,
            payload=request.model_dump(),
        )
        return self._to_response(stored), created

    def list_active(self, *, tenant_id: str) -> list[GapBacktracerResponse]:
        return [self._to_response(r) for r in self.repo.list_active(tenant_id=tenant_id)]

    def get(self, *, tenant_id: str, resource_id: str) -> GapBacktracerResponse:
        return self._to_response(self.repo.get(tenant_id=tenant_id, resource_id=resource_id))

    def update(
        self,
        *,
        tenant_id: str,
        actor_id: str,
        resource_id: str,
        request: GapBacktracerUpdateRequest,
    ) -> GapBacktracerResponse:
        updates: dict[str, Any] = {}
        if request.max_probes is not None:
            updates["max_probes"] = request.max_probes
        if request.confirmation_strikes is not None:
            updates["confirmation_strikes"] = request.confirmation_strikes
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

    def backtrace(
        self,
        *,
        tenant_id: str,
        resource_id: str,
        request: BacktraceRequest,
    ) -> BacktraceResponse:
        stored = self.repo.get(tenant_id=tenant_id, resource_id=resource_id)
        payload = stored.payload
        max_probes = int(payload.get("max_probes", 3))
        confirmation_strikes = int(payload.get("confirmation_strikes", 2))
        edges = payload.get("edges", [])

        # Build reverse adjacency map: concept -> ordered prerequisites
        prereqs_by_concept: dict[str, list[str]] = {}
        for edge in edges:
            concept = str(edge["concept"])
            prerequisite = str(edge["prerequisite"])
            prereqs_by_concept.setdefault(concept, []).append(prerequisite)

        visited: set[str] = {request.failed_concept}
        queue: deque[tuple[str, int, list[str]]] = deque(
            [(request.failed_concept, 0, [request.failed_concept])]
        )
        probes_used = 0
        root_gap = request.failed_concept
        best_depth = -1
        best_path: list[str] = [request.failed_concept]

        while queue and probes_used < max_probes:
            current, depth, path = queue.popleft()
            for prereq in prereqs_by_concept.get(current, []):
                if prereq in visited:
                    continue
                if probes_used >= max_probes:
                    break
                visited.add(prereq)
                probes_used += 1
                next_depth = depth + 1
                next_path = [*path, prereq]
                score = request.concept_scores.get(prereq, 1.0)
                if score < GAP_SCORE_THRESHOLD and next_depth > best_depth:
                    root_gap = prereq
                    best_depth = next_depth
                    best_path = next_path
                queue.append((prereq, next_depth, next_path))

        strikes = request.failure_strikes.get(root_gap, 1)
        fallback_used = bool(request.simulate_noisy_quiz)
        confirmed = strikes >= confirmation_strikes
        sla_met = probes_used <= SLA_MAX_PROBES
        trace_id = f"gap_{uuid.uuid4().hex[:12]}"

        with self.repo._lock:
            conn = self.repo._conn
            conn.execute(
                """
                INSERT INTO r42_f49_gap_traces (
                    trace_id, tenant_id, resource_id, learner_id,
                    failed_concept, root_gap_concept, probes_used,
                    confirmed, created_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    trace_id,
                    tenant_id,
                    resource_id,
                    request.learner_id,
                    request.failed_concept,
                    root_gap,
                    probes_used,
                    int(confirmed),
                    time.time(),
                ),
            )
            conn.commit()

        return BacktraceResponse(
            trace_id=trace_id,
            resource_id=resource_id,
            tenant_id=tenant_id,
            learner_id=request.learner_id,
            failed_concept=request.failed_concept,
            root_gap_concept=root_gap,
            backtrace_path=best_path,
            probes_used=probes_used,
            confirmed=confirmed,
            sla_met=sla_met,
            fallback_used=fallback_used,
        )

    def ledger_summary(self, *, tenant_id: str) -> dict[str, Any]:
        return self.repo.ledger_summary(tenant_id=tenant_id)

    def healthz(self, *, tenant_id: str) -> dict[str, Any]:
        return self.repo.healthz(tenant_id=tenant_id)

    def stream_events(self, *, tenant_id: str, resource_id: str) -> Iterator[str]:
        return self.repo.stream_events(tenant_id=tenant_id, resource_id=resource_id)


_singleton_lock = threading.RLock()
_service_instance: PrerequisiteGapBacktracerService | None = None


def get_f49_service(
    db_path: str | None = None,
) -> PrerequisiteGapBacktracerService:
    global _service_instance
    with _singleton_lock:
        if _service_instance is None or (
            db_path is not None and _service_instance.repo.db_path != db_path
        ):
            _service_instance = PrerequisiteGapBacktracerService(db_path=db_path)
        return _service_instance


def reset_f49_service() -> None:
    global _service_instance
    with _singleton_lock:
        _service_instance = None
