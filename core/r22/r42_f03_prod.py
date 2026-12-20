"""R42-F03: R22 Node-Level ReBAC Graph Partitioning production service."""

from __future__ import annotations

from collections.abc import Iterator
from typing import Any

from pydantic import BaseModel, Field

from core.r42_prod_runtime import (
    SQLiteR42FeatureRepository,
    StoredResource,
    compute_sha256_hex,
    validate_dag_kahn,
)

FEATURE_ID = "R42-F03"
STATE_TABLE = "rj_deeptutor_core_f03_state_f03"
LEDGER_TABLE = "rj_deeptutor_core_f03_usage_ledger"
EVENT_TYPE = "com.strataiq.r42.r22_node_level_rebac_graph_partitioning.v1"
SOURCE_URI = "/api/v2/rj_deeptutor/r22-node-level-rebac-graph-partitioning"


class RebacTupleInput(BaseModel):
    subject: str = Field(min_length=1, max_length=128)
    relation: str = Field(pattern="^(owner|editor|viewer|member|inherits)$")
    object_node: str = Field(min_length=1, max_length=128)


class RebacPartitionCreateRequest(BaseModel):
    partition_name: str = Field(min_length=1, max_length=160)
    shard_count: int = Field(default=4, ge=1, le=64)
    tuples: list[RebacTupleInput] = Field(min_length=1, max_length=256)


class RebacPartitionUpdateRequest(BaseModel):
    expected_version: int = Field(ge=1)
    shard_count: int | None = Field(default=None, ge=1, le=64)
    tuples: list[RebacTupleInput] | None = Field(default=None, min_length=1, max_length=256)
    status: str | None = Field(default=None, pattern="^(active|rebalancing|sealed)$")


class RebacPartitionResponse(BaseModel):
    resource_id: str
    tenant_id: str
    actor_id: str
    version: int
    status: str
    partition_name: str
    shard_count: int
    tuples: list[dict[str, str]]
    shard_assignments: dict[str, int]
    policy_digest_sha256: str
    created_at: float
    updated_at: float


def _assign_shards(
    tenant_id: str, tuples: list[dict[str, str]], shard_count: int
) -> dict[str, int]:
    nodes = sorted({t["object_node"] for t in tuples})
    assignments: dict[str, int] = {}
    for node in nodes:
        h = int(compute_sha256_hex(f"{tenant_id}:{node}")[:8], 16)
        assignments[node] = h % shard_count
    return assignments


def _validate_rebac_dag(tuples: list[dict[str, str]]) -> None:
    nodes = sorted({t["subject"] for t in tuples} | {t["object_node"] for t in tuples})
    inherit_edges = [
        (t["subject"], t["object_node"]) for t in tuples if t["relation"] == "inherits"
    ]
    if inherit_edges:
        validate_dag_kahn(nodes, inherit_edges)


