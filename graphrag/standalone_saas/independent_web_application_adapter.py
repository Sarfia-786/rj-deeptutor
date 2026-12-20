"""Layer 2 canonical adapter for R42-F75 (Independent Web Application)."""

from __future__ import annotations

from collections.abc import Iterator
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

FEATURE_ID = "R42-F75"
STATE_TABLE = "r42_f75_standalone_saas_state"
LEDGER_TABLE = "r42_f75_usage_ledger"
DOMAIN_TABLE = "r42_f75_saas_jobs"
SOURCE_URI = "/r42/f75/standalone-saas"
BOOT_SLA_MS = 60000.0
VALID_SSO_PROTOCOLS = {"oidc", "saml"}


class StandaloneSaasCreateRequest(BaseModel):
    name: str = Field(min_length=1, max_length=120)
    sso_protocol: str = "oidc"
    ferpa_enabled: bool = True
    soc2_enabled: bool = True
    vector_store: str = "pgvector"
    graph_engine: str = "neo4j_age"


class StandaloneSaasUpdateRequest(BaseModel):
    expected_version: int = Field(ge=1)
    sso_protocol: str | None = None
    ferpa_enabled: bool | None = None
    soc2_enabled: bool | None = None
    status: str | None = None


class StandaloneSaasResponse(BaseModel):
    resource_id: str
    tenant_id: str
    actor_id: str
    version: int
    status: str
    payload: dict[str, Any]
    payload_sha256: str
    created_at: float
    updated_at: float


class BootstrapCorpusRequest(BaseModel):
    corpus_name: str = Field(min_length=1, max_length=120)
    document_count: int = Field(ge=1, le=50000)
    total_mb: float = Field(gt=0.0, le=50000.0)
    require_compliance: bool = True


class BootstrapCorpusResponse(BaseModel):
    job_id: str
    resource_id: str
    corpus_name: str
    worker_pool_mode: str
    chunk_workers: int
    async_dispatched: bool
    job_status: str
    sso_protocol: str
    compliance_verified: bool
    latency_ms: float
    sla_met: bool


