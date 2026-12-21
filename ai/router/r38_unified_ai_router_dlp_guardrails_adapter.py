"""R42-F10: R38 Unified AI Router & DLP Guardrails canonical adapter & service (OWN-04).

Implements:
- True Pareto cost-latency-quality frontier filtering (prunes strictly dominated models)
- Full DLP classifier & redactor (email, ssn, api_key, Luhn-validated credit_card, jwt, phone)
  supporting both `block` and `redact` enforcement modes with zero raw PII persisted in SQLite
- Persistent zero-PII DLP audit trail in r42_f10_dlp_audit_log
- Router overhead timing (<10ms P99 target)
- [SES-2] fallback model routing when the primary model is degraded
"""

from __future__ import annotations

from collections.abc import Iterator
import json
import re
import time
from typing import Any
import uuid

from pydantic import BaseModel, Field

from core.r42_prod_runtime import (
    SQLiteR42FeatureRepository,
    StoredResource,
    compute_sha256_hex,
)

FEATURE_ID = "R42-F10"
STATE_TABLE = "rj_deeptutor_ai_routing_traces_f10"
LEDGER_TABLE = "rj_deeptutor_ai_f10_usage_ledger"
EVENT_TYPE = "com.strataiq.r42.r38_unified_ai_router_dlp_guardrails.v1"
SOURCE_URI = "/api/v2/rj_deeptutor/r38-unified-ai-router-dlp-guardrails"

_DLP_PATTERNS: tuple[tuple[str, re.Pattern[str]], ...] = (
    ("email", re.compile(r"\b[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}\b")),
    ("ssn", re.compile(r"\b\d{3}-\d{2}-\d{4}\b")),
    ("api_key", re.compile(r"\bsk-[A-Za-z0-9_-]{12,}\b")),
    ("jwt", re.compile(r"\beyJ[A-Za-z0-9_-]{8,}\.[A-Za-z0-9_-]{8,}\.[A-Za-z0-9_-]{8,}\b")),
    ("phone", re.compile(r"\b(?:\+?1[-.\s]?)?\(?\d{3}\)?[-.\s]\d{3}[-.\s]\d{4}\b")),
)
_CC_CANDIDATE_RE = re.compile(r"\b(?:\d[ -]*?){13,19}\b")


def _luhn_valid(digits: str) -> bool:
    if not (13 <= len(digits) <= 19) or not digits.isdigit():
        return False
    total = 0
    reverse_digits = digits[::-1]
    for idx, ch in enumerate(reverse_digits):
        n = int(ch)
        if idx % 2 == 1:
            n *= 2
            if n > 9:
                n -= 9
        total += n
    return total % 10 == 0


def scan_and_redact_dlp(text: str) -> tuple[dict[str, int], str]:
    """Return (findings_by_type, redacted_text) with zero raw PII retained."""
    findings: dict[str, int] = {}
    redacted = text

    for name, pat in _DLP_PATTERNS:
        matches = pat.findall(redacted)
        if matches:
            findings[name] = len(matches)
            redacted = pat.sub(f"[REDACTED:{name.upper()}]", redacted)

    cc_hits = 0

    def _replace_cc(match: re.Match[str]) -> str:
        nonlocal cc_hits
        raw = match.group(0)
        digits = re.sub(r"\D", "", raw)
        if _luhn_valid(digits):
            cc_hits += 1
            return "[REDACTED:CREDIT_CARD]"
        return raw

    redacted = _CC_CANDIDATE_RE.sub(_replace_cc, redacted)
    if cc_hits:
        findings["credit_card"] = cc_hits

    return findings, redacted


