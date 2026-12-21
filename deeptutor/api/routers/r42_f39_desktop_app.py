"""FastAPI router for R42-F39 Standalone Desktop Application."""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends, Header, HTTPException, Response, status
from fastapi.responses import StreamingResponse

from apps.desktop_sync.standalone_desktop_application_adapter import (
    DeltaSyncRequest,
    DeltaSyncResponse,
    DesktopDeviceCreateRequest,
    DesktopDeviceResponse,
    DesktopDeviceUpdateRequest,
    DesktopHealthAuditResponse,
    get_f39_service,
)
from core.r42_prod_runtime import R42DomainError
from deeptutor.api.r42_auth_guard import (
    NO_STORE_HEADERS,
    VerifiedPrincipal,
    require_r42_principal,
)

PRIMARY_PREFIX = "/api/v2/rj_deeptutor/standalone-desktop-application"
ALIAS_PREFIX = "/api/v2/r42/f39/desktop-app"

router = APIRouter(tags=["r42-f39-desktop-app"])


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
        return get_f39_service().healthz(tenant_id=principal.tenant_id)

    @router.get(f"{prefix}/ledger")
    async def ledger(
        principal: VerifiedPrincipal = Depends(require_r42_principal(("member",))),
    ) -> dict[str, Any]:
        return get_f39_service().ledger_summary(tenant_id=principal.tenant_id)

    @router.post(f"{prefix}", response_model=DesktopDeviceResponse)
    async def create_item(
        body: DesktopDeviceCreateRequest,
        response: Response,
        idempotency_key: str | None = Header(default=None, alias="Idempotency-Key"),
        principal: VerifiedPrincipal = Depends(require_r42_principal(("member",))),
    ) -> DesktopDeviceResponse:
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
            res, created = get_f39_service().create(
                tenant_id=principal.tenant_id,
                actor_id=principal.actor_id,
                idempotency_key=idempotency_key.strip(),
                request=body,
            )
            response.status_code = status.HTTP_201_CREATED if created else status.HTTP_200_OK
            return res
        except R42DomainError as exc:
            _raise_domain(exc)

    @router.get(f"{prefix}", response_model=list[DesktopDeviceResponse])
    async def list_items(
        principal: VerifiedPrincipal = Depends(require_r42_principal(("member",))),
    ) -> list[DesktopDeviceResponse]:
        try:
            return get_f39_service().list_active(tenant_id=principal.tenant_id)
        except R42DomainError as exc:
            _raise_domain(exc)

    @router.get(f"{prefix}/{{resource_id}}", response_model=DesktopDeviceResponse)
    async def get_item(
        resource_id: str,
        principal: VerifiedPrincipal = Depends(require_r42_principal(("member",))),
    ) -> DesktopDeviceResponse:
        try:
            return get_f39_service().get(tenant_id=principal.tenant_id, resource_id=resource_id)
        except R42DomainError as exc:
            _raise_domain(exc)

    @router.put(f"{prefix}/{{resource_id}}", response_model=DesktopDeviceResponse)
    async def update_item(
        resource_id: str,
        body: DesktopDeviceUpdateRequest,
        principal: VerifiedPrincipal = Depends(require_r42_principal(("member",))),
    ) -> DesktopDeviceResponse:
        try:
            return get_f39_service().update(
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
            return get_f39_service().soft_delete(
                tenant_id=principal.tenant_id,
                actor_id=principal.actor_id,
                resource_id=resource_id,
            )
        except R42DomainError as exc:
            _raise_domain(exc)

    @router.post(f"{prefix}/{{resource_id}}/delta-sync", response_model=DeltaSyncResponse)
    async def delta_sync_item(
        resource_id: str,
        body: DeltaSyncRequest,
        principal: VerifiedPrincipal = Depends(require_r42_principal(("member",))),
    ) -> DeltaSyncResponse:
        try:
            return get_f39_service().delta_sync(
                tenant_id=principal.tenant_id,
                actor_id=principal.actor_id,
                resource_id=resource_id,
                request=body,
            )
        except R42DomainError as exc:
            _raise_domain(exc)

    @router.post(
        f"{prefix}/{{resource_id}}/health-audit", response_model=DesktopHealthAuditResponse
    )
    async def health_audit_item(
        resource_id: str,
        principal: VerifiedPrincipal = Depends(require_r42_principal(("member",))),
    ) -> DesktopHealthAuditResponse:
        try:
            return get_f39_service().health_audit(
                tenant_id=principal.tenant_id, resource_id=resource_id
            )
        except R42DomainError as exc:
            _raise_domain(exc)

    @router.get(f"{prefix}/{{resource_id}}/stream")
    async def stream_item(
        resource_id: str,
        principal: VerifiedPrincipal = Depends(require_r42_principal(("member",))),
    ) -> StreamingResponse:
        try:
            gen = get_f39_service().stream_events(
                tenant_id=principal.tenant_id, resource_id=resource_id
            )
            return StreamingResponse(gen, media_type="text/event-stream", headers=NO_STORE_HEADERS)
        except R42DomainError as exc:
            _raise_domain(exc)


_register_routes(PRIMARY_PREFIX)
_register_routes(ALIAS_PREFIX)
