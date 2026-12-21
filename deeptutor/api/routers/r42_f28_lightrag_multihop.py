"""FastAPI router for R42-F28 R42 LightRAG Multi-Hop Context Enrichment."""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends, Header, HTTPException, Response, status
from fastapi.responses import StreamingResponse

from ai.graph_rag.r42_lightrag_multi_hop_context_enrichment_adapter import (
    GraphEnrichCreateRequest,
    GraphEnrichResponse,
    GraphEnrichUpdateRequest,
    GraphIngestRequest,
    GraphIngestResponse,
    GraphQueryRequest,
    GraphQueryResponse,
    get_f28_service,
)
from core.r42_prod_runtime import R42DomainError
from deeptutor.api.r42_auth_guard import (
    NO_STORE_HEADERS,
    VerifiedPrincipal,
    require_r42_principal,
)

PRIMARY_PREFIX = "/api/v2/rj_deeptutor/r42-lightrag-multi-hop-context-enrichment"
ALIAS_PREFIX = "/api/v2/r42/f28/lightrag-multihop"

router = APIRouter(tags=["r42-f28-lightrag-multihop"])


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
        return get_f28_service().healthz(tenant_id=principal.tenant_id)

    @router.get(f"{prefix}/ledger")
    async def ledger(
        principal: VerifiedPrincipal = Depends(require_r42_principal(("member",))),
    ) -> dict[str, Any]:
        return get_f28_service().get_ledger_summary(tenant_id=principal.tenant_id)

    @router.post(f"{prefix}", response_model=GraphEnrichResponse)
    async def create_item(
        body: GraphEnrichCreateRequest,
        response: Response,
        idempotency_key: str | None = Header(default=None, alias="Idempotency-Key"),
        principal: VerifiedPrincipal = Depends(require_r42_principal(("member",))),
    ) -> GraphEnrichResponse:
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
            res, created = get_f28_service().create_graph(
                tenant_id=principal.tenant_id,
                actor_id=principal.actor_id,
                idempotency_key=idempotency_key.strip(),
                request=body,
            )
            response.status_code = status.HTTP_201_CREATED if created else status.HTTP_200_OK
            return res
        except R42DomainError as exc:
            _raise_domain(exc)

    @router.get(f"{prefix}", response_model=list[GraphEnrichResponse])
    async def list_items(
        principal: VerifiedPrincipal = Depends(require_r42_principal(("member",))),
    ) -> list[GraphEnrichResponse]:
        try:
            return get_f28_service().list_graphs(tenant_id=principal.tenant_id)
        except R42DomainError as exc:
            _raise_domain(exc)

    @router.get(f"{prefix}/{{resource_id}}", response_model=GraphEnrichResponse)
    async def get_item(
        resource_id: str,
        principal: VerifiedPrincipal = Depends(require_r42_principal(("member",))),
    ) -> GraphEnrichResponse:
        try:
            return get_f28_service().get_graph(
                tenant_id=principal.tenant_id, resource_id=resource_id
            )
        except R42DomainError as exc:
            _raise_domain(exc)

    @router.put(f"{prefix}/{{resource_id}}", response_model=GraphEnrichResponse)
    async def update_item(
        resource_id: str,
        body: GraphEnrichUpdateRequest,
        principal: VerifiedPrincipal = Depends(require_r42_principal(("member",))),
    ) -> GraphEnrichResponse:
        try:
            return get_f28_service().update_graph(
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
            return get_f28_service().delete_graph(
                tenant_id=principal.tenant_id,
                actor_id=principal.actor_id,
                resource_id=resource_id,
            )
        except R42DomainError as exc:
            _raise_domain(exc)

    @router.post(f"{prefix}/{{resource_id}}/ingest-edges", response_model=GraphIngestResponse)
    async def ingest_edges_item(
        resource_id: str,
        body: GraphIngestRequest,
        principal: VerifiedPrincipal = Depends(require_r42_principal(("member",))),
    ) -> GraphIngestResponse:
        try:
            return get_f28_service().ingest_edges(
                tenant_id=principal.tenant_id,
                actor_id=principal.actor_id,
                resource_id=resource_id,
                request=body,
            )
        except R42DomainError as exc:
            _raise_domain(exc)

    @router.post(f"{prefix}/{{resource_id}}/query-2hop", response_model=GraphQueryResponse)
    async def query_2hop_item(
        resource_id: str,
        body: GraphQueryRequest,
        principal: VerifiedPrincipal = Depends(require_r42_principal(("member",))),
    ) -> GraphQueryResponse:
        try:
            return get_f28_service().query_2hop(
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
            gen = get_f28_service().stream_graph_events(
                tenant_id=principal.tenant_id, resource_id=resource_id
            )
            return StreamingResponse(gen, media_type="text/event-stream", headers=NO_STORE_HEADERS)
        except R42DomainError as exc:
            _raise_domain(exc)


_register_routes(PRIMARY_PREFIX)
_register_routes(ALIAS_PREFIX)
