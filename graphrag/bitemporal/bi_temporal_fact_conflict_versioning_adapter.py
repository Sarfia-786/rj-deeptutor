"""R42-F45 Bi-Temporal Fact & Conflict Versioning adapter."""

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

FEATURE_ID = "R42-F45"
STATE_TABLE = "rj_deeptutor_bitemporal_stores_f45"
LEDGER_TABLE = "rj_deeptutor_bitemporal_f45_usage_ledger"
EVENT_TYPE = "com.strataiq.r42.bi_temporal_fact_conflict_versioning.v1"
SOURCE_URI = "/api/v2/rj_deeptutor/bi-temporal-fact-conflict-versioning"


class BiTemporalStoreCreateRequest(BaseModel):
    store_name: str
    conflict_policy: str = Field(
        default="supersede_newer",
        pattern="^(supersede_newer|strict_reject)$",
    )


class BiTemporalStoreUpdateRequest(BaseModel):
    expected_version: int
    conflict_policy: str | None = Field(
        default=None,
        pattern="^(supersede_newer|strict_reject)$",
    )
    status: str | None = None


class BiTemporalStoreResponse(BaseModel):
    resource_id: str
    tenant_id: str
    actor_id: str
    version: int
    status: str
    store_name: str
    conflict_policy: str
    config_sha256: str
    created_at: float
    updated_at: float


class IngestFactRequest(BaseModel):
    subject: str
    predicate: str
    object_value: str
    valid_from: float | None = None
    doc_mtime: float | None = None


class IngestFactResponse(BaseModel):
    fact_id: str
    resource_id: str
    tenant_id: str
    subject: str
    predicate: str
    object_value: str
    valid_from: float
    ingested_at: float
    conflicts_resolved: int
    fallback_used: bool


class TimeTravelQueryRequest(BaseModel):
    subject: str
    as_of: float


class TemporalFactItem(BaseModel):
    fact_id: str
    subject: str
    predicate: str
    object_value: str
    valid_from: float
    valid_to: float | None
    ingested_at: float


class TimeTravelQueryResponse(BaseModel):
    resource_id: str
    tenant_id: str
    subject: str
    as_of: float
    facts: list[TemporalFactItem]


