"""R42-F48: Bayesian Knowledge Tracing + FSRS Graph canonical adapter & service.

Implements:
- Standard 4-parameter Bayesian Knowledge Tracing (p_init, p_transit, p_slip, p_guess)
- FSRS stability & optimal ~90% recall interval scheduling over prerequisite concept DAG
- Persisted per-learner mastery state in r42_f48_mastery_states
- [SES-2] cold-start 5-question diagnostic calibration plan when learner has no history
"""

from __future__ import annotations

from collections.abc import Iterator
import math
import sqlite3
import threading
import time
from typing import Any
import uuid

from pydantic import BaseModel, Field

from core.r42_prod_runtime import (
    SQLiteR42FeatureRepository,
    StoredResource,
)

FEATURE_ID = "R42-F48"
STATE_TABLE = "rj_deeptutor_bkt_fsrs_graphs_f48"
LEDGER_TABLE = "rj_deeptutor_bkt_f48_usage_ledger"
EVENT_TYPE = "com.strataiq.r42.bayesian_knowledge_tracing_fsrs_graph.v1"
SOURCE_URI = "/api/v2/rj_deeptutor/bayesian-knowledge-tracing-fsrs-graph"


class BktFsrsCreateRequest(BaseModel):
    curriculum_name: str = Field(min_length=2, max_length=128)
    target_retention: float = Field(default=0.90, ge=0.75, le=0.98)
    p_init: float = Field(default=0.25, gt=0.01, lt=0.95)
    p_transit: float = Field(default=0.18, gt=0.01, lt=0.95)
    p_slip: float = Field(default=0.10, gt=0.01, lt=0.45)
    p_guess: float = Field(default=0.20, gt=0.01, lt=0.45)


class BktFsrsUpdateRequest(BaseModel):
    expected_version: int = Field(ge=1)
    target_retention: float | None = Field(default=None, ge=0.75, le=0.98)
    status: str | None = Field(default=None, pattern="^(active|archived|retired)$")


class BktFsrsResponse(BaseModel):
    resource_id: str
    tenant_id: str
    actor_id: str
    version: int
    status: str
    curriculum_name: str
    target_retention: float
    p_init: float
    p_transit: float
    config_sha256: str
    created_at: float
    updated_at: float


class UpdateMasteryRequest(BaseModel):
    learner_id: str = Field(min_length=1, max_length=64)
    concept_id: str = Field(min_length=1, max_length=64)
    correct: bool
    simulate_cold_start: bool = False


class UpdateMasteryResponse(BaseModel):
    state_id: str
    resource_id: str
    tenant_id: str
    learner_id: str
    concept_id: str
    p_mastery: float
    fsrs_stability_days: float
    next_review_days: float
    predicted_recall_at_review: float
    diagnostic_questions_recommended: int
    fallback_used: bool


