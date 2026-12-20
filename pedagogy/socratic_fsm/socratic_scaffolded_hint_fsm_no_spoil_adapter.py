"""R42-F50 Socratic Scaffolded Hint FSM (No-Spoil) production adapter."""

from __future__ import annotations

from collections.abc import Iterator
import re
import sqlite3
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

FEATURE_ID = "R42-F50"
STATE_TABLE = "rj_deeptutor_socratic_fsms_f50"
LEDGER_TABLE = "rj_deeptutor_socratic_f50_usage_ledger"
EVENT_TYPE = "com.strataiq.r42.socratic_scaffolded_hint_fsm_no_spoil.v1"
SOURCE_URI = "/api/v2/rj_deeptutor/socratic-scaffolded-hint-fsm-no-spoil"

FSM_STAGES: tuple[str, ...] = (
    "DIAGNOSE",
    "CONCEPT_NUDGE",
    "WORKED_ANALOGY",
    "STEP_SCAFFOLD",
)

_HINT_TURNS_DDL = """
CREATE TABLE IF NOT EXISTS r42_f50_hint_turns (
    turn_id TEXT PRIMARY KEY,
    tenant_id TEXT NOT NULL,
    resource_id TEXT NOT NULL,
    session_id TEXT NOT NULL,
    stage TEXT NOT NULL,
    spoiler_blocked INTEGER NOT NULL,
    frustration_escalated INTEGER NOT NULL,
    created_at REAL NOT NULL
)
"""

_REDACTED_MARKER = "[REDACTED_FINAL_ANSWER]"


class SocraticFsmCreateRequest(BaseModel):
    fsm_name: str
    teacher_lock_no_spoil: bool = True
    frustration_threshold: float = Field(default=0.75, ge=0.3, le=0.99)


class SocraticFsmUpdateRequest(BaseModel):
    expected_version: int = Field(ge=1)
    teacher_lock_no_spoil: bool | None = None
    frustration_threshold: float | None = Field(default=None, ge=0.3, le=0.99)
    status: str | None = None


class SocraticFsmResponse(BaseModel):
    resource_id: str
    tenant_id: str
    actor_id: str
    version: int
    status: str
    fsm_name: str
    teacher_lock_no_spoil: bool
    frustration_threshold: float
    config_sha256: str
    created_at: float
    updated_at: float


class NextHintRequest(BaseModel):
    session_id: str
    problem_prompt: str
    final_answer: str
    student_attempt: str
    current_stage_index: int = Field(default=0, ge=0, le=3)
    frustration_score: float = Field(default=0.2, ge=0.0, le=1.0)
    draft_hint: str | None = None


class NextHintResponse(BaseModel):
    turn_id: str
    resource_id: str
    tenant_id: str
    session_id: str
    stage: str
    next_stage_index: int
    hint_text: str
    spoiler_blocked: bool
    frustration_escalated: bool
    fallback_used: bool


def _to_response(resource: StoredResource) -> SocraticFsmResponse:
    payload = resource.payload
    return SocraticFsmResponse(
        resource_id=resource.resource_id,
        tenant_id=resource.tenant_id,
        actor_id=resource.actor_id,
        version=resource.version,
        status=resource.status,
        fsm_name=str(payload["fsm_name"]),
        teacher_lock_no_spoil=bool(payload["teacher_lock_no_spoil"]),
        frustration_threshold=float(payload["frustration_threshold"]),
        config_sha256=resource.payload_sha256,
        created_at=resource.created_at,
        updated_at=resource.updated_at,
    )


