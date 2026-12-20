"""R42-F70 Per-Node/Edge & Query-Token Metering canonical adapter."""

from __future__ import annotations

from collections.abc import Iterator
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

FEATURE_ID = "R42-F70"
STATE_TABLE = "r42_f70_metering_state"
LEDGER_TABLE = "r42_f70_usage_ledger"
DOMAIN_TABLE = "r42_f70_meter_events"
EVENT_TYPE = "com.strataiq.r42.metering.v1"
SOURCE_URI = "/r42/f70/metering"

DEFAULT_TOKEN_BUDGET_CAP = 8000
DEFAULT_MICRO_USD_PER_NODE = 2
DEFAULT_MICRO_USD_PER_EDGE = 1
DEFAULT_MICRO_USD_PER_1K_TOKENS = 500


class MeteringCreateRequest(BaseModel):
    name: str
    token_budget_cap: int = Field(default=DEFAULT_TOKEN_BUDGET_CAP, ge=100, le=1000000)
    micro_usd_per_node: int = Field(default=DEFAULT_MICRO_USD_PER_NODE, ge=1)
    micro_usd_per_edge: int = Field(default=DEFAULT_MICRO_USD_PER_EDGE, ge=1)
    micro_usd_per_1k_tokens: int = Field(default=DEFAULT_MICRO_USD_PER_1K_TOKENS, ge=1)


class MeteringUpdateRequest(BaseModel):
    expected_version: int = Field(ge=1)
    token_budget_cap: int | None = Field(default=None, ge=100, le=1000000)
    status: str | None = None


class MeteringResponse(BaseModel):
    resource_id: str
    tenant_id: str
    actor_id: str
    version: int
    status: str
    payload_sha256: str
    name: str
    token_budget_cap: int
    micro_usd_per_node: int
    micro_usd_per_edge: int
    micro_usd_per_1k_tokens: int
    created_at: float
    updated_at: float


class MeterQueryRequest(BaseModel):
    query_id: str
    nodes_traversed: int = Field(ge=0)
    edges_traversed: int = Field(ge=0)
    requested_tokens: int = Field(ge=1)
    enforce_hard_cap: bool = False


class MeterQueryResponse(BaseModel):
    meter_id: str
    resource_id: str
    tenant_id: str
    actor_id: str
    query_id: str
    nodes_traversed: int
    edges_traversed: int
    requested_tokens: int
    query_tokens: int
    billed_micro_usd: int
    budget_capped: bool
    r20_billing_event_id: str
    unbilled_queries_pct: float
    cost_breakdown: dict[str, int]
    latency_ms: float
    created_at: float


def _to_response(res: StoredResource) -> MeteringResponse:
    p = res.payload
    return MeteringResponse(
        resource_id=res.resource_id,
        tenant_id=res.tenant_id,
        actor_id=res.actor_id,
        version=res.version,
        status=res.status,
        payload_sha256=res.payload_sha256,
        name=str(p["name"]),
        token_budget_cap=int(p.get("token_budget_cap", DEFAULT_TOKEN_BUDGET_CAP)),
        micro_usd_per_node=int(p.get("micro_usd_per_node", DEFAULT_MICRO_USD_PER_NODE)),
        micro_usd_per_edge=int(p.get("micro_usd_per_edge", DEFAULT_MICRO_USD_PER_EDGE)),
        micro_usd_per_1k_tokens=int(
            p.get("micro_usd_per_1k_tokens", DEFAULT_MICRO_USD_PER_1K_TOKENS)
        ),
        created_at=res.created_at,
        updated_at=res.updated_at,
    )


