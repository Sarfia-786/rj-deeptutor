"""Layer 2 canonical adapter for R42-F72 (Voice-Driven Socratic STEM Tutor Mode)."""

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
    R42DomainError,
    SQLiteR42FeatureRepository,
    StoredResource,
)

FEATURE_ID = "R42-F72"
STATE_TABLE = "r42_f72_voice_tutor_state"
LEDGER_TABLE = "r42_f72_usage_ledger"
DOMAIN_TABLE = "r42_f72_voice_turns"
SOURCE_URI = "/r42/f72/voice-tutor"
VOICE_SLA_MS = 400.0
AUDIT_ROLES = frozenset({"parent", "teacher", "admin"})

_FRAC_RE = re.compile(r"\\frac\{([^{}]+)\}\{([^{}]+)\}")
_SQRT_RE = re.compile(r"\\sqrt\{([^{}]+)\}")
_POW_RE = re.compile(r"([A-Za-z0-9]+)\^(?:\{([A-Za-z0-9+-]+)\}|([A-Za-z0-9+-]+))")


def latex_to_ssml(text: str, *, locale: str = "en-US") -> str:
    """Convert inline LaTeX math expressions into speech-ready SSML."""
    spoken = _SQRT_RE.sub(r"the square root of \1", text)
    spoken = _POW_RE.sub(
        lambda m: f"{m.group(1)} to the power of {m.group(2) or m.group(3)}", spoken
    )
    spoken = _FRAC_RE.sub(r"\1 over \2", spoken)
    replacements = (
        ("\\sum", "the sum of"),
        ("\\int", "the integral of"),
        ("\\pi", "pi"),
        ("<=", "less than or equal to"),
        (">=", "greater than or equal to"),
        ("$", ""),
    )
    for src, dst in replacements:
        spoken = spoken.replace(src, dst)
    spoken = re.sub(r"\s+", " ", spoken).strip()
    safe_locale = re.sub(r"[^A-Za-z0-9_-]", "", locale) or "en-US"
    return f'<speak xml:lang="{safe_locale}"><prosody rate="medium">{spoken}</prosody></speak>'


class VoiceTutorCreateRequest(BaseModel):
    name: str = Field(min_length=1, max_length=120)
    default_locale: str = Field(default="en-US", min_length=2, max_length=24)
    no_spoil_enabled: bool = True
    audit_log_enabled: bool = True


class VoiceTutorUpdateRequest(BaseModel):
    expected_version: int = Field(ge=1)
    default_locale: str | None = Field(default=None, min_length=2, max_length=24)
    no_spoil_enabled: bool | None = None
    audit_log_enabled: bool | None = None
    status: str | None = None


class VoiceTutorResponse(BaseModel):
    resource_id: str
    tenant_id: str
    actor_id: str
    version: int
    status: str
    payload: dict[str, Any]
    payload_sha256: str
    created_at: float
    updated_at: float


class VoiceTurnRequest(BaseModel):
    student_transcript: str = Field(min_length=1, max_length=2000)
    latex_expression: str | None = None
    locale: str = Field(default="en-US", min_length=2, max_length=24)
    hint_level: int = Field(default=1, ge=1, le=3)
    target_answer: str | None = None


class VoiceTurnResponse(BaseModel):
    turn_id: str
    resource_id: str
    locale: str
    hint_level: int
    socratic_prompt: str
    ssml_response: str
    spoiled_answer: bool
    latency_ms: float
    sla_met: bool