def compute_pareto_frontier(
    candidates: list[dict[str, Any]],
) -> tuple[list[dict[str, Any]], list[str]]:
    """Return (pareto_non_dominated_candidates, pruned_model_ids).

    Candidate A dominates B iff A.cost <= B.cost, A.p99_latency_ms <= B.p99_latency_ms,
    A.quality_score >= B.quality_score, and at least one inequality is strict.
    """
    frontier: list[dict[str, Any]] = []
    pruned: list[str] = []
    for i, b in enumerate(candidates):
        dominated = False
        for j, a in enumerate(candidates):
            if i == j:
                continue
            no_worse = (
                float(a["cost_per_1k_usd"]) <= float(b["cost_per_1k_usd"])
                and int(a["p99_latency_ms"]) <= int(b["p99_latency_ms"])
                and float(a["quality_score"]) >= float(b["quality_score"])
            )
            strictly_better = (
                float(a["cost_per_1k_usd"]) < float(b["cost_per_1k_usd"])
                or int(a["p99_latency_ms"]) < int(b["p99_latency_ms"])
                or float(a["quality_score"]) > float(b["quality_score"])
            )
            if no_worse and strictly_better:
                dominated = True
                break
        if dominated:
            pruned.append(str(b["model_id"]))
        else:
            frontier.append(b)
    return frontier, pruned


def _rank_candidates(candidates: list[dict[str, Any]], priority: str = "balanced") -> list[str]:
    def _score(c: dict[str, Any]) -> tuple[float, float, str]:
        cost = float(c["cost_per_1k_usd"])
        lat = float(c["p99_latency_ms"])
        qual = float(c["quality_score"])
        if priority == "cost":
            return (cost, lat, str(c["model_id"]))
        if priority == "latency":
            return (lat, cost, str(c["model_id"]))
        if priority == "quality":
            return (-qual, cost, str(c["model_id"]))
        efficiency = qual / (1.0 + cost + (lat / 1000.0))
        return (-efficiency, cost, str(c["model_id"]))

    return [str(c["model_id"]) for c in sorted(candidates, key=_score)]


class ModelCandidateInput(BaseModel):
    model_id: str = Field(min_length=1, max_length=128)
    cost_per_1k_usd: float = Field(ge=0.0, le=100.0)
    p99_latency_ms: int = Field(ge=1, le=60000)
    quality_score: float = Field(ge=0.0, le=1.0)


class AiRouteCreateRequest(BaseModel):
    route_name: str = Field(min_length=1, max_length=160)
    prompt_preview: str = Field(min_length=1, max_length=2048)
    candidates: list[ModelCandidateInput] = Field(min_length=1, max_length=16)


class AiRouteUpdateRequest(BaseModel):
    expected_version: int = Field(ge=1)
    candidates: list[ModelCandidateInput] | None = Field(default=None, min_length=1, max_length=16)
    status: str | None = Field(default=None, pattern="^(active|blocked|fallback)$")


class AiRouteResponse(BaseModel):
    resource_id: str
    tenant_id: str
    actor_id: str
    version: int
    status: str
    route_name: str
    selected_model: str
    fallback_order: list[str]
    dlp_findings: dict[str, int]
    prompt_fingerprint_sha256: str
    audit_checksum: str
    created_at: float
    updated_at: float


class AiRouteExecuteRequest(BaseModel):
    prompt: str = Field(min_length=1, max_length=4096)
    dlp_mode: str = Field(default="redact", pattern="^(block|redact)$")
    priority: str = Field(default="balanced", pattern="^(balanced|cost|latency|quality)$")
    simulate_primary_degraded: bool = False


class AiRouteExecuteResponse(BaseModel):
    audit_id: str
    resource_id: str
    tenant_id: str
    action_taken: str
    selected_model: str
    pareto_frontier: list[str]
    pruned_models: list[str]
    fallback_order: list[str]
    fallback_used: bool
    dlp_findings: dict[str, int]
    sanitized_prompt: str
    prompt_fingerprint_sha256: str
    router_overhead_ms: float


