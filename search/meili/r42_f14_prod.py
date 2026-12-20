"""R42-F14: R24 Hybrid Lexical-Vector Search Adapter production service (OWN-07)."""

from __future__ import annotations

from collections.abc import Iterator
from typing import Any

from pydantic import BaseModel, Field

from core.r42_prod_runtime import (
    SQLiteR42FeatureRepository,
    StoredResource,
    compute_sha256_hex,
)

FEATURE_ID = "R42-F14"
STATE_TABLE = "rj_deeptutor_search_sync_checkpoints_f14"
LEDGER_TABLE = "rj_deeptutor_search_f14_usage_ledger"
EVENT_TYPE = "com.strataiq.r42.r24_hybrid_lexical_vector_search_adapter.v1"
SOURCE_URI = "/api/v2/rj_deeptutor/r24-hybrid-lexical-vector-search-adapter"


class HybridHitInput(BaseModel):
    doc_id: str = Field(min_length=1, max_length=128)
    bm25_rank: int = Field(ge=1, le=10000)
    ann_rank: int = Field(ge=1, le=10000)


class HybridSearchCreateRequest(BaseModel):
    index_name: str = Field(min_length=1, max_length=128)
    checkpoint_seq: int = Field(ge=1)
    lexical_weight: float = Field(default=0.5, ge=0.0, le=1.0)
    rrf_k: int = Field(default=60, ge=1, le=500)
    hits: list[HybridHitInput] = Field(min_length=1, max_length=256)


class HybridSearchUpdateRequest(BaseModel):
    expected_version: int = Field(ge=1)
    checkpoint_seq: int | None = Field(default=None, ge=1)
    lexical_weight: float | None = Field(default=None, ge=0.0, le=1.0)
    hits: list[HybridHitInput] | None = Field(default=None, min_length=1, max_length=256)
    status: str | None = Field(default=None, pattern="^(synced|reindexing|degraded)$")


class HybridSearchResponse(BaseModel):
    resource_id: str
    tenant_id: str
    actor_id: str
    version: int
    status: str
    index_name: str
    checkpoint_seq: int
    lexical_weight: float
    fused_hits: list[dict[str, Any]]
    audit_checksum: str
    created_at: float
    updated_at: float


def _fuse_hits(
    hits: list[dict[str, Any]], lexical_weight: float, rrf_k: int
) -> list[dict[str, Any]]:
    vec_weight = 1.0 - lexical_weight
    fused: list[dict[str, Any]] = []
    for h in hits:
        score = (lexical_weight / (rrf_k + int(h["bm25_rank"]))) + (
            vec_weight / (rrf_k + int(h["ann_rank"]))
        )
        fused.append(
            {
                "doc_id": str(h["doc_id"]),
                "bm25_rank": int(h["bm25_rank"]),
                "ann_rank": int(h["ann_rank"]),
                "fused_score": round(score, 8),
            }
        )
    fused.sort(key=lambda item: (-item["fused_score"], item["doc_id"]))
    return fused