class MeteringService:
    def __init__(self, db_path: str | None = None) -> None:
        self.repo = SQLiteR42FeatureRepository(
            feature_id=FEATURE_ID,
            state_table=STATE_TABLE,
            ledger_table=LEDGER_TABLE,
            event_type=EVENT_TYPE,
            source_uri=SOURCE_URI,
            db_path=db_path,
        )
        self._ensure_domain_table()

    def _ensure_domain_table(self) -> None:
        with self.repo._lock:
            self.repo._conn.execute(
                f"""
                CREATE TABLE IF NOT EXISTS {DOMAIN_TABLE} (
                    meter_id TEXT PRIMARY KEY,
                    tenant_id TEXT NOT NULL,
                    resource_id TEXT NOT NULL,
                    actor_id TEXT NOT NULL,
                    nodes_traversed INTEGER NOT NULL,
                    edges_traversed INTEGER NOT NULL,
                    query_tokens INTEGER NOT NULL,
                    billed_micro_usd INTEGER NOT NULL,
                    budget_capped INTEGER NOT NULL DEFAULT 0,
                    r20_billing_event_id TEXT NOT NULL,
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
        request: MeteringCreateRequest,
    ) -> tuple[MeteringResponse, bool]:
        payload = {
            "name": request.name,
            "token_budget_cap": request.token_budget_cap,
            "micro_usd_per_node": request.micro_usd_per_node,
            "micro_usd_per_edge": request.micro_usd_per_edge,
            "micro_usd_per_1k_tokens": request.micro_usd_per_1k_tokens,
        }
        res, created = self.repo.create(
            tenant_id=tenant_id,
            actor_id=actor_id,
            idempotency_key=idempotency_key,
            payload=payload,
            units=1,
            cost_micro_usd=request.micro_usd_per_node,
        )
        return _to_response(res), created

    def list_active(self, *, tenant_id: str) -> list[MeteringResponse]:
        return [_to_response(r) for r in self.repo.list_active(tenant_id=tenant_id)]

    def get(self, *, tenant_id: str, resource_id: str) -> MeteringResponse:
        return _to_response(self.repo.get(tenant_id=tenant_id, resource_id=resource_id))

    def update(
        self,
        *,
        tenant_id: str,
        actor_id: str,
        resource_id: str,
        request: MeteringUpdateRequest,
    ) -> MeteringResponse:
        payload_updates: dict[str, Any] = {}
        if request.token_budget_cap is not None:
            payload_updates["token_budget_cap"] = request.token_budget_cap
        updated = self.repo.update(
            tenant_id=tenant_id,
            actor_id=actor_id,
            resource_id=resource_id,
            expected_version=request.expected_version,
            payload_updates=payload_updates,
            status=request.status,
            units=1,
            cost_micro_usd=0,
        )
        return _to_response(updated)

    def soft_delete(self, *, tenant_id: str, actor_id: str, resource_id: str) -> dict[str, Any]:
        return self.repo.soft_delete(
            tenant_id=tenant_id, actor_id=actor_id, resource_id=resource_id
        )

    def meter_query(
        self,
        *,
        tenant_id: str,
        actor_id: str,
        resource_id: str,
        request: MeterQueryRequest,
    ) -> MeterQueryResponse:
        started = time.perf_counter()
        res = self.repo.get(tenant_id=tenant_id, resource_id=resource_id)
        payload = res.payload

        token_budget_cap = int(payload.get("token_budget_cap", DEFAULT_TOKEN_BUDGET_CAP))
        micro_usd_per_node = int(payload.get("micro_usd_per_node", DEFAULT_MICRO_USD_PER_NODE))
        micro_usd_per_edge = int(payload.get("micro_usd_per_edge", DEFAULT_MICRO_USD_PER_EDGE))
        micro_usd_per_1k_tokens = int(
            payload.get("micro_usd_per_1k_tokens", DEFAULT_MICRO_USD_PER_1K_TOKENS)
        )

        if request.requested_tokens > token_budget_cap:
            if request.enforce_hard_cap:
                raise R42DomainError(
                    status_code=429,
                    code="TOKEN_BUDGET_CAP_EXCEEDED",
                    message=(
                        f"Query token request {request.requested_tokens} "
                        f"exceeds cap {token_budget_cap}"
                    ),
                )
            billed_tokens = token_budget_cap
            budget_capped = True
        else:
            billed_tokens = request.requested_tokens
            budget_capped = False

        nodes_micro_usd = request.nodes_traversed * micro_usd_per_node
        edges_micro_usd = request.edges_traversed * micro_usd_per_edge
        tokens_micro_usd = max(1, (billed_tokens * micro_usd_per_1k_tokens) // 1000)
        billed_micro_usd = nodes_micro_usd + edges_micro_usd + tokens_micro_usd

        cost_breakdown = {
            "nodes_micro_usd": nodes_micro_usd,
            "edges_micro_usd": edges_micro_usd,
            "tokens_micro_usd": tokens_micro_usd,
        }

        meter_id = f"mtr_{uuid.uuid4().hex[:16]}"
        r20_billing_event_id = f"r20_evt_{uuid.uuid4().hex[:12]}"
        now = time.time()
        latency_ms = round((time.perf_counter() - started) * 1000.0, 3)
        total_units = request.nodes_traversed + request.edges_traversed + billed_tokens

        with self.repo._lock:
            self.repo._conn.execute(
                f"""
                INSERT INTO {DOMAIN_TABLE} (
                    meter_id, tenant_id, resource_id, actor_id,
                    nodes_traversed, edges_traversed, query_tokens,
                    billed_micro_usd, budget_capped, r20_billing_event_id,
                    latency_ms, created_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    meter_id,
                    tenant_id,
                    resource_id,
                    actor_id,
                    request.nodes_traversed,
                    request.edges_traversed,
                    billed_tokens,
                    billed_micro_usd,
                    1 if budget_capped else 0,
                    r20_billing_event_id,
                    latency_ms,
                    now,
                ),
            )
            self.repo._append_ledger_locked(
                tenant_id=tenant_id,
                actor_id=actor_id,
                resource_id=resource_id,
                operation="meter_query",
                units=total_units,
                cost_micro_usd=billed_micro_usd,
            )
            self.repo._emit_outbox_locked(
                tenant_id=tenant_id,
                resource_id=resource_id,
                action="query_metered",
                data={
                    "meter_id": meter_id,
                    "query_id": request.query_id,
                    "r20_billing_event_id": r20_billing_event_id,
                    "nodes_traversed": request.nodes_traversed,
                    "edges_traversed": request.edges_traversed,
                    "requested_tokens": request.requested_tokens,
                    "query_tokens": billed_tokens,
                    "billed_micro_usd": billed_micro_usd,
                    "budget_capped": budget_capped,
                    "unbilled_queries_pct": 0.0,
                    "cost_breakdown": cost_breakdown,
                    "latency_ms": latency_ms,
                },
            )
            self.repo._conn.commit()

        return MeterQueryResponse(
            meter_id=meter_id,
            resource_id=resource_id,
            tenant_id=tenant_id,
            actor_id=actor_id,
            query_id=request.query_id,
            nodes_traversed=request.nodes_traversed,
            edges_traversed=request.edges_traversed,
            requested_tokens=request.requested_tokens,
            query_tokens=billed_tokens,
            billed_micro_usd=billed_micro_usd,
            budget_capped=budget_capped,
            r20_billing_event_id=r20_billing_event_id,
            unbilled_queries_pct=0.0,
            cost_breakdown=cost_breakdown,
            latency_ms=latency_ms,
            created_at=now,
        )

    def list_events(self, *, tenant_id: str, resource_id: str) -> list[dict[str, Any]]:
        self.repo.get(tenant_id=tenant_id, resource_id=resource_id)
        with self.repo._lock:
            rows = self.repo._conn.execute(
                """
                SELECT event_id, event_type, cloudevent_json, signature_hmac, created_at
                FROM r42_outbox_events
                WHERE feature_id = ? AND tenant_id = ? AND resource_id = ?
                ORDER BY created_at ASC
                """,
                (FEATURE_ID, tenant_id, resource_id),
            ).fetchall()
        return [
            {
                "event_id": str(r["event_id"]),
                "event_type": str(r["event_type"]),
                "event": json.loads(str(r["cloudevent_json"])),
                "signature_hmac": str(r["signature_hmac"]),
                "created_at": float(r["created_at"]),
            }
            for r in rows
        ]

    def ledger_summary(self, *, tenant_id: str) -> dict[str, Any]:
        return self.repo.ledger_summary(tenant_id=tenant_id)

    def healthz(self, *, tenant_id: str) -> dict[str, Any]:
        return self.repo.healthz(tenant_id=tenant_id)

    def stream_events(self, *, tenant_id: str, resource_id: str) -> Iterator[str]:
        return self.repo.stream_events(tenant_id=tenant_id, resource_id=resource_id)


_SERVICE: MeteringService | None = None
_SERVICE_LOCK = threading.Lock()


def get_f70_service(db_path: str | None = None) -> MeteringService:
    global _SERVICE
    with _SERVICE_LOCK:
        if _SERVICE is None or (db_path is not None and _SERVICE.repo.db_path != db_path):
            _SERVICE = MeteringService(db_path=db_path)
        return _SERVICE


def reset_f70_service() -> None:
    global _SERVICE
    with _SERVICE_LOCK:
        _SERVICE = None
