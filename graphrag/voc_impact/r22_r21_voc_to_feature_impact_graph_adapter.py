"""Layer 2 canonical adapter for R42-F66 (R22/R21 VoC-to-Feature Impact Graph)."""

from __future__ import annotations

from collections.abc import Iterator
import json
import threading
import time
from typing import Any
import uuid

from pydantic import BaseModel, Field

from core.r42_prod_runtime import (
    SQLiteR42FeatureRepository,
    StoredResource,
)

FEATURE_ID = "R42-F66"
STATE_TABLE = "r42_f66_voc_impact_state"
LEDGER_TABLE = "r42_f66_usage_ledger"
DOMAIN_TABLE = "r42_f66_voc_impacts"
SOURCE_URI = "/r42/f66/voc-impact"
IMPACT_SLA_MS = 200.0


class VocImpactCreateRequest(BaseModel):
    name: str = Field(min_length=1, max_length=120)
    account_arr_registry: dict[str, float] = Field(default_factory=dict)
    canonical_account_names: dict[str, str] = Field(default_factory=dict)


class VocImpactUpdateRequest(BaseModel):
    expected_version: int = Field(ge=1)
    account_arr_registry: dict[str, float] | None = None
    canonical_account_names: dict[str, str] | None = None
    status: str | None = None


class VocImpactResponse(BaseModel):
    resource_id: str
    tenant_id: str
    actor_id: str
    version: int
    status: str
    payload: dict[str, Any]
    payload_sha256: str
    created_at: float
    updated_at: float


class VocSignalInput(BaseModel):
    feature_key: str = Field(min_length=1, max_length=120)
    r22_theme: str = Field(min_length=1, max_length=120)
    r21_ticket_id: str = Field(min_length=1, max_length=80)
    r26_account_id: str = Field(min_length=1, max_length=80)
    reported_account_name: str | None = None
    nps_detractor_weight: float = Field(default=1.0, ge=0.1, le=5.0)


class ComputeImpactRequest(BaseModel):
    signals: list[VocSignalInput] = Field(min_length=1, max_length=500)


class ComputeImpactResponse(BaseModel):
    impact_id: str
    resource_id: str
    ranked_features: list[dict[str, Any]]
    total_arr_linked: float
    account_anchor_fallback: bool
    latency_ms: float
    sla_met: bool