class F03RebacPartitionService:
    def __init__(self, repo: SQLiteR42FeatureRepository | None = None) -> None:
        self.repo = repo or SQLiteR42FeatureRepository(
            feature_id=FEATURE_ID,
            state_table=STATE_TABLE,
            ledger_table=LEDGER_TABLE,
            event_type=EVENT_TYPE,
            source_uri=SOURCE_URI,
        )

    @staticmethod
    def _to_response(res: StoredResource) -> RebacPartitionResponse:
        p = res.payload
        return RebacPartitionResponse(
            resource_id=res.resource_id,
            tenant_id=res.tenant_id,
            actor_id=res.actor_id,
            version=res.version,
            status=res.status,
            partition_name=str(p["partition_name"]),
            shard_count=int(p["shard_count"]),
            tuples=list(p["tuples"]),
            shard_assignments=dict(p["shard_assignments"]),
            policy_digest_sha256=str(p["policy_digest_sha256"]),
            created_at=res.created_at,
            updated_at=res.updated_at,
        )

    def create_partition(
        self,
        *,
        tenant_id: str,
        actor_id: str,
        idempotency_key: str,
        request: RebacPartitionCreateRequest,
    ) -> tuple[RebacPartitionResponse, bool]:
        tuple_dicts = [t.model_dump() for t in request.tuples]
        _validate_rebac_dag(tuple_dicts)
        shards = _assign_shards(tenant_id, tuple_dicts, request.shard_count)
        digest = compute_sha256_hex(
            {"tenant_id": tenant_id, "tuples": tuple_dicts, "shards": shards}
        )
        payload = {
            "partition_name": request.partition_name,
            "shard_count": request.shard_count,
            "tuples": tuple_dicts,
            "shard_assignments": shards,
            "policy_digest_sha256": digest,
        }
        units = max(1, len(tuple_dicts))
        res, created = self.repo.create(
            tenant_id=tenant_id,
            actor_id=actor_id,
            idempotency_key=idempotency_key,
            payload=payload,
            units=units,
            cost_micro_usd=units * 140,
        )
        return self._to_response(res), created

    def list_partitions(self, *, tenant_id: str) -> list[RebacPartitionResponse]:
        return [self._to_response(r) for r in self.repo.list_active(tenant_id=tenant_id)]

    def get_partition(self, *, tenant_id: str, resource_id: str) -> RebacPartitionResponse:
        return self._to_response(self.repo.get(tenant_id=tenant_id, resource_id=resource_id))

    def update_partition(
        self,
        *,
        tenant_id: str,
        actor_id: str,
        resource_id: str,
        request: RebacPartitionUpdateRequest,
    ) -> RebacPartitionResponse:
        current = self.repo.get(tenant_id=tenant_id, resource_id=resource_id)
        tuple_dicts = (
            [t.model_dump() for t in request.tuples]
            if request.tuples is not None
            else list(current.payload["tuples"])
        )
        shard_count = (
            request.shard_count
            if request.shard_count is not None
            else int(current.payload["shard_count"])
        )
        _validate_rebac_dag(tuple_dicts)
        shards = _assign_shards(tenant_id, tuple_dicts, shard_count)
        updates: dict[str, Any] = {
            "shard_count": shard_count,
            "tuples": tuple_dicts,
            "shard_assignments": shards,
            "policy_digest_sha256": compute_sha256_hex(
                {"tenant_id": tenant_id, "tuples": tuple_dicts, "shards": shards}
            ),
        }
        res = self.repo.update(
            tenant_id=tenant_id,
            actor_id=actor_id,
            resource_id=resource_id,
            expected_version=request.expected_version,
            payload_updates=updates,
            status=request.status,
            units=max(1, len(tuple_dicts)),
            cost_micro_usd=max(1, len(tuple_dicts)) * 70,
        )
        return self._to_response(res)

    def delete_partition(
        self, *, tenant_id: str, actor_id: str, resource_id: str
    ) -> dict[str, Any]:
        return self.repo.soft_delete(
            tenant_id=tenant_id, actor_id=actor_id, resource_id=resource_id
        )

    def healthz(self, *, tenant_id: str) -> dict[str, Any]:
        return self.repo.healthz(tenant_id=tenant_id)

    def get_ledger_summary(self, *, tenant_id: str) -> dict[str, Any]:
        return self.repo.ledger_summary(tenant_id=tenant_id)

    def stream_partition_events(self, *, tenant_id: str, resource_id: str) -> Iterator[str]:
        return self.repo.stream_events(tenant_id=tenant_id, resource_id=resource_id)


_DEFAULT_SERVICE: F03RebacPartitionService | None = None


def get_f03_service() -> F03RebacPartitionService:
    global _DEFAULT_SERVICE
    if _DEFAULT_SERVICE is None:
        _DEFAULT_SERVICE = F03RebacPartitionService()
    return _DEFAULT_SERVICE


def reset_f03_service(
    db_path: str | None = None, *, rate_limit_max: int = 120
) -> F03RebacPartitionService:
    global _DEFAULT_SERVICE
    _DEFAULT_SERVICE = F03RebacPartitionService(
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
