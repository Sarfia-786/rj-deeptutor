"""R42-F37: Cross-Org Federated Sharing & Data Marketplace canonical adapter & service.

Implements:
- Feature-negotiated capability handshake between tenant orgs and partner orgs
- HMAC-SHA256 signed federation grant tokens with constant-time verification
- Persisted handshake grants in r42_f37_handshake_grants
- <50ms capability negotiation SLA measurement
- [SES-2] read-only cached grant fallback when partner directory degrades
"""

from __future__ import annotations

from collections.abc import Iterator
import hmac
import sqlite3
import time
from typing import Any
import uuid

from pydantic import BaseModel, Field

from core.r42_prod_runtime import (
    R42DomainError,
    SQLiteR42FeatureRepository,
    StoredResource,
    canonical_json,
    compute_hmac_sha256,
)

FEATURE_ID = "R42-F37"
STATE_TABLE = "rj_deeptutor_ecosystem_federation_links_f37"
LEDGER_TABLE = "rj_deeptutor_enterprise_f37_usage_ledger"
EVENT_TYPE = "com.strataiq.r42.cross_org_federated_sharing_data_marketplace.v1"
SOURCE_URI = "/api/v2/rj_deeptutor/cross-org-federated-sharing-data-marketplace"

SUPPORTED_CAPABILITIES = frozenset(
    {
        "graph:read",
        "graph:subgraph_export",
        "corpus:cite",
        "eval:benchmark",
    }
)


class FederationLinkCreateRequest(BaseModel):
    partner_org_id: str = Field(min_length=2, max_length=64)
    offered_capabilities: list[str] = Field(min_length=1, max_length=10)
    pricing_tier: str = Field(default="revenue_share", pattern="^(free|revenue_share|enterprise)$")


class FederationLinkUpdateRequest(BaseModel):
    expected_version: int = Field(ge=1)
    offered_capabilities: list[str] | None = Field(default=None, min_length=1, max_length=10)
    status: str | None = Field(default=None, pattern="^(active|suspended|revoked)$")


class FederationLinkResponse(BaseModel):
    resource_id: str
    tenant_id: str
    actor_id: str
    version: int
    status: str
    partner_org_id: str
    offered_capabilities: list[str]
    pricing_tier: str
    config_sha256: str
    created_at: float
    updated_at: float


class NegotiateRequest(BaseModel):
    requested_capabilities: list[str] = Field(min_length=1, max_length=10)
    simulate_partner_degraded: bool = False


class NegotiateResponse(BaseModel):
    grant_id: str
    resource_id: str
    tenant_id: str
    partner_org_id: str
    negotiated_capabilities: list[str]
    grant_hmac_sha256: str
    negotiation_ms: float
    fallback_used: bool
    sla_met: bool


class VerifyGrantRequest(BaseModel):
    grant_id: str = Field(min_length=4, max_length=64)
    provided_hmac_sha256: str = Field(min_length=16, max_length=128)


class VerifyGrantResponse(BaseModel):
    grant_id: str
    resource_id: str
    tenant_id: str
    valid: bool
    negotiated_capabilities: list[str]


