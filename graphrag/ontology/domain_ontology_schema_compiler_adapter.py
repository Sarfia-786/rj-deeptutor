"""R42-F55 Domain Ontology & Schema Compiler production adapter."""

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

FEATURE_ID = "R42-F55"
STATE_TABLE = "rj_deeptutor_ontology_compilers_f55"
LEDGER_TABLE = "rj_deeptutor_ontology_f55_usage_ledger"
EVENT_TYPE = "com.strataiq.r42.domain_ontology_schema_compiler.v1"
SOURCE_URI = "/api/v2/rj_deeptutor/domain-ontology-schema-compiler"

_QUARANTINE_TABLE = "r42_f55_quarantine_queue"
_SLA_VALIDITY_THRESHOLD = 0.92


class OntologyCreateRequest(BaseModel):
    ontology_name: str
    allowed_entity_types: list[str] = Field(min_length=1)
    allowed_predicates: list[str] = Field(min_length=1)


class OntologyUpdateRequest(BaseModel):
    expected_version: int = Field(ge=1)
    allowed_entity_types: list[str] | None = None
    allowed_predicates: list[str] | None = None
    status: str | None = None


class OntologyResponse(BaseModel):
    resource_id: str
    tenant_id: str
    actor_id: str
    version: int
    status: str
    ontology_name: str
    entity_type_count: int
    predicate_count: int
    config_sha256: str
    created_at: float
    updated_at: float


class TripleInput(BaseModel):
    subject: str
    subject_type: str
    predicate: str
    object_value: str
    object_type: str


class ValidateTriplesRequest(BaseModel):
    triples: list[TripleInput] = Field(min_length=1, max_length=100)


class ValidateTriplesResponse(BaseModel):
    resource_id: str
    tenant_id: str
    valid_triples: list[TripleInput]
    quarantined_count: int
    validity_ratio: float
    fallback_used: bool
    sla_met: bool


def _normalize_terms(terms: list[str], *, field_name: str) -> list[str]:
    cleaned: list[str] = []
    seen: set[str] = set()
    for term in terms:
        item = term.strip()
        if not item:
            continue
        if item not in seen:
            seen.add(item)
            cleaned.append(item)
    if not cleaned:
        raise R42DomainError(
            400,
            "EMPTY_ONTOLOGY_TERMS",
            f"Field '{field_name}' must contain at least one non-empty value.",
        )
    return sorted(cleaned)


def _to_response(resource: StoredResource) -> OntologyResponse:
    payload = resource.payload
    entity_types = list(payload.get("allowed_entity_types", []))
    predicates = list(payload.get("allowed_predicates", []))
    return OntologyResponse(
        resource_id=resource.resource_id,
        tenant_id=resource.tenant_id,
        actor_id=resource.actor_id,
        version=resource.version,
        status=resource.status,
        ontology_name=str(payload.get("ontology_name", "")),
        entity_type_count=len(entity_types),
        predicate_count=len(predicates),
        config_sha256=resource.payload_sha256,
        created_at=resource.created_at,
        updated_at=resource.updated_at,
    )


