"""SQLite persistence & query-planner adapter for R42-F06 Temporal KG Versioning."""

from __future__ import annotations

import json
import time
from typing import Any
import uuid

from core.r42_prod_runtime import (
    R42DomainError,
    SQLiteR42FeatureRepository,
    canonical_json,
)

FEATURE_ID = "R42-F06"
STATE_TABLE = "rj_deeptutor_core_f06_state_f06"
LEDGER_TABLE = "rj_deeptutor_core_f06_usage_ledger"
EVENT_TYPE = "com.strataiq.r42.temporal_knowledge_graph_versioning.v1"
SOURCE_URI = "/api/v2/rj_deeptutor/temporal-knowledge-graph-versioning"


class TemporalKnowledgeGraphAdapter:
    """Real SQLite persistence adapter for R42-F06 state and point-in-time versions."""

    def __init__(self, repo: SQLiteR42FeatureRepository | None = None) -> None:
        self.repo = repo or SQLiteR42FeatureRepository(
            feature_id=FEATURE_ID,
            state_table=STATE_TABLE,
            ledger_table=LEDGER_TABLE,
            event_type=EVENT_TYPE,
            source_uri=SOURCE_URI,
        )

    def record_version_snapshot(
        self,
        *,
        tenant_id: str,
        resource_id: str,
        version: int,
        valid_from_epoch: float,
        valid_to_epoch: float | None,
        ranked_nodes: list[dict[str, Any]],
        audit_checksum: str,
    ) -> str:
        snap_id = f"tsnap_{uuid.uuid4().hex[:12]}"
        with self.repo._lock:
            self.repo._conn.execute(
                """
                INSERT INTO r42_f06_temporal_versions (
                    snapshot_id, resource_id, tenant_id, version,
                    valid_from_epoch, valid_to_epoch, ranked_nodes_json,
                    audit_checksum, created_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    snap_id,
                    resource_id,
                    tenant_id,
                    version,
                    valid_from_epoch,
                    valid_to_epoch,
                    canonical_json(ranked_nodes),
                    audit_checksum,
                    time.time(),
                ),
            )
            self.repo._conn.commit()
        return snap_id

    def fetch_snapshot_as_of(
        self,
        *,
        tenant_id: str,
        resource_id: str,
        as_of_epoch: float | None,
    ) -> list[dict[str, Any]]:
        # Always verify ownership & non-deleted state first
        res = self.repo.get(tenant_id=tenant_id, resource_id=resource_id)
        if as_of_epoch is None:
            return list(res.payload["ranked_nodes"])
        with self.repo._lock:
            row = self.repo._conn.execute(
                """
                SELECT ranked_nodes_json FROM r42_f06_temporal_versions
                WHERE tenant_id = ? AND resource_id = ?
                  AND valid_from_epoch <= ?
                  AND (valid_to_epoch IS NULL OR valid_to_epoch > ?)
                ORDER BY version DESC
                LIMIT 1
                """,
                (tenant_id, resource_id, as_of_epoch, as_of_epoch),
            ).fetchone()
        if row is None:
            raise R42DomainError(
                404,
                "TEMPORAL_VERSION_NOT_FOUND",
                f"No temporal snapshot active at epoch {as_of_epoch} for resource '{resource_id}'.",
            )
        return json.loads(str(row["ranked_nodes_json"]))

    def list_versions(self, *, tenant_id: str, resource_id: str) -> list[dict[str, Any]]:
        self.repo.get(tenant_id=tenant_id, resource_id=resource_id)
        with self.repo._lock:
            rows = self.repo._conn.execute(
                """
                SELECT snapshot_id, version, valid_from_epoch, valid_to_epoch, audit_checksum, created_at
                FROM r42_f06_temporal_versions
                WHERE tenant_id = ? AND resource_id = ?
                ORDER BY version ASC
                """,
                (tenant_id, resource_id),
            ).fetchall()
        return [dict(r) for r in rows]
