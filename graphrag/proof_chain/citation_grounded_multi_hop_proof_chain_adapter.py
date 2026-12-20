"""R42-F54 Citation-Grounded Multi-Hop Proof Chain adapter."""

from __future__ import annotations

from collections.abc import Iterator
import sqlite3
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

FEATURE_ID = "R42-F54"
STATE_TABLE = "rj_deeptutor_proof_chains_f54"
LEDGER_TABLE = "rj_deeptutor_proof_f54_usage_ledger"
EVENT_TYPE = "com.strataiq.r42.citation_grounded_multi_hop_proof_chain.v1"
SOURCE_URI = "/api/v2/rj_deeptutor/citation-grounded-multi-hop-proof-chain"

_AUDIT_TABLE_DDL = """
CREATE TABLE IF NOT EXISTS r42_f54_proof_audits (
    audit_id TEXT PRIMARY KEY,
    tenant_id TEXT NOT NULL,
    resource_id TEXT NOT NULL,
    supported_hops INTEGER NOT NULL,
    pruned_claims INTEGER NOT NULL,
    backing_ratio REAL NOT NULL,
    created_at REAL NOT NULL
)
"""


class ProofChainCreateRequest(BaseModel):
    chain_name: str
    prune_unsupported: bool = True
    max_hops: int = Field(default=4, ge=1, le=8)


class ProofChainUpdateRequest(BaseModel):
    expected_version: int = Field(ge=1)
    prune_unsupported: bool | None = None
    status: str | None = None


class ProofChainResponse(BaseModel):
    resource_id: str
    tenant_id: str
    actor_id: str
    version: int
    status: str
    chain_name: str
    prune_unsupported: bool
    max_hops: int
    config_sha256: str
    created_at: float
    updated_at: float


class ProofHopInput(BaseModel):
    entity: str
    edge: str
    target_entity: str
    chunk_id: str | None = None


class BuildProofRequest(BaseModel):
    claim: str
    hops: list[ProofHopInput] = Field(min_length=1, max_length=16)


class BuildProofResponse(BaseModel):
    audit_id: str
    resource_id: str
    tenant_id: str
    claim: str
    grounded_hops: list[ProofHopInput]
    pruned_claims: int
    backing_ratio: float
    fallback_used: bool
    sla_met: bool


def _to_response(resource: StoredResource) -> ProofChainResponse:
    return ProofChainResponse(
        resource_id=resource.resource_id,
        tenant_id=resource.tenant_id,
        actor_id=resource.actor_id,
        version=resource.version,
        status=resource.status,
        chain_name=str(resource.payload["chain_name"]),
        prune_unsupported=bool(resource.payload["prune_unsupported"]),
        max_hops=int(resource.payload["max_hops"]),
        config_sha256=resource.payload_sha256,
        created_at=resource.created_at,
        updated_at=resource.updated_at,
    )