class F14HybridSearchService:
    def __init__(self, repo: SQLiteR42FeatureRepository | None = None) -> None:
        self.repo = repo or SQLiteR42FeatureRepository(
            feature_id=FEATURE_ID,
            state_table=STATE_TABLE,
            ledger_table=LEDGER_TABLE,
            event_type=EVENT_TYPE,
            source_uri=SOURCE_URI,
        )

    @staticmethod
    def _to_response(res: StoredResource) -> HybridSearchResponse:
        p = res.payload
        return HybridSearchResponse(
            resource_id=res.resource_id,
            tenant_id=res.tenant_id,
            actor_id=res.actor_id,
            version=res.version,
            status=res.status,
            index_name=str(p["index_name"]),
            checkpoint_seq=int(p["checkpoint_seq"]),
            lexical_weight=float(p["lexical_weight"]),
            fused_hits=list(p["fused_hits"]),
            audit_checksum=str(p["audit_checksum"]),
            created_at=res.created_at,
            updated_at=res.updated_at,
        )

    def create_checkpoint(
        self,
        *,
        tenant_id: str,
        actor_id: str,
        idempotency_key: str,
        request: HybridSearchCreateRequest,
    ) -> tuple[HybridSearchResponse, bool]:
        hit_dicts = [h.model_dump() for h in request.hits]
        fused = _fuse_hits(hit_dicts, request.lexical_weight, request.rrf_k)
        checksum = compute_sha256_hex(
            {
                "tenant_id": tenant_id,
                "index_name": request.index_name,
                "checkpoint_seq": request.checkpoint_seq,
                "fused_hits": fused,
            }
        )
        payload = {
            "index_name": request.index_name,
            "checkpoint_seq": request.checkpoint_seq,
            "lexical_weight": request.lexical_weight,
            "rrf_k": request.rrf_k,
            "hits": hit_dicts,
            "fused_hits": fused,
            "audit_checksum": checksum,
        }
        res, created = self.repo.create(
            tenant_id=tenant_id,
            actor_id=actor_id,
            idempotency_key=idempotency_key,
            payload=payload,
            units=max(1, len(fused)),
            cost_micro_usd=max(1, len(fused)) * 85,
            status="synced",
        )
        return self._to_response(res), created

    def list_checkpoints(self, *, tenant_id: str) -> list[HybridSearchResponse]:
        return [self._to_response(r) for r in self.repo.list_active(tenant_id=tenant_id)]

    def get_checkpoint(self, *, tenant_id: str, resource_id: str) -> HybridSearchResponse:
        return self._to_response(self.repo.get(tenant_id=tenant_id, resource_id=resource_id))

    def update_checkpoint(
        self,
        *,
        tenant_id: str,
        actor_id: str,
        resource_id: str,
        request: HybridSearchUpdateRequest,
    ) -> HybridSearchResponse:
        current = self.repo.get(tenant_id=tenant_id, resource_id=resource_id)
        hit_dicts = (
            [h.model_dump() for h in request.hits]
            if request.hits is not None
            else list(current.payload["hits"])
        )
        lw = (
            request.lexical_weight
            if request.lexical_weight is not None
            else float(current.payload["lexical_weight"])
        )
        seq = (
            request.checkpoint_seq
            if request.checkpoint_seq is not None
            else int(current.payload["checkpoint_seq"])
        )
        fused = _fuse_hits(hit_dicts, lw, int(current.payload["rrf_k"]))
        checksum = compute_sha256_hex(
            {
                "tenant_id": tenant_id,
                "index_name": current.payload["index_name"],
                "checkpoint_seq": seq,
                "fused_hits": fused,
            }
        )
        res = self.repo.update(
            tenant_id=tenant_id,
            actor_id=actor_id,
            resource_id=resource_id,
            expected_version=request.expected_version,
            payload_updates={
                "checkpoint_seq": seq,
                "lexical_weight": lw,
                "hits": hit_dicts,
                "fused_hits": fused,
                "audit_checksum": checksum,
            },
            status=request.status,
            units=max(1, len(fused)),
            cost_micro_usd=max(1, len(fused)) * 45,
        )
        return self._to_response(res)

    def delete_checkpoint(
        self, *, tenant_id: str, actor_id: str, resource_id: str
    ) -> dict[str, Any]:
        return self.repo.soft_delete(
            tenant_id=tenant_id, actor_id=actor_id, resource_id=resource_id
        )

    def healthz(self, *, tenant_id: str) -> dict[str, Any]:
        return self.repo.healthz(tenant_id=tenant_id)

    def get_ledger_summary(self, *, tenant_id: str) -> dict[str, Any]:
        return self.repo.ledger_summary(tenant_id=tenant_id)

    def stream_checkpoint_events(self, *, tenant_id: str, resource_id: str) -> Iterator[str]:
        return self.repo.stream_events(tenant_id=tenant_id, resource_id=resource_id)


_DEFAULT_SERVICE: F14HybridSearchService | None = None


def get_f14_service() -> F14HybridSearchService:
    global _DEFAULT_SERVICE
    if _DEFAULT_SERVICE is None:
        _DEFAULT_SERVICE = F14HybridSearchService()
    return _DEFAULT_SERVICE


def reset_f14_service(
    db_path: str | None = None, *, rate_limit_max: int = 120
) -> F14HybridSearchService:
    global _DEFAULT_SERVICE
    _DEFAULT_SERVICE = F14HybridSearchService(
        SQLiteR42FeatureRepository(
            feature_id=FEATURE_ID,
            state_table=STATE_TABLE,
            ledger_table=LEDGER_TABLE,
            event_type=EVENT_TYPE,
            source_uri=SOURCE_URI,
            db_path=db_path,
            rate_limit_max=rate_limit_max,
        )
    )
    return _DEFAULT_SERVICE