class DomainOntologySchemaCompilerService:
    """Service layer for R42-F55 Domain Ontology & Schema Compiler."""

    def __init__(self, db_path: str | None = None) -> None:
        self.repo = SQLiteR42FeatureRepository(
            feature_id=FEATURE_ID,
            state_table=STATE_TABLE,
            ledger_table=LEDGER_TABLE,
            event_type=EVENT_TYPE,
            source_uri=SOURCE_URI,
            db_path=db_path,
        )
        self._ensure_quarantine_table()

    def _ensure_quarantine_table(self) -> None:
        with self.repo._lock:
            conn = self.repo._conn
            with conn:
                conn.execute(
                    f"""
                    CREATE TABLE IF NOT EXISTS {_QUARANTINE_TABLE} (
                        quarantine_id TEXT PRIMARY KEY,
                        tenant_id TEXT NOT NULL,
                        resource_id TEXT NOT NULL,
                        subject_type TEXT NOT NULL,
                        predicate TEXT NOT NULL,
                        object_type TEXT NOT NULL,
                        reason TEXT NOT NULL,
                        created_at REAL NOT NULL
                    )
                    """
                )

    def create(
        self,
        *,
        tenant_id: str,
        actor_id: str,
        idempotency_key: str,
        request: OntologyCreateRequest,
    ) -> tuple[OntologyResponse, bool]:
        ontology_name = request.ontology_name.strip()
        if not ontology_name:
            raise R42DomainError(
                400,
                "INVALID_ONTOLOGY_NAME",
                "ontology_name must be a non-empty string.",
            )
        entity_types = _normalize_terms(
            request.allowed_entity_types,
            field_name="allowed_entity_types",
        )
        predicates = _normalize_terms(
            request.allowed_predicates,
            field_name="allowed_predicates",
        )
        payload: dict[str, Any] = {
            "ontology_name": ontology_name,
            "allowed_entity_types": entity_types,
            "allowed_predicates": predicates,
        }
        resource, created = self.repo.create(
            tenant_id=tenant_id,
            actor_id=actor_id,
            idempotency_key=idempotency_key,
            payload=payload,
        )
        return _to_response(resource), created

    def list_active(self, *, tenant_id: str) -> list[OntologyResponse]:
        return [_to_response(r) for r in self.repo.list_active(tenant_id=tenant_id)]

    def get(self, *, tenant_id: str, resource_id: str) -> OntologyResponse:
        return _to_response(self.repo.get(tenant_id=tenant_id, resource_id=resource_id))

    def update(
        self,
        *,
        tenant_id: str,
        actor_id: str,
        resource_id: str,
        request: OntologyUpdateRequest,
    ) -> OntologyResponse:
        updates: dict[str, Any] = {}
        if request.allowed_entity_types is not None:
            updates["allowed_entity_types"] = _normalize_terms(
                request.allowed_entity_types,
                field_name="allowed_entity_types",
            )
        if request.allowed_predicates is not None:
            updates["allowed_predicates"] = _normalize_terms(
                request.allowed_predicates,
                field_name="allowed_predicates",
            )
        resource = self.repo.update(
            tenant_id=tenant_id,
            actor_id=actor_id,
            resource_id=resource_id,
            expected_version=request.expected_version,
            payload_updates=updates,
            status=request.status,
        )
        return _to_response(resource)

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

    def validate_triples(
        self,
        *,
        tenant_id: str,
        resource_id: str,
        request: ValidateTriplesRequest,
    ) -> ValidateTriplesResponse:
        resource = self.repo.get(tenant_id=tenant_id, resource_id=resource_id)
        allowed_entity_types = set(resource.payload.get("allowed_entity_types", []))
        allowed_predicates = set(resource.payload.get("allowed_predicates", []))

        valid_triples: list[TripleInput] = []
        quarantined: list[tuple[TripleInput, str]] = []

        for triple in request.triples:
            reasons: list[str] = []
            if triple.subject_type not in allowed_entity_types:
                reasons.append(f"disallowed_subject_type:{triple.subject_type}")
            if triple.predicate not in allowed_predicates:
                reasons.append(f"disallowed_predicate:{triple.predicate}")
            if triple.object_type not in allowed_entity_types:
                reasons.append(f"disallowed_object_type:{triple.object_type}")

            if reasons:
                quarantined.append((triple, ";".join(reasons)))
            else:
                valid_triples.append(triple)

        if quarantined:
            now = time.time()
            rows = [
                (
                    f"qtn_{uuid.uuid4().hex}",
                    tenant_id,
                    resource_id,
                    triple.subject_type,
                    triple.predicate,
                    triple.object_type,
                    reason,
                    now,
                )
                for triple, reason in quarantined
            ]
            with self.repo._lock:
                conn = self.repo._conn
                with conn:
                    conn.execute(
                        f"""
                        CREATE TABLE IF NOT EXISTS {_QUARANTINE_TABLE} (
                            quarantine_id TEXT PRIMARY KEY,
                            tenant_id TEXT NOT NULL,
                            resource_id TEXT NOT NULL,
                            subject_type TEXT NOT NULL,
                            predicate TEXT NOT NULL,
                            object_type TEXT NOT NULL,
                            reason TEXT NOT NULL,
                            created_at REAL NOT NULL
                        )
                        """
                    )
                    conn.executemany(
                        f"""
                        INSERT INTO {_QUARANTINE_TABLE} (
                            quarantine_id, tenant_id, resource_id, subject_type,
                            predicate, object_type, reason, created_at
                        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                        """,
                        rows,
                    )

        quarantined_count = len(quarantined)
        fallback_used = quarantined_count > 0
        validity_ratio = round(len(valid_triples) / len(request.triples), 4)
        sla_met = validity_ratio >= _SLA_VALIDITY_THRESHOLD

        return ValidateTriplesResponse(
            resource_id=resource_id,
            tenant_id=tenant_id,
            valid_triples=valid_triples,
            quarantined_count=quarantined_count,
            validity_ratio=validity_ratio,
            fallback_used=fallback_used,
            sla_met=sla_met,
        )

    def list_quarantine(self, *, tenant_id: str, resource_id: str) -> list[dict[str, Any]]:
        self.repo.get(tenant_id=tenant_id, resource_id=resource_id)
        with self.repo._lock:
            rows = self.repo._conn.execute(
                """
                SELECT quarantine_id, subject_type, predicate, object_type, reason, created_at
                FROM r42_f55_quarantine_queue
                WHERE tenant_id = ? AND resource_id = ?
                ORDER BY created_at DESC
                """,
                (tenant_id, resource_id),
            ).fetchall()
        return [
            {
                "quarantine_id": r[0],
                "subject_type": r[1],
                "predicate": r[2],
                "object_type": r[3],
                "reason": r[4],
                "created_at": float(r[5]),
            }
            for r in rows
        ]

    def resolve_quarantine(
        self, *, tenant_id: str, resource_id: str, quarantine_id: str, decision: str
    ) -> dict[str, Any]:
        self.repo.get(tenant_id=tenant_id, resource_id=resource_id)
        if decision not in {"approved", "rejected"}:
            raise R42DomainError(
                422, "INVALID_DECISION", "decision must be 'approved' or 'rejected'."
            )
        with self.repo._lock:
            cur = self.repo._conn.execute(
                """
                DELETE FROM r42_f55_quarantine_queue
                WHERE quarantine_id = ? AND tenant_id = ? AND resource_id = ?
                """,
                (quarantine_id, tenant_id, resource_id),
            )
            self.repo._conn.commit()
        if cur.rowcount == 0:
            raise R42DomainError(
                404, "QUARANTINE_ITEM_NOT_FOUND", f"Item '{quarantine_id}' not found."
            )
        return {
            "quarantine_id": quarantine_id,
            "resource_id": resource_id,
            "tenant_id": tenant_id,
            "decision": decision,
        }

    def ledger_summary(self, *, tenant_id: str) -> dict[str, Any]:
        return self.repo.ledger_summary(tenant_id=tenant_id)

    def healthz(self, *, tenant_id: str) -> dict[str, Any]:
        return self.repo.healthz(tenant_id=tenant_id)

    def stream_events(self, *, tenant_id: str, resource_id: str) -> Iterator[str]:
        return self.repo.stream_events(tenant_id=tenant_id, resource_id=resource_id)


_SERVICE_LOCK = threading.RLock()
_SERVICE_INSTANCE: DomainOntologySchemaCompilerService | None = None


def get_f55_service(db_path: str | None = None) -> DomainOntologySchemaCompilerService:
    """Return the thread-safe singleton DomainOntologySchemaCompilerService."""
    global _SERVICE_INSTANCE
    with _SERVICE_LOCK:
        if _SERVICE_INSTANCE is None or (
            db_path is not None and _SERVICE_INSTANCE.repo.db_path != db_path
        ):
            _SERVICE_INSTANCE = DomainOntologySchemaCompilerService(db_path=db_path)
        return _SERVICE_INSTANCE


def reset_f55_service() -> None:
    """Reset the singleton service instance (for tests and reconfiguration)."""
    global _SERVICE_INSTANCE
    with _SERVICE_LOCK:
        _SERVICE_INSTANCE = None
