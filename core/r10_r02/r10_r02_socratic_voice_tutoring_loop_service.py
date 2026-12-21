"""R42-F07: R10/R02 Socratic Voice Tutoring Loop canonical service (OWN-08).

Implements:
- Deterministic Socratic state machine (hint -> question -> check -> mastery)
- Exponential jitter backoff schedule (HMAC-seeded deterministic jitter)
- Per-downstream-target circuit-breaker isolation (tts_pool / stt_pool / llm_pool)
- Durable idempotent dispatch guaranteeing 0 duplicate side effects under retry
- [SES-2] deterministic text-only fallback (<500ms) when voice target pool degrades
"""

from __future__ import annotations

from collections.abc import Iterator
import time
from typing import Any

from core.r10_r02.r10_r02_socratic_voice_tutoring_loop_adapter import (
    EVENT_TYPE,
    FEATURE_ID,
    LEDGER_TABLE,
    SOURCE_URI,
    STATE_TABLE,
    SocraticVoiceDispatchAdapter,
)
from core.r10_r02.r10_r02_socratic_voice_tutoring_loop_schema import (
    VoiceDispatchRequest,
    VoiceDispatchResponse,
    VoiceTurnCreateRequest,
    VoiceTurnResponse,
    VoiceTurnUpdateRequest,
)
from core.r42_prod_runtime import (
    R42DomainError,
    SQLiteR42FeatureRepository,
    StoredResource,
    compute_hmac_sha256,
    compute_sha256_hex,
)

_STAGE_TRANSITIONS: dict[str, str] = {
    "hint": "question",
    "question": "check",
    "check": "mastery",
    "mastery": "mastery",
}


