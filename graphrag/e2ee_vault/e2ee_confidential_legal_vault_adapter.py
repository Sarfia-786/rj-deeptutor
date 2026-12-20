"""Layer 2 canonical adapter for R42-F73 (E2EE Confidential Legal/M&A Graph Vault)."""

from __future__ import annotations

import base64
from collections import deque
from collections.abc import Iterator
import hashlib
import hmac
import json
import os
import secrets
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

FEATURE_ID = "R42-F73"
STATE_TABLE = "r42_f73_e2ee_vault_state"
LEDGER_TABLE = "r42_f73_usage_ledger"
DOMAIN_TABLE = "r42_f73_vault_chunks"
SOURCE_URI = "/r42/f73/e2ee-vault"
MAX_TRAVERSE_HOPS = 3

_EPHEMERAL_PEPPER = secrets.token_bytes(32)


def _blind_node_id(tenant_id: str, raw_node_ref: str) -> str:
    """Derive a blind HMAC-SHA256 node ID so raw labels never leak into graph storage."""
    env_pepper = os.environ.get("R42_E2EE_BLIND_INDEX_PEPPER")
    key = env_pepper.encode("utf-8") if env_pepper else _EPHEMERAL_PEPPER
    digest = hmac.new(
        key,
        f"{tenant_id}:{raw_node_ref.strip()}".encode(),
        hashlib.sha256,
    ).hexdigest()
    return f"blind_{digest[:24]}"


class E2eeVaultCreateRequest(BaseModel):
    name: str = Field(min_length=1, max_length=120)
    cipher_suite: str = Field(default="AES-256-GCM", min_length=4, max_length=32)
    blind_index_enabled: bool = True


class E2eeVaultUpdateRequest(BaseModel):
    expected_version: int = Field(ge=1)
    blind_index_enabled: bool | None = None
    status: str | None = None


class E2eeVaultResponse(BaseModel):
    resource_id: str
    tenant_id: str
    actor_id: str
    version: int
    status: str
    payload: dict[str, Any]
    payload_sha256: str
    created_at: float
    updated_at: float


class StoreEncryptedChunkRequest(BaseModel):
    node_ref: str = Field(min_length=1, max_length=200)
    neighbor_refs: list[str] = Field(default_factory=list, max_length=64)
    nonce_b64: str = Field(min_length=12, max_length=64)
    ciphertext_b64: str = Field(min_length=24, max_length=200000)
    plaintext_chunk: str | None = None


class StoreEncryptedChunkResponse(BaseModel):
    chunk_id: str
    resource_id: str
    blind_node_id: str
    blind_neighbor_ids: list[str]
    ciphertext_sha256: str
    plaintext_chunks_stored: int


class BlindTraverseRequest(BaseModel):
    start_blind_node_id: str = Field(min_length=6, max_length=80)
    max_hops: int = Field(default=2, ge=1, le=MAX_TRAVERSE_HOPS)


class BlindTraverseResponse(BaseModel):
    resource_id: str
    start_blind_node_id: str
    visited_blind_node_ids: list[str]
    encrypted_chunks: list[dict[str, Any]]
    plaintext_chunks_stored: int


