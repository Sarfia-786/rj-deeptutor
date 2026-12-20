"""Layer 2 canonical adapter for R42-F78 (P6 StrataIQ + Portfolio GraphRAG Blueprint)."""

from __future__ import annotations

from collections.abc import Iterator
from datetime import UTC, datetime
import json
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

FEATURE_ID = "R42-F78"
STATE_TABLE = "r42_f78_strataiq_blueprint_state"
LEDGER_TABLE = "r42_f78_usage_ledger"
DOMAIN_TABLE = "r42_f78_portfolio_events"
SOURCE_URI = "/r42/f78/strataiq-blueprint"
PORTFOLIO_REPOS = frozenset({"R24", "R37", "R41", "R19", "R26", "R32"})
PORTFOLIO_ROLES = frozenset({"admin", "portfolio_reader", "strataiq_analyst"})


class StrataiqBlueprintCreateRequest(BaseModel):
    name: str = Field(min_length=1, max_length=120)
    connected_repos: list[str] = Field(
        default_factory=lambda: ["R24", "R37", "R41", "R19", "R26", "R32"]
    )
    global_rebac_enforced: bool = True
    e2ee_enabled: bool = True


class StrataiqBlueprintUpdateRequest(BaseModel):
    expected_version: int = Field(ge=1)
    connected_repos: list[str] | None = None
    global_rebac_enforced: bool | None = None
    e2ee_enabled: bool | None = None
    status: str | None = None


class StrataiqBlueprintResponse(BaseModel):
    resource_id: str
    tenant_id: str
    actor_id: str
    version: int
    status: str
    payload: dict[str, Any]
    payload_sha256: str
    created_at: float
    updated_at: float


class FederatedQueryRequest(BaseModel):
    query: str = Field(min_length=1, max_length=1000)
    target_repos: list[str] = Field(default_factory=lambda: ["R24", "R37", "R41"])
    r42_online: bool = True


class FederatedQueryResponse(BaseModel):
    event_id: str
    resource_id: str
    repos_queried: list[str]
    r24_local_hybrid_fallback: bool
    cloudevent: dict[str, Any]
    cross_platform_coverage_pct: float
    latency_ms: float


