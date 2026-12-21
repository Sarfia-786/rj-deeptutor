"""Pydantic schemas for R42-F06 Temporal Knowledge-Graph Versioning (OWN-08)."""

from __future__ import annotations

from typing import Any

from pydantic import BaseModel, Field


class RankCandidateInput(BaseModel):
    node_id: str = Field(min_length=1, max_length=128)
    lexical_rank: int = Field(ge=1, le=10000)
    vector_rank: int = Field(ge=1, le=10000)
    bit_index: int = Field(default=0, ge=0, le=63)
    estimated_bytes: int = Field(default=1024, ge=1, le=536870912)
    tags: list[str] = Field(default_factory=list)


class TemporalSnapshotCreateRequest(BaseModel):
    graph_id: str = Field(min_length=1, max_length=128)
    valid_from_epoch: float = Field(ge=0.0)
    valid_to_epoch: float | None = Field(default=None, ge=0.0)
    candidates: list[RankCandidateInput] = Field(min_length=1, max_length=256)
    rrf_k: int = Field(default=60, ge=1, le=500)


class TemporalSnapshotUpdateRequest(BaseModel):
    expected_version: int = Field(ge=1)
    valid_to_epoch: float | None = Field(default=None, ge=0.0)
    candidates: list[RankCandidateInput] | None = Field(default=None, min_length=1, max_length=256)
    rrf_k: int | None = Field(default=None, ge=1, le=500)
    status: str | None = Field(default=None, pattern="^(active|superseded|archived)$")


class TemporalQueryRequest(BaseModel):
    as_of_epoch: float | None = Field(default=None, ge=0.0)
    allowed_bitmask: int = Field(default=(1 << 64) - 1, ge=0)
    required_tag: str | None = Field(default=None, max_length=64)
    cursor: int = Field(default=0, ge=0)
    limit: int = Field(default=20, ge=1, le=100)
    memory_ceiling_mb: int = Field(default=512, ge=1, le=512)
    simulate_pool_degraded: bool = False


class TemporalQueryResponse(BaseModel):
    resource_id: str
    tenant_id: str
    as_of_epoch: float | None
    plan_strategy: str
    predicate_pushdown_applied: bool
    bitmap_prefilter_applied: bool
    spilled_to_disk: bool
    fallback_mode: bool
    latency_ms: float
    items: list[dict[str, Any]]
    next_cursor: int | None


class TemporalSnapshotResponse(BaseModel):
    resource_id: str
    tenant_id: str
    actor_id: str
    version: int
    status: str
    graph_id: str
    valid_from_epoch: float
    valid_to_epoch: float | None
    rrf_k: int
    ranked_nodes: list[dict[str, Any]]
    audit_checksum: str
    created_at: float
    updated_at: float