def _deterministic_socratic_hint(
    *,
    stage: str,
    problem_prompt: str,
    student_attempt: str,
) -> str:
    attempt_preview = student_attempt.strip()[:80] or "your current response"
    prompt_preview = problem_prompt.strip()[:80] or "this problem"
    if stage == "DIAGNOSE":
        return (
            f"Let's check your reasoning on '{attempt_preview}'. "
            f"Which part of '{prompt_preview}' are you most confident about, "
            "and where did you feel unsure?"
        )
    if stage == "CONCEPT_NUDGE":
        return (
            f"Revisit the core concept behind '{prompt_preview}'. "
            f"How does that rule apply to your step '{attempt_preview}'?"
        )
    if stage == "WORKED_ANALOGY":
        return (
            "Consider a simpler analogous problem with the same structure: "
            "identify the given values, apply the governing relationship step by step, "
            "and check whether the units or constraints match."
        )
    return (
        "Let's break this into small steps: (1) list what is given, "
        "(2) write down the intermediate expression or relation without skipping steps, "
        "and (3) verify your intermediate result before computing the final value."
    )


def _apply_no_spoil_guardrail(
    *,
    hint_text: str,
    final_answer: str,
    teacher_lock_no_spoil: bool,
) -> tuple[str, bool]:
    answer_clean = final_answer.strip()
    if teacher_lock_no_spoil and answer_clean and answer_clean.lower() in hint_text.lower():
        pattern = re.compile(re.escape(answer_clean), flags=re.IGNORECASE)
        return pattern.sub(_REDACTED_MARKER, hint_text), True
    return hint_text, False