def _to_response(res: StoredResource) -> StrataiqBlueprintResponse:
    return StrataiqBlueprintResponse(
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


class StrataiqBlueprintService:
    def __init__(self, db_path: str | None = None) -> None:
        self.repo = SQLiteR42FeatureRepository(
            feature_id=FEATURE_ID,
            state_table=STATE_TABLE,
            ledger_table=LEDGER_TABLE,
            event_type="r42.portfolio.blueprint.v1",
            source_uri=SOURCE_URI,
            db_path=db_path,
        )
        self._ensure_domain_table()

    def _ensure_domain_table(self) -> None:
        with self.repo._lock:
            self.repo._conn.execute(
                f"""
                CREATE TABLE IF NOT EXISTS {DOMAIN_TABLE} (
                    event_id TEXT PRIMARY KEY,
                    tenant_id TEXT NOT NULL,
                    resource_id TEXT NOT NULL,
                    actor_id TEXT NOT NULL,
                    cloudevent_type TEXT NOT NULL,
                    repos_queried_json TEXT NOT NULL,
                    r24_local_hybrid_fallback INTEGER NOT NULL DEFAULT 0,
                    envelope_json TEXT NOT NULL,
                    latency_ms REAL NOT NULL,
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
        request: StrataiqBlueprintCreateRequest,
    ) -> tuple[StrataiqBlueprintResponse, bool]:
        normalized = [r.strip().upper() for r in request.connected_repos]
        invalid = [r for r in normalized if r not in PORTFOLIO_REPOS]
        if invalid:
            raise R42DomainError(
                status_code=400,
                code="UNSUPPORTED_PORTFOLIO_REPO",
                message=f"Unsupported portfolio repositories: {', '.join(invalid)}",
            )
        payload = request.model_dump()
        payload["connected_repos"] = sorted(set(normalized))
        res, created = self.repo.create(
            tenant_id=tenant_id,
            actor_id=actor_id,
            idempotency_key=idempotency_key,
            payload=payload,
            units=1,
            cost_micro_usd=30,
        )
        return _to_response(res), created

    def list_active(self, *, tenant_id: str) -> list[StrataiqBlueprintResponse]:
        return [_to_response(r) for r in self.repo.list_active(tenant_id=tenant_id)]

    def get(self, *, tenant_id: str, resource_id: str) -> StrataiqBlueprintResponse:
        return _to_response(self.repo.get(tenant_id=tenant_id, resource_id=resource_id))

    def update(
        self,
        *,
        tenant_id: str,
        actor_id: str,
        resource_id: str,
        request: StrataiqBlueprintUpdateRequest,
    ) -> StrataiqBlueprintResponse:
        current = self.repo.get(tenant_id=tenant_id, resource_id=resource_id)
        payload = dict(current.payload)
        if request.connected_repos is not None:
            normalized = [r.strip().upper() for r in request.connected_repos]
            invalid = [r for r in normalized if r not in PORTFOLIO_REPOS]
            if invalid:
                raise R42DomainError(
                    status_code=400,
                    code="UNSUPPORTED_PORTFOLIO_REPO",
                    message=f"Unsupported portfolio repositories: {', '.join(invalid)}",
                )
            payload["connected_repos"] = sorted(set(normalized))
        if request.global_rebac_enforced is not None:
            payload["global_rebac_enforced"] = request.global_rebac_enforced
        if request.e2ee_enabled is not None:
            payload["e2ee_enabled"] = request.e2ee_enabled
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

    def federated_query(
        self,
        *,
        tenant_id: str,
        actor_id: str,
        actor_roles: set[str],
        resource_id: str,
        request: FederatedQueryRequest,
    ) -> FederatedQueryResponse:
        t0 = time.perf_counter()
        res = self.repo.get(tenant_id=tenant_id, resource_id=resource_id)
        if res.payload.get("global_rebac_enforced", True) and not (
            {r.lower() for r in actor_roles} & PORTFOLIO_ROLES
        ):
            raise R42DomainError(
                status_code=403,
                code="REBAC_PORTFOLIO_DENIED",
                message="Global R22 ReBAC requires admin, portfolio_reader, or strataiq_analyst role",
            )

        requested = sorted({r.strip().upper() for r in request.target_repos})
        fallback = not request.r42_online
        repos_queried = ["R24"] if fallback else requested
        event_id = f"ce_{uuid.uuid4().hex[:12]}"
        ce_type = "r42.portfolio.fallback.v1" if fallback else "r42.portfolio.query.v1"
        envelope = {
            "specversion": "1.0",
            "id": event_id,
            "source": f"urn:strataiq:r42:{tenant_id}:{resource_id}",
            "type": ce_type,
            "time": datetime.now(UTC).isoformat(),
            "datacontenttype": "application/json",
            "data": {
                "query": request.query,
                "repos_queried": repos_queried,
                "r24_local_hybrid_fallback": fallback,
                "e2ee_enabled": bool(res.payload.get("e2ee_enabled", True)),
            },
        }
        latency_ms = round((time.perf_counter() - t0) * 1000.0, 3)

        with self.repo._lock:
            self.repo._conn.execute(
                f"""
                INSERT INTO {DOMAIN_TABLE} (
                    event_id, tenant_id, resource_id, actor_id, cloudevent_type,
                    repos_queried_json, r24_local_hybrid_fallback, envelope_json,
                    latency_ms, created_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    event_id,
                    tenant_id,
                    resource_id,
                    actor_id,
                    ce_type,
                    json.dumps(repos_queried),
                    int(fallback),
                    json.dumps(envelope, sort_keys=True),
                    latency_ms,
                    time.time(),
                ),
            )
            self.repo._conn.commit()

        coverage = 100.0 if not fallback else round((1.0 / max(1, len(requested))) * 100.0, 2)
        return FederatedQueryResponse(
            event_id=event_id,
            resource_id=resource_id,
            repos_queried=repos_queried,
            r24_local_hybrid_fallback=fallback,
            cloudevent=envelope,
            cross_platform_coverage_pct=coverage,
            latency_ms=latency_ms,
        )

    def list_cloudevents(self, *, tenant_id: str, resource_id: str) -> list[dict[str, Any]]:
        self.repo.get(tenant_id=tenant_id, resource_id=resource_id)
        with self.repo._lock:
            rows = self.repo._conn.execute(
                f"""
                SELECT event_id, cloudevent_type, r24_local_hybrid_fallback, envelope_json
                FROM {DOMAIN_TABLE}
                WHERE tenant_id = ? AND resource_id = ?
                ORDER BY created_at DESC
                """,
                (tenant_id, resource_id),
            ).fetchall()
        return [
            {
                "event_id": row[0],
                "cloudevent_type": row[1],
                "r24_local_hybrid_fallback": bool(row[2]),
                "envelope": json.loads(row[3]),
            }
            for row in rows
        ]

    def stream_events(self, *, tenant_id: str, resource_id: str) -> Iterator[str]:
        yield from self.repo.stream_events(tenant_id=tenant_id, resource_id=resource_id)


_SERVICE_LOCK = threading.Lock()
_SERVICE_INSTANCE: StrataiqBlueprintService | None = None


def get_f78_service() -> StrataiqBlueprintService:
    global _SERVICE_INSTANCE
    with _SERVICE_LOCK:
        if _SERVICE_INSTANCE is None:
            _SERVICE_INSTANCE = StrataiqBlueprintService()
        return _SERVICE_INSTANCE


def reset_f78_service(db_path: str | None = None) -> StrataiqBlueprintService:
    global _SERVICE_INSTANCE
    with _SERVICE_LOCK:
        _SERVICE_INSTANCE = StrataiqBlueprintService(db_path=db_path)
        return _SERVICE_INSTANCE
