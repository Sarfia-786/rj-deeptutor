"""R42-F39: Standalone Desktop Application canonical adapter & service.

Implements:
- Desktop device registration and state management backed by SQLite
- Offline-first delta sync with monotonic sequence tracking and conflict detection
  logged to r42_f39_delta_sync_log
- Air-gapped / network-offline fallback preserving last_seq without remote commit
- Desktop health audit against cold launch (<1500ms) and idle RAM (<180MB) SLAs
"""

from __future__ import annotations

from collections.abc import Iterator
import time
from typing import Any
import uuid

from pydantic import BaseModel, Field

from core.r42_prod_runtime import (
    R42DomainError,
    SQLiteR42FeatureRepository,
    StoredResource,
    compute_sha256_hex,
)

FEATURE_ID = "R42-F39"
STATE_TABLE = "rj_deeptutor_desktop_sync_state_f39"
LEDGER_TABLE = "rj_deeptutor_desktop_f39_usage_ledger"
EVENT_TYPE = "com.strataiq.r42.standalone_desktop_application.v1"
SOURCE_URI = "/api/v2/rj_deeptutor/standalone-desktop-application"

COLD_LAUNCH_SLA_MS = 1500
IDLE_RAM_SLA_MB = 180


class DesktopDeviceCreateRequest(BaseModel):
    device_id: str = Field(min_length=2, max_length=128)
    os_platform: str = Field(pattern="^(windows|macos|linux)$")
    air_gapped: bool = False
    local_store: str = Field(default="sqlite_cipher", min_length=1, max_length=64)
    idle_ram_mb: int = Field(default=128, ge=1)
    cold_launch_ms: int = Field(default=850, ge=1)


class DesktopDeviceUpdateRequest(BaseModel):
    expected_version: int = Field(ge=1)
    air_gapped: bool | None = None
    idle_ram_mb: int | None = Field(default=None, ge=1)
    status: str | None = Field(default=None, pattern="^(active|paused|revoked)$")


class DesktopDeviceResponse(BaseModel):
    resource_id: str
    tenant_id: str
    actor_id: str
    version: int
    status: str
    device_id: str
    os_platform: str
    air_gapped: bool
    local_store: str
    last_seq: int
    idle_ram_mb: int
    cold_launch_ms: int
    config_sha256: str
    created_at: float
    updated_at: float


class DesktopDeltaOp(BaseModel):
    seq: int = Field(ge=0)
    entity_key: str = Field(min_length=1, max_length=256)
    op_type: str = Field(pattern="^(upsert|delete)$")
    payload_sha256: str = Field(min_length=1, max_length=128)


class DeltaSyncRequest(BaseModel):
    ops: list[DesktopDeltaOp] = Field(default_factory=list)
    simulate_network_offline: bool = False


class DeltaSyncResponse(BaseModel):
    sync_id: str
    resource_id: str
    tenant_id: str
    from_seq: int
    to_seq: int
    applied_count: int
    conflict_count: int
    fallback_used: bool


class DesktopHealthAuditResponse(BaseModel):
    resource_id: str
    tenant_id: str
    cold_launch_ms: int
    idle_ram_mb: int
    offline_ready: bool
    sla_met: bool