class BiTemporalFactService:
    """Production service for R42-F45 Bi-Temporal Fact & Conflict Versioning."""

    def __init__(self, db_path: str | None = None) -> None:
        self.repo = SQLiteR42FeatureRepository(
            feature_id=FEATURE_ID,
            state_table=STATE_TABLE,
            ledger_table=LEDGER_TABLE,
            event_type=EVENT_TYPE,
            source_uri=SOURCE_URI,
            db_path=db_path,
        )

    @staticmethod
    def _to_response(resource: StoredResource) -> BiTemporalStoreResponse:
        return BiTemporalStoreResponse(
            resource_id=resource.resource_id,
            tenant_id=resource.tenant_id,
            actor_id=resource.actor_id,
            version=resource.version,
            status=resource.status,
            store_name=str(resource.payload.get("store_name", "")),
            conflict_policy=str(resource.payload.get("conflict_policy", "supersede_newer")),
            config_sha256=resource.payload_sha256,
            created_at=resource.created_at,
            updated_at=resource.updated_at,
        )

    def create(
        self,
        *,
        tenant_id: str,
        actor_id: str,
        idempotency_key: str,
        request: BiTemporalStoreCreateRequest,
    ) -> tuple[BiTemporalStoreResponse, bool]:
        stored, created = self.repo.create(
            tenant_id=tenant_id,
            actor_id=actor_id,
            idempotency_key=idempotency_key,
            payload=request.model_dump(),
        )
        return self._to_response(stored), created

    def update(
        self,
        *,
        tenant_id: str,
        actor_id: str,
        resource_id: str,
        request: BiTemporalStoreUpdateRequest,
    ) -> BiTemporalStoreResponse:
        payload_updates: dict[str, Any] = {}
        if request.conflict_policy is not None:
            payload_updates["conflict_policy"] = request.conflict_policy
        stored = self.repo.update(
            tenant_id=tenant_id,
            actor_id=actor_id,
            resource_id=resource_id,
            expected_version=request.expected_version,
            payload_updates=payload_updates,
            status=request.status,
        )
        return self._to_response(stored)

    def list_active(self, *, tenant_id: str) -> list[BiTemporalStoreResponse]:
        return [self._to_response(r) for r in self.repo.list_active(tenant_id=tenant_id)]

    def get(self, *, tenant_id: str, resource_id: str) -> BiTemporalStoreResponse:
        return self._to_response(self.repo.get(tenant_id=tenant_id, resource_id=resource_id))

    def soft_delete(
        self,
        *,
        tenant_id: str,
        actor_id: str,
        resource_id: str,
    ) -> dict[str, Any]:
        return self.repo.soft_delete(
            tenant_id=tenant_id,
            actor_id=actor_id,
            resource_id=resource_id,
        )

    def ingest_fact(
        self,
        *,
        tenant_id: str,
        resource_id: str,
        request: IngestFactRequest,
    ) -> IngestFactResponse:
        store = self.repo.get(tenant_id=tenant_id, resource_id=resource_id)
        conflict_policy = str(store.payload.get("conflict_policy", "supersede_newer"))

        ingested_at = time.time()
        fallback_used = False
        if request.valid_from is not None:
            effective_valid_from = float(request.valid_from)
        elif request.doc_mtime is not None:
            effective_valid_from = float(request.doc_mtime)
            fallback_used = True
        else:
            effective_valid_from = ingested_at
            fallback_used = True

        new_fact_id = f"fact_{uuid.uuid4().hex[:12]}"
        conflicts_resolved = 0

        with self.repo._lock:
            conflicting_rows = self.repo._conn.execute(
                """
                SELECT fact_id
                FROM r42_f45_temporal_facts
                WHERE tenant_id = ?
                  AND resource_id = ?
                  AND subject = ?
                  AND predicate = ?
                  AND valid_to IS NULL
                """,
                (tenant_id, resource_id, request.subject, request.predicate),
            ).fetchall()

            if conflicting_rows and conflict_policy == "strict_reject":
                raise R42DomainError(
                    409,
                    "temporal_conflict",
                    (
                        f"Active fact already exists for subject='{request.subject}' "
                        f"predicate='{request.predicate}' under strict_reject policy."
                    ),
                )

            if conflicting_rows:
                for row in conflicting_rows:
                    self.repo._conn.execute(
                        """
                        UPDATE r42_f45_temporal_facts
                        SET valid_to = ?, superseded_by = ?
                        WHERE fact_id = ? AND tenant_id = ? AND resource_id = ?
                        """,
                        (
                            effective_valid_from,
                            new_fact_id,
                            str(row["fact_id"]),
                            tenant_id,
                            resource_id,
                        ),
                    )
                    conflicts_resolved += 1

            self.repo._conn.execute(
                """
                INSERT INTO r42_f45_temporal_facts (
                    fact_id, tenant_id, resource_id, subject, predicate,
                    object_value, valid_from, valid_to, ingested_at, superseded_by
                ) VALUES (?, ?, ?, ?, ?, ?, ?, NULL, ?, NULL)
                """,
                (
                    new_fact_id,
                    tenant_id,
                    resource_id,
                    request.subject,
                    request.predicate,
                    request.object_value,
                    effective_valid_from,
                    ingested_at,
                ),
            )
            self.repo._append_ledger_locked(
                tenant_id=tenant_id,
                actor_id=store.actor_id,
                resource_id=resource_id,
                operation="ingest_fact",
                units=1,
                cost_micro_usd=25,
            )
            self.repo._emit_outbox_locked(
                tenant_id=tenant_id,
                resource_id=resource_id,
                action="fact_ingested",
                data={
                    "fact_id": new_fact_id,
                    "subject": request.subject,
                    "predicate": request.predicate,
                    "valid_from": effective_valid_from,
                    "conflicts_resolved": conflicts_resolved,
                    "fallback_used": fallback_used,
                },
            )
            self.repo._conn.commit()

        return IngestFactResponse(
            fact_id=new_fact_id,
            resource_id=resource_id,
            tenant_id=tenant_id,
            subject=request.subject,
            predicate=request.predicate,
            object_value=request.object_value,
            valid_from=effective_valid_from,
            ingested_at=ingested_at,
            conflicts_resolved=conflicts_resolved,
            fallback_used=fallback_used,
        )

    def time_travel_query(
        self,
        *,
        tenant_id: str,
        resource_id: str,
        request: TimeTravelQueryRequest,
    ) -> TimeTravelQueryResponse:
        self.repo.get(tenant_id=tenant_id, resource_id=resource_id)
        with self.repo._lock:
            rows = self.repo._conn.execute(
                """
                SELECT fact_id, subject, predicate, object_value,
                       valid_from, valid_to, ingested_at
                FROM r42_f45_temporal_facts
                WHERE tenant_id = ?
                  AND resource_id = ?
                  AND subject = ?
                  AND valid_from <= ?
                  AND (valid_to IS NULL OR valid_to > ?)
                ORDER BY valid_from ASC, ingested_at ASC
                """,
                (
                    tenant_id,
                    resource_id,
                    request.subject,
                    request.as_of,
                    request.as_of,
                ),
            ).fetchall()

        facts = [
            TemporalFactItem(
                fact_id=str(r["fact_id"]),
                subject=str(r["subject"]),
                predicate=str(r["predicate"]),
                object_value=str(r["object_value"]),
                valid_from=float(r["valid_from"]),
                valid_to=float(r["valid_to"]) if r["valid_to"] is not None else None,
                ingested_at=float(r["ingested_at"]),
            )
            for r in rows
        ]
        return TimeTravelQueryResponse(
            resource_id=resource_id,
            tenant_id=tenant_id,
            subject=request.subject,
            as_of=float(request.as_of),
            facts=facts,
        )

    def ledger_summary(self, *, tenant_id: str) -> dict[str, Any]:
        return self.repo.ledger_summary(tenant_id=tenant_id)

    def healthz(self, *, tenant_id: str) -> dict[str, Any]:
        return self.repo.healthz(tenant_id=tenant_id)

    def stream_events(self, *, tenant_id: str, resource_id: str) -> Iterator[str]:
        return self.repo.stream_events(tenant_id=tenant_id, resource_id=resource_id)


_singleton_lock = threading.RLock()
_service_singleton: BiTemporalFactService | None = None


def get_f45_service(db_path: str | None = None) -> BiTemporalFactService:
    global _service_singleton
    with _singleton_lock:
        if _service_singleton is None:
            _service_singleton = BiTemporalFactService(db_path=db_path)
        return _service_singleton


def reset_f45_service() -> None:
    global _service_singleton
    with _singleton_lock:
        _service_singleton = None
