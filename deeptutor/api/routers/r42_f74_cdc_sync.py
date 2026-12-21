"""FastAPI router for R42-F74 Live CDC Graph Sync from R26/R21/Notion."""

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
from graphrag.cdc_sync import (
    CdcSyncCreateRequest,
    CdcSyncResponse,
    CdcSyncUpdateRequest,
    IngestCdcRequest,
    IngestCdcResponse,
    get_f74_service,
)

PRIMARY_PREFIX = "/api/v2/rj_deeptutor/live-cdc-graph-sync-from-r26-r21-notion"
ALIAS_PREFIX = "/api/v2/r42/f74/cdc-sync"

router = APIRouter(tags=["r42-f74"])


def _apply_no_store(response: Response) -> None:
    for k, v in NO_STORE_HEADERS.items():
        response.headers[k] = v


def _raise_domain_error(exc: R42DomainError) -> None:
    raise HTTPException(
        status_code=exc.status_code,
        detail={"code": exc.code, "message": exc.message},
        headers=NO_STORE_HEADERS,
    ) from exc


def _mount_routes(prefix: str) -> None:
    @router.post(
        prefix,
        response_model=CdcSyncResponse,
        status_code=status.HTTP_201_CREATED,
    )
    def create_item(
        body: CdcSyncCreateRequest,
        response: Response,
        principal: VerifiedPrincipal = Depends(require_r42_principal()),
        idempotency_key: str | None = Header(default=None, alias="Idempotency-Key"),
    ) -> CdcSyncResponse:
        _apply_no_store(response)
        if not idempotency_key or not idempotency_key.strip():
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="Idempotency-Key header is required",
                headers=NO_STORE_HEADERS,
            )
        try:
            res, created = get_f74_service().create(
                tenant_id=principal.tenant_id,
                actor_id=principal.actor_id,
                idempotency_key=idempotency_key.strip(),
                request=body,
            )
            response.status_code = status.HTTP_201_CREATED if created else status.HTTP_200_OK
            return res
        except R42DomainError as exc:
            _raise_domain_error(exc)
            raise

    @router.get(prefix, response_model=list[CdcSyncResponse])
    def list_items(
        response: Response,
        principal: VerifiedPrincipal = Depends(require_r42_principal()),
    ) -> list[CdcSyncResponse]:
        _apply_no_store(response)
        try:
            return get_f74_service().list_active(tenant_id=principal.tenant_id)
        except R42DomainError as exc:
            _raise_domain_error(exc)
            raise

    @router.get(f"{prefix}/{{resource_id}}", response_model=CdcSyncResponse)
    def get_item(
        resource_id: str,
        response: Response,
        principal: VerifiedPrincipal = Depends(require_r42_principal()),
    ) -> CdcSyncResponse:
        _apply_no_store(response)
        try:
            return get_f74_service().get(
                tenant_id=principal.tenant_id,
                resource_id=resource_id,
            )
        except R42DomainError as exc:
            _raise_domain_error(exc)
            raise

    @router.put(f"{prefix}/{{resource_id}}", response_model=CdcSyncResponse)
    def update_item(
        resource_id: str,
        body: CdcSyncUpdateRequest,
        response: Response,
        principal: VerifiedPrincipal = Depends(require_r42_principal()),
    ) -> CdcSyncResponse:
        _apply_no_store(response)
        try:
            return get_f74_service().update(
                tenant_id=principal.tenant_id,
                actor_id=principal.actor_id,
                resource_id=resource_id,
                request=body,
            )
        except R42DomainError as exc:
            _raise_domain_error(exc)
            raise

    @router.delete(f"{prefix}/{{resource_id}}")
    def delete_item(
        resource_id: str,
        response: Response,
        principal: VerifiedPrincipal = Depends(require_r42_principal()),
    ) -> dict[str, Any]:
        _apply_no_store(response)
        try:
            return get_f74_service().soft_delete(
                tenant_id=principal.tenant_id,
                actor_id=principal.actor_id,
                resource_id=resource_id,
            )
        except R42DomainError as exc:
            _raise_domain_error(exc)
            raise

    @router.post(
        f"{prefix}/{{resource_id}}/ingest-cdc",
        response_model=IngestCdcResponse,
    )
    def ingest_cdc(
        resource_id: str,
        body: IngestCdcRequest,
        response: Response,
        principal: VerifiedPrincipal = Depends(require_r42_principal()),
    ) -> IngestCdcResponse:
        _apply_no_store(response)
        try:
            return get_f74_service().ingest_cdc(
                tenant_id=principal.tenant_id,
                actor_id=principal.actor_id,
                resource_id=resource_id,
                request=body,
            )
        except R42DomainError as exc:
            _raise_domain_error(exc)
            raise

    @router.get(f"{prefix}/{{resource_id}}/backpressure-queue")
    def list_backpressure_queue(
        resource_id: str,
        response: Response,
        principal: VerifiedPrincipal = Depends(require_r42_principal()),
    ) -> list[dict[str, Any]]:
        _apply_no_store(response)
        try:
            return get_f74_service().list_backpressure_queue(
                tenant_id=principal.tenant_id,
                resource_id=resource_id,
            )
        except R42DomainError as exc:
            _raise_domain_error(exc)
            raise

    @router.get(f"{prefix}/{{resource_id}}/events")
    def stream_events(
        resource_id: str,
        principal: VerifiedPrincipal = Depends(require_r42_principal()),
    ) -> StreamingResponse:
        try:
            get_f74_service().get(tenant_id=principal.tenant_id, resource_id=resource_id)
        except R42DomainError as exc:
            _raise_domain_error(exc)
            raise
        return StreamingResponse(
            get_f74_service().stream_events(
                tenant_id=principal.tenant_id,
                resource_id=resource_id,
            ),
            media_type="text/event-stream",
            headers=NO_STORE_HEADERS,
        )


_mount_routes(PRIMARY_PREFIX)
_mount_routes(ALIAS_PREFIX)
