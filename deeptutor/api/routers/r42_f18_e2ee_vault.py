"""FastAPI router for R42-F18 R08 Zero-Knowledge E2EE Sensitive Vault Mode."""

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
from security.e2ee.r08_zero_knowledge_e2ee_sensitive_vault_mode_adapter import (
    E2eeVaultCreateRequest,
    E2eeVaultResponse,
    E2eeVaultUpdateRequest,
    VaultRebacCheckRequest,
    VaultRebacCheckResponse,
    VaultSealRequest,
    VaultSealResponse,
    VaultUnsealRequest,
    VaultUnsealResponse,
    get_f18_service,
)

PRIMARY_PREFIX = "/api/v2/rj_deeptutor/r08-zero-knowledge-e2ee-sensitive-vault-mode"
ALIAS_PREFIX = "/api/v2/r42/f18/e2ee-vault"

router = APIRouter(tags=["r42-f18-e2ee-vault"])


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
        return get_f18_service().healthz(tenant_id=principal.tenant_id)

    @router.get(f"{prefix}/ledger")
    async def ledger(
        principal: VerifiedPrincipal = Depends(require_r42_principal(("member",))),
    ) -> dict[str, Any]:
        return get_f18_service().get_ledger_summary(tenant_id=principal.tenant_id)

    @router.post(f"{prefix}", response_model=E2eeVaultResponse)
    async def create_item(
        body: E2eeVaultCreateRequest,
        response: Response,
        idempotency_key: str | None = Header(default=None, alias="Idempotency-Key"),
        principal: VerifiedPrincipal = Depends(require_r42_principal(("member",))),
    ) -> E2eeVaultResponse:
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
            res, created = get_f18_service().create_vault(
                tenant_id=principal.tenant_id,
                actor_id=principal.actor_id,
                idempotency_key=idempotency_key.strip(),
                request=body,
            )
            response.status_code = status.HTTP_201_CREATED if created else status.HTTP_200_OK
            return res
        except R42DomainError as exc:
            _raise_domain(exc)

    @router.get(f"{prefix}", response_model=list[E2eeVaultResponse])
    async def list_items(
        principal: VerifiedPrincipal = Depends(require_r42_principal(("member",))),
    ) -> list[E2eeVaultResponse]:
        try:
            return get_f18_service().list_vaults(tenant_id=principal.tenant_id)
        except R42DomainError as exc:
            _raise_domain(exc)

    @router.get(f"{prefix}/{{resource_id}}", response_model=E2eeVaultResponse)
    async def get_item(
        resource_id: str,
        principal: VerifiedPrincipal = Depends(require_r42_principal(("member",))),
    ) -> E2eeVaultResponse:
        try:
            return get_f18_service().get_vault(
                tenant_id=principal.tenant_id, resource_id=resource_id
            )
        except R42DomainError as exc:
            _raise_domain(exc)

    @router.put(f"{prefix}/{{resource_id}}", response_model=E2eeVaultResponse)
    async def update_item(
        resource_id: str,
        body: E2eeVaultUpdateRequest,
        principal: VerifiedPrincipal = Depends(require_r42_principal(("member",))),
    ) -> E2eeVaultResponse:
        try:
            return get_f18_service().update_vault(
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
            return get_f18_service().delete_vault(
                tenant_id=principal.tenant_id,
                actor_id=principal.actor_id,
                resource_id=resource_id,
            )
        except R42DomainError as exc:
            _raise_domain(exc)

    @router.post(f"{prefix}/{{resource_id}}/seal", response_model=VaultSealResponse)
    async def seal_item(
        resource_id: str,
        body: VaultSealRequest,
        principal: VerifiedPrincipal = Depends(require_r42_principal(("member",))),
    ) -> VaultSealResponse:
        try:
            return get_f18_service().seal_secret(
                tenant_id=principal.tenant_id, resource_id=resource_id, request=body
            )
        except R42DomainError as exc:
            _raise_domain(exc)

    @router.post(f"{prefix}/{{resource_id}}/unseal", response_model=VaultUnsealResponse)
    async def unseal_item(
        resource_id: str,
        body: VaultUnsealRequest,
        principal: VerifiedPrincipal = Depends(require_r42_principal(("member",))),
    ) -> VaultUnsealResponse:
        try:
            return get_f18_service().unseal_secret(
                tenant_id=principal.tenant_id, resource_id=resource_id, request=body
            )
        except R42DomainError as exc:
            _raise_domain(exc)

    @router.post(f"{prefix}/{{resource_id}}/rebac-check", response_model=VaultRebacCheckResponse)
    async def rebac_check_item(
        resource_id: str,
        body: VaultRebacCheckRequest,
        principal: VerifiedPrincipal = Depends(require_r42_principal(("member",))),
    ) -> VaultRebacCheckResponse:
        try:
            return get_f18_service().check_rebac(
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
            gen = get_f18_service().stream_vault_events(
                tenant_id=principal.tenant_id, resource_id=resource_id
            )
            return StreamingResponse(gen, media_type="text/event-stream", headers=NO_STORE_HEADERS)
        except R42DomainError as exc:
            _raise_domain(exc)


_register_routes(PRIMARY_PREFIX)
_register_routes(ALIAS_PREFIX)