class SocraticScaffoldedHintFsmService:
    """Service layer for R42-F50 Socratic Scaffolded Hint FSM (No-Spoil)."""

    def __init__(self, db_path: str | None = None) -> None:
        self.repo = SQLiteR42FeatureRepository(
            feature_id=FEATURE_ID,
            state_table=STATE_TABLE,
            ledger_table=LEDGER_TABLE,
            event_type=EVENT_TYPE,
            source_uri=SOURCE_URI,
            db_path=db_path,
        )
        self._turns_lock = threading.RLock()
        self._ensure_turns_table()

    def _ensure_turns_table(self) -> None:
        with self._turns_lock:
            conn = sqlite3.connect(self.repo.db_path)
            try:
                conn.execute(_HINT_TURNS_DDL)
                conn.commit()
            finally:
                conn.close()

    def _persist_turn(
        self,
        *,
        turn_id: str,
        tenant_id: str,
        resource_id: str,
        session_id: str,
        stage: str,
        spoiler_blocked: bool,
        frustration_escalated: bool,
        created_at: float,
    ) -> None:
        with self._turns_lock:
            conn = sqlite3.connect(self.repo.db_path)
            try:
                conn.execute(_HINT_TURNS_DDL)
                conn.execute(
                    """
                    INSERT INTO r42_f50_hint_turns (
                        turn_id, tenant_id, resource_id, session_id, stage,
                        spoiler_blocked, frustration_escalated, created_at
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        turn_id,
                        tenant_id,
                        resource_id,
                        session_id,
                        stage,
                        int(spoiler_blocked),
                        int(frustration_escalated),
                        created_at,
                    ),
                )
                conn.commit()
            finally:
                conn.close()

    def create(
        self,
        *,
        tenant_id: str,
        actor_id: str,
        idempotency_key: str,
        request: SocraticFsmCreateRequest,
    ) -> tuple[SocraticFsmResponse, bool]:
        fsm_name = request.fsm_name.strip()
        if not fsm_name:
            raise R42DomainError(400, "INVALID_FSM_NAME", "fsm_name must not be empty.")
        payload = {
            "fsm_name": fsm_name,
            "teacher_lock_no_spoil": request.teacher_lock_no_spoil,
            "frustration_threshold": request.frustration_threshold,
            "stages": list(FSM_STAGES),
        }
        stored, created = self.repo.create(
            tenant_id=tenant_id,
            actor_id=actor_id,
            idempotency_key=idempotency_key,
            payload=payload,
        )
        return _to_response(stored), created

    def list_active(self, *, tenant_id: str) -> list[SocraticFsmResponse]:
        return [_to_response(item) for item in self.repo.list_active(tenant_id=tenant_id)]

    def get(self, *, tenant_id: str, resource_id: str) -> SocraticFsmResponse:
        return _to_response(self.repo.get(tenant_id=tenant_id, resource_id=resource_id))

    def update(
        self,
        *,
        tenant_id: str,
        actor_id: str,
        resource_id: str,
        request: SocraticFsmUpdateRequest,
    ) -> SocraticFsmResponse:
        updates: dict[str, Any] = {}
        if request.teacher_lock_no_spoil is not None:
            updates["teacher_lock_no_spoil"] = request.teacher_lock_no_spoil
        if request.frustration_threshold is not None:
            updates["frustration_threshold"] = request.frustration_threshold
        stored = self.repo.update(
            tenant_id=tenant_id,
            actor_id=actor_id,
            resource_id=resource_id,
            expected_version=request.expected_version,
            payload_updates=updates,
            status=request.status,
        )
        return _to_response(stored)

    def soft_delete(
        self,
        *,
        tenant_id: str,
        actor_id: str,
        resource_id: str,
    ) -> dict[str, Any]:
        return self.repo.soft_delete(
            tenant_id=tenant_id,
            actor_id=actor_id,
            resource_id=resource_id,
        )

    def next_hint(
        self,
        *,
        tenant_id: str,
        resource_id: str,
        request: NextHintRequest,
    ) -> NextHintResponse:
        fsm = self.get(tenant_id=tenant_id, resource_id=resource_id)

        if request.frustration_score >= fsm.frustration_threshold:
            stage_idx = min(len(FSM_STAGES) - 1, request.current_stage_index + 1)
            frustration_escalated = True
            fallback_used = True
        else:
            stage_idx = request.current_stage_index
            frustration_escalated = False
            fallback_used = False

        stage = FSM_STAGES[stage_idx]
        raw_hint = (
            request.draft_hint.strip()
            if request.draft_hint and request.draft_hint.strip()
            else _deterministic_socratic_hint(
                stage=stage,
                problem_prompt=request.problem_prompt,
                student_attempt=request.student_attempt,
            )
        )
        hint_text, spoiler_blocked = _apply_no_spoil_guardrail(
            hint_text=raw_hint,
            final_answer=request.final_answer,
            teacher_lock_no_spoil=fsm.teacher_lock_no_spoil,
        )

        turn_id = f"trn_{uuid.uuid4().hex[:12]}"
        self._persist_turn(
            turn_id=turn_id,
            tenant_id=tenant_id,
            resource_id=resource_id,
            session_id=request.session_id,
            stage=stage,
            spoiler_blocked=spoiler_blocked,
            frustration_escalated=frustration_escalated,
            created_at=time.time(),
        )
        return NextHintResponse(
            turn_id=turn_id,
            resource_id=resource_id,
            tenant_id=tenant_id,
            session_id=request.session_id,
            stage=stage,
            next_stage_index=stage_idx,
            hint_text=hint_text,
            spoiler_blocked=spoiler_blocked,
            frustration_escalated=frustration_escalated,
            fallback_used=fallback_used,
        )

    def ledger_summary(self, *, tenant_id: str) -> dict[str, Any]:
        return self.repo.ledger_summary(tenant_id=tenant_id)

    def healthz(self, *, tenant_id: str) -> dict[str, Any]:
        return self.repo.healthz(tenant_id=tenant_id)

    def stream_events(self, *, tenant_id: str, resource_id: str) -> Iterator[str]:
        return self.repo.stream_events(tenant_id=tenant_id, resource_id=resource_id)


_service_lock = threading.RLock()
_service_instance: SocraticScaffoldedHintFsmService | None = None


def get_f50_service(db_path: str | None = None) -> SocraticScaffoldedHintFsmService:
    global _service_instance
    with _service_lock:
        if _service_instance is None or (
            db_path is not None and _service_instance.repo.db_path != db_path
        ):
            _service_instance = SocraticScaffoldedHintFsmService(db_path=db_path)
        return _service_instance


def reset_f50_service() -> None:
    global _service_instance
    with _service_lock:
        _service_instance = None