def _to_response(res: StoredResource) -> VocImpactResponse:
    return VocImpactResponse(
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


class VocImpactService:
    def __init__(self, db_path: str | None = None) -> None:
        self.repo = SQLiteR42FeatureRepository(
            feature_id=FEATURE_ID,
            state_table=STATE_TABLE,
            ledger_table=LEDGER_TABLE,
            event_type="com.strataiq.r42.voc_impact.v1",
            source_uri=SOURCE_URI,
            db_path=db_path,
        )
        self._ensure_domain_table()

    def _ensure_domain_table(self) -> None:
        with self.repo._lock:
            self.repo._conn.execute(
                f"""
                CREATE TABLE IF NOT EXISTS {DOMAIN_TABLE} (
                    impact_id TEXT PRIMARY KEY,
                    tenant_id TEXT NOT NULL,
                    resource_id TEXT NOT NULL,
                    actor_id TEXT NOT NULL,
                    ranked_features_json TEXT NOT NULL,
                    total_arr_linked REAL NOT NULL,
                    account_anchor_fallback INTEGER NOT NULL DEFAULT 0,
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
        request: VocImpactCreateRequest,
    ) -> tuple[VocImpactResponse, bool]:
        res, created = self.repo.create(
            tenant_id=tenant_id,
            actor_id=actor_id,
            idempotency_key=idempotency_key,
            payload=request.model_dump(),
            units=1,
            cost_micro_usd=25,
        )
        return _to_response(res), created

    def list_active(self, *, tenant_id: str) -> list[VocImpactResponse]:
        return [_to_response(r) for r in self.repo.list_active(tenant_id=tenant_id)]

    def get(self, *, tenant_id: str, resource_id: str) -> VocImpactResponse:
        return _to_response(self.repo.get(tenant_id=tenant_id, resource_id=resource_id))

    def update(
        self,
        *,
        tenant_id: str,
        actor_id: str,
        resource_id: str,
        request: VocImpactUpdateRequest,
    ) -> VocImpactResponse:
        current = self.repo.get(tenant_id=tenant_id, resource_id=resource_id)
        payload = dict(current.payload)
        if request.account_arr_registry is not None:
            payload["account_arr_registry"] = request.account_arr_registry
        if request.canonical_account_names is not None:
            payload["canonical_account_names"] = request.canonical_account_names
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

    def compute_impact(
        self,
        *,
        tenant_id: str,
        actor_id: str,
        resource_id: str,
        request: ComputeImpactRequest,
    ) -> ComputeImpactResponse:
        t0 = time.perf_counter()
        res = self.repo.get(tenant_id=tenant_id, resource_id=resource_id)
        arr_map: dict[str, float] = {
            k: float(v) for k, v in res.payload.get("account_arr_registry", {}).items()
        }
        canon_names: dict[str, str] = dict(res.payload.get("canonical_account_names", {}))

        by_feature: dict[str, dict[str, Any]] = {}
        linked_accounts: set[str] = set()
        anchor_fallback = False

        for sig in request.signals:
            acct_id = sig.r26_account_id.strip()
            canonical = canon_names.get(acct_id)
            if (
                canonical is not None
                and sig.reported_account_name
                and sig.reported_account_name.strip().lower() != canonical.strip().lower()
            ):
                anchor_fallback = True
            arr = arr_map.get(acct_id, 0.0)
            linked_accounts.add(acct_id)
            bucket = by_feature.setdefault(
                sig.feature_key,
                {
                    "feature_key": sig.feature_key,
                    "weighted_arr_impact": 0.0,
                    "ticket_count": 0,
                    "themes": set(),
                    "account_ids": set(),
                },
            )
            bucket["weighted_arr_impact"] += arr * sig.nps_detractor_weight
            bucket["ticket_count"] += 1
            bucket["themes"].add(sig.r22_theme)
            bucket["account_ids"].add(acct_id)

        ranked = [
            {
                "feature_key": b["feature_key"],
                "weighted_arr_impact": round(b["weighted_arr_impact"], 2),
                "ticket_count": b["ticket_count"],
                "themes": sorted(b["themes"]),
                "account_ids": sorted(b["account_ids"]),
            }
            for b in by_feature.values()
        ]
        ranked.sort(key=lambda x: (-x["weighted_arr_impact"], x["feature_key"]))
        total_arr = round(sum(arr_map.get(a, 0.0) for a in linked_accounts), 2)
        latency_ms = round((time.perf_counter() - t0) * 1000.0, 3)
        impact_id = f"voc_{uuid.uuid4().hex[:12]}"

        with self.repo._lock:
            self.repo._conn.execute(
                f"""
                INSERT INTO {DOMAIN_TABLE} (
                    impact_id, tenant_id, resource_id, actor_id, ranked_features_json,
                    total_arr_linked, account_anchor_fallback, latency_ms, created_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    impact_id,
                    tenant_id,
                    resource_id,
                    actor_id,
                    json.dumps(ranked, sort_keys=True),
                    total_arr,
                    int(anchor_fallback),
                    latency_ms,
                    time.time(),
                ),
            )
            self.repo._conn.commit()

        return ComputeImpactResponse(
            impact_id=impact_id,
            resource_id=resource_id,
            ranked_features=ranked,
            total_arr_linked=total_arr,
            account_anchor_fallback=anchor_fallback,
            latency_ms=latency_ms,
            sla_met=latency_ms < IMPACT_SLA_MS,
        )

    def stream_events(self, *, tenant_id: str, resource_id: str) -> Iterator[str]:
        return self.repo.stream_events(tenant_id=tenant_id, resource_id=resource_id)


_LOCK = threading.Lock()
_SERVICE: VocImpactService | None = None


def get_f66_service(db_path: str | None = None) -> VocImpactService:
    global _SERVICE
    with _LOCK:
        if _SERVICE is None or db_path is not None:
            _SERVICE = VocImpactService(db_path=db_path)
        return _SERVICE


def reset_f66_service() -> None:
    global _SERVICE
    with _LOCK:
        _SERVICE = None