class StandaloneDesktopService:
    """Production service for R42-F39 Standalone Desktop Application."""

    def __init__(self, db_path: str | None = None) -> None:
        self.repo = SQLiteR42FeatureRepository(
            feature_id=FEATURE_ID,
            state_table=STATE_TABLE,
            ledger_table=LEDGER_TABLE,
            event_type=EVENT_TYPE,
            source_uri=SOURCE_URI,
            db_path=db_path,
        )

    def _to_response(self, res: StoredResource) -> DesktopDeviceResponse:
        p = res.payload
        return DesktopDeviceResponse(
            resource_id=res.resource_id,
            tenant_id=res.tenant_id,
            actor_id=res.actor_id,
            version=res.version,
            status=res.status,
            device_id=str(p["device_id"]),
            os_platform=str(p["os_platform"]),
            air_gapped=bool(p.get("air_gapped", False)),
            local_store=str(p.get("local_store", "sqlite_cipher")),
            last_seq=int(p.get("last_seq", 0)),
            idle_ram_mb=int(p.get("idle_ram_mb", 128)),
            cold_launch_ms=int(p.get("cold_launch_ms", 850)),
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
        request: DesktopDeviceCreateRequest,
    ) -> tuple[DesktopDeviceResponse, bool]:
        payload = {
            "device_id": request.device_id,
            "os_platform": request.os_platform,
            "air_gapped": request.air_gapped,
            "local_store": request.local_store,
            "last_seq": 0,
            "idle_ram_mb": request.idle_ram_mb,
            "cold_launch_ms": request.cold_launch_ms,
        }
        res, created = self.repo.create(
            tenant_id=tenant_id,
            actor_id=actor_id,
            idempotency_key=idempotency_key,
            payload=payload,
            units=1,
            cost_micro_usd=100,
        )
        return self._to_response(res), created

    def list_active(self, *, tenant_id: str) -> list[DesktopDeviceResponse]:
        return [self._to_response(r) for r in self.repo.list_active(tenant_id=tenant_id)]

    def get(self, *, tenant_id: str, resource_id: str) -> DesktopDeviceResponse:
        return self._to_response(self.repo.get(tenant_id=tenant_id, resource_id=resource_id))

    def update(
        self,
        *,
        tenant_id: str,
        actor_id: str,
        resource_id: str,
        request: DesktopDeviceUpdateRequest,
    ) -> DesktopDeviceResponse:
        updates: dict[str, Any] = {}
        if request.air_gapped is not None:
            updates["air_gapped"] = request.air_gapped
        if request.idle_ram_mb is not None:
            updates["idle_ram_mb"] = request.idle_ram_mb
        res = self.repo.update(
            tenant_id=tenant_id,
            actor_id=actor_id,
            resource_id=resource_id,
            expected_version=request.expected_version,
            payload_updates=updates,
            status=request.status,
            units=1,
            cost_micro_usd=50,
        )
        return self._to_response(res)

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

    def delta_sync(
        self,
        *,
        tenant_id: str,
        actor_id: str,
        resource_id: str,
        request: DeltaSyncRequest,
    ) -> DeltaSyncResponse:
        res = self.repo.get(tenant_id=tenant_id, resource_id=resource_id)
        if res.status == "revoked":
            raise R42DomainError(409, "DEVICE_REVOKED", "Revoked desktop device cannot sync.")

        from_seq = int(res.payload.get("last_seq", 0))
        device_id = str(res.payload["device_id"])
        fallback_used = (
            bool(res.payload.get("air_gapped", False)) or request.simulate_network_offline
        )

        applied_count = 0
        conflict_count = 0
        current_seq = from_seq
        for op in request.ops:
            if op.seq <= current_seq:
                conflict_count += 1
            else:
                applied_count += 1
                current_seq = op.seq

        to_seq = from_seq if fallback_used else current_seq
        sync_id = f"sync_{uuid.uuid4().hex[:12]}"
        now = time.time()
        sync_digest = compute_sha256_hex(
            {
                "sync_id": sync_id,
                "resource_id": resource_id,
                "from_seq": from_seq,
                "to_seq": to_seq,
                "applied_count": applied_count,
                "conflict_count": conflict_count,
                "fallback_used": fallback_used,
            }
        )

        with self.repo._lock:
            self.repo._conn.execute(
                """
                INSERT INTO r42_f39_delta_sync_log (
                    sync_id, tenant_id, resource_id, device_id,
                    from_seq, to_seq, conflict_count, created_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    sync_id,
                    tenant_id,
                    resource_id,
                    device_id,
                    from_seq,
                    to_seq,
                    conflict_count,
                    now,
                ),
            )
            self.repo._append_ledger_locked(
                tenant_id=tenant_id,
                actor_id=actor_id,
                resource_id=resource_id,
                operation="delta_sync",
                units=len(request.ops),
                cost_micro_usd=len(request.ops) * 10,
            )
            self.repo._emit_outbox_locked(
                tenant_id=tenant_id,
                resource_id=resource_id,
                action="delta_synced",
                data={
                    "sync_id": sync_id,
                    "from_seq": from_seq,
                    "to_seq": to_seq,
                    "applied_count": applied_count,
                    "conflict_count": conflict_count,
                    "fallback_used": fallback_used,
                    "sync_sha256": sync_digest,
                },
            )
            self.repo._conn.commit()

        if not fallback_used and to_seq > from_seq:
            self.repo.update(
                tenant_id=tenant_id,
                actor_id=actor_id,
                resource_id=resource_id,
                expected_version=res.version,
                payload_updates={"last_seq": to_seq},
                units=0,
                cost_micro_usd=0,
            )

        return DeltaSyncResponse(
            sync_id=sync_id,
            resource_id=resource_id,
            tenant_id=tenant_id,
            from_seq=from_seq,
            to_seq=to_seq,
            applied_count=applied_count,
            conflict_count=conflict_count,
            fallback_used=fallback_used,
        )

    def health_audit(
        self,
        *,
        tenant_id: str,
        resource_id: str,
    ) -> DesktopHealthAuditResponse:
        res = self.repo.get(tenant_id=tenant_id, resource_id=resource_id)
        cold_launch_ms = int(res.payload.get("cold_launch_ms", 850))
        idle_ram_mb = int(res.payload.get("idle_ram_mb", 128))
        local_store = str(res.payload.get("local_store", ""))
        offline_ready = bool(local_store)
        sla_met = cold_launch_ms < COLD_LAUNCH_SLA_MS and idle_ram_mb < IDLE_RAM_SLA_MB
        return DesktopHealthAuditResponse(
            resource_id=resource_id,
            tenant_id=tenant_id,
            cold_launch_ms=cold_launch_ms,
            idle_ram_mb=idle_ram_mb,
            offline_ready=offline_ready,
            sla_met=sla_met,
        )

    def ledger_summary(self, *, tenant_id: str) -> dict[str, Any]:
        return self.repo.ledger_summary(tenant_id=tenant_id)

    def healthz(self, *, tenant_id: str) -> dict[str, Any]:
        return self.repo.healthz(tenant_id=tenant_id)

    def stream_events(self, *, tenant_id: str, resource_id: str) -> Iterator[str]:
        return self.repo.stream_events(tenant_id=tenant_id, resource_id=resource_id)


_SERVICE: StandaloneDesktopService | None = None


def get_f39_service(db_path: str | None = None) -> StandaloneDesktopService:
    global _SERVICE
    if _SERVICE is None or (db_path is not None and str(_SERVICE.repo.db_path) != db_path):
        _SERVICE = StandaloneDesktopService(db_path=db_path)
    return _SERVICE


def reset_f39_service() -> None:
    global _SERVICE
    _SERVICE = None
