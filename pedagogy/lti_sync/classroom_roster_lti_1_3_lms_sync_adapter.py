"""R42-F69 Classroom Roster, LTI 1.3 & LMS Sync canonical adapter."""

from __future__ import annotations

from collections.abc import Iterator
import hashlib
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

FEATURE_ID = "R42-F69"
STATE_TABLE = "r42_f69_lti_sync_state"
LEDGER_TABLE = "r42_f69_usage_ledger"
DOMAIN_TABLE = "r42_f69_lti_sync_jobs"
EVENT_TYPE = "com.strataiq.r42.lti_sync.v1"
SOURCE_URI = "/r42/f69/lti-sync"

REQUIRED_LTI_CLAIMS = ("iss", "aud", "nonce", "deployment_id", "message_type")


class LtiSyncCreateRequest(BaseModel):
    name: str
    lms_provider: str = "canvas"
    issuer: str = "https://canvas.instructure.com"
    deployment_id: str = "dep-1"
    ferpa_hash_student_ids: bool = True


class LtiSyncUpdateRequest(BaseModel):
    expected_version: int
    lms_provider: str | None = None
    ferpa_hash_student_ids: bool | None = None
    status: str | None = None


class LtiSyncResponse(BaseModel):
    resource_id: str
    tenant_id: str
    actor_id: str
    version: int
    status: str
    payload_sha256: str
    name: str
    lms_provider: str
    issuer: str
    deployment_id: str
    ferpa_hash_student_ids: bool
    created_at: float
    updated_at: float


class SyncGradebookRequest(BaseModel):
    idempotency_key: str
    lti_claims: dict[str, Any]
    student_id: str
    score: float = Field(ge=0.0, le=100.0)
    simulate_lms_outage: bool = False


class SyncGradebookResponse(BaseModel):
    job_id: str
    resource_id: str
    tenant_id: str
    actor_id: str
    idempotency_key: str
    lms_provider: str
    student_hash: str
    score: float
    sync_status: str
    retry_count: int
    queued_for_retry: bool
    deduplicated: bool
    latency_ms: float
    created_at: float


def _to_response(res: StoredResource) -> LtiSyncResponse:
    p = res.payload
    return LtiSyncResponse(
        resource_id=res.resource_id,
        tenant_id=res.tenant_id,
        actor_id=res.actor_id,
        version=res.version,
        status=res.status,
        payload_sha256=res.payload_sha256,
        name=str(p["name"]),
        lms_provider=str(p.get("lms_provider", "canvas")),
        issuer=str(p.get("issuer", "https://canvas.instructure.com")),
        deployment_id=str(p.get("deployment_id", "dep-1")),
        ferpa_hash_student_ids=bool(p.get("ferpa_hash_student_ids", True)),
        created_at=res.created_at,
        updated_at=res.updated_at,
    )


