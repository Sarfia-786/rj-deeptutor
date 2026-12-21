"""Layer 2 canonical adapter for R42-F67 (R41 Open-Notebook Deep-Synthesis Hook)."""

from __future__ import annotations

from collections.abc import Iterator
import json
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

FEATURE_ID = "R42-F67"
STATE_TABLE = "r42_f67_notebook_hook_state"
LEDGER_TABLE = "r42_f67_usage_ledger"
DOMAIN_TABLE = "r42_f67_notebook_syntheses"
SOURCE_URI = "/r42/f67/notebook-hook"
UPDATE_SLA_MS = 1000.0
LARGE_PDF_PAGES_THRESHOLD = 50
LARGE_TEXT_CHARS_THRESHOLD = 50000


class NotebookHookCreateRequest(BaseModel):
    name: str = Field(min_length=1, max_length=120)
    allowed_notebook_roles: list[str] = Field(
        default_factory=lambda: ["notebook_editor", "admin", "owner"]
    )
    chunk_size_pages: int = Field(default=25, ge=5, le=200)


class NotebookHookUpdateRequest(BaseModel):
    expected_version: int = Field(ge=1)
    allowed_notebook_roles: list[str] | None = None
    chunk_size_pages: int | None = Field(default=None, ge=5, le=200)
    status: str | None = None


class NotebookHookResponse(BaseModel):
    resource_id: str
    tenant_id: str
    actor_id: str
    version: int
    status: str
    payload: dict[str, Any]
    payload_sha256: str
    created_at: float
    updated_at: float


class SynthesizeNotebookRequest(BaseModel):
    notebook_id: str = Field(min_length=1, max_length=120)
    sources: list[str] = Field(min_length=1, max_length=100)
    source_pages: int = Field(default=10, ge=1, le=5000)


class SynthesizeNotebookResponse(BaseModel):
    synthesis_id: str
    resource_id: str
    notebook_id: str
    entities: list[str]
    causal_edges: list[dict[str, str]]
    async_stream_mode: bool
    progress_chunks: int
    latency_ms: float
    sla_met: bool


