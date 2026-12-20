"""FastAPI router for R42-F69 Classroom Roster, LTI 1.3 & LMS Sync."""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends, Header, HTTPException, Response, status

from core.r42_prod_runtime import R42DomainError
from deeptutor.api.r42_auth_guard import (
    NO_STORE_HEADERS,
    VerifiedPrincipal,
    require_r42_principal,
)
from pedagogy.lti_sync import (
    LtiSyncCreateRequest,
    LtiSyncResponse,
    LtiSyncUpdateRequest,
    SyncGradebookRequest,
    SyncGradebookResponse,
    get_f69_service,
)

PRIMARY_PREFIX = "/api/v2/rj_deeptutor/classroom-roster-lti-1-3-lms-sync"
ALIAS_PREFIX = "/api/v2/r42/f69/lti-sync"

router = APIRouter()


def _raise_domain(exc: R42DomainError) -> None:
    raise HTTPException(
        status_code=exc.status_code,
        detail={"code": exc.code, "message": exc.message},
        headers=NO_STORE_HEADERS,
    )


def _register_routes(prefix: str) -> None:
    @router.post(
        prefix,
        response_model=LtiSyncResponse,
        status_code=status.HTTP_201_CREATED,
    )
    async def create_item(
        body: LtiSyncCreateRequest,
        response: Response,
        idempotency_key: str | None = Header(default=None, alias="Idempotency-Key"),
        principal: VerifiedPrincipal = Depends(require_r42_principal()),
    ) -> LtiSyncResponse:
        for k, v in NO_STORE_HEADERS.items():
            response.headers[k] = v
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
            res, created = get_f69_service().create(
                tenant_id=principal.tenant_id,
                actor_id=principal.actor_id,
                idempotency_key=idempotency_key.strip(),
                request=body,
            )
            response.status_code = status.HTTP_201_CREATED if created else status.HTTP_200_OK
            return res
        except R42DomainError as exc:
            _raise_domain(exc)

    @router.get(prefix, response_model=list[LtiSyncResponse])
    async def list_items(
        response: Response,
        principal: VerifiedPrincipal = Depends(require_r42_principal()),
    ) -> list[LtiSyncResponse]:
        for k, v in NO_STORE_HEADERS.items():
            response.headers[k] = v
        try:
            return get_f69_service().list_active(tenant_id=principal.tenant_id)
        except R42DomainError as exc:
            _raise_domain(exc)

    @router.get(f"{prefix}/{{resource_id}}", response_model=LtiSyncResponse)
    async def get_item(
        resource_id: str,
        response: Response,
        principal: VerifiedPrincipal = Depends(require_r42_principal()),
    ) -> LtiSyncResponse:
        for k, v in NO_STORE_HEADERS.items():
            response.headers[k] = v
        try:
            return get_f69_service().get(tenant_id=principal.tenant_id, resource_id=resource_id)
        except R42DomainError as exc:
            _raise_domain(exc)

    @router.put(f"{prefix}/{{resource_id}}", response_model=LtiSyncResponse)
    async def update_item(
        resource_id: str,
        body: LtiSyncUpdateRequest,
        response: Response,
        principal: VerifiedPrincipal = Depends(require_r42_principal()),
    ) -> LtiSyncResponse:
        for k, v in NO_STORE_HEADERS.items():
            response.headers[k] = v
        try:
            return get_f69_service().update(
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
        response: Response,
        principal: VerifiedPrincipal = Depends(require_r42_principal()),
    ) -> dict[str, Any]:
        for k, v in NO_STORE_HEADERS.items():
            response.headers[k] = v
        try:
            return get_f69_service().soft_delete(
                tenant_id=principal.tenant_id,
                actor_id=principal.actor_id,
                resource_id=resource_id,
            )
        except R42DomainError as exc:
            _raise_domain(exc)

    @router.get(f"{prefix}/{{resource_id}}/events")
    async def list_events(
        resource_id: str,
        response: Response,
        principal: VerifiedPrincipal = Depends(require_r42_principal()),
    ) -> list[dict[str, Any]]:
        for k, v in NO_STORE_HEADERS.items():
            response.headers[k] = v
        try:
            return get_f69_service().list_events(
                tenant_id=principal.tenant_id, resource_id=resource_id
            )
        except R42DomainError as exc:
            _raise_domain(exc)

    @router.post(
        f"{prefix}/{{resource_id}}/sync-gradebook",
        response_model=SyncGradebookResponse,
    )
    async def sync_gradebook(
        resource_id: str,
        body: SyncGradebookRequest,
        response: Response,
        principal: VerifiedPrincipal = Depends(require_r42_principal()),
    ) -> SyncGradebookResponse:
        for k, v in NO_STORE_HEADERS.items():
            response.headers[k] = v
        try:
            return get_f69_service().sync_gradebook(
                tenant_id=principal.tenant_id,
                actor_id=principal.actor_id,
                resource_id=resource_id,
                request=body,
            )
        except R42DomainError as exc:
            _raise_domain(exc)

    @router.get(f"{prefix}/{{resource_id}}/retry-queue")
    async def list_retry_queue(
        resource_id: str,
        response: Response,
        principal: VerifiedPrincipal = Depends(require_r42_principal()),
    ) -> list[dict[str, Any]]:
        for k, v in NO_STORE_HEADERS.items():
            response.headers[k] = v
        try:
            return get_f69_service().list_retry_queue(
                tenant_id=principal.tenant_id, resource_id=resource_id
            )
        except R42DomainError as exc:
            _raise_domain(exc)


_register_routes(PRIMARY_PREFIX)
_register_routes(ALIAS_PREFIX)