class LtiSyncService:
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
                    job_id TEXT PRIMARY KEY,
                    tenant_id TEXT NOT NULL,
                    resource_id TEXT NOT NULL,
                    actor_id TEXT NOT NULL,
                    idempotency_key TEXT NOT NULL,
                    lms_provider TEXT NOT NULL,
                    student_hash TEXT NOT NULL,
                    score REAL NOT NULL,
                    sync_status TEXT NOT NULL,
                    retry_count INTEGER NOT NULL DEFAULT 0,
                    latency_ms REAL NOT NULL,
                    created_at REAL NOT NULL,
                    UNIQUE(tenant_id, resource_id, idempotency_key)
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
        request: LtiSyncCreateRequest,
    ) -> tuple[LtiSyncResponse, bool]:
        payload = {
            "name": request.name,
            "lms_provider": request.lms_provider,
            "issuer": request.issuer,
            "deployment_id": request.deployment_id,
            "ferpa_hash_student_ids": request.ferpa_hash_student_ids,
        }
        res, created = self.repo.create(
            tenant_id=tenant_id,
            actor_id=actor_id,
            idempotency_key=idempotency_key,
            payload=payload,
            units=1,
            cost_micro_usd=25,
        )
        return _to_response(res), created

    def list_active(self, *, tenant_id: str) -> list[LtiSyncResponse]:
        return [_to_response(r) for r in self.repo.list_active(tenant_id=tenant_id)]

    def get(self, *, tenant_id: str, resource_id: str) -> LtiSyncResponse:
        return _to_response(self.repo.get(tenant_id=tenant_id, resource_id=resource_id))

    def update(
        self,
        *,
        tenant_id: str,
        actor_id: str,
        resource_id: str,
        request: LtiSyncUpdateRequest,
    ) -> LtiSyncResponse:
        current = self.repo.get(tenant_id=tenant_id, resource_id=resource_id)
        payload = dict(current.payload)
        if request.lms_provider is not None:
            payload["lms_provider"] = request.lms_provider
        if request.ferpa_hash_student_ids is not None:
            payload["ferpa_hash_student_ids"] = request.ferpa_hash_student_ids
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

    def sync_gradebook(
        self,
        *,
        tenant_id: str,
        actor_id: str,
        resource_id: str,
        request: SyncGradebookRequest,
    ) -> SyncGradebookResponse:
        started = time.perf_counter()
        res = self.repo.get(tenant_id=tenant_id, resource_id=resource_id)
        payload = res.payload
        expected_issuer = str(payload.get("issuer", ""))
        lms_provider = str(payload.get("lms_provider", "canvas"))
        ferpa_hash_student_ids = bool(payload.get("ferpa_hash_student_ids", True))

        # Validate required LTI 1.3 launch claims and issuer match
        claims = request.lti_claims
        for claim in REQUIRED_LTI_CLAIMS:
            val = claims.get(claim)
            if val is None or (isinstance(val, str) and not val.strip()):
                raise R42DomainError(
                    status_code=400,
                    code="LTI_CLAIM_INVALID",
                    message="Invalid or missing LTI 1.3 launch claims",
                )
        if str(claims["iss"]) != expected_issuer:
            raise R42DomainError(
                status_code=400,
                code="LTI_CLAIM_INVALID",
                message="Invalid or missing LTI 1.3 launch claims",
            )

        # Idempotency check
        with self.repo._lock:
            existing = self.repo._conn.execute(
                f"""
                SELECT job_id, tenant_id, resource_id, actor_id, idempotency_key,
                       lms_provider, student_hash, score, sync_status, retry_count,
                       latency_ms, created_at
                FROM {DOMAIN_TABLE}
                WHERE tenant_id = ? AND resource_id = ? AND idempotency_key = ?
                """,
                (tenant_id, resource_id, request.idempotency_key),
            ).fetchone()
            if existing is not None:
                sync_status = str(existing["sync_status"])
                return SyncGradebookResponse(
                    job_id=str(existing["job_id"]),
                    resource_id=str(existing["resource_id"]),
                    tenant_id=str(existing["tenant_id"]),
                    actor_id=str(existing["actor_id"]),
                    idempotency_key=str(existing["idempotency_key"]),
                    lms_provider=str(existing["lms_provider"]),
                    student_hash=str(existing["student_hash"]),
                    score=float(existing["score"]),
                    sync_status=sync_status,
                    retry_count=int(existing["retry_count"]),
                    queued_for_retry=sync_status == "queued_for_retry",
                    deduplicated=True,
                    latency_ms=float(existing["latency_ms"]),
                    created_at=float(existing["created_at"]),
                )

            # FERPA/COPPA/GDPR student identifier minimization
            if ferpa_hash_student_ids:
                student_hash = hashlib.sha256(request.student_id.encode("utf-8")).hexdigest()
            else:
                student_hash = request.student_id

            if request.simulate_lms_outage:
                sync_status = "queued_for_retry"
                retry_count = 1
                queued_for_retry = True
            else:
                sync_status = "synced"
                retry_count = 0
                queued_for_retry = False

            now = time.time()
            latency_ms = round((time.perf_counter() - started) * 1000.0, 3)
            job_id = f"sync_{uuid.uuid4().hex[:16]}"

            self.repo._conn.execute(
                f"""
                INSERT INTO {DOMAIN_TABLE} (
                    job_id, tenant_id, resource_id, actor_id, idempotency_key,
                    lms_provider, student_hash, score, sync_status, retry_count,
                    latency_ms, created_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    job_id,
                    tenant_id,
                    resource_id,
                    actor_id,
                    request.idempotency_key,
                    lms_provider,
                    student_hash,
                    request.score,
                    sync_status,
                    retry_count,
                    latency_ms,
                    now,
                ),
            )
            event_data = {
                "job_id": job_id,
                "idempotency_key": request.idempotency_key,
                "lms_provider": lms_provider,
                "student_hash": student_hash,
                "score": request.score,
                "sync_status": sync_status,
                "retry_count": retry_count,
                "latency_ms": latency_ms,
            }
            if hasattr(self.repo, "_emit_outbox_locked"):
                self.repo._emit_outbox_locked(
                    tenant_id=tenant_id,
                    resource_id=resource_id,
                    action="gradebook_synced"
                    if not queued_for_retry
                    else "gradebook_queued_for_retry",
                    data=event_data,
                )
            self.repo._conn.commit()

        return SyncGradebookResponse(
            job_id=job_id,
            resource_id=resource_id,
            tenant_id=tenant_id,
            actor_id=actor_id,
            idempotency_key=request.idempotency_key,
            lms_provider=lms_provider,
            student_hash=student_hash,
            score=request.score,
            sync_status=sync_status,
            retry_count=retry_count,
            queued_for_retry=queued_for_retry,
            deduplicated=False,
            latency_ms=latency_ms,
            created_at=now,
        )

    def list_retry_queue(self, *, tenant_id: str, resource_id: str) -> list[dict[str, Any]]:
        self.repo.get(tenant_id=tenant_id, resource_id=resource_id)
        with self.repo._lock:
            rows = self.repo._conn.execute(
                f"""
                SELECT job_id, tenant_id, resource_id, actor_id, idempotency_key,
                       lms_provider, student_hash, score, sync_status, retry_count,
                       latency_ms, created_at
                FROM {DOMAIN_TABLE}
                WHERE tenant_id = ? AND resource_id = ? AND sync_status = 'queued_for_retry'
                ORDER BY created_at ASC
                """,
                (tenant_id, resource_id),
            ).fetchall()
        return [
            {
                "job_id": str(r["job_id"]),
                "tenant_id": str(r["tenant_id"]),
                "resource_id": str(r["resource_id"]),
                "actor_id": str(r["actor_id"]),
                "idempotency_key": str(r["idempotency_key"]),
                "lms_provider": str(r["lms_provider"]),
                "student_hash": str(r["student_hash"]),
                "score": float(r["score"]),
                "sync_status": str(r["sync_status"]),
                "retry_count": int(r["retry_count"]),
                "latency_ms": float(r["latency_ms"]),
                "created_at": float(r["created_at"]),
            }
            for r in rows
        ]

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


_SERVICE: LtiSyncService | None = None
_SERVICE_LOCK = threading.Lock()


def get_f69_service(db_path: str | None = None) -> LtiSyncService:
    global _SERVICE
    with _SERVICE_LOCK:
        if _SERVICE is None or (db_path is not None and _SERVICE.repo.db_path != db_path):
            _SERVICE = LtiSyncService(db_path=db_path)
        return _SERVICE


def reset_f69_service() -> None:
    global _SERVICE
    with _SERVICE_LOCK:
        _SERVICE = None
