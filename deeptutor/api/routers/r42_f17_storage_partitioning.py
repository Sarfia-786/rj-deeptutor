"""FastAPI router for R42-F17 Postgres/Object-Store Partitioning & Backup."""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends, Header, HTTPException, Response, status
from fastapi.responses import StreamingResponse

from core.r42_prod_runtime import R42DomainError
from db.storage.postgres_object_store_partitioning_backup_adapter import (
    BackupSnapshotRequest,
    BackupSnapshotResponse,
    PartitionPolicyCreateRequest,
    PartitionPolicyResponse,
    PartitionPolicyUpdateRequest,
    PartitionRouteRequest,
    PartitionRouteResponse,
    RestoreVerifyRequest,
    RestoreVerifyResponse,
    get_f17_service,
)
from deeptutor.api.r42_auth_guard import (
    NO_STORE_HEADERS,
    VerifiedPrincipal,
    require_r42_principal,
)

PRIMARY_PREFIX = "/api/v2/rj_deeptutor/postgres-object-store-partitioning-backup"
ALIAS_PREFIX = "/api/v2/r42/f17/storage-partitioning"

router = APIRouter(tags=["r42-f17-storage-partitioning"])


def _raise_domain(exc: R42DomainError) -> None:
    raise HTTPException(
        status_code=exc.status_code,
        detail={"code": exc.code, "message": exc.message},
        headers=NO_STORE_HEADERS,
    ) from exc


def _register_routes(prefix: str) -> None:
    @router.get(f"{prefix}/healthz")
    async def healthz(
        principal: VerifiedPrincipal = Depends(require_r42_principal(("member",))),
    ) -> dict[str, Any]:
        return get_f17_service().healthz(tenant_id=principal.tenant_id)

    @router.get(f"{prefix}/ledger")
    async def ledger(
        principal: VerifiedPrincipal = Depends(require_r42_principal(("member",))),
    ) -> dict[str, Any]:
        return get_f17_service().get_ledger_summary(tenant_id=principal.tenant_id)

    @router.post(f"{prefix}", response_model=PartitionPolicyResponse)
    async def create_item(
        body: PartitionPolicyCreateRequest,
        response: Response,
        idempotency_key: str | None = Header(default=None, alias="Idempotency-Key"),
        principal: VerifiedPrincipal = Depends(require_r42_principal(("member",))),
    ) -> PartitionPolicyResponse:
        if not idempotency_key or not idempotency_key.strip():
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail={
                    "code": "MISSING_IDEMPOTENCY_KEY",
                    "message": "Idempotency-Key header is required.",
                },
                headers=NO_STORE_HEADERS,
            )
        try:
            res, created = get_f17_service().create_policy(
                tenant_id=principal.tenant_id,
                actor_id=principal.actor_id,
                idempotency_key=idempotency_key.strip(),
                request=body,
            )
            response.status_code = status.HTTP_201_CREATED if created else status.HTTP_200_OK
            return res
        except R42DomainError as exc:
            _raise_domain(exc)

    @router.get(f"{prefix}", response_model=list[PartitionPolicyResponse])
    async def list_items(
        principal: VerifiedPrincipal = Depends(require_r42_principal(("member",))),
    ) -> list[PartitionPolicyResponse]:
        try:
            return get_f17_service().list_policies(tenant_id=principal.tenant_id)
        except R42DomainError as exc:
            _raise_domain(exc)

    @router.get(f"{prefix}/{{resource_id}}", response_model=PartitionPolicyResponse)
    async def get_item(
        resource_id: str,
        principal: VerifiedPrincipal = Depends(require_r42_principal(("member",))),
    ) -> PartitionPolicyResponse:
        try:
            return get_f17_service().get_policy(
                tenant_id=principal.tenant_id, resource_id=resource_id
            )
        except R42DomainError as exc:
            _raise_domain(exc)

    @router.put(f"{prefix}/{{resource_id}}", response_model=PartitionPolicyResponse)
    async def update_item(
        resource_id: str,
        body: PartitionPolicyUpdateRequest,
        principal: VerifiedPrincipal = Depends(require_r42_principal(("member",))),
    ) -> PartitionPolicyResponse:
        try:
            return get_f17_service().update_policy(
                tenant_id=principal.tenant_id,
                actor_id=principal.actor_id,
                resource_id=resource_id,
                request=body,
            )
        except R42DomainError as exc:
            _raise_domain(exc)

    @router.delete(f"{prefix}/{{resource_id}}")
    async def delete_item(
        resource_id: str,
        principal: VerifiedPrincipal = Depends(require_r42_principal(("admin",))),
    ) -> dict[str, Any]:
        try:
            return get_f17_service().delete_policy(
                tenant_id=principal.tenant_id,
                actor_id=principal.actor_id,
                resource_id=resource_id,
            )
        except R42DomainError as exc:
            _raise_domain(exc)

    @router.post(f"{prefix}/{{resource_id}}/route-partition", response_model=PartitionRouteResponse)
    async def route_partition_item(
        resource_id: str,
        body: PartitionRouteRequest,
        principal: VerifiedPrincipal = Depends(require_r42_principal(("member",))),
    ) -> PartitionRouteResponse:
        try:
            return get_f17_service().route_partition(
                tenant_id=principal.tenant_id, resource_id=resource_id, request=body
            )
        except R42DomainError as exc:
            _raise_domain(exc)

    @router.post(f"{prefix}/{{resource_id}}/backup", response_model=BackupSnapshotResponse)
    async def backup_item(
        resource_id: str,
        body: BackupSnapshotRequest,
        principal: VerifiedPrincipal = Depends(require_r42_principal(("member",))),
    ) -> BackupSnapshotResponse:
        try:
            return get_f17_service().create_backup(
                tenant_id=principal.tenant_id, resource_id=resource_id, request=body
            )
        except R42DomainError as exc:
            _raise_domain(exc)

    @router.post(f"{prefix}/{{resource_id}}/verify-restore", response_model=RestoreVerifyResponse)
    async def verify_restore_item(
        resource_id: str,
        body: RestoreVerifyRequest,
        principal: VerifiedPrincipal = Depends(require_r42_principal(("member",))),
    ) -> RestoreVerifyResponse:
        try:
            return get_f17_service().verify_restore(
                tenant_id=principal.tenant_id, resource_id=resource_id, request=body
            )
        except R42DomainError as exc:
            _raise_domain(exc)

    @router.get(f"{prefix}/{{resource_id}}/stream")
    async def stream_item(
        resource_id: str,
        principal: VerifiedPrincipal = Depends(require_r42_principal(("member",))),
    ) -> StreamingResponse:
        try:
            gen = get_f17_service().stream_policy_events(
                tenant_id=principal.tenant_id, resource_id=resource_id
            )
            return StreamingResponse(gen, media_type="text/event-stream", headers=NO_STORE_HEADERS)
        except R42DomainError as exc:
            _raise_domain(exc)


_register_routes(PRIMARY_PREFIX)
_register_routes(ALIAS_PREFIX)
