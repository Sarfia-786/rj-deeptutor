"""FastAPI router for R42-F46 Incremental Delta Entity-Resolution."""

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
from graphrag.delta_resolution.incremental_delta_entity_resolution_adapter import (
    DeltaResolverCreateRequest,
    DeltaResolverResponse,
    DeltaResolverUpdateRequest,
    ResolveDeltaRequest,
    ResolveDeltaResponse,
    get_f46_service,
)

PRIMARY_PREFIX = "/api/v2/rj_deeptutor/incremental-delta-entity-resolution"
ALIAS_PREFIX = "/api/v2/r42/f46/delta-resolution"

router = APIRouter(tags=["r42-f46-delta-resolution"])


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
        return get_f46_service().healthz(tenant_id=principal.tenant_id)

    @router.get(f"{prefix}/ledger")
    async def ledger(
        principal: VerifiedPrincipal = Depends(require_r42_principal(("member",))),
    ) -> dict[str, Any]:
        return get_f46_service().ledger_summary(tenant_id=principal.tenant_id)

    @router.post(f"{prefix}", response_model=DeltaResolverResponse)
    async def create_item(
        body: DeltaResolverCreateRequest,
        response: Response,
        idempotency_key: str | None = Header(default=None, alias="Idempotency-Key"),
        principal: VerifiedPrincipal = Depends(require_r42_principal(("member",))),
    ) -> DeltaResolverResponse:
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
            res, created = get_f46_service().create(
                tenant_id=principal.tenant_id,
                actor_id=principal.actor_id,
                idempotency_key=idempotency_key.strip(),
                request=body,
            )
            response.status_code = status.HTTP_201_CREATED if created else status.HTTP_200_OK
            return res
        except R42DomainError as exc:
            _raise_domain(exc)

    @router.get(f"{prefix}", response_model=list[DeltaResolverResponse])
    async def list_items(
        principal: VerifiedPrincipal = Depends(require_r42_principal(("member",))),
    ) -> list[DeltaResolverResponse]:
        try:
            return get_f46_service().list_active(tenant_id=principal.tenant_id)
        except R42DomainError as exc:
            _raise_domain(exc)

    @router.get(f"{prefix}/{{resource_id}}", response_model=DeltaResolverResponse)
    async def get_item(
        resource_id: str,
        principal: VerifiedPrincipal = Depends(require_r42_principal(("member",))),
    ) -> DeltaResolverResponse:
        try:
            return get_f46_service().get(tenant_id=principal.tenant_id, resource_id=resource_id)
        except R42DomainError as exc:
            _raise_domain(exc)

    @router.put(f"{prefix}/{{resource_id}}", response_model=DeltaResolverResponse)
    async def update_item(
        resource_id: str,
        body: DeltaResolverUpdateRequest,
        principal: VerifiedPrincipal = Depends(require_r42_principal(("member",))),
    ) -> DeltaResolverResponse:
        try:
            return get_f46_service().update(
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
            return get_f46_service().soft_delete(
                tenant_id=principal.tenant_id,
                actor_id=principal.actor_id,
                resource_id=resource_id,
            )
        except R42DomainError as exc:
            _raise_domain(exc)

    @router.post(f"{prefix}/{{resource_id}}/resolve-delta", response_model=ResolveDeltaResponse)
    async def resolve_delta_item(
        resource_id: str,
        body: ResolveDeltaRequest,
        principal: VerifiedPrincipal = Depends(require_r42_principal(("member",))),
    ) -> ResolveDeltaResponse:
        try:
            return get_f46_service().resolve_delta(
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
            gen = get_f46_service().stream_events(
                tenant_id=principal.tenant_id, resource_id=resource_id
            )
            return StreamingResponse(gen, media_type="text/event-stream", headers=NO_STORE_HEADERS)
        except R42DomainError as exc:
            _raise_domain(exc)


_register_routes(PRIMARY_PREFIX)
_register_routes(ALIAS_PREFIX)