def _to_response(res: StoredResource) -> VoiceTutorResponse:
    return VoiceTutorResponse(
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


class VoiceTutorService:
    def __init__(self, db_path: str | None = None) -> None:
        self.repo = SQLiteR42FeatureRepository(
            feature_id=FEATURE_ID,
            state_table=STATE_TABLE,
            ledger_table=LEDGER_TABLE,
            event_type="com.strataiq.r42.voice_tutor.v1",
            source_uri=SOURCE_URI,
            db_path=db_path,
        )
        self._ensure_domain_table()

    def _ensure_domain_table(self) -> None:
        with self.repo._lock:
            self.repo._conn.execute(
                f"""
                CREATE TABLE IF NOT EXISTS {DOMAIN_TABLE} (
                    turn_id TEXT PRIMARY KEY,
                    tenant_id TEXT NOT NULL,
                    resource_id TEXT NOT NULL,
                    actor_id TEXT NOT NULL,
                    locale TEXT NOT NULL,
                    hint_level INTEGER NOT NULL,
                    transcript_sha256 TEXT NOT NULL,
                    ssml_response TEXT NOT NULL,
                    spoiled_answer INTEGER NOT NULL DEFAULT 0,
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
        request: VoiceTutorCreateRequest,
    ) -> tuple[VoiceTutorResponse, bool]:
        res, created = self.repo.create(
            tenant_id=tenant_id,
            actor_id=actor_id,
            idempotency_key=idempotency_key,
            payload=request.model_dump(),
            units=1,
            cost_micro_usd=25,
        )
        return _to_response(res), created

    def list_active(self, *, tenant_id: str) -> list[VoiceTutorResponse]:
        return [_to_response(r) for r in self.repo.list_active(tenant_id=tenant_id)]

    def get(self, *, tenant_id: str, resource_id: str) -> VoiceTutorResponse:
        return _to_response(self.repo.get(tenant_id=tenant_id, resource_id=resource_id))

    def update(
        self,
        *,
        tenant_id: str,
        actor_id: str,
        resource_id: str,
        request: VoiceTutorUpdateRequest,
    ) -> VoiceTutorResponse:
        current = self.repo.get(tenant_id=tenant_id, resource_id=resource_id)
        payload = dict(current.payload)
        if request.default_locale is not None:
            payload["default_locale"] = request.default_locale
        if request.no_spoil_enabled is not None:
            payload["no_spoil_enabled"] = request.no_spoil_enabled
        if request.audit_log_enabled is not None:
            payload["audit_log_enabled"] = request.audit_log_enabled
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

    def voice_turn(
        self,
        *,
        tenant_id: str,
        actor_id: str,
        resource_id: str,
        request: VoiceTurnRequest,
    ) -> VoiceTurnResponse:
        t0 = time.perf_counter()
        res = self.repo.get(tenant_id=tenant_id, resource_id=resource_id)
        no_spoil = bool(res.payload.get("no_spoil_enabled", True))
        locale = request.locale or str(res.payload.get("default_locale", "en-US"))

        math_part = request.latex_expression or request.student_transcript
        spoiled = False
        if request.hint_level == 1:
            prompt = f"Let's break down {math_part}. Which operation should you apply first?"
        elif request.hint_level == 2:
            prompt = (
                f"Good progress on {math_part}. Try isolating the main term and checking its units."
            )
        elif not no_spoil and request.target_answer:
            prompt = f"The verified result for {math_part} is {request.target_answer}."
            spoiled = True
        else:
            prompt = (
                f"Final Socratic check for {math_part}: substitute your candidate value back in "
                "to verify both sides match."
            )

        ssml = latex_to_ssml(prompt, locale=locale)
        transcript_hash = hashlib.sha256(request.student_transcript.encode("utf-8")).hexdigest()
        latency_ms = round((time.perf_counter() - t0) * 1000.0, 3)
        turn_id = f"vt_{uuid.uuid4().hex[:12]}"

        with self.repo._lock:
            self.repo._conn.execute(
                f"""
                INSERT INTO {DOMAIN_TABLE} (
                    turn_id, tenant_id, resource_id, actor_id, locale, hint_level,
                    transcript_sha256, ssml_response, spoiled_answer, latency_ms, created_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    turn_id,
                    tenant_id,
                    resource_id,
                    actor_id,
                    locale,
                    request.hint_level,
                    transcript_hash,
                    ssml,
                    int(spoiled),
                    latency_ms,
                    time.time(),
                ),
            )
            self.repo._conn.commit()

        return VoiceTurnResponse(
            turn_id=turn_id,
            resource_id=resource_id,
            locale=locale,
            hint_level=request.hint_level,
            socratic_prompt=prompt,
            ssml_response=ssml,
            spoiled_answer=spoiled,
            latency_ms=latency_ms,
            sla_met=latency_ms < VOICE_SLA_MS,
        )

    def get_audit_log(
        self,
        *,
        tenant_id: str,
        actor_roles: set[str],
        resource_id: str,
    ) -> list[dict[str, Any]]:
        self.repo.get(tenant_id=tenant_id, resource_id=resource_id)
        if not ({r.lower() for r in actor_roles} & AUDIT_ROLES):
            raise R42DomainError(
                status_code=403,
                code="AUDIT_LOG_FORBIDDEN",
                message="Parent, teacher, or admin role is required to read voice audit logs",
            )
        with self.repo._lock:
            rows = self.repo._conn.execute(
                f"""
                SELECT turn_id, actor_id, locale, hint_level, transcript_sha256,
                       ssml_response, spoiled_answer, latency_ms, created_at
                FROM {DOMAIN_TABLE}
                WHERE tenant_id = ? AND resource_id = ?
                ORDER BY created_at DESC
                """,
                (tenant_id, resource_id),
            ).fetchall()
        return [
            {
                "turn_id": row[0],
                "actor_id": row[1],
                "locale": row[2],
                "hint_level": row[3],
                "transcript_sha256": row[4],
                "ssml_response": row[5],
                "spoiled_answer": bool(row[6]),
                "latency_ms": row[7],
                "created_at": row[8],
            }
            for row in rows
        ]

    def stream_events(self, *, tenant_id: str, resource_id: str) -> Iterator[str]:
        yield from self.repo.stream_events(tenant_id=tenant_id, resource_id=resource_id)


_SERVICE_LOCK = threading.Lock()
_SERVICE_INSTANCE: VoiceTutorService | None = None


def get_f72_service() -> VoiceTutorService:
    global _SERVICE_INSTANCE
    with _SERVICE_LOCK:
        if _SERVICE_INSTANCE is None:
            _SERVICE_INSTANCE = VoiceTutorService()
        return _SERVICE_INSTANCE


def reset_f72_service(db_path: str | None = None) -> VoiceTutorService:
    global _SERVICE_INSTANCE
    with _SERVICE_LOCK:
        _SERVICE_INSTANCE = VoiceTutorService(db_path=db_path)
        return _SERVICE_INSTANCE
