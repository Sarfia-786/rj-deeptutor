"""FastAPI router for R42-F59 Multi-Tenant Graph Snapshot & Branching."""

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
from graphrag.branching import (
    BranchCloneRequest,
    BranchCloneResponse,
    GraphBranchCreateRequest,
    GraphBranchResponse,
    GraphBranchUpdateRequest,
    get_f59_service,
)

PRIMARY_PREFIX = "/api/v2/rj_deeptutor/multi-tenant-graph-snapshot-branching"
ALIAS_PREFIX = "/api/v2/r42/f59/graph-branching"

router = APIRouter()


def _raise_domain(exc: R42DomainError) -> None:
    raise HTTPException(
        status_code=exc.status_code,
        detail={"code": exc.code, "message": exc.message},
        headers=NO_STORE_HEADERS,
    )


def _register_routes(prefix: str) -> None:
    @router.get(f"{prefix}/healthz")
    async def healthz(
        response: Response,
        principal: VerifiedPrincipal = Depends(require_r42_principal(("member",))),
    ) -> dict[str, Any]:
        for k, v in NO_STORE_HEADERS.items():
            response.headers[k] = v
        return get_f59_service().healthz(tenant_id=principal.tenant_id)

    @router.get(f"{prefix}/ledger")
    async def ledger(
        response: Response,
        principal: VerifiedPrincipal = Depends(require_r42_principal(("member",))),
    ) -> dict[str, Any]:
        for k, v in NO_STORE_HEADERS.items():
            response.headers[k] = v
        return get_f59_service().ledger_summary(tenant_id=principal.tenant_id)

    @router.post(
        prefix,
        response_model=GraphBranchResponse,
        status_code=status.HTTP_201_CREATED,
    )
    async def create_item(
        body: GraphBranchCreateRequest,
        response: Response,
        idempotency_key: str | None = Header(default=None, alias="Idempotency-Key"),
        principal: VerifiedPrincipal = Depends(require_r42_principal(("member",))),
    ) -> GraphBranchResponse:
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
            res, created = get_f59_service().create(
                tenant_id=principal.tenant_id,
                actor_id=principal.actor_id,
                idempotency_key=idempotency_key.strip(),
                req=body,
            )
            response.status_code = status.HTTP_201_CREATED if created else status.HTTP_200_OK
            return res
        except R42DomainError as exc:
            _raise_domain(exc)

    @router.get(prefix, response_model=list[GraphBranchResponse])
    async def list_items(
        response: Response,
        principal: VerifiedPrincipal = Depends(require_r42_principal(("member",))),
    ) -> list[GraphBranchResponse]:
        for k, v in NO_STORE_HEADERS.items():
            response.headers[k] = v
        try:
            return get_f59_service().list_active(tenant_id=principal.tenant_id)
        except R42DomainError as exc:
            _raise_domain(exc)

    @router.get(f"{prefix}/{{resource_id}}", response_model=GraphBranchResponse)
    async def get_item(
        resource_id: str,
        response: Response,
        principal: VerifiedPrincipal = Depends(require_r42_principal(("member",))),
    ) -> GraphBranchResponse:
        for k, v in NO_STORE_HEADERS.items():
            response.headers[k] = v
        try:
            return get_f59_service().get(tenant_id=principal.tenant_id, resource_id=resource_id)
        except R42DomainError as exc:
            _raise_domain(exc)

    @router.put(f"{prefix}/{{resource_id}}", response_model=GraphBranchResponse)
    async def update_item(
        resource_id: str,
        body: GraphBranchUpdateRequest,
        response: Response,
        principal: VerifiedPrincipal = Depends(require_r42_principal(("member",))),
    ) -> GraphBranchResponse:
        for k, v in NO_STORE_HEADERS.items():
            response.headers[k] = v
        try:
            return get_f59_service().update(
                tenant_id=principal.tenant_id,
                actor_id=principal.actor_id,
                resource_id=resource_id,
                req=body,
            )
        except R42DomainError as exc:
            _raise_domain(exc)

    @router.delete(f"{prefix}/{{resource_id}}")
    async def delete_item(
        resource_id: str,
        response: Response,
        principal: VerifiedPrincipal = Depends(require_r42_principal(("admin",))),
    ) -> dict[str, Any]:
        for k, v in NO_STORE_HEADERS.items():
            response.headers[k] = v
        try:
            return get_f59_service().soft_delete(
                tenant_id=principal.tenant_id,
                actor_id=principal.actor_id,
                resource_id=resource_id,
            )
        except R42DomainError as exc:
            _raise_domain(exc)

    @router.post(f"{prefix}/{{resource_id}}/clone-branch", response_model=BranchCloneResponse)
    async def domain_action_item(
        resource_id: str,
        body: BranchCloneRequest,
        response: Response,
        principal: VerifiedPrincipal = Depends(require_r42_principal(("member",))),
    ) -> BranchCloneResponse:
        for k, v in NO_STORE_HEADERS.items():
            response.headers[k] = v
        try:
            return get_f59_service().clone_branch(
                tenant_id=principal.tenant_id,
                actor_id=principal.actor_id,
                resource_id=resource_id,
                req=body,
            )
        except R42DomainError as exc:
            _raise_domain(exc)

    @router.get(f"{prefix}/{{resource_id}}/branches")
    async def list_branches_item(
        resource_id: str,
        principal: VerifiedPrincipal = Depends(require_r42_principal(("member",))),
    ) -> dict[str, Any]:
        try:
            items = get_f59_service().list_branches(
                tenant_id=principal.tenant_id, resource_id=resource_id
            )
            return {"items": items, "count": len(items)}
        except R42DomainError as exc:
            _raise_domain(exc)

    @router.get(f"{prefix}/{{resource_id}}/stream")
    async def stream_item(
        resource_id: str,
        principal: VerifiedPrincipal = Depends(require_r42_principal(("member",))),
    ) -> StreamingResponse:
        try:
            gen = get_f59_service().stream_events(
                tenant_id=principal.tenant_id, resource_id=resource_id
            )
            return StreamingResponse(gen, media_type="text/event-stream", headers=NO_STORE_HEADERS)
        except R42DomainError as exc:
            _raise_domain(exc)


_register_routes(PRIMARY_PREFIX)
_register_routes(ALIAS_PREFIX)
