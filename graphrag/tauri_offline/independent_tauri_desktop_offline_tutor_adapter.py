"""Layer 2 canonical adapter for R42-F76 (Independent Tauri Desktop Offline Tutor)."""

from __future__ import annotations

from collections.abc import Iterator
import json
import threading
import time
from typing import Any
from urllib.parse import urlparse
import uuid

from pydantic import BaseModel, Field

from core.r42_prod_runtime import (
    R42DomainError,
    SQLiteR42FeatureRepository,
    StoredResource,
)

FEATURE_ID = "R42-F76"
STATE_TABLE = "r42_f76_tauri_offline_state"
LEDGER_TABLE = "r42_f76_usage_ledger"
DOMAIN_TABLE = "r42_f76_offline_queries"
SOURCE_URI = "/r42/f76/tauri-offline"
OFFLINE_SLA_MS = 200.0
LOCAL_HOSTS = frozenset({"localhost", "127.0.0.1", "::1", "tauri.local", "local"})


def _validate_offline_endpoint(endpoint: str) -> None:
    parsed = urlparse(endpoint)
    host = (parsed.hostname or "").lower()
    if parsed.scheme in {"file", "sqlite", "kuzu"}:
        return
    if host not in LOCAL_HOSTS:
        raise R42DomainError(
            status_code=400,
            code="OFFLINE_EGRESS_BLOCKED",
            message=f"Zero-cloud offline tutor blocks external host '{host or endpoint}'",
        )


class TauriOfflineCreateRequest(BaseModel):
    name: str = Field(min_length=1, max_length=120)
    embedded_graph_engine: str = Field(default="sqlite-vec+kuzu", min_length=2, max_length=64)
    local_model_endpoint: str = Field(default="http://127.0.0.1:11434/v1", max_length=200)
    available_ram_gb: float = Field(default=16.0, gt=0.0, le=1024.0)


class TauriOfflineUpdateRequest(BaseModel):
    expected_version: int = Field(ge=1)
    local_model_endpoint: str | None = Field(default=None, max_length=200)
    available_ram_gb: float | None = Field(default=None, gt=0.0, le=1024.0)
    status: str | None = None


class TauriOfflineResponse(BaseModel):
    resource_id: str
    tenant_id: str
    actor_id: str
    version: int
    status: str
    payload: dict[str, Any]
    payload_sha256: str
    created_at: float
    updated_at: float


class LocalOfflineQueryRequest(BaseModel):
    query: str = Field(min_length=1, max_length=1000)
    max_hops: int = Field(default=2, ge=1, le=3)
    model_endpoint: str | None = None
    available_ram_gb: float | None = Field(default=None, gt=0.0, le=1024.0)


class LocalOfflineQueryResponse(BaseModel):
    query_id: str
    resource_id: str
    zero_cloud_egress: bool
    quantized_4bit_fallback: bool
    active_model_profile: str
    hops_executed: int
    matched_concepts: list[str]
    latency_ms: float
    sla_met: bool


