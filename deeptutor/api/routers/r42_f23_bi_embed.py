"""FastAPI router for R42-F23 R37 Embedded Analytics & Executive Dashboards."""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends, Header, HTTPException, Response, status
from fastapi.responses import StreamingResponse

from analytics.bi.r37_embedded_analytics_executive_dashboards_adapter import (
    DashboardCreateRequest,
    DashboardResponse,
    DashboardUpdateRequest,
    EmbedJwtMintRequest,
    EmbedJwtMintResponse,
    EmbedJwtVerifyRequest,
    EmbedJwtVerifyResponse,
    WidgetRenderRequest,
    WidgetRenderResponse,
    get_f23_service,
)
from core.r42_prod_runtime import R42DomainError
from deeptutor.api.r42_auth_guard import (
    NO_STORE_HEADERS,
    VerifiedPrincipal,
    require_r42_principal,
)

PRIMARY_PREFIX = "/api/v2/rj_deeptutor/r37-embedded-analytics-executive-dashboards"
ALIAS_PREFIX = "/api/v2/r42/f23/bi-embed"

router = APIRouter(tags=["r42-f23-bi-embed"])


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
        return get_f23_service().healthz(tenant_id=principal.tenant_id)

    @router.get(f"{prefix}/ledger")
    async def ledger(
        principal: VerifiedPrincipal = Depends(require_r42_principal(("member",))),
    ) -> dict[str, Any]:
        return get_f23_service().get_ledger_summary(tenant_id=principal.tenant_id)

    @router.post(f"{prefix}", response_model=DashboardResponse)
    async def create_item(
        body: DashboardCreateRequest,
        response: Response,
        idempotency_key: str | None = Header(default=None, alias="Idempotency-Key"),
        principal: VerifiedPrincipal = Depends(require_r42_principal(("member",))),
    ) -> DashboardResponse:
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
            res, created = get_f23_service().create_dashboard(
                tenant_id=principal.tenant_id,
                actor_id=principal.actor_id,
                idempotency_key=idempotency_key.strip(),
                request=body,
            )
            response.status_code = status.HTTP_201_CREATED if created else status.HTTP_200_OK
            return res
        except R42DomainError as exc:
            _raise_domain(exc)

    @router.get(f"{prefix}", response_model=list[DashboardResponse])
    async def list_items(
        principal: VerifiedPrincipal = Depends(require_r42_principal(("member",))),
    ) -> list[DashboardResponse]:
        try:
            return get_f23_service().list_dashboards(tenant_id=principal.tenant_id)
        except R42DomainError as exc:
            _raise_domain(exc)

    @router.get(f"{prefix}/{{resource_id}}", response_model=DashboardResponse)
    async def get_item(
        resource_id: str,
        principal: VerifiedPrincipal = Depends(require_r42_principal(("member",))),
    ) -> DashboardResponse:
        try:
            return get_f23_service().get_dashboard(
                tenant_id=principal.tenant_id, resource_id=resource_id
            )
        except R42DomainError as exc:
            _raise_domain(exc)

    @router.put(f"{prefix}/{{resource_id}}", response_model=DashboardResponse)
    async def update_item(
        resource_id: str,
        body: DashboardUpdateRequest,
        principal: VerifiedPrincipal = Depends(require_r42_principal(("member",))),
    ) -> DashboardResponse:
        try:
            return get_f23_service().update_dashboard(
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
            return get_f23_service().delete_dashboard(
                tenant_id=principal.tenant_id,
                actor_id=principal.actor_id,
                resource_id=resource_id,
            )
        except R42DomainError as exc:
            _raise_domain(exc)

    @router.post(f"{prefix}/{{resource_id}}/mint-embed-jwt", response_model=EmbedJwtMintResponse)
    async def mint_embed_jwt_item(
        resource_id: str,
        body: EmbedJwtMintRequest,
        principal: VerifiedPrincipal = Depends(require_r42_principal(("member",))),
    ) -> EmbedJwtMintResponse:
        try:
            return get_f23_service().mint_embed_jwt(
                tenant_id=principal.tenant_id,
                actor_id=principal.actor_id,
                resource_id=resource_id,
                request=body,
            )
        except R42DomainError as exc:
            _raise_domain(exc)

    @router.post(
        f"{prefix}/{{resource_id}}/verify-embed-jwt", response_model=EmbedJwtVerifyResponse
    )
    async def verify_embed_jwt_item(
        resource_id: str,
        body: EmbedJwtVerifyRequest,
        principal: VerifiedPrincipal = Depends(require_r42_principal(("member",))),
    ) -> EmbedJwtVerifyResponse:
        try:
            return get_f23_service().verify_embed_jwt(
                tenant_id=principal.tenant_id, resource_id=resource_id, request=body
            )
        except R42DomainError as exc:
            _raise_domain(exc)

    @router.post(f"{prefix}/{{resource_id}}/render-widget", response_model=WidgetRenderResponse)
    async def render_widget_item(
        resource_id: str,
        body: WidgetRenderRequest,
        principal: VerifiedPrincipal = Depends(require_r42_principal(("member",))),
    ) -> WidgetRenderResponse:
        try:
            return get_f23_service().render_widget(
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
            gen = get_f23_service().stream_bi_events(
                tenant_id=principal.tenant_id, resource_id=resource_id
            )
            return StreamingResponse(gen, media_type="text/event-stream", headers=NO_STORE_HEADERS)
        except R42DomainError as exc:
            _raise_domain(exc)

    @router.get(f"{prefix}/.well-known/jwks.json")
    async def get_jwks(response: Response) -> dict[str, Any]:
        for k, v in NO_STORE_HEADERS.items():
            response.headers[k] = v
        svc = get_f23_service()
        return {
            "keys": [
                {
                    "kty": "RSA",
                    "alg": "RS256",
                    "use": "sig",
                    "kid": getattr(svc, "_key_id", "r42-f23-rs256-v1"),
                }
            ]
        }


_register_routes(PRIMARY_PREFIX)
_register_routes(ALIAS_PREFIX)