class CitationGroundedMultiHopProofChainService:
    """Service adapter for R42-F54 Citation-Grounded Multi-Hop Proof Chains."""

    def __init__(self, db_path: str | None = None) -> None:
        self.repo = SQLiteR42FeatureRepository(
            feature_id=FEATURE_ID,
            state_table=STATE_TABLE,
            ledger_table=LEDGER_TABLE,
            event_type=EVENT_TYPE,
            source_uri=SOURCE_URI,
            db_path=db_path,
        )
        self._init_audit_table()

    def _init_audit_table(self) -> None:
        conn = sqlite3.connect(self.repo.db_path)
        try:
            conn.execute(_AUDIT_TABLE_DDL)
            conn.commit()
        finally:
            conn.close()

    def create(
        self,
        *,
        tenant_id: str,
        actor_id: str,
        idempotency_key: str,
        request: ProofChainCreateRequest,
    ) -> tuple[ProofChainResponse, bool]:
        if not request.chain_name.strip():
            raise R42DomainError(400, "INVALID_CHAIN_NAME", "chain_name must not be empty.")
        resource, created = self.repo.create(
            tenant_id=tenant_id,
            actor_id=actor_id,
            idempotency_key=idempotency_key,
            payload={
                "chain_name": request.chain_name.strip(),
                "prune_unsupported": request.prune_unsupported,
                "max_hops": request.max_hops,
            },
        )
        return _to_response(resource), created

    def get(self, *, tenant_id: str, resource_id: str) -> ProofChainResponse:
        resource = self.repo.get(tenant_id=tenant_id, resource_id=resource_id)
        return _to_response(resource)

    def list_active(self, *, tenant_id: str) -> list[ProofChainResponse]:
        resources = self.repo.list_active(tenant_id=tenant_id)
        return [_to_response(r) for r in resources]

    def update(
        self,
        *,
        tenant_id: str,
        actor_id: str,
        resource_id: str,
        request: ProofChainUpdateRequest,
    ) -> ProofChainResponse:
        payload_updates: dict[str, Any] = {}
        if request.prune_unsupported is not None:
            payload_updates["prune_unsupported"] = request.prune_unsupported
        resource = self.repo.update(
            tenant_id=tenant_id,
            actor_id=actor_id,
            resource_id=resource_id,
            expected_version=request.expected_version,
            payload_updates=payload_updates,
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

    def build_proof(
        self,
        *,
        tenant_id: str,
        resource_id: str,
        request: BuildProofRequest,
    ) -> BuildProofResponse:
        resource = self.repo.get(tenant_id=tenant_id, resource_id=resource_id)
        max_hops = int(resource.payload["max_hops"])
        prune_unsupported = bool(resource.payload["prune_unsupported"])

        grounded_hops: list[ProofHopInput] = []
        pruned_claims = 0
        fallback_used = False
        supported_hops = 0

        for hop in request.hops[:max_hops]:
            is_grounded = bool(hop.chunk_id and hop.chunk_id.strip())
            if is_grounded:
                grounded_hops.append(hop)
                supported_hops += 1
            elif prune_unsupported:
                pruned_claims += 1
                fallback_used = True
            else:
                grounded_hops.append(hop)

        if not grounded_hops:
            backing_ratio = 0.0
        elif supported_hops == len(grounded_hops):
            backing_ratio = 1.0
        else:
            backing_ratio = supported_hops / len(grounded_hops)

        sla_met = backing_ratio == 1.0
        audit_id = f"aud_f54_{uuid.uuid4().hex[:12]}"
        now = time.time()

        conn = sqlite3.connect(self.repo.db_path)
        try:
            conn.execute(_AUDIT_TABLE_DDL)
            conn.execute(
                """
                INSERT INTO r42_f54_proof_audits (
                    audit_id, tenant_id, resource_id, supported_hops,
                    pruned_claims, backing_ratio, created_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    audit_id,
                    tenant_id,
                    resource_id,
                    supported_hops,
                    pruned_claims,
                    backing_ratio,
                    now,
                ),
            )
            conn.commit()
        finally:
            conn.close()

        return BuildProofResponse(
            audit_id=audit_id,
            resource_id=resource_id,
            tenant_id=tenant_id,
            claim=request.claim,
            grounded_hops=grounded_hops,
            pruned_claims=pruned_claims,
            backing_ratio=backing_ratio,
            fallback_used=fallback_used,
            sla_met=sla_met,
        )

    def ledger_summary(self, *, tenant_id: str) -> dict[str, Any]:
        return self.repo.ledger_summary(tenant_id=tenant_id)

    def healthz(self, *, tenant_id: str) -> dict[str, Any]:
        return self.repo.healthz(tenant_id=tenant_id)

    def stream_events(self, *, tenant_id: str, resource_id: str) -> Iterator[str]:
        return self.repo.stream_events(tenant_id=tenant_id, resource_id=resource_id)


_SERVICE_LOCK = threading.RLock()
_SERVICE_INSTANCE: CitationGroundedMultiHopProofChainService | None = None


def get_f54_service(db_path: str | None = None) -> CitationGroundedMultiHopProofChainService:
    """Return the thread-safe singleton instance of the R42-F54 service."""
    global _SERVICE_INSTANCE
    with _SERVICE_LOCK:
        if _SERVICE_INSTANCE is None or (
            db_path is not None and _SERVICE_INSTANCE.repo.db_path != db_path
        ):
            _SERVICE_INSTANCE = CitationGroundedMultiHopProofChainService(db_path=db_path)
        return _SERVICE_INSTANCE


def reset_f54_service() -> None:
    """Reset the thread-safe singleton instance of the R42-F54 service."""
    global _SERVICE_INSTANCE
    with _SERVICE_LOCK:
        _SERVICE_INSTANCE = None
