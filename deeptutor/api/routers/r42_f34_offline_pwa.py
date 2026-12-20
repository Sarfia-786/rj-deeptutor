"""FastAPI router for R42-F34 Offline-First Responsive PWA & Push Alerts."""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends, Header, HTTPException, Response, status
from fastapi.responses import StreamingResponse

from core.r42_prod_runtime import R42DomainError
from deeptutor.api.r42_auth_guard import (
    NO_STORE_HEADERS,
    VerifiedPrincipal,
    require_r42_principal,
)
from mobile.pwa.offline_first_responsive_pwa_push_alerts_adapter import (
    PushAlertRequest,
    PushAlertResponse,
    PwaAuditResponse,
    PwaClientCreateRequest,
    PwaClientResponse,
    PwaClientUpdateRequest,
    SyncQueueRequest,
    SyncQueueResponse,
    get_f34_service,
)

PRIMARY_PREFIX = "/api/v2/rj_deeptutor/offline-first-responsive-pwa-push-alerts"
ALIAS_PREFIX = "/api/v2/r42/f34/offline-pwa"

router = APIRouter(tags=["r42-f34-offline-pwa"])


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
        return get_f34_service().healthz(tenant_id=principal.tenant_id)

    @router.get(f"{prefix}/ledger")
    async def ledger(
        principal: VerifiedPrincipal = Depends(require_r42_principal(("member",))),
    ) -> dict[str, Any]:
        return get_f34_service().get_ledger_summary(tenant_id=principal.tenant_id)

    @router.post(f"{prefix}", response_model=PwaClientResponse)
    async def create_item(
        body: PwaClientCreateRequest,
        response: Response,
        idempotency_key: str | None = Header(default=None, alias="Idempotency-Key"),
        principal: VerifiedPrincipal = Depends(require_r42_principal(("member",))),
    ) -> PwaClientResponse:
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
            res, created = get_f34_service().create_client(
                tenant_id=principal.tenant_id,
                actor_id=principal.actor_id,
                idempotency_key=idempotency_key.strip(),
                request=body,
            )
            response.status_code = status.HTTP_201_CREATED if created else status.HTTP_200_OK
            return res
        except R42DomainError as exc:
            _raise_domain(exc)

    @router.get(f"{prefix}", response_model=list[PwaClientResponse])
    async def list_items(
        principal: VerifiedPrincipal = Depends(require_r42_principal(("member",))),
    ) -> list[PwaClientResponse]:
        try:
            return get_f34_service().list_clients(tenant_id=principal.tenant_id)
        except R42DomainError as exc:
            _raise_domain(exc)

    @router.get(f"{prefix}/{{resource_id}}", response_model=PwaClientResponse)
    async def get_item(
        resource_id: str,
        principal: VerifiedPrincipal = Depends(require_r42_principal(("member",))),
    ) -> PwaClientResponse:
        try:
            return get_f34_service().get_client(
                tenant_id=principal.tenant_id, resource_id=resource_id
            )
        except R42DomainError as exc:
            _raise_domain(exc)

    @router.put(f"{prefix}/{{resource_id}}", response_model=PwaClientResponse)
    async def update_item(
        resource_id: str,
        body: PwaClientUpdateRequest,
        principal: VerifiedPrincipal = Depends(require_r42_principal(("member",))),
    ) -> PwaClientResponse:
        try:
            return get_f34_service().update_client(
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
            return get_f34_service().delete_client(
                tenant_id=principal.tenant_id,
                actor_id=principal.actor_id,
                resource_id=resource_id,
            )
        except R42DomainError as exc:
            _raise_domain(exc)

    @router.post(f"{prefix}/{{resource_id}}/sync-queue", response_model=SyncQueueResponse)
    async def sync_queue_item(
        resource_id: str,
        body: SyncQueueRequest,
        principal: VerifiedPrincipal = Depends(require_r42_principal(("member",))),
    ) -> SyncQueueResponse:
        try:
            return get_f34_service().sync_queue(
                tenant_id=principal.tenant_id,
                actor_id=principal.actor_id,
                resource_id=resource_id,
                request=body,
            )
        except R42DomainError as exc:
            _raise_domain(exc)

    @router.post(f"{prefix}/{{resource_id}}/push-alert", response_model=PushAlertResponse)
    async def push_alert_item(
        resource_id: str,
        body: PushAlertRequest,
        principal: VerifiedPrincipal = Depends(require_r42_principal(("member",))),
    ) -> PushAlertResponse:
        try:
            return get_f34_service().send_push_alert(
                tenant_id=principal.tenant_id,
                actor_id=principal.actor_id,
                resource_id=resource_id,
                request=body,
            )
        except R42DomainError as exc:
            _raise_domain(exc)

    @router.post(f"{prefix}/{{resource_id}}/pwa-audit", response_model=PwaAuditResponse)
    async def pwa_audit_item(
        resource_id: str,
        principal: VerifiedPrincipal = Depends(require_r42_principal(("member",))),
    ) -> PwaAuditResponse:
        try:
            return get_f34_service().run_pwa_audit(
                tenant_id=principal.tenant_id,
                resource_id=resource_id,
            )
        except R42DomainError as exc:
            _raise_domain(exc)

    @router.get(f"{prefix}/{{resource_id}}/stream")
    async def stream_item(
        resource_id: str,
        principal: VerifiedPrincipal = Depends(require_r42_principal(("member",))),
    ) -> StreamingResponse:
        try:
            gen = get_f34_service().stream_pwa_events(
                tenant_id=principal.tenant_id, resource_id=resource_id
            )
            return StreamingResponse(gen, media_type="text/event-stream", headers=NO_STORE_HEADERS)
        except R42DomainError as exc:
            _raise_domain(exc)


_register_routes(PRIMARY_PREFIX)
_register_routes(ALIAS_PREFIX)