def _to_response(res: StoredResource) -> NotebookHookResponse:
    return NotebookHookResponse(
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


def _extract_entities_and_edges(sources: list[str]) -> tuple[list[str], list[dict[str, str]]]:
    entities: list[str] = []
    seen: set[str] = set()
    edges: list[dict[str, str]] = []
    for src in sources:
        tokens = re.findall(r"[A-Z][a-zA-Z0-9_-]{2,}", src)
        local: list[str] = []
        for tok in tokens:
            if tok not in local:
                local.append(tok)
            if tok not in seen:
                seen.add(tok)
                entities.append(tok)
        for i in range(len(local) - 1):
            edges.append(
                {"source": local[i], "target": local[i + 1], "relation": "co_occurs_causal"}
            )
    return entities, edges


class NotebookHookService:
    def __init__(self, db_path: str | None = None) -> None:
        self.repo = SQLiteR42FeatureRepository(
            feature_id=FEATURE_ID,
            state_table=STATE_TABLE,
            ledger_table=LEDGER_TABLE,
            event_type="com.strataiq.r42.notebook_hook.v1",
            source_uri=SOURCE_URI,
            db_path=db_path,
        )
        self._ensure_domain_table()

    def _ensure_domain_table(self) -> None:
        with self.repo._lock:
            self.repo._conn.execute(
                f"""
                CREATE TABLE IF NOT EXISTS {DOMAIN_TABLE} (
                    synthesis_id TEXT PRIMARY KEY,
                    tenant_id TEXT NOT NULL,
                    resource_id TEXT NOT NULL,
                    actor_id TEXT NOT NULL,
                    notebook_id TEXT NOT NULL,
                    entities_json TEXT NOT NULL,
                    edges_json TEXT NOT NULL,
                    async_stream_mode INTEGER NOT NULL DEFAULT 0,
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
        request: NotebookHookCreateRequest,
    ) -> tuple[NotebookHookResponse, bool]:
        res, created = self.repo.create(
            tenant_id=tenant_id,
            actor_id=actor_id,
            idempotency_key=idempotency_key,
            payload=request.model_dump(),
            units=1,
            cost_micro_usd=25,
        )
        return _to_response(res), created

    def list_active(self, *, tenant_id: str) -> list[NotebookHookResponse]:
        return [_to_response(r) for r in self.repo.list_active(tenant_id=tenant_id)]

    def get(self, *, tenant_id: str, resource_id: str) -> NotebookHookResponse:
        return _to_response(self.repo.get(tenant_id=tenant_id, resource_id=resource_id))

    def update(
        self,
        *,
        tenant_id: str,
        actor_id: str,
        resource_id: str,
        request: NotebookHookUpdateRequest,
    ) -> NotebookHookResponse:
        current = self.repo.get(tenant_id=tenant_id, resource_id=resource_id)
        payload = dict(current.payload)
        if request.allowed_notebook_roles is not None:
            payload["allowed_notebook_roles"] = request.allowed_notebook_roles
        if request.chunk_size_pages is not None:
            payload["chunk_size_pages"] = request.chunk_size_pages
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

    def synthesize_notebook(
        self,
        *,
        tenant_id: str,
        actor_id: str,
        actor_roles: tuple[str, ...] | list[str],
        resource_id: str,
        request: SynthesizeNotebookRequest,
    ) -> SynthesizeNotebookResponse:
        t0 = time.perf_counter()
        res = self.repo.get(tenant_id=tenant_id, resource_id=resource_id)
        allowed = set(
            res.payload.get("allowed_notebook_roles", ["notebook_editor", "admin", "owner"])
        )
        if not (set(actor_roles) & allowed):
            raise R42DomainError(
                status_code=403,
                code="NOTEBOOK_ACL_DENIED",
                message="R22 notebook ACL role required for deep synthesis",
            )

        total_chars = sum(len(s) for s in request.sources)
        async_stream = (
            request.source_pages > LARGE_PDF_PAGES_THRESHOLD
            or total_chars > LARGE_TEXT_CHARS_THRESHOLD
        )
        chunk_size = max(1, int(res.payload.get("chunk_size_pages", 25)))
        progress_chunks = (request.source_pages + chunk_size - 1) // chunk_size

        entities, edges = _extract_entities_and_edges(request.sources)
        latency_ms = round((time.perf_counter() - t0) * 1000.0, 3)
        synthesis_id = f"nb_{uuid.uuid4().hex[:12]}"

        with self.repo._lock:
            self.repo._conn.execute(
                f"""
                INSERT INTO {DOMAIN_TABLE} (
                    synthesis_id, tenant_id, resource_id, actor_id, notebook_id,
                    entities_json, edges_json, async_stream_mode, latency_ms, created_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    synthesis_id,
                    tenant_id,
                    resource_id,
                    actor_id,
                    request.notebook_id,
                    json.dumps(entities),
                    json.dumps(edges),
                    int(async_stream),
                    latency_ms,
                    time.time(),
                ),
            )
            self.repo._conn.commit()

        return SynthesizeNotebookResponse(
            synthesis_id=synthesis_id,
            resource_id=resource_id,
            notebook_id=request.notebook_id,
            entities=entities,
            causal_edges=edges,
            async_stream_mode=async_stream,
            progress_chunks=progress_chunks,
            latency_ms=latency_ms,
            sla_met=latency_ms < UPDATE_SLA_MS,
        )

    def stream_events(self, *, tenant_id: str, resource_id: str) -> Iterator[str]:
        return self.repo.stream_events(tenant_id=tenant_id, resource_id=resource_id)


_LOCK = threading.Lock()
_SERVICE: NotebookHookService | None = None


def get_f67_service(db_path: str | None = None) -> NotebookHookService:
    global _SERVICE
    with _LOCK:
        if _SERVICE is None or db_path is not None:
            _SERVICE = NotebookHookService(db_path=db_path)
        return _SERVICE


def reset_f67_service() -> None:
    global _SERVICE
    with _LOCK:
        _SERVICE = None