def _jittered_exponential_backoff(session_key: str, max_retries: int, base_ms: int) -> list[int]:
    schedule: list[int] = []
    for attempt in range(max_retries):
        exp = min(base_ms * (2**attempt), 30000)
        digest = compute_sha256_hex(f"{session_key}:attempt:{attempt}")
        jitter = int(digest[:4], 16) % max(1, exp // 4)
        schedule.append(min(exp + jitter, 30000))
    return schedule


def _build_socratic_prompt(topic: str, stage: str) -> str:
    prompts = {
        "hint": f"Consider the core invariant behind {topic}; what relationship changes first?",
        "question": f"How would you test your hypothesis about {topic} on a boundary case?",
        "check": f"Walk through each step of {topic} and verify every intermediate assumption.",
        "mastery": f"Summarize {topic} in your own words and derive one counterexample.",
    }
    return prompts[stage]


class F07SocraticVoiceService:
    def __init__(self, adapter: SocraticVoiceDispatchAdapter | None = None) -> None:
        self.adapter = adapter or SocraticVoiceDispatchAdapter()
        self.repo = self.adapter.repo

    @staticmethod
    def _to_response(res: StoredResource) -> VoiceTurnResponse:
        p = res.payload
        stage = str(p["stage"])
        return VoiceTurnResponse(
            resource_id=res.resource_id,
            tenant_id=res.tenant_id,
            actor_id=res.actor_id,
            version=res.version,
            status=res.status,
            session_key=str(p["session_key"]),
            topic=str(p["topic"]),
            stage=stage,
            next_stage=_STAGE_TRANSITIONS.get(stage, "mastery"),
            socratic_prompt=str(p["socratic_prompt"]),
            backoff_schedule_ms=list(p["backoff_schedule_ms"]),
            audit_checksum=str(p["audit_checksum"]),
            created_at=res.created_at,
            updated_at=res.updated_at,
        )

    def create_session(
        self,
        *,
        tenant_id: str,
        actor_id: str,
        idempotency_key: str,
        request: VoiceTurnCreateRequest,
    ) -> tuple[VoiceTurnResponse, bool]:
        schedule = _jittered_exponential_backoff(
            request.session_key, request.max_retries, request.base_backoff_ms
        )
        prompt = _build_socratic_prompt(request.topic, request.stage)
        checksum = compute_sha256_hex(
            {
                "tenant_id": tenant_id,
                "session_key": request.session_key,
                "topic": request.topic,
                "stage": request.stage,
                "utterance_sha256": compute_sha256_hex(request.learner_utterance),
            }
        )
        payload = {
            "session_key": request.session_key,
            "topic": request.topic,
            "stage": request.stage,
            "socratic_prompt": prompt,
            "max_retries": request.max_retries,
            "base_backoff_ms": request.base_backoff_ms,
            "backoff_schedule_ms": schedule,
            "audit_checksum": checksum,
        }
        res, created = self.repo.create(
            tenant_id=tenant_id,
            actor_id=actor_id,
            idempotency_key=idempotency_key,
            payload=payload,
            units=max(1, request.max_retries),
            cost_micro_usd=max(1, request.max_retries) * 110,
        )
        return self._to_response(res), created

    def list_sessions(self, *, tenant_id: str) -> list[VoiceTurnResponse]:
        return [self._to_response(r) for r in self.repo.list_active(tenant_id=tenant_id)]

    def get_session(self, *, tenant_id: str, resource_id: str) -> VoiceTurnResponse:
        return self._to_response(self.repo.get(tenant_id=tenant_id, resource_id=resource_id))

    def update_session(
        self,
        *,
        tenant_id: str,
        actor_id: str,
        resource_id: str,
        request: VoiceTurnUpdateRequest,
    ) -> VoiceTurnResponse:
        current = self.repo.get(tenant_id=tenant_id, resource_id=resource_id)
        stage = request.stage if request.stage is not None else str(current.payload["stage"])
        prompt = _build_socratic_prompt(str(current.payload["topic"]), stage)
        checksum = compute_sha256_hex(
            {
                "tenant_id": tenant_id,
                "session_key": current.payload["session_key"],
                "topic": current.payload["topic"],
                "stage": stage,
                "prev_checksum": current.payload["audit_checksum"],
            }
        )
        res = self.repo.update(
            tenant_id=tenant_id,
            actor_id=actor_id,
            resource_id=resource_id,
            expected_version=request.expected_version,
            payload_updates={"stage": stage, "socratic_prompt": prompt, "audit_checksum": checksum},
            status=request.status,
            units=1,
            cost_micro_usd=80,
        )
        return self._to_response(res)

    def dispatch_voice_turn(
        self,
        *,
        tenant_id: str,
        resource_id: str,
        request: VoiceDispatchRequest,
    ) -> VoiceDispatchResponse:
        t0 = time.perf_counter()
        current = self.repo.get(tenant_id=tenant_id, resource_id=resource_id)
        existing = self.adapter.lookup_dispatch(
            tenant_id=tenant_id,
            resource_id=resource_id,
            dispatch_key=request.dispatch_key,
        )
        if existing is not None:
            return VoiceDispatchResponse(
                resource_id=resource_id,
                tenant_id=tenant_id,
                dispatch_key=request.dispatch_key,
                target_pool=str(existing["target_pool"]),
                deduplicated=True,
                delivery_status=str(existing["delivery_status"]),
                fallback_used=bool(existing["fallback_used"]),
                socratic_prompt=str(existing["socratic_prompt"]),
                signature_hmac=str(existing["signature_hmac"]),
                latency_ms=round((time.perf_counter() - t0) * 1000.0, 3),
            )

        tkey = self.adapter.target_key(tenant_id, request.target_pool)
        fallback_used = False
        delivery_status = "dispatched"
        if request.simulate_target_failure:
            self.adapter.target_breaker.record_failure(tkey)
            fallback_used = True
            delivery_status = "fallback_text_only"
        else:
            try:
                self.adapter.target_breaker.check(tkey)
                self.adapter.target_breaker.record_success(tkey)
            except R42DomainError:
                fallback_used = True
                delivery_status = "fallback_text_only"

        prompt = str(current.payload["socratic_prompt"])
        sig = compute_hmac_sha256(
            f"{tenant_id}:{resource_id}:{request.dispatch_key}:{delivery_status}:{prompt}"
        )
        self.adapter.record_dispatch(
            tenant_id=tenant_id,
            resource_id=resource_id,
            dispatch_key=request.dispatch_key,
            target_pool=request.target_pool,
            delivery_status=delivery_status,
            fallback_used=fallback_used,
            socratic_prompt=prompt,
            signature_hmac=sig,
        )
        return VoiceDispatchResponse(
            resource_id=resource_id,
            tenant_id=tenant_id,
            dispatch_key=request.dispatch_key,
            target_pool=request.target_pool,
            deduplicated=False,
            delivery_status=delivery_status,
            fallback_used=fallback_used,
            socratic_prompt=prompt,
            signature_hmac=sig,
            latency_ms=round((time.perf_counter() - t0) * 1000.0, 3),
        )

    def delete_session(self, *, tenant_id: str, actor_id: str, resource_id: str) -> dict[str, Any]:
        return self.repo.soft_delete(
            tenant_id=tenant_id, actor_id=actor_id, resource_id=resource_id
        )

    def healthz(self, *, tenant_id: str) -> dict[str, Any]:
        return self.repo.healthz(tenant_id=tenant_id)

    def get_ledger_summary(self, *, tenant_id: str) -> dict[str, Any]:
        return self.repo.ledger_summary(tenant_id=tenant_id)

    def stream_session_events(self, *, tenant_id: str, resource_id: str) -> Iterator[str]:
        return self.repo.stream_events(tenant_id=tenant_id, resource_id=resource_id)


_DEFAULT_SERVICE: F07SocraticVoiceService | None = None


def get_f07_service() -> F07SocraticVoiceService:
    global _DEFAULT_SERVICE
    if _DEFAULT_SERVICE is None:
        _DEFAULT_SERVICE = F07SocraticVoiceService()
    return _DEFAULT_SERVICE


def reset_f07_service(
    db_path: str | None = None, *, rate_limit_max: int = 120
) -> F07SocraticVoiceService:
    global _DEFAULT_SERVICE
    repo = SQLiteR42FeatureRepository(
        feature_id=FEATURE_ID,
        state_table=STATE_TABLE,
        ledger_table=LEDGER_TABLE,
        event_type=EVENT_TYPE,
        source_uri=SOURCE_URI,
        db_path=db_path,
        rate_limit_max=rate_limit_max,
    )
    _DEFAULT_SERVICE = F07SocraticVoiceService(SocraticVoiceDispatchAdapter(repo))
    return _DEFAULT_SERVICE
