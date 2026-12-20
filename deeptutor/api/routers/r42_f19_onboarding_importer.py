"""FastAPI router for R42-F19 Zero-Friction Importer & Interactive Templates."""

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
from ux.onboarding.zero_friction_importer_interactive_templates_adapter import (
    ImportPreviewRequest,
    ImportPreviewResponse,
    OnboardingCreateRequest,
    OnboardingResponse,
    OnboardingUpdateRequest,
    StageTransitionRequest,
    TemplateApplyRequest,
    TemplateApplyResponse,
    get_f19_service,
)

PRIMARY_PREFIX = "/api/v2/rj_deeptutor/zero-friction-importer-interactive-templates"
ALIAS_PREFIX = "/api/v2/r42/f19/onboarding-importer"

router = APIRouter(tags=["r42-f19-onboarding-importer"])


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
        return get_f19_service().healthz(tenant_id=principal.tenant_id)

    @router.get(f"{prefix}/ledger")
    async def ledger(
        principal: VerifiedPrincipal = Depends(require_r42_principal(("member",))),
    ) -> dict[str, Any]:
        return get_f19_service().get_ledger_summary(tenant_id=principal.tenant_id)

    @router.post(f"{prefix}", response_model=OnboardingResponse)
    async def create_item(
        body: OnboardingCreateRequest,
        response: Response,
        idempotency_key: str | None = Header(default=None, alias="Idempotency-Key"),
        principal: VerifiedPrincipal = Depends(require_r42_principal(("member",))),
    ) -> OnboardingResponse:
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
            res, created = get_f19_service().create_onboarding(
                tenant_id=principal.tenant_id,
                actor_id=principal.actor_id,
                idempotency_key=idempotency_key.strip(),
                request=body,
            )
            response.status_code = status.HTTP_201_CREATED if created else status.HTTP_200_OK
            return res
        except R42DomainError as exc:
            _raise_domain(exc)

    @router.get(f"{prefix}", response_model=list[OnboardingResponse])
    async def list_items(
        principal: VerifiedPrincipal = Depends(require_r42_principal(("member",))),
    ) -> list[OnboardingResponse]:
        try:
            return get_f19_service().list_onboardings(tenant_id=principal.tenant_id)
        except R42DomainError as exc:
            _raise_domain(exc)

    @router.get(f"{prefix}/{{resource_id}}", response_model=OnboardingResponse)
    async def get_item(
        resource_id: str,
        principal: VerifiedPrincipal = Depends(require_r42_principal(("member",))),
    ) -> OnboardingResponse:
        try:
            return get_f19_service().get_onboarding(
                tenant_id=principal.tenant_id, resource_id=resource_id
            )
        except R42DomainError as exc:
            _raise_domain(exc)

    @router.put(f"{prefix}/{{resource_id}}", response_model=OnboardingResponse)
    async def update_item(
        resource_id: str,
        body: OnboardingUpdateRequest,
        principal: VerifiedPrincipal = Depends(require_r42_principal(("member",))),
    ) -> OnboardingResponse:
        try:
            return get_f19_service().update_onboarding(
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
            return get_f19_service().delete_onboarding(
                tenant_id=principal.tenant_id,
                actor_id=principal.actor_id,
                resource_id=resource_id,
            )
        except R42DomainError as exc:
            _raise_domain(exc)

    @router.post(f"{prefix}/{{resource_id}}/transition", response_model=OnboardingResponse)
    async def transition_item(
        resource_id: str,
        body: StageTransitionRequest,
        principal: VerifiedPrincipal = Depends(require_r42_principal(("member",))),
    ) -> OnboardingResponse:
        try:
            return get_f19_service().transition_stage(
                tenant_id=principal.tenant_id,
                actor_id=principal.actor_id,
                resource_id=resource_id,
                request=body,
            )
        except R42DomainError as exc:
            _raise_domain(exc)

    @router.post(f"{prefix}/{{resource_id}}/import-preview", response_model=ImportPreviewResponse)
    async def import_preview_item(
        resource_id: str,
        body: ImportPreviewRequest,
        principal: VerifiedPrincipal = Depends(require_r42_principal(("member",))),
    ) -> ImportPreviewResponse:
        try:
            return get_f19_service().preview_import(
                tenant_id=principal.tenant_id, resource_id=resource_id, request=body
            )
        except R42DomainError as exc:
            _raise_domain(exc)

    @router.post(f"{prefix}/{{resource_id}}/apply-template", response_model=TemplateApplyResponse)
    async def apply_template_item(
        resource_id: str,
        body: TemplateApplyRequest,
        principal: VerifiedPrincipal = Depends(require_r42_principal(("member",))),
    ) -> TemplateApplyResponse:
        try:
            return get_f19_service().apply_template(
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
            gen = get_f19_service().stream_onboarding_events(
                tenant_id=principal.tenant_id, resource_id=resource_id
            )
            return StreamingResponse(gen, media_type="text/event-stream", headers=NO_STORE_HEADERS)
        except R42DomainError as exc:
            _raise_domain(exc)


_register_routes(PRIMARY_PREFIX)
_register_routes(ALIAS_PREFIX)
