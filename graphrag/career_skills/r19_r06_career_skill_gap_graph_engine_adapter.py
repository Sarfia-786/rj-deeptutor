"""R42-F64 R19/R06 Career-Skill & Gap Graph Engine canonical adapter."""

from __future__ import annotations

from collections import deque
from collections.abc import Iterator
import json
import threading
import time
from typing import Any
import uuid

from pydantic import BaseModel, Field

from core.r42_prod_runtime import (
    SQLiteR42FeatureRepository,
    StoredResource,
)

FEATURE_ID = "R42-F64"
STATE_TABLE = "r42_f64_career_skills_state"
LEDGER_TABLE = "r42_f64_usage_ledger"
DOMAIN_TABLE = "r42_f64_skill_gaps"
EVENT_TYPE = "com.strataiq.r42.career_skills.v1"
SOURCE_URI = "/r42/f64/career-skills"

STALE_TAXONOMY_DAYS = 90
SLA_THRESHOLD_MS = 150.0
BLIND_MODE_PII_KEYS = frozenset(
    {"name", "email", "phone", "age", "gender", "address", "nationality"}
)


class CareerSkillsCreateRequest(BaseModel):
    name: str = Field(min_length=2, max_length=128)
    esco_version: str = Field(default="1.2.0", min_length=1, max_length=32)
    taxonomy_age_days: int = Field(default=30, ge=0)
    blind_mode: bool = True
    skill_graph: dict[str, list[str]] = Field(default_factory=dict)


class CareerSkillsUpdateRequest(BaseModel):
    expected_version: int = Field(ge=1)
    taxonomy_age_days: int | None = Field(default=None, ge=0)
    blind_mode: bool | None = None
    status: str | None = None


class CareerSkillsResponse(BaseModel):
    resource_id: str
    tenant_id: str
    actor_id: str
    version: int
    status: str
    payload_sha256: str
    name: str
    esco_version: str
    taxonomy_age_days: int
    blind_mode: bool
    skill_graph: dict[str, list[str]]
    esco_sync_recommended: bool
    created_at: float
    updated_at: float


class SkillGapAnalyzeRequest(BaseModel):
    resume_skills: list[str]
    target_role: str = Field(min_length=1, max_length=128)
    required_skills: list[str]
    candidate_metadata: dict[str, Any] = Field(default_factory=dict)


class SkillGapAnalyzeResponse(BaseModel):
    gap_id: str
    resource_id: str
    tenant_id: str
    actor_id: str
    target_role: str
    matched_skills: list[str]
    transferable_skills: list[str]
    missing_skills: list[str]
    readiness_score: float
    upskilling_path: list[str]
    blind_mode: bool
    blind_mode_redacted: bool
    sanitized_metadata: dict[str, Any]
    esco_sync_recommended: bool
    latency_ms: float
    sla_met: bool
    created_at: float


def _norm_skill(skill: str) -> str:
    return skill.strip().lower()


def _to_response(res: StoredResource) -> CareerSkillsResponse:
    p = res.payload
    taxonomy_age_days = int(p.get("taxonomy_age_days", 30))
    return CareerSkillsResponse(
        resource_id=res.resource_id,
        tenant_id=res.tenant_id,
        actor_id=res.actor_id,
        version=res.version,
        status=res.status,
        payload_sha256=res.payload_sha256,
        name=str(p["name"]),
        esco_version=str(p.get("esco_version", "1.2.0")),
        taxonomy_age_days=taxonomy_age_days,
        blind_mode=bool(p.get("blind_mode", True)),
        skill_graph={
            str(k): [str(v) for v in vs] for k, vs in dict(p.get("skill_graph", {})).items()
        },
        esco_sync_recommended=taxonomy_age_days > STALE_TAXONOMY_DAYS,
        created_at=res.created_at,
        updated_at=res.updated_at,
    )