def _to_response(res: StoredResource) -> E2eeVaultResponse:
    return E2eeVaultResponse(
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


class E2eeVaultService:
    def __init__(self, db_path: str | None = None) -> None:
        self.repo = SQLiteR42FeatureRepository(
            feature_id=FEATURE_ID,
            state_table=STATE_TABLE,
            ledger_table=LEDGER_TABLE,
            event_type="com.strataiq.r42.e2ee_vault.v1",
            source_uri=SOURCE_URI,
            db_path=db_path,
        )
        self._ensure_domain_table()

    def _ensure_domain_table(self) -> None:
        with self.repo._lock:
            self.repo._conn.execute(
                f"""
                CREATE TABLE IF NOT EXISTS {DOMAIN_TABLE} (
                    chunk_id TEXT PRIMARY KEY,
                    tenant_id TEXT NOT NULL,
                    resource_id TEXT NOT NULL,
                    actor_id TEXT NOT NULL,
                    blind_node_id TEXT NOT NULL,
                    blind_neighbors_json TEXT NOT NULL,
                    nonce_b64 TEXT NOT NULL,
                    ciphertext_b64 TEXT NOT NULL,
                    ciphertext_sha256 TEXT NOT NULL,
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
        request: E2eeVaultCreateRequest,
    ) -> tuple[E2eeVaultResponse, bool]:
        if request.cipher_suite.upper() != "AES-256-GCM":
            raise R42DomainError(
                status_code=400,
                code="UNSUPPORTED_CIPHER_SUITE",
                message="Only AES-256-GCM client-side encryption is supported",
            )
        res, created = self.repo.create(
            tenant_id=tenant_id,
            actor_id=actor_id,
            idempotency_key=idempotency_key,
            payload=request.model_dump(),
            units=1,
            cost_micro_usd=30,
        )
        return _to_response(res), created

    def list_active(self, *, tenant_id: str) -> list[E2eeVaultResponse]:
        return [_to_response(r) for r in self.repo.list_active(tenant_id=tenant_id)]

    def get(self, *, tenant_id: str, resource_id: str) -> E2eeVaultResponse:
        return _to_response(self.repo.get(tenant_id=tenant_id, resource_id=resource_id))

    def update(
        self,
        *,
        tenant_id: str,
        actor_id: str,
        resource_id: str,
        request: E2eeVaultUpdateRequest,
    ) -> E2eeVaultResponse:
        current = self.repo.get(tenant_id=tenant_id, resource_id=resource_id)
        payload = dict(current.payload)
        if request.blind_index_enabled is not None:
            payload["blind_index_enabled"] = request.blind_index_enabled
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

    def store_encrypted_chunk(
        self,
        *,
        tenant_id: str,
        actor_id: str,
        resource_id: str,
        request: StoreEncryptedChunkRequest,
    ) -> StoreEncryptedChunkResponse:
        self.repo.get(tenant_id=tenant_id, resource_id=resource_id)
        if request.plaintext_chunk is not None:
            raise R42DomainError(
                status_code=400,
                code="PLAINTEXT_REJECTED",
                message="Zero-plaintext vault rejects unencrypted plaintext_chunk payloads",
            )
        try:
            nonce = base64.b64decode(request.nonce_b64, validate=True)
            ct = base64.b64decode(request.ciphertext_b64, validate=True)
        except Exception as exc:
            raise R42DomainError(
                status_code=400,
                code="INVALID_CIPHERTEXT_ENCODING",
                message="nonce_b64 and ciphertext_b64 must be valid base64",
            ) from exc

        if len(nonce) != 12 or len(ct) < 17:
            raise R42DomainError(
                status_code=400,
                code="INVALID_AES_GCM_PAYLOAD",
                message="AES-256-GCM requires a 12-byte nonce and ciphertext with 16-byte tag",
            )

        blind_node = _blind_node_id(tenant_id, request.node_ref)
        blind_neighbors = sorted({_blind_node_id(tenant_id, n) for n in request.neighbor_refs})
        ct_sha256 = hashlib.sha256(ct).hexdigest()
        chunk_id = f"chk_{uuid.uuid4().hex[:12]}"

        with self.repo._lock:
            self.repo._conn.execute(
                f"""
                INSERT INTO {DOMAIN_TABLE} (
                    chunk_id, tenant_id, resource_id, actor_id, blind_node_id,
                    blind_neighbors_json, nonce_b64, ciphertext_b64, ciphertext_sha256, created_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    chunk_id,
                    tenant_id,
                    resource_id,
                    actor_id,
                    blind_node,
                    json.dumps(blind_neighbors),
                    request.nonce_b64,
                    request.ciphertext_b64,
                    ct_sha256,
                    time.time(),
                ),
            )
            self.repo._conn.commit()

        return StoreEncryptedChunkResponse(
            chunk_id=chunk_id,
            resource_id=resource_id,
            blind_node_id=blind_node,
            blind_neighbor_ids=blind_neighbors,
            ciphertext_sha256=ct_sha256,
            plaintext_chunks_stored=0,
        )

    def blind_traverse(
        self,
        *,
        tenant_id: str,
        resource_id: str,
        request: BlindTraverseRequest,
    ) -> BlindTraverseResponse:
        self.repo.get(tenant_id=tenant_id, resource_id=resource_id)
        with self.repo._lock:
            rows = self.repo._conn.execute(
                f"""
                SELECT chunk_id, blind_node_id, blind_neighbors_json,
                       nonce_b64, ciphertext_b64, ciphertext_sha256
                FROM {DOMAIN_TABLE}
                WHERE tenant_id = ? AND resource_id = ?
                """,
                (tenant_id, resource_id),
            ).fetchall()

        by_node: dict[str, list[dict[str, Any]]] = {}
        adjacency: dict[str, set[str]] = {}
        for row in rows:
            neighbors = json.loads(row[2])
            by_node.setdefault(row[1], []).append(
                {
                    "chunk_id": row[0],
                    "blind_node_id": row[1],
                    "nonce_b64": row[3],
                    "ciphertext_b64": row[4],
                    "ciphertext_sha256": row[5],
                }
            )
            adjacency.setdefault(row[1], set()).update(neighbors)

        visited: list[str] = []
        seen: set[str] = {request.start_blind_node_id}
        queue: deque[tuple[str, int]] = deque([(request.start_blind_node_id, 0)])
        collected: list[dict[str, Any]] = []

        while queue:
            node_id, depth = queue.popleft()
            visited.append(node_id)
            collected.extend(by_node.get(node_id, []))
            if depth >= request.max_hops:
                continue
            for nxt in sorted(adjacency.get(node_id, set())):
                if nxt not in seen:
                    seen.add(nxt)
                    queue.append((nxt, depth + 1))

        return BlindTraverseResponse(
            resource_id=resource_id,
            start_blind_node_id=request.start_blind_node_id,
            visited_blind_node_ids=visited,
            encrypted_chunks=collected,
            plaintext_chunks_stored=0,
        )

    def stream_events(self, *, tenant_id: str, resource_id: str) -> Iterator[str]:
        yield from self.repo.stream_events(tenant_id=tenant_id, resource_id=resource_id)


_SERVICE_LOCK = threading.Lock()
_SERVICE_INSTANCE: E2eeVaultService | None = None


def get_f73_service() -> E2eeVaultService:
    global _SERVICE_INSTANCE
    with _SERVICE_LOCK:
        if _SERVICE_INSTANCE is None:
            _SERVICE_INSTANCE = E2eeVaultService()
        return _SERVICE_INSTANCE


def reset_f73_service(db_path: str | None = None) -> E2eeVaultService:
    global _SERVICE_INSTANCE
    with _SERVICE_LOCK:
        _SERVICE_INSTANCE = E2eeVaultService(db_path=db_path)
        return _SERVICE_INSTANCE
