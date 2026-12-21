"""Pydantic schemas for R42-F07 R10/R02 Socratic Voice Tutoring Loop (OWN-08)."""

from __future__ import annotations

from pydantic import BaseModel, Field


class VoiceTurnCreateRequest(BaseModel):
    session_key: str = Field(min_length=1, max_length=128)
    topic: str = Field(min_length=1, max_length=160)
    learner_utterance: str = Field(min_length=1, max_length=1024)
    stage: str = Field(default="hint", pattern="^(hint|question|check|mastery)$")
    max_retries: int = Field(default=3, ge=1, le=8)
    base_backoff_ms: int = Field(default=250, ge=50, le=5000)


class VoiceTurnUpdateRequest(BaseModel):
    expected_version: int = Field(ge=1)
    learner_utterance: str | None = Field(default=None, min_length=1, max_length=1024)
    stage: str | None = Field(default=None, pattern="^(hint|question|check|mastery)$")
    status: str | None = Field(default=None, pattern="^(active|completed|fallback)$")


class VoiceDispatchRequest(BaseModel):
    dispatch_key: str = Field(min_length=1, max_length=128)
    target_pool: str = Field(default="tts_pool", pattern="^(tts_pool|stt_pool|llm_pool)$")
    simulate_target_failure: bool = False


class VoiceDispatchResponse(BaseModel):
    resource_id: str
    tenant_id: str
    dispatch_key: str
    target_pool: str
    deduplicated: bool
    delivery_status: str
    fallback_used: bool
    socratic_prompt: str
    signature_hmac: str
    latency_ms: float


class VoiceTurnResponse(BaseModel):
    resource_id: str
    tenant_id: str
    actor_id: str
    version: int
    status: str
    session_key: str
    topic: str
    stage: str
    next_stage: str
    socratic_prompt: str
    backoff_schedule_ms: list[int]
    audit_checksum: str
    created_at: float
    updated_at: float