class CareerSkillsService:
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
                    gap_id TEXT PRIMARY KEY,
                    tenant_id TEXT NOT NULL,
                    resource_id TEXT NOT NULL,
                    actor_id TEXT NOT NULL,
                    target_role TEXT NOT NULL,
                    matched_skills_json TEXT NOT NULL,
                    transferable_skills_json TEXT NOT NULL,
                    missing_skills_json TEXT NOT NULL,
                    blind_mode INTEGER NOT NULL DEFAULT 1,
                    esco_sync_recommended INTEGER NOT NULL DEFAULT 0,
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
        request: CareerSkillsCreateRequest,
    ) -> tuple[CareerSkillsResponse, bool]:
        payload = {
            "name": request.name,
            "esco_version": request.esco_version,
            "taxonomy_age_days": request.taxonomy_age_days,
            "blind_mode": request.blind_mode,
            "skill_graph": request.skill_graph,
        }
        node_count = max(1, len(request.skill_graph))
        res, created = self.repo.create(
            tenant_id=tenant_id,
            actor_id=actor_id,
            idempotency_key=idempotency_key,
            payload=payload,
            units=node_count,
            cost_micro_usd=node_count * 25,
        )
        return _to_response(res), created

    def list_active(self, *, tenant_id: str) -> list[CareerSkillsResponse]:
        return [_to_response(r) for r in self.repo.list_active(tenant_id=tenant_id)]

    def get(self, *, tenant_id: str, resource_id: str) -> CareerSkillsResponse:
        return _to_response(self.repo.get(tenant_id=tenant_id, resource_id=resource_id))

    def update(
        self,
        *,
        tenant_id: str,
        actor_id: str,
        resource_id: str,
        request: CareerSkillsUpdateRequest,
    ) -> CareerSkillsResponse:
        current = self.repo.get(tenant_id=tenant_id, resource_id=resource_id)
        payload = dict(current.payload)
        if request.taxonomy_age_days is not None:
            payload["taxonomy_age_days"] = request.taxonomy_age_days
        if request.blind_mode is not None:
            payload["blind_mode"] = request.blind_mode
        updated = self.repo.update(
            tenant_id=tenant_id,
            actor_id=actor_id,
            resource_id=resource_id,
            expected_version=request.expected_version,
            payload_updates=payload,
            status=request.status,
            units=1,
            cost_micro_usd=20,
        )
        return _to_response(updated)

    def soft_delete(self, *, tenant_id: str, actor_id: str, resource_id: str) -> dict[str, Any]:
        return self.repo.soft_delete(
            tenant_id=tenant_id, actor_id=actor_id, resource_id=resource_id
        )

    def analyze_gap(
        self,
        *,
        tenant_id: str,
        actor_id: str,
        resource_id: str,
        request: SkillGapAnalyzeRequest,
    ) -> SkillGapAnalyzeResponse:
        started = time.perf_counter()
        res = self.repo.get(tenant_id=tenant_id, resource_id=resource_id)
        payload = res.payload
        blind_mode = bool(payload.get("blind_mode", True))
        taxonomy_age_days = int(payload.get("taxonomy_age_days", 30))
        esco_sync_recommended = taxonomy_age_days > STALE_TAXONOMY_DAYS

        # Build normalized adjacency map for 2-hop BFS transferable skill discovery
        raw_graph = dict(payload.get("skill_graph", {}))
        adj: dict[str, list[str]] = {}
        for src, neighbors in raw_graph.items():
            src_norm = _norm_skill(str(src))
            if not src_norm:
                continue
            bucket = adj.setdefault(src_norm, [])
            for nbr in neighbors:
                nbr_norm = _norm_skill(str(nbr))
                if nbr_norm and nbr_norm not in bucket:
                    bucket.append(nbr_norm)

        resume_set = {_norm_skill(s) for s in request.resume_skills if _norm_skill(s)}

        # BFS up to 2 hops from each resume skill
        transferable_candidates: set[str] = set()
        queue: deque[tuple[str, int]] = deque((s, 0) for s in sorted(resume_set))
        visited: set[str] = set(resume_set)
        while queue:
            current, depth = queue.popleft()
            if depth >= 2:
                continue
            for nxt in adj.get(current, []):
                if nxt not in visited:
                    visited.add(nxt)
                    transferable_candidates.add(nxt)
                    queue.append((nxt, depth + 1))

        # Deduplicate required skills while preserving order
        seen_req: set[str] = set()
        matched_skills: list[str] = []
        transferable_skills: list[str] = []
        missing_skills: list[str] = []
        for req in request.required_skills:
            req_clean = req.strip()
            req_norm = _norm_skill(req_clean)
            if not req_norm or req_norm in seen_req:
                continue
            seen_req.add(req_norm)
            if req_norm in resume_set:
                matched_skills.append(req_clean)
            elif req_norm in transferable_candidates:
                transferable_skills.append(req_clean)
            else:
                missing_skills.append(req_clean)

        total_required = len(seen_req)
        readiness_score = round(
            (len(matched_skills) + 0.5 * len(transferable_skills)) / max(1, total_required),
            4,
        )
        upskilling_path = list(missing_skills)

        # R22 blind-mode PII redaction
        if blind_mode:
            sanitized_metadata = {
                k: v
                for k, v in request.candidate_metadata.items()
                if str(k).strip().lower() not in BLIND_MODE_PII_KEYS
            }
            blind_mode_redacted = True
        else:
            sanitized_metadata = dict(request.candidate_metadata)
            blind_mode_redacted = False

        now = time.time()
        latency_ms = round((time.perf_counter() - started) * 1000.0, 3)
        sla_met = latency_ms < SLA_THRESHOLD_MS
        gap_id = f"gap_{uuid.uuid4().hex[:16]}"

        with self.repo._lock:
            self.repo._conn.execute(
                f"""
                INSERT INTO {DOMAIN_TABLE} (
                    gap_id, tenant_id, resource_id, actor_id, target_role,
                    matched_skills_json, transferable_skills_json, missing_skills_json,
                    blind_mode, esco_sync_recommended, latency_ms, created_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    gap_id,
                    tenant_id,
                    resource_id,
                    actor_id,
                    request.target_role,
                    json.dumps(matched_skills),
                    json.dumps(transferable_skills),
                    json.dumps(missing_skills),
                    1 if blind_mode else 0,
                    1 if esco_sync_recommended else 0,
                    latency_ms,
                    now,
                ),
            )
            event_data = {
                "gap_id": gap_id,
                "target_role": request.target_role,
                "readiness_score": readiness_score,
                "blind_mode": blind_mode,
                "esco_sync_recommended": esco_sync_recommended,
                "latency_ms": latency_ms,
            }
            if hasattr(self.repo, "_emit_outbox_locked"):
                self.repo._emit_outbox_locked(
                    tenant_id=tenant_id,
                    resource_id=resource_id,
                    action="gap_analyzed",
                    data=event_data,
                )
            self.repo._conn.commit()

        if hasattr(self.repo, "record_event"):
            self.repo.record_event(
                tenant_id=tenant_id,
                resource_id=resource_id,
                action="gap_analyzed",
                data={
                    "gap_id": gap_id,
                    "target_role": request.target_role,
                    "readiness_score": readiness_score,
                },
            )

        return SkillGapAnalyzeResponse(
            gap_id=gap_id,
            resource_id=resource_id,
            tenant_id=tenant_id,
            actor_id=actor_id,
            target_role=request.target_role,
            matched_skills=matched_skills,
            transferable_skills=transferable_skills,
            missing_skills=missing_skills,
            readiness_score=readiness_score,
            upskilling_path=upskilling_path,
            blind_mode=blind_mode,
            blind_mode_redacted=blind_mode_redacted,
            sanitized_metadata=sanitized_metadata,
            esco_sync_recommended=esco_sync_recommended,
            latency_ms=latency_ms,
            sla_met=sla_met,
            created_at=now,
        )

    def list_events(self, *, tenant_id: str, resource_id: str) -> list[dict[str, Any]]:
        self.repo.get(tenant_id=tenant_id, resource_id=resource_id)
        with self.repo._lock:
            rows = self.repo._conn.execute(
                """
                SELECT event_id, event_type, cloudevent_json, signature_hmac, created_at
                FROM r42_outbox_events
                WHERE feature_id = ? AND tenant_id = ? AND resource_id = ?
                ORDER BY created_at ASC
                """,
                (FEATURE_ID, tenant_id, resource_id),
            ).fetchall()
        return [
            {
                "event_id": str(r["event_id"]),
                "event_type": str(r["event_type"]),
                "event": json.loads(str(r["cloudevent_json"])),
                "signature_hmac": str(r["signature_hmac"]),
                "created_at": float(r["created_at"]),
            }
            for r in rows
        ]

    def ledger_summary(self, *, tenant_id: str) -> dict[str, Any]:
        return self.repo.ledger_summary(tenant_id=tenant_id)

    def healthz(self, *, tenant_id: str) -> dict[str, Any]:
        return self.repo.healthz(tenant_id=tenant_id)

    def stream_events(self, *, tenant_id: str, resource_id: str) -> Iterator[str]:
        return self.repo.stream_events(tenant_id=tenant_id, resource_id=resource_id)


_SERVICE: CareerSkillsService | None = None
_SERVICE_LOCK = threading.Lock()


def get_f64_service(db_path: str | None = None) -> CareerSkillsService:
    global _SERVICE
    with _SERVICE_LOCK:
        if _SERVICE is None or (db_path is not None and _SERVICE.repo.db_path != db_path):
            _SERVICE = CareerSkillsService(db_path=db_path)
        return _SERVICE


def reset_f64_service() -> None:
    global _SERVICE
    with _SERVICE_LOCK:
        _SERVICE = None