class R38UnifiedAiRouterDlpAdapter:
    """Canonical R42-F10 SQLite adapter with zero-PII DLP audit persistence."""

    def __init__(self, repo: SQLiteR42FeatureRepository | None = None) -> None:
        self.repo = repo or SQLiteR42FeatureRepository(
            feature_id=FEATURE_ID,
            state_table=STATE_TABLE,
            ledger_table=LEDGER_TABLE,
            event_type=EVENT_TYPE,
            source_uri=SOURCE_URI,
        )
        self._ensure_aux_tables()

    def _ensure_aux_tables(self) -> None:
        with self.repo._lock:
            conn = self.repo._conn
            conn.executescript(
                """
                CREATE TABLE IF NOT EXISTS r42_f10_dlp_audit_log (
                    audit_id TEXT PRIMARY KEY,
                    tenant_id TEXT NOT NULL,
                    resource_id TEXT NOT NULL,
                    action_taken TEXT NOT NULL,
                    selected_model TEXT NOT NULL,
                    findings_json TEXT NOT NULL,
                    prompt_fingerprint_sha256 TEXT NOT NULL,
                    router_overhead_ms REAL NOT NULL,
                    created_at REAL NOT NULL
                );
                CREATE INDEX IF NOT EXISTS idx_f10_dlp_audit_tenant
                    ON r42_f10_dlp_audit_log (tenant_id, resource_id, created_at);
                """
            )

    def record_dlp_audit(
        self,
        *,
        tenant_id: str,
        resource_id: str,
        action_taken: str,
        selected_model: str,
        findings: dict[str, int],
        prompt_fingerprint_sha256: str,
        router_overhead_ms: float,
    ) -> str:
        audit_id = f"dlp_{uuid.uuid4().hex[:16]}"
        now = time.time()
        with self.repo._lock:
            conn = self.repo._conn
            conn.execute(
                """
                INSERT INTO r42_f10_dlp_audit_log (
                    audit_id, tenant_id, resource_id, action_taken, selected_model,
                    findings_json, prompt_fingerprint_sha256, router_overhead_ms, created_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    audit_id,
                    tenant_id,
                    resource_id,
                    action_taken,
                    selected_model,
                    json.dumps(findings, sort_keys=True),
                    prompt_fingerprint_sha256,
                    router_overhead_ms,
                    now,
                ),
            )
        return audit_id


class F10AiRouterDlpService:
    def __init__(self, adapter: R38UnifiedAiRouterDlpAdapter | None = None) -> None:
        self.adapter = adapter or R38UnifiedAiRouterDlpAdapter()
        self.repo = self.adapter.repo

    @staticmethod
    def _to_response(res: StoredResource) -> AiRouteResponse:
        p = res.payload
        return AiRouteResponse(
            resource_id=res.resource_id,
            tenant_id=res.tenant_id,
            actor_id=res.actor_id,
            version=res.version,
            status=res.status,
            route_name=str(p["route_name"]),
            selected_model=str(p["selected_model"]),
            fallback_order=list(p["fallback_order"]),
            dlp_findings=dict(p["dlp_findings"]),
            prompt_fingerprint_sha256=str(p["prompt_fingerprint_sha256"]),
            audit_checksum=str(p["audit_checksum"]),
            created_at=res.created_at,
            updated_at=res.updated_at,
        )

    def create_trace(
        self,
        *,
        tenant_id: str,
        actor_id: str,
        idempotency_key: str,
        request: AiRouteCreateRequest,
    ) -> tuple[AiRouteResponse, bool]:
        cand_dicts = [c.model_dump() for c in request.candidates]
        frontier, pruned = compute_pareto_frontier(cand_dicts)
        ranked_frontier = _rank_candidates(frontier, priority="balanced")
        ranked_all = ranked_frontier + [
            m for m in _rank_candidates(cand_dicts, priority="balanced") if m not in ranked_frontier
        ]
        dlp, _ = scan_and_redact_dlp(request.prompt_preview)
        prompt_fp = compute_sha256_hex(request.prompt_preview)
        checksum = compute_sha256_hex(
            {
                "tenant_id": tenant_id,
                "route_name": request.route_name,
                "selected": ranked_all[0],
                "pareto_frontier": ranked_frontier,
                "pruned_models": pruned,
                "dlp_findings": dlp,
                "prompt_fp": prompt_fp,
            }
        )
        payload = {
            "route_name": request.route_name,
            "candidates": cand_dicts,
            "pareto_frontier": ranked_frontier,
            "pruned_models": pruned,
            "selected_model": ranked_all[0],
            "fallback_order": ranked_all[1:],
            "dlp_findings": dlp,
            "prompt_fingerprint_sha256": prompt_fp,
            "audit_checksum": checksum,
        }
        units = max(1, len(cand_dicts))
        res, created = self.repo.create(
            tenant_id=tenant_id,
            actor_id=actor_id,
            idempotency_key=idempotency_key,
            payload=payload,
            status="blocked" if dlp else "active",
            units=units,
            cost_micro_usd=units * 140,
        )
        return self._to_response(res), created

    def execute_route(
        self,
        *,
        tenant_id: str,
        actor_id: str,
        resource_id: str,
        request: AiRouteExecuteRequest,
    ) -> AiRouteExecuteResponse:
        start = time.perf_counter()
        res = self.repo.get(tenant_id=tenant_id, resource_id=resource_id)
        cand_dicts = list(res.payload.get("candidates", []))
        frontier, pruned = compute_pareto_frontier(cand_dicts)
        ranked_frontier = _rank_candidates(frontier, priority=request.priority)
        ranked_all = ranked_frontier + [
            m
            for m in _rank_candidates(cand_dicts, priority=request.priority)
            if m not in ranked_frontier
        ]

        findings, sanitized = scan_and_redact_dlp(request.prompt)
        prompt_fp = compute_sha256_hex(request.prompt)

        fallback_used = False
        if findings and request.dlp_mode == "block":
            action_taken = "blocked"
            selected_model = "none:dlp_blocked"
            sanitized_out = "[BLOCKED_BY_DLP]"
            fallback_order = ranked_all
        else:
            if request.simulate_primary_degraded and len(ranked_all) > 1:
                # [SES-2] deterministic fallback model selection
                fallback_used = True
                selected_model = ranked_all[1]
                fallback_order = ranked_all[2:]
                action_taken = "fallback_redacted" if findings else "fallback_routed"
            else:
                selected_model = ranked_all[0]
                fallback_order = ranked_all[1:]
                action_taken = "redacted_and_routed" if findings else "routed"
            sanitized_out = sanitized

        overhead_ms = round((time.perf_counter() - start) * 1000.0, 3)
        audit_id = self.adapter.record_dlp_audit(
            tenant_id=tenant_id,
            resource_id=resource_id,
            action_taken=action_taken,
            selected_model=selected_model,
            findings=findings,
            prompt_fingerprint_sha256=prompt_fp,
            router_overhead_ms=overhead_ms,
        )
        return AiRouteExecuteResponse(
            audit_id=audit_id,
            resource_id=resource_id,
            tenant_id=tenant_id,
            action_taken=action_taken,
            selected_model=selected_model,
            pareto_frontier=ranked_frontier,
            pruned_models=pruned,
            fallback_order=fallback_order,
            fallback_used=fallback_used,
            dlp_findings=findings,
            sanitized_prompt=sanitized_out,
            prompt_fingerprint_sha256=prompt_fp,
            router_overhead_ms=overhead_ms,
        )

    def get_trace(self, *, tenant_id: str, resource_id: str) -> AiRouteResponse:
        return self._to_response(self.repo.get(tenant_id=tenant_id, resource_id=resource_id))

    def list_traces(self, *, tenant_id: str) -> list[AiRouteResponse]:
        return [self._to_response(r) for r in self.repo.list_active(tenant_id=tenant_id)]

    def update_trace(
        self,
        *,
        tenant_id: str,
        actor_id: str,
        resource_id: str,
        request: AiRouteUpdateRequest,
    ) -> AiRouteResponse:
        current = self.repo.get(tenant_id=tenant_id, resource_id=resource_id)
        payload = dict(current.payload)
        if request.candidates is not None:
            cand_dicts = [c.model_dump() for c in request.candidates]
            frontier, pruned = compute_pareto_frontier(cand_dicts)
            ranked_frontier = _rank_candidates(frontier, priority="balanced")
            ranked_all = ranked_frontier + [
                m
                for m in _rank_candidates(cand_dicts, priority="balanced")
                if m not in ranked_frontier
            ]
            payload["candidates"] = cand_dicts
            payload["pareto_frontier"] = ranked_frontier
            payload["pruned_models"] = pruned
            payload["selected_model"] = ranked_all[0]
            payload["fallback_order"] = ranked_all[1:]
        payload["audit_checksum"] = compute_sha256_hex(
            {
                "tenant_id": tenant_id,
                "route_name": payload["route_name"],
                "selected": payload["selected_model"],
                "dlp_findings": payload["dlp_findings"],
                "prompt_fp": payload["prompt_fingerprint_sha256"],
            }
        )
        updated = self.repo.update(
            tenant_id=tenant_id,
            actor_id=actor_id,
            resource_id=resource_id,
            expected_version=request.expected_version,
            payload_updates=payload,
            status=request.status,
            units=len(payload["candidates"]),
            cost_micro_usd=len(payload["candidates"]) * 140,
        )
        return self._to_response(updated)

    def delete_trace(self, *, tenant_id: str, actor_id: str, resource_id: str) -> dict[str, Any]:
        return self.repo.soft_delete(
            tenant_id=tenant_id, actor_id=actor_id, resource_id=resource_id
        )

    def get_ledger_summary(self, *, tenant_id: str) -> dict[str, Any]:
        return self.repo.ledger_summary(tenant_id=tenant_id)

    def healthz(self, *, tenant_id: str) -> dict[str, Any]:
        return self.repo.healthz(tenant_id=tenant_id)

    def stream_trace_events(self, *, tenant_id: str, resource_id: str) -> Iterator[str]:
        return self.repo.stream_events(tenant_id=tenant_id, resource_id=resource_id)


_SERVICE: F10AiRouterDlpService | None = None


def get_f10_service() -> F10AiRouterDlpService:
    global _SERVICE
    if _SERVICE is None:
        _SERVICE = F10AiRouterDlpService()
    return _SERVICE


def reset_f10_service(
    db_path: str | None = None, *, rate_limit_max: int = 120
) -> F10AiRouterDlpService:
    global _SERVICE
    repo = SQLiteR42FeatureRepository(
        feature_id=FEATURE_ID,
        state_table=STATE_TABLE,
        ledger_table=LEDGER_TABLE,
        event_type=EVENT_TYPE,
        source_uri=SOURCE_URI,
        db_path=db_path,
        rate_limit_max=rate_limit_max,
    )
    _SERVICE = F10AiRouterDlpService(R38UnifiedAiRouterDlpAdapter(repo))
    return _SERVICE


__all__ = [
    "EVENT_TYPE",
    "FEATURE_ID",
    "LEDGER_TABLE",
    "SOURCE_URI",
    "STATE_TABLE",
    "AiRouteCreateRequest",
    "AiRouteExecuteRequest",
    "AiRouteExecuteResponse",
    "AiRouteResponse",
    "AiRouteUpdateRequest",
    "F10AiRouterDlpService",
    "ModelCandidateInput",
    "R38UnifiedAiRouterDlpAdapter",
    "compute_pareto_frontier",
    "get_f10_service",
    "reset_f10_service",
    "scan_and_redact_dlp",
]
