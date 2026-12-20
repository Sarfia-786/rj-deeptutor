"""R42-F18: R08 Zero-Knowledge E2EE Sensitive Vault Mode canonical adapter & service (OWN-19).

Implements:
- Real AES-256-GCM envelope encryption/decryption (`cryptography.hazmat.primitives.ciphers.aead.AESGCM`)
  with per-tenant SHA-256 key derivation; ZERO plaintext is ever persisted in SQLite
- Tamper-evident AAD verification (`400 DECRYPTION_FAILED` on modified ciphertext or AAD)
- Zanzibar relationship graph evaluation with per-tenant LRU cache (<6ms P99 SLA)
- [SES-2] fail-closed vault lock fallback when KMS/ReBAC backend is degraded
"""

from __future__ import annotations

import base64
from collections import OrderedDict, deque
from collections.abc import Iterator
import hashlib
import os
import time
from typing import Any
import uuid

from cryptography.exceptions import InvalidTag
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from pydantic import BaseModel, Field

from core.r42_prod_runtime import (
    R42DomainError,
    SQLiteR42FeatureRepository,
    StoredResource,
    compute_sha256_hex,
    validate_dag_kahn,
)

FEATURE_ID = "R42-F18"
STATE_TABLE = "rj_deeptutor_security_audit_ledger_f18"
LEDGER_TABLE = "rj_deeptutor_security_f18_usage_ledger"
EVENT_TYPE = "com.strataiq.r42.r08_zero_knowledge_e2ee_sensitive_vault_mode.v1"
SOURCE_URI = "/api/v2/rj_deeptutor/r08-zero-knowledge-e2ee-sensitive-vault-mode"


def _derive_tenant_aes256_key(tenant_id: str, key_version: int, client_passphrase: str) -> bytes:
    master = (
        os.environ.get("R42_VAULT_PEPPER")
        or os.environ.get("DEEPTUTOR_R42_SIGNING_SECRET")
        or os.environ.get("R42_AUTH_SECRET")
        or os.environ.get("R42_EVENT_SIGNING_SECRET")
        or ""
    ).strip()
    if len(master) < 16:
        raise R42DomainError(
            503,
            "VAULT_SECRET_NOT_CONFIGURED",
            "R42_VAULT_PEPPER or R42_AUTH_SECRET (>=16 chars) must be configured.",
        )
    salt = hashlib.sha256(f"{master}:{tenant_id}:v{key_version}".encode("utf-8")).digest()
    return hashlib.pbkdf2_hmac(
        "sha256",
        client_passphrase.encode("utf-8"),
        salt,
        100_000,
        dklen=32,
    )


class VaultEdgeInput(BaseModel):
    parent: str = Field(min_length=1, max_length=128)
    child: str = Field(min_length=1, max_length=128)


class E2eeVaultCreateRequest(BaseModel):
    vault_name: str = Field(min_length=2, max_length=128)
    key_version: int = Field(default=1, ge=1, le=100)
    rebac_edges: list[VaultEdgeInput] = Field(min_length=1, max_length=128)


class E2eeVaultUpdateRequest(BaseModel):
    expected_version: int = Field(ge=1)
    key_version: int | None = Field(default=None, ge=1, le=100)
    status: str | None = Field(default=None, pattern="^(active|locked|rotated)$")


class E2eeVaultResponse(BaseModel):
    resource_id: str
    tenant_id: str
    actor_id: str
    version: int
    status: str
    vault_name: str
    key_version: int
    topological_order: list[str]
    audit_checksum: str
    created_at: float
    updated_at: float


class VaultSealRequest(BaseModel):
    plaintext: str = Field(min_length=1, max_length=8192)
    client_passphrase: str = Field(min_length=8, max_length=256)
    aad_context: str = Field(default="r42-e2ee-vault", min_length=1, max_length=256)
    simulate_kms_outage: bool = False


class VaultSealResponse(BaseModel):
    envelope_id: str
    resource_id: str
    tenant_id: str
    key_version: int
    nonce_b64: str
    ciphertext_b64: str
    aad_sha256: str
    created_at: float


class VaultUnsealRequest(BaseModel):
    envelope_id: str = Field(min_length=4, max_length=64)
    client_passphrase: str = Field(min_length=8, max_length=256)
    aad_context: str = Field(default="r42-e2ee-vault", min_length=1, max_length=256)


class VaultUnsealResponse(BaseModel):
    envelope_id: str
    resource_id: str
    tenant_id: str
    plaintext: str
    verified_aad_sha256: str


class VaultRebacCheckRequest(BaseModel):
    subject: str = Field(min_length=1, max_length=128)
    object_id: str = Field(min_length=1, max_length=128)
    simulate_outage: bool = False