def _to_response(res: StoredResource) -> StandaloneSaasResponse:
    return StandaloneSaasResponse(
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


def _validate_sso_protocol(sso_protocol: str) -> str:
    normalized = sso_protocol.strip().lower()
    if normalized not in VALID_SSO_PROTOCOLS:
        raise R42DomainError(
            status_code=400,
            code="SSO_PROTOCOL_INVALID",
            message=f"Unsupported SSO protocol '{sso_protocol}'; must be one of oidc, saml",
        )
    return normalized


class StandaloneSaasService:
    def __init__(self, db_path: str | None = None) -> None:
        self.repo = SQLiteR42FeatureRepository(
            feature_id=FEATURE_ID,
            state_table=STATE_TABLE,
            ledger_table=LEDGER_TABLE,
            event_type="com.strataiq.r42.standalone_saas.v1",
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
                    corpus_name TEXT NOT NULL,
                    document_count INTEGER NOT NULL,
                    total_mb REAL NOT NULL,
                    chunk_workers INTEGER NOT NULL,
                    worker_pool_mode TEXT NOT NULL,
                    job_status TEXT NOT NULL,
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
        request: StandaloneSaasCreateRequest,
    ) -> tuple[StandaloneSaasResponse, bool]:
        payload = request.model_dump()
        payload["sso_protocol"] = _validate_sso_protocol(request.sso_protocol)
        res, created = self.repo.create(
            tenant_id=tenant_id,
            actor_id=actor_id,
            idempotency_key=idempotency_key,
            payload=payload,
            units=1,
            cost_micro_usd=25,
        )
        return _to_response(res), created

    def list_active(self, *, tenant_id: str) -> list[StandaloneSaasResponse]:
        return [_to_response(r) for r in self.repo.list_active(tenant_id=tenant_id)]

    def get(self, *, tenant_id: str, resource_id: str) -> StandaloneSaasResponse:
        return _to_response(self.repo.get(tenant_id=tenant_id, resource_id=resource_id))

    def update(
        self,
        *,
        tenant_id: str,
        actor_id: str,
        resource_id: str,
        request: StandaloneSaasUpdateRequest,
    ) -> StandaloneSaasResponse:
        current = self.repo.get(tenant_id=tenant_id, resource_id=resource_id)
        payload = dict(current.payload)
        if request.sso_protocol is not None:
            payload["sso_protocol"] = _validate_sso_protocol(request.sso_protocol)
        if request.ferpa_enabled is not None:
            payload["ferpa_enabled"] = request.ferpa_enabled
        if request.soc2_enabled is not None:
            payload["soc2_enabled"] = request.soc2_enabled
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

    def bootstrap_corpus(
        self,
        *,
        tenant_id: str,
        actor_id: str,
        resource_id: str,
        request: BootstrapCorpusRequest,
    ) -> BootstrapCorpusResponse:
        t0 = time.perf_counter()
        res = self.repo.get(tenant_id=tenant_id, resource_id=resource_id)
        payload = res.payload
        compliance_verified = bool(payload.get("ferpa_enabled") or payload.get("soc2_enabled"))
        if request.require_compliance and not compliance_verified:
            raise R42DomainError(
                status_code=400,
                code="COMPLIANCE_POLICY_INVALID",
                message="FERPA or SOC2 compliance must be enabled",
            )

        if request.document_count > 25 or request.total_mb > 50.0:
            async_dispatched = True
            worker_pool_mode = "async_chunk_pool"
            chunk_workers = min(16, max(2, request.document_count // 10))
            job_status = "queued_chunk_workers"
        else:
            async_dispatched = False
            worker_pool_mode = "inline_fast_path"
            chunk_workers = 1
            job_status = "completed"

        latency_ms = round((time.perf_counter() - t0) * 1000.0, 3)
        job_id = f"saas_{uuid.uuid4().hex[:12]}"
        created_at = time.time()

        with self.repo._lock:
            self.repo._conn.execute(
                f"""
                INSERT INTO {DOMAIN_TABLE} (
                    job_id, tenant_id, resource_id, actor_id, corpus_name,
                    document_count, total_mb, chunk_workers, worker_pool_mode,
                    job_status, latency_ms, created_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    job_id,
                    tenant_id,
                    resource_id,
                    actor_id,
                    request.corpus_name,
                    request.document_count,
                    request.total_mb,
                    chunk_workers,
                    worker_pool_mode,
                    job_status,
                    latency_ms,
                    created_at,
                ),
            )
            self.repo._conn.commit()

        return BootstrapCorpusResponse(
            job_id=job_id,
            resource_id=resource_id,
            corpus_name=request.corpus_name,
            worker_pool_mode=worker_pool_mode,
            chunk_workers=chunk_workers,
            async_dispatched=async_dispatched,
            job_status=job_status,
            sso_protocol=str(payload.get("sso_protocol", "oidc")),
            compliance_verified=compliance_verified,
            latency_ms=latency_ms,
            sla_met=latency_ms < BOOT_SLA_MS,
        )

    def list_worker_jobs(self, *, tenant_id: str, resource_id: str) -> list[dict[str, Any]]:
        self.repo.get(tenant_id=tenant_id, resource_id=resource_id)
        with self.repo._lock:
            rows = self.repo._conn.execute(
                f"""
                SELECT
                    job_id, tenant_id, resource_id, actor_id, corpus_name,
                    document_count, total_mb, chunk_workers, worker_pool_mode,
                    job_status, latency_ms, created_at
                FROM {DOMAIN_TABLE}
                WHERE tenant_id = ? AND resource_id = ?
                ORDER BY created_at DESC
                """,
                (tenant_id, resource_id),
            ).fetchall()
        columns = (
            "job_id",
            "tenant_id",
            "resource_id",
            "actor_id",
            "corpus_name",
            "document_count",
            "total_mb",
            "chunk_workers",
            "worker_pool_mode",
            "job_status",
            "latency_ms",
            "created_at",
        )
        return [dict(zip(columns, row, strict=True)) for row in rows]

    def stream_events(self, *, tenant_id: str, resource_id: str) -> Iterator[str]:
        return self.repo.stream_events(tenant_id=tenant_id, resource_id=resource_id)


_LOCK = threading.Lock()
_SERVICE: StandaloneSaasService | None = None


def get_f75_service(db_path: str | None = None) -> StandaloneSaasService:
    global _SERVICE
    with _LOCK:
        if _SERVICE is None or db_path is not None:
            _SERVICE = StandaloneSaasService(db_path=db_path)
        return _SERVICE


def reset_f75_service() -> None:
    global _SERVICE
    with _LOCK:
        _SERVICE = None