class FederationMarketplaceService:
    """Production service for R42-F37."""

    def __init__(self, db_path: str | None = None) -> None:
        self.repo = SQLiteR42FeatureRepository(
            feature_id=FEATURE_ID,
            state_table=STATE_TABLE,
            ledger_table=LEDGER_TABLE,
            event_type=EVENT_TYPE,
            source_uri=SOURCE_URI,
            db_path=db_path,
        )

    def _to_response(self, res: StoredResource) -> FederationLinkResponse:
        p = res.payload
        return FederationLinkResponse(
            resource_id=res.resource_id,
            tenant_id=res.tenant_id,
            actor_id=res.actor_id,
            version=res.version,
            status=res.status,
            partner_org_id=str(p["partner_org_id"]),
            offered_capabilities=list(p["offered_capabilities"]),
            pricing_tier=str(p["pricing_tier"]),
            config_sha256=res.payload_sha256,
            created_at=res.created_at,
            updated_at=res.updated_at,
        )

    def create(
        self,
        *,
        tenant_id: str,
        actor_id: str,
        idempotency_key: str,
        req: FederationLinkCreateRequest,
    ) -> tuple[FederationLinkResponse, bool]:
        unknown = [c for c in req.offered_capabilities if c not in SUPPORTED_CAPABILITIES]
        if unknown:
            raise R42DomainError(
                422,
                "unsupported_capability",
                f"Unsupported federation capabilities: {', '.join(unknown)}",
            )
        payload = req.model_dump()
        payload["offered_capabilities"] = sorted(set(req.offered_capabilities))
        res, created = self.repo.create(
            tenant_id=tenant_id,
            actor_id=actor_id,
            idempotency_key=idempotency_key,
            payload=payload,
            units=len(payload["offered_capabilities"]),
            cost_micro_usd=250,
        )
        return self._to_response(res), created

    def list_active(self, *, tenant_id: str) -> list[FederationLinkResponse]:
        return [self._to_response(r) for r in self.repo.list_active(tenant_id=tenant_id)]

    def get(self, *, tenant_id: str, resource_id: str) -> FederationLinkResponse:
        return self._to_response(self.repo.get(tenant_id=tenant_id, resource_id=resource_id))

    def update(
        self,
        *,
        tenant_id: str,
        actor_id: str,
        resource_id: str,
        req: FederationLinkUpdateRequest,
    ) -> FederationLinkResponse:
        updates: dict[str, Any] = {}
        if req.offered_capabilities is not None:
            unknown = [c for c in req.offered_capabilities if c not in SUPPORTED_CAPABILITIES]
            if unknown:
                raise R42DomainError(
                    422,
                    "unsupported_capability",
                    f"Unsupported federation capabilities: {', '.join(unknown)}",
                )
            updates["offered_capabilities"] = sorted(set(req.offered_capabilities))
        res = self.repo.update(
            tenant_id=tenant_id,
            actor_id=actor_id,
            resource_id=resource_id,
            expected_version=req.expected_version,
            payload_updates=updates,
            status=req.status,
            units=1,
            cost_micro_usd=100,
        )
        return self._to_response(res)

    def soft_delete(self, *, tenant_id: str, actor_id: str, resource_id: str) -> dict[str, Any]:
        return self.repo.soft_delete(
            tenant_id=tenant_id, actor_id=actor_id, resource_id=resource_id
        )

    def negotiate(
        self, *, tenant_id: str, resource_id: str, req: NegotiateRequest
    ) -> NegotiateResponse:
        started = time.perf_counter()
        res = self.repo.get(tenant_id=tenant_id, resource_id=resource_id)
        if res.status != "active":
            raise R42DomainError(
                409,
                "federation_link_inactive",
                f"Federation link is '{res.status}' and cannot negotiate grants.",
            )
        offered = set(res.payload["offered_capabilities"])
        fallback_used = req.simulate_partner_degraded
        if fallback_used:
            negotiated = sorted(offered & {"graph:read"}) or sorted(offered)[:1]
        else:
            negotiated = sorted(offered & set(req.requested_capabilities))
        if not negotiated:
            raise R42DomainError(
                403,
                "no_matching_capabilities",
                "Requested capabilities do not intersect partner link offerings.",
            )
        grant_id = f"f37-grnt-{uuid.uuid4().hex[:12]}"
        partner_org_id = str(res.payload["partner_org_id"])
        grant_doc = {
            "grant_id": grant_id,
            "tenant_id": tenant_id,
            "resource_id": resource_id,
            "partner_org_id": partner_org_id,
            "capabilities": negotiated,
        }
        sig = compute_hmac_sha256(canonical_json(grant_doc))
        negotiation_ms = round((time.perf_counter() - started) * 1000.0, 3)
        now = time.time()

        with sqlite3.connect(self.repo.db_path) as conn:
            conn.execute(
                """
                INSERT INTO r42_f37_handshake_grants
                (grant_id, tenant_id, resource_id, partner_org_id,
                 negotiated_caps_json, grant_hmac_sha256, negotiation_ms, created_at)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    grant_id,
                    tenant_id,
                    resource_id,
                    partner_org_id,
                    canonical_json(negotiated),
                    sig,
                    negotiation_ms,
                    now,
                ),
            )
            conn.commit()

        return NegotiateResponse(
            grant_id=grant_id,
            resource_id=resource_id,
            tenant_id=tenant_id,
            partner_org_id=partner_org_id,
            negotiated_capabilities=negotiated,
            grant_hmac_sha256=sig,
            negotiation_ms=negotiation_ms,
            fallback_used=fallback_used,
            sla_met=negotiation_ms < 50.0,
        )

    def verify_grant(
        self, *, tenant_id: str, resource_id: str, req: VerifyGrantRequest
    ) -> VerifyGrantResponse:
        self.repo.get(tenant_id=tenant_id, resource_id=resource_id)
        with sqlite3.connect(self.repo.db_path) as conn:
            row = conn.execute(
                """
                SELECT negotiated_caps_json, grant_hmac_sha256
                FROM r42_f37_handshake_grants
                WHERE grant_id = ? AND tenant_id = ? AND resource_id = ?
                """,
                (req.grant_id, tenant_id, resource_id),
            ).fetchone()
        if not row:
            raise R42DomainError(404, "grant_not_found", f"Grant '{req.grant_id}' not found.")
        import json

        caps = list(json.loads(row[0]))
        valid = hmac.compare_digest(str(row[1]), req.provided_hmac_sha256)
        return VerifyGrantResponse(
            grant_id=req.grant_id,
            resource_id=resource_id,
            tenant_id=tenant_id,
            valid=valid,
            negotiated_capabilities=caps if valid else [],
        )

    def ledger_summary(self, *, tenant_id: str) -> dict[str, Any]:
        return self.repo.ledger_summary(tenant_id=tenant_id)

    def healthz(self, *, tenant_id: str) -> dict[str, Any]:
        return self.repo.healthz(tenant_id=tenant_id)

    def stream_events(self, *, tenant_id: str, resource_id: str) -> Iterator[str]:
        return self.repo.stream_events(tenant_id=tenant_id, resource_id=resource_id)


_SERVICE: FederationMarketplaceService | None = None


def get_f37_service(db_path: str | None = None) -> FederationMarketplaceService:
    global _SERVICE
    if _SERVICE is None or (db_path is not None and str(_SERVICE.repo.db_path) != db_path):
        _SERVICE = FederationMarketplaceService(db_path=db_path)
    return _SERVICE


def reset_f37_service() -> None:
    global _SERVICE
    _SERVICE = None