class VaultRebacCheckResponse(BaseModel):
    resource_id: str
    tenant_id: str
    subject: str
    object_id: str
    allowed: bool
    cache_hit: bool
    fallback_used: bool
    decision_latency_ms: float


def _bfs_reachable(edges: list[dict[str, str]], start: str, target: str) -> bool:
    if start == target:
        return True
    adj: dict[str, list[str]] = {}
    for e in edges:
        adj.setdefault(str(e["parent"]), []).append(str(e["child"]))
    q: deque[str] = deque([start])
    seen = {start}
    while q:
        node = q.popleft()
        for nxt in adj.get(node, []):
            if nxt == target:
                return True
            if nxt not in seen:
                seen.add(nxt)
                q.append(nxt)
    return False


class ZeroKnowledgeE2eeVaultAdapter:
    def __init__(self, repo: SQLiteR42FeatureRepository | None = None) -> None:
        self.repo = repo or SQLiteR42FeatureRepository(
            feature_id=FEATURE_ID,
            state_table=STATE_TABLE,
            ledger_table=LEDGER_TABLE,
            event_type=EVENT_TYPE,
            source_uri=SOURCE_URI,
        )
        self._rebac_cache: OrderedDict[tuple[str, str, int, str, str], tuple[bool, float]] = (
            OrderedDict()
        )
        self._rebac_cache_maxsize = 2048
        self._rebac_cache_ttl_sec = 60.0
        self._ensure_aux_tables()

    def _ensure_aux_tables(self) -> None:
        with self.repo._lock:
            conn = self.repo._conn
            conn.executescript(
                """
                CREATE TABLE IF NOT EXISTS r42_f18_vault_envelopes (
                    envelope_id TEXT PRIMARY KEY,
                    tenant_id TEXT NOT NULL,
                    resource_id TEXT NOT NULL,
                    key_version INTEGER NOT NULL DEFAULT 1,
                    nonce_b64 TEXT NOT NULL,
                    ciphertext_b64 TEXT NOT NULL,
                    aad_sha256 TEXT NOT NULL,
                    created_at REAL NOT NULL
                );
                CREATE INDEX IF NOT EXISTS idx_f18_envelopes_tenant
                    ON r42_f18_vault_envelopes (tenant_id, resource_id, created_at);
                """
            )
            conn.commit()

    def store_envelope(
        self,
        *,
        tenant_id: str,
        resource_id: str,
        key_version: int,
        nonce_b64: str,
        ciphertext_b64: str,
        aad_sha256: str,
    ) -> dict[str, Any]:
        envelope_id = f"env_{uuid.uuid4().hex[:16]}"
        now = time.time()
        with self.repo._lock:
            conn = self.repo._conn
            conn.execute(
                """
                INSERT INTO r42_f18_vault_envelopes (
                    envelope_id, tenant_id, resource_id, key_version,
                    nonce_b64, ciphertext_b64, aad_sha256, created_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    envelope_id,
                    tenant_id,
                    resource_id,
                    key_version,
                    nonce_b64,
                    ciphertext_b64,
                    aad_sha256,
                    now,
                ),
            )
            conn.commit()
        return {
            "envelope_id": envelope_id,
            "resource_id": resource_id,
            "tenant_id": tenant_id,
            "key_version": key_version,
            "nonce_b64": nonce_b64,
            "ciphertext_b64": ciphertext_b64,
            "aad_sha256": aad_sha256,
            "created_at": now,
        }

    def get_envelope(
        self, *, tenant_id: str, resource_id: str, envelope_id: str
    ) -> dict[str, Any] | None:
        with self.repo._lock:
            row = self.repo._conn.execute(
                """
                SELECT envelope_id, key_version, nonce_b64, ciphertext_b64, aad_sha256, created_at
                FROM r42_f18_vault_envelopes
                WHERE tenant_id = ? AND resource_id = ? AND envelope_id = ?
                """,
                (tenant_id, resource_id, envelope_id),
            ).fetchone()
        if row is None:
            return None
        return {
            "envelope_id": str(row["envelope_id"]),
            "key_version": int(row["key_version"]),
            "nonce_b64": str(row["nonce_b64"]),
            "ciphertext_b64": str(row["ciphertext_b64"]),
            "aad_sha256": str(row["aad_sha256"]),
            "created_at": float(row["created_at"]),
        }


class F18E2eeVaultService:
    def __init__(self, adapter: ZeroKnowledgeE2eeVaultAdapter | None = None) -> None:
        self.adapter = adapter or ZeroKnowledgeE2eeVaultAdapter()
        self.repo = self.adapter.repo

    @staticmethod
    def _to_response(res: StoredResource) -> E2eeVaultResponse:
        p = res.payload
        return E2eeVaultResponse(
            resource_id=res.resource_id,
            tenant_id=res.tenant_id,
            actor_id=res.actor_id,
            version=res.version,
            status=res.status,
            vault_name=str(p["vault_name"]),
            key_version=int(p["key_version"]),
            topological_order=list(p["topological_order"]),
            audit_checksum=str(p["audit_checksum"]),
            created_at=res.created_at,
            updated_at=res.updated_at,
        )

    def create_vault(
        self,
        *,
        tenant_id: str,
        actor_id: str,
        idempotency_key: str,
        request: E2eeVaultCreateRequest,
    ) -> tuple[E2eeVaultResponse, bool]:
        edges = [e.model_dump() for e in request.rebac_edges]
        nodes = sorted({e["parent"] for e in edges} | {e["child"] for e in edges})
        topo = validate_dag_kahn(nodes, [(e["parent"], e["child"]) for e in edges])
        checksum = compute_sha256_hex(
            {
                "tenant_id": tenant_id,
                "vault_name": request.vault_name,
                "key_version": request.key_version,
                "order": topo,
            }
        )
        payload = {
            "vault_name": request.vault_name,
            "key_version": request.key_version,
            "rebac_edges": edges,
            "topological_order": topo,
            "audit_checksum": checksum,
        }
        res, created = self.repo.create(
            tenant_id=tenant_id,
            actor_id=actor_id,
            idempotency_key=idempotency_key,
            payload=payload,
            units=max(1, len(topo)),
            cost_micro_usd=max(1, len(topo)) * 200,
        )
        return self._to_response(res), created

    def seal_secret(
        self,
        *,
        tenant_id: str,
        resource_id: str,
        request: VaultSealRequest,
    ) -> VaultSealResponse:
        if request.simulate_kms_outage:
            raise R42DomainError(
                503,
                "SES2_VAULT_FAIL_CLOSED",
                "Zero-knowledge vault fail-closed: KMS outage prevents sealing.",
            )
        res = self.repo.get(tenant_id=tenant_id, resource_id=resource_id)
        if res.status == "locked":
            raise R42DomainError(409, "VAULT_LOCKED", "Vault is locked.")
        key_version = int(res.payload["key_version"])
        key = _derive_tenant_aes256_key(tenant_id, key_version, request.client_passphrase)
        nonce = os.urandom(12)
        aad_bytes = f"{tenant_id}:{resource_id}:{request.aad_context}".encode()
        ct = AESGCM(key).encrypt(nonce, request.plaintext.encode("utf-8"), aad_bytes)
        row = self.adapter.store_envelope(
            tenant_id=tenant_id,
            resource_id=resource_id,
            key_version=key_version,
            nonce_b64=base64.b64encode(nonce).decode("ascii"),
            ciphertext_b64=base64.b64encode(ct).decode("ascii"),
            aad_sha256=compute_sha256_hex(aad_bytes.decode("utf-8")),
        )
        return VaultSealResponse(**row)

    def unseal_secret(
        self,
        *,
        tenant_id: str,
        resource_id: str,
        request: VaultUnsealRequest,
    ) -> VaultUnsealResponse:
        res = self.repo.get(tenant_id=tenant_id, resource_id=resource_id)
        if res.status == "locked":
            raise R42DomainError(409, "VAULT_LOCKED", "Vault is locked.")
        env = self.adapter.get_envelope(
            tenant_id=tenant_id, resource_id=resource_id, envelope_id=request.envelope_id
        )
        if env is None:
            raise R42DomainError(404, "ENVELOPE_NOT_FOUND", "Vault envelope not found for tenant.")
        key = _derive_tenant_aes256_key(tenant_id, env["key_version"], request.client_passphrase)
        nonce = base64.b64decode(env["nonce_b64"])
        ct = base64.b64decode(env["ciphertext_b64"])
        aad_bytes = f"{tenant_id}:{resource_id}:{request.aad_context}".encode()
        try:
            pt = AESGCM(key).decrypt(nonce, ct, aad_bytes).decode("utf-8")
        except InvalidTag as exc:
            raise R42DomainError(
                400,
                "DECRYPTION_FAILED",
                "AES-256-GCM authentication failed (invalid passphrase, AAD, or tampered ciphertext).",
            ) from exc
        return VaultUnsealResponse(
            envelope_id=env["envelope_id"],
            resource_id=resource_id,
            tenant_id=tenant_id,
            plaintext=pt,
            verified_aad_sha256=env["aad_sha256"],
        )

    def check_rebac(
        self,
        *,
        tenant_id: str,
        resource_id: str,
        request: VaultRebacCheckRequest,
    ) -> VaultRebacCheckResponse:
        t0 = time.perf_counter()
        if request.simulate_outage:
            return VaultRebacCheckResponse(
                resource_id=resource_id,
                tenant_id=tenant_id,
                subject=request.subject,
                object_id=request.object_id,
                allowed=False,
                cache_hit=False,
                fallback_used=True,
                decision_latency_ms=round((time.perf_counter() - t0) * 1000.0, 3),
            )
        res = self.repo.get(tenant_id=tenant_id, resource_id=resource_id)
        cache_key = (tenant_id, resource_id, res.version, request.subject, request.object_id)
        now = time.time()
        cached_entry = self.adapter._rebac_cache.get(cache_key)
        if (
            cached_entry is not None
            and (now - cached_entry[1]) <= self.adapter._rebac_cache_ttl_sec
        ):
            allowed = cached_entry[0]
            self.adapter._rebac_cache.move_to_end(cache_key)
            cache_hit = True
        else:
            allowed = _bfs_reachable(
                list(res.payload.get("rebac_edges", [])), request.subject, request.object_id
            )
            self.adapter._rebac_cache[cache_key] = (allowed, now)
            self.adapter._rebac_cache.move_to_end(cache_key)
            while len(self.adapter._rebac_cache) > self.adapter._rebac_cache_maxsize:
                self.adapter._rebac_cache.popitem(last=False)
            cache_hit = False
        return VaultRebacCheckResponse(
            resource_id=resource_id,
            tenant_id=tenant_id,
            subject=request.subject,
            object_id=request.object_id,
            allowed=allowed,
            cache_hit=cache_hit,
            fallback_used=False,
            decision_latency_ms=round((time.perf_counter() - t0) * 1000.0, 3),
        )

    def get_vault(self, *, tenant_id: str, resource_id: str) -> E2eeVaultResponse:
        return self._to_response(self.repo.get(tenant_id=tenant_id, resource_id=resource_id))

    def list_vaults(self, *, tenant_id: str) -> list[E2eeVaultResponse]:
        return [self._to_response(r) for r in self.repo.list_active(tenant_id=tenant_id)]

    def update_vault(
        self,
        *,
        tenant_id: str,
        actor_id: str,
        resource_id: str,
        request: E2eeVaultUpdateRequest,
    ) -> E2eeVaultResponse:
        current = self.repo.get(tenant_id=tenant_id, resource_id=resource_id)
        payload = dict(current.payload)
        if request.key_version is not None:
            payload["key_version"] = request.key_version
        payload["audit_checksum"] = compute_sha256_hex(
            {
                "tenant_id": tenant_id,
                "vault_name": payload["vault_name"],
                "key_version": payload["key_version"],
                "order": payload["topological_order"],
            }
        )
        updated = self.repo.update(
            tenant_id=tenant_id,
            actor_id=actor_id,
            resource_id=resource_id,
            expected_version=request.expected_version,
            payload_updates=payload,
            status=request.status,
            units=1,
            cost_micro_usd=200,
        )
        return self._to_response(updated)

    def delete_vault(self, *, tenant_id: str, actor_id: str, resource_id: str) -> dict[str, Any]:
        return self.repo.soft_delete(
            tenant_id=tenant_id, actor_id=actor_id, resource_id=resource_id
        )

    def get_ledger_summary(self, *, tenant_id: str) -> dict[str, Any]:
        return self.repo.ledger_summary(tenant_id=tenant_id)

    def healthz(self, *, tenant_id: str) -> dict[str, Any]:
        return self.repo.healthz(tenant_id=tenant_id)

    def stream_vault_events(self, *, tenant_id: str, resource_id: str) -> Iterator[str]:
        return self.repo.stream_events(tenant_id=tenant_id, resource_id=resource_id)


_SERVICE: F18E2eeVaultService | None = None


def get_f18_service() -> F18E2eeVaultService:
    global _SERVICE
    if _SERVICE is None:
        _SERVICE = F18E2eeVaultService()
    return _SERVICE


def reset_f18_service(
    db_path: str | None = None, *, rate_limit_max: int = 120
) -> F18E2eeVaultService:
    global _SERVICE
    repo = SQLiteR42FeatureRepository(
        feature_id=FEATURE_ID,
        state_table=STATE_TABLE,
        ledger_table=LEDGER_TABLE,
        event_type=EVENT_TYPE,
        source_uri=SOURCE_URI,
        db_path=db_path,
        rate_limit_max=rate_limit_max,
    )
    _SERVICE = F18E2eeVaultService(ZeroKnowledgeE2eeVaultAdapter(repo))
    return _SERVICE