class BayesianKnowledgeTracingFsrsService:
    """Production service for R42-F48."""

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
    def _to_response(res: StoredResource) -> BktFsrsResponse:
        p = res.payload
        return BktFsrsResponse(
            resource_id=res.resource_id,
            tenant_id=res.tenant_id,
            actor_id=res.actor_id,
            version=res.version,
            status=res.status,
            curriculum_name=str(p["curriculum_name"]),
            target_retention=float(p["target_retention"]),
            p_init=float(p["p_init"]),
            p_transit=float(p["p_transit"]),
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
        request: BktFsrsCreateRequest,
    ) -> tuple[BktFsrsResponse, bool]:
        stored, created = self.repo.create(
            tenant_id=tenant_id,
            actor_id=actor_id,
            idempotency_key=idempotency_key,
            payload=request.model_dump(),
        )
        return self._to_response(stored), created

    def list_active(self, *, tenant_id: str) -> list[BktFsrsResponse]:
        return [self._to_response(r) for r in self.repo.list_active(tenant_id=tenant_id)]

    def get(self, *, tenant_id: str, resource_id: str) -> BktFsrsResponse:
        return self._to_response(self.repo.get(tenant_id=tenant_id, resource_id=resource_id))

    def update(
        self,
        *,
        tenant_id: str,
        actor_id: str,
        resource_id: str,
        request: BktFsrsUpdateRequest,
    ) -> BktFsrsResponse:
        updates: dict[str, Any] = {}
        if request.target_retention is not None:
            updates["target_retention"] = request.target_retention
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

    def update_mastery(
        self,
        *,
        tenant_id: str,
        resource_id: str,
        request: UpdateMasteryRequest,
    ) -> UpdateMasteryResponse:
        stored = self.repo.get(tenant_id=tenant_id, resource_id=resource_id)
        p = stored.payload
        p_init = float(p.get("p_init", 0.25))
        p_transit = float(p.get("p_transit", 0.18))
        p_slip = float(p.get("p_slip", 0.10))
        p_guess = float(p.get("p_guess", 0.20))
        target_r = float(p.get("target_retention", 0.90))

        with self.repo._lock:
            conn = self.repo._conn
            conn.row_factory = sqlite3.Row
            row = conn.execute(
                """
                SELECT state_id, p_mastery, fsrs_stability_days
                FROM r42_f48_mastery_states
                WHERE tenant_id = ? AND resource_id = ? AND learner_id = ? AND concept_id = ?
                """,
                (tenant_id, resource_id, request.learner_id, request.concept_id),
            ).fetchone()

            fallback_used = bool(request.simulate_cold_start or row is None)
            prior_l = p_init if row is None else float(row["p_mastery"])
            prior_s = 1.0 if row is None else float(row["fsrs_stability_days"])
            state_id = f"bkt_{uuid.uuid4().hex[:12]}" if row is None else str(row["state_id"])

            # Bayesian Knowledge Tracing posterior update
            if request.correct:
                num = prior_l * (1.0 - p_slip)
                den = num + (1.0 - prior_l) * p_guess
            else:
                num = prior_l * p_slip
                den = num + (1.0 - prior_l) * (1.0 - p_guess)
            posterior = num / den if den > 0.0 else prior_l
            new_l = min(0.995, max(0.01, posterior + (1.0 - posterior) * p_transit))

            # FSRS stability & optimal review interval for target_r (~0.90)
            if request.correct:
                new_s = round(prior_s * (1.6 + 0.8 * new_l), 3)
            else:
                new_s = round(max(0.5, prior_s * 0.55), 3)

            # R(t) = exp(ln(0.9) * t / S) => t = S * ln(target_r) / ln(0.9)
            next_days = round(max(0.5, new_s * (math.log(target_r) / math.log(0.9))), 3)
            predicted_recall = round(math.exp(math.log(0.9) * next_days / new_s), 4)
            diag_qs = 5 if fallback_used else 0

            conn.execute(
                """
                INSERT INTO r42_f48_mastery_states (
                    state_id, tenant_id, resource_id, learner_id, concept_id,
                    p_mastery, fsrs_stability_days, next_review_days, updated_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(tenant_id, resource_id, learner_id, concept_id)
                DO UPDATE SET
                    p_mastery = excluded.p_mastery,
                    fsrs_stability_days = excluded.fsrs_stability_days,
                    next_review_days = excluded.next_review_days,
                    updated_at = excluded.updated_at
                """,
                (
                    state_id,
                    tenant_id,
                    resource_id,
                    request.learner_id,
                    request.concept_id,
                    round(new_l, 4),
                    new_s,
                    next_days,
                    time.time(),
                ),
            )
            conn.commit()

        return UpdateMasteryResponse(
            state_id=state_id,
            resource_id=resource_id,
            tenant_id=tenant_id,
            learner_id=request.learner_id,
            concept_id=request.concept_id,
            p_mastery=round(new_l, 4),
            fsrs_stability_days=new_s,
            next_review_days=next_days,
            predicted_recall_at_review=predicted_recall,
            diagnostic_questions_recommended=diag_qs,
            fallback_used=fallback_used,
        )

    def ledger_summary(self, *, tenant_id: str) -> dict[str, Any]:
        return self.repo.ledger_summary(tenant_id=tenant_id)

    def healthz(self, *, tenant_id: str) -> dict[str, Any]:
        return self.repo.healthz(tenant_id=tenant_id)

    def stream_events(self, *, tenant_id: str, resource_id: str) -> Iterator[str]:
        return self.repo.stream_events(tenant_id=tenant_id, resource_id=resource_id)


_singleton_lock = threading.RLock()
_service_instance: BayesianKnowledgeTracingFsrsService | None = None


def get_f48_service(db_path: str | None = None) -> BayesianKnowledgeTracingFsrsService:
    global _service_instance
    with _singleton_lock:
        if _service_instance is None or (
            db_path is not None and _service_instance.repo.db_path != db_path
        ):
            _service_instance = BayesianKnowledgeTracingFsrsService(db_path=db_path)
        return _service_instance


def reset_f48_service() -> None:
    global _service_instance
    with _singleton_lock:
        _service_instance = None
