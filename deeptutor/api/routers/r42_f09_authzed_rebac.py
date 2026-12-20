"""FastAPI router for R42-F09 R22 Authzed ReBAC & Tenant Isolation."""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends, Header, HTTPException, Response, status
from fastapi.responses import StreamingResponse

from auth.rebac.r22_authzed_rebac_tenant_isolation_adapter import (
    AuthzedRebacCreateRequest,
    AuthzedRebacResponse,
    AuthzedRebacUpdateRequest,
    OutboxReplayRequest,
    OutboxReplayResponse,
    RebacCheckRequest,
    RebacCheckResponse,
    get_f09_service,
)
from core.r42_prod_runtime import R42DomainError
from deeptutor.api.r42_auth_guard import (
    NO_STORE_HEADERS,
    VerifiedPrincipal,
    require_r42_principal,
)

PRIMARY_PREFIX = "/api/v2/rj_deeptutor/r22-authzed-rebac-tenant-isolation"
ALIAS_PREFIX = "/api/v2/r42/f09/authzed-rebac"

router = APIRouter(tags=["r42-f09-authzed-rebac"])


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
        return get_f09_service().healthz(tenant_id=principal.tenant_id)

    @router.get(f"{prefix}/ledger")
    async def ledger(
        principal: VerifiedPrincipal = Depends(require_r42_principal(("member",))),
    ) -> dict[str, Any]:
        return get_f09_service().get_ledger_summary(tenant_id=principal.tenant_id)

    @router.post(f"{prefix}", response_model=AuthzedRebacResponse)
    async def create_item(
        body: AuthzedRebacCreateRequest,
        response: Response,
        idempotency_key: str | None = Header(default=None, alias="Idempotency-Key"),
        principal: VerifiedPrincipal = Depends(require_r42_principal(("member",))),
    ) -> AuthzedRebacResponse:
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
            res, created = get_f09_service().create_policy(
                tenant_id=principal.tenant_id,
                actor_id=principal.actor_id,
                idempotency_key=idempotency_key.strip(),
                request=body,
            )
            response.status_code = status.HTTP_201_CREATED if created else status.HTTP_200_OK
            return res
        except R42DomainError as exc:
            _raise_domain(exc)

    @router.get(f"{prefix}", response_model=list[AuthzedRebacResponse])
    async def list_items(
        principal: VerifiedPrincipal = Depends(require_r42_principal(("member",))),
    ) -> list[AuthzedRebacResponse]:
        try:
            return get_f09_service().list_policies(tenant_id=principal.tenant_id)
        except R42DomainError as exc:
            _raise_domain(exc)

    @router.get(f"{prefix}/{{resource_id}}", response_model=AuthzedRebacResponse)
    async def get_item(
        resource_id: str,
        principal: VerifiedPrincipal = Depends(require_r42_principal(("member",))),
    ) -> AuthzedRebacResponse:
        try:
            return get_f09_service().get_policy(
                tenant_id=principal.tenant_id, resource_id=resource_id
            )
        except R42DomainError as exc:
            _raise_domain(exc)

    @router.put(f"{prefix}/{{resource_id}}", response_model=AuthzedRebacResponse)
    async def update_item(
        resource_id: str,
        body: AuthzedRebacUpdateRequest,
        principal: VerifiedPrincipal = Depends(require_r42_principal(("member",))),
    ) -> AuthzedRebacResponse:
        try:
            return get_f09_service().update_policy(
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
            return get_f09_service().delete_policy(
                tenant_id=principal.tenant_id,
                actor_id=principal.actor_id,
                resource_id=resource_id,
            )
        except R42DomainError as exc:
            _raise_domain(exc)

    @router.post(f"{prefix}/{{resource_id}}/check", response_model=RebacCheckResponse)
    async def check_item(
        resource_id: str,
        body: RebacCheckRequest,
        principal: VerifiedPrincipal = Depends(require_r42_principal(("member",))),
    ) -> RebacCheckResponse:
        try:
            return get_f09_service().check_permission(
                tenant_id=principal.tenant_id,
                actor_id=principal.actor_id,
                resource_id=resource_id,
                request=body,
            )
        except R42DomainError as exc:
            _raise_domain(exc)

    @router.post(f"{prefix}/{{resource_id}}/replay-outbox", response_model=OutboxReplayResponse)
    async def replay_outbox_item(
        resource_id: str,
        body: OutboxReplayRequest,
        principal: VerifiedPrincipal = Depends(require_r42_principal(("admin",))),
    ) -> OutboxReplayResponse:
        try:
            return get_f09_service().replay_outbox(
                tenant_id=principal.tenant_id,
                actor_id=principal.actor_id,
                resource_id=resource_id,
                request=body,
            )
        except R42DomainError as exc:
            _raise_domain(exc)

    @router.get(f"{prefix}/{{resource_id}}/stream")
    async def stream_item(
        resource_id: str,
        principal: VerifiedPrincipal = Depends(require_r42_principal(("member",))),
    ) -> StreamingResponse:
        try:
            gen = get_f09_service().stream_policy_events(
                tenant_id=principal.tenant_id,
                resource_id=resource_id,
            )
            return StreamingResponse(gen, media_type="text/event-stream", headers=NO_STORE_HEADERS)
        except R42DomainError as exc:
            _raise_domain(exc)


_register_routes(PRIMARY_PREFIX)
_register_routes(ALIAS_PREFIX)