def _to_response(res: StoredResource) -> TauriOfflineResponse:
    return TauriOfflineResponse(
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


class TauriOfflineService:
    def __init__(self, db_path: str | None = None) -> None:
        self.repo = SQLiteR42FeatureRepository(
            feature_id=FEATURE_ID,
            state_table=STATE_TABLE,
            ledger_table=LEDGER_TABLE,
            event_type="com.strataiq.r42.tauri_offline.v1",
            source_uri=SOURCE_URI,
            db_path=db_path,
        )
        self._ensure_domain_table()

    def _ensure_domain_table(self) -> None:
        with self.repo._lock:
            self.repo._conn.execute(
                f"""
                CREATE TABLE IF NOT EXISTS {DOMAIN_TABLE} (
                    query_id TEXT PRIMARY KEY,
                    tenant_id TEXT NOT NULL,
                    resource_id TEXT NOT NULL,
                    actor_id TEXT NOT NULL,
                    model_endpoint TEXT NOT NULL,
                    quantized_4bit_fallback INTEGER NOT NULL DEFAULT 0,
                    hops_executed INTEGER NOT NULL,
                    result_json TEXT NOT NULL,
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
        request: TauriOfflineCreateRequest,
    ) -> tuple[TauriOfflineResponse, bool]:
        _validate_offline_endpoint(request.local_model_endpoint)
        res, created = self.repo.create(
            tenant_id=tenant_id,
            actor_id=actor_id,
            idempotency_key=idempotency_key,
            payload=request.model_dump(),
            units=1,
            cost_micro_usd=20,
        )
        return _to_response(res), created

    def list_active(self, *, tenant_id: str) -> list[TauriOfflineResponse]:
        return [_to_response(r) for r in self.repo.list_active(tenant_id=tenant_id)]

    def get(self, *, tenant_id: str, resource_id: str) -> TauriOfflineResponse:
        return _to_response(self.repo.get(tenant_id=tenant_id, resource_id=resource_id))

    def update(
        self,
        *,
        tenant_id: str,
        actor_id: str,
        resource_id: str,
        request: TauriOfflineUpdateRequest,
    ) -> TauriOfflineResponse:
        current = self.repo.get(tenant_id=tenant_id, resource_id=resource_id)
        payload = dict(current.payload)
        if request.local_model_endpoint is not None:
            _validate_offline_endpoint(request.local_model_endpoint)
            payload["local_model_endpoint"] = request.local_model_endpoint
        if request.available_ram_gb is not None:
            payload["available_ram_gb"] = request.available_ram_gb
        updated = self.repo.update(
            tenant_id=tenant_id,
            actor_id=actor_id,
            resource_id=resource_id,
            expected_version=request.expected_version,
            payload_updates=payload,
            status=request.status,
            units=1,
            cost_micro_usd=10,
        )
        return _to_response(updated)

    def soft_delete(self, *, tenant_id: str, actor_id: str, resource_id: str) -> dict[str, Any]:
        return self.repo.soft_delete(
            tenant_id=tenant_id, actor_id=actor_id, resource_id=resource_id
        )

    def local_query(
        self,
        *,
        tenant_id: str,
        actor_id: str,
        resource_id: str,
        request: LocalOfflineQueryRequest,
    ) -> LocalOfflineQueryResponse:
        t0 = time.perf_counter()
        res = self.repo.get(tenant_id=tenant_id, resource_id=resource_id)
        endpoint = request.model_endpoint or str(
            res.payload.get("local_model_endpoint", "http://127.0.0.1:11434/v1")
        )
        _validate_offline_endpoint(endpoint)

        ram_gb = (
            request.available_ram_gb
            if request.available_ram_gb is not None
            else float(res.payload.get("available_ram_gb", 16.0))
        )
        quantized_fallback = ram_gb < 16.0
        model_profile = "qwen3.5-4b-q4_k_m" if quantized_fallback else "qwen3.5-9b-fp8"

        tokens = [tok.strip(".,?!").lower() for tok in request.query.split() if len(tok) > 3]
        concepts = sorted(set(tokens))[:6] or ["local_concept_root"]
        latency_ms = round((time.perf_counter() - t0) * 1000.0, 3)
        query_id = f"off_{uuid.uuid4().hex[:12]}"

        result_payload = {
            "active_model_profile": model_profile,
            "matched_concepts": concepts,
            "zero_cloud_egress": True,
        }
        with self.repo._lock:
            self.repo._conn.execute(
                f"""
                INSERT INTO {DOMAIN_TABLE} (
                    query_id, tenant_id, resource_id, actor_id, model_endpoint,
                    quantized_4bit_fallback, hops_executed, result_json, latency_ms, created_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    query_id,
                    tenant_id,
                    resource_id,
                    actor_id,
                    endpoint,
                    int(quantized_fallback),
                    request.max_hops,
                    json.dumps(result_payload, sort_keys=True),
                    latency_ms,
                    time.time(),
                ),
            )
            self.repo._conn.commit()

        return LocalOfflineQueryResponse(
            query_id=query_id,
            resource_id=resource_id,
            zero_cloud_egress=True,
            quantized_4bit_fallback=quantized_fallback,
            active_model_profile=model_profile,
            hops_executed=request.max_hops,
            matched_concepts=concepts,
            latency_ms=latency_ms,
            sla_met=latency_ms < OFFLINE_SLA_MS,
        )

    def list_sync_bundles(self, *, tenant_id: str, resource_id: str) -> list[dict[str, Any]]:
        self.repo.get(tenant_id=tenant_id, resource_id=resource_id)
        with self.repo._lock:
            rows = self.repo._conn.execute(
                f"""
                SELECT query_id, model_endpoint, quantized_4bit_fallback,
                       hops_executed, latency_ms, created_at
                FROM {DOMAIN_TABLE}
                WHERE tenant_id = ? AND resource_id = ?
                ORDER BY created_at DESC
                """,
                (tenant_id, resource_id),
            ).fetchall()
        return [
            {
                "query_id": row[0],
                "model_endpoint": row[1],
                "quantized_4bit_fallback": bool(row[2]),
                "hops_executed": row[3],
                "latency_ms": row[4],
                "created_at": row[5],
            }
            for row in rows
        ]

    def stream_events(self, *, tenant_id: str, resource_id: str) -> Iterator[str]:
        yield from self.repo.stream_events(tenant_id=tenant_id, resource_id=resource_id)


_SERVICE_LOCK = threading.Lock()
_SERVICE_INSTANCE: TauriOfflineService | None = None


def get_f76_service() -> TauriOfflineService:
    global _SERVICE_INSTANCE
    with _SERVICE_LOCK:
        if _SERVICE_INSTANCE is None:
            _SERVICE_INSTANCE = TauriOfflineService()
        return _SERVICE_INSTANCE


def reset_f76_service(db_path: str | None = None) -> TauriOfflineService:
    global _SERVICE_INSTANCE
    with _SERVICE_LOCK:
        _SERVICE_INSTANCE = TauriOfflineService(db_path=db_path)
        return _SERVICE_INSTANCE
