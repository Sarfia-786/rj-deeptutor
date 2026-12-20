"""FastAPI router for R42-F08 LTI 1.3 University & LMS Integration."""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends, Header, HTTPException, Response, status
from fastapi.responses import StreamingResponse

from core.lti.lti_1_3_university_lms_integration_schema import (
    LtiDeploymentCreateRequest,
    LtiDeploymentResponse,
    LtiDeploymentUpdateRequest,
    LtiGradePassbackRequest,
    LtiGradePassbackResponse,
    LtiIsolateRunRequest,
    LtiIsolateRunResponse,
    LtiOidcLaunchRequest,
    LtiOidcLaunchResponse,
)
from core.lti.lti_1_3_university_lms_integration_service import get_f08_service
from core.r42_prod_runtime import R42DomainError
from deeptutor.api.r42_auth_guard import (
    NO_STORE_HEADERS,
    VerifiedPrincipal,
    require_r42_principal,
)

PRIMARY_PREFIX = "/api/v2/rj_deeptutor/lti-1-3-university-lms-integration"
ALIAS_PREFIX = "/api/v2/r42/f08/lti-integration"

router = APIRouter(tags=["r42-f08-lti-integration"])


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
        return get_f08_service().healthz(tenant_id=principal.tenant_id)

    @router.get(f"{prefix}/ledger")
    async def ledger(
        principal: VerifiedPrincipal = Depends(require_r42_principal(("member",))),
    ) -> dict[str, Any]:
        return get_f08_service().get_ledger_summary(tenant_id=principal.tenant_id)

    @router.post(f"{prefix}", response_model=LtiDeploymentResponse)
    async def create_item(
        body: LtiDeploymentCreateRequest,
        response: Response,
        idempotency_key: str | None = Header(default=None, alias="Idempotency-Key"),
        principal: VerifiedPrincipal = Depends(require_r42_principal(("member",))),
    ) -> LtiDeploymentResponse:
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
            res, created = get_f08_service().create_deployment(
                tenant_id=principal.tenant_id,
                actor_id=principal.actor_id,
                idempotency_key=idempotency_key.strip(),
                request=body,
            )
            response.status_code = status.HTTP_201_CREATED if created else status.HTTP_200_OK
            return res
        except R42DomainError as exc:
            _raise_domain(exc)

    @router.get(f"{prefix}", response_model=list[LtiDeploymentResponse])
    async def list_items(
        principal: VerifiedPrincipal = Depends(require_r42_principal(("member",))),
    ) -> list[LtiDeploymentResponse]:
        try:
            return get_f08_service().list_deployments(tenant_id=principal.tenant_id)
        except R42DomainError as exc:
            _raise_domain(exc)

    @router.get(f"{prefix}/{{resource_id}}", response_model=LtiDeploymentResponse)
    async def get_item(
        resource_id: str,
        principal: VerifiedPrincipal = Depends(require_r42_principal(("member",))),
    ) -> LtiDeploymentResponse:
        try:
            return get_f08_service().get_deployment(
                tenant_id=principal.tenant_id, resource_id=resource_id
            )
        except R42DomainError as exc:
            _raise_domain(exc)

    @router.put(f"{prefix}/{{resource_id}}", response_model=LtiDeploymentResponse)
    async def update_item(
        resource_id: str,
        body: LtiDeploymentUpdateRequest,
        principal: VerifiedPrincipal = Depends(require_r42_principal(("member",))),
    ) -> LtiDeploymentResponse:
        try:
            return get_f08_service().update_deployment(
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
            return get_f08_service().delete_deployment(
                tenant_id=principal.tenant_id,
                actor_id=principal.actor_id,
                resource_id=resource_id,
            )
        except R42DomainError as exc:
            _raise_domain(exc)

    @router.post(f"{prefix}/{{resource_id}}/launch", response_model=LtiOidcLaunchResponse)
    async def launch_item(
        resource_id: str,
        body: LtiOidcLaunchRequest,
        principal: VerifiedPrincipal = Depends(require_r42_principal(("member",))),
    ) -> LtiOidcLaunchResponse:
        try:
            return get_f08_service().launch_oidc(
                tenant_id=principal.tenant_id,
                actor_id=principal.actor_id,
                resource_id=resource_id,
                request=body,
            )
        except R42DomainError as exc:
            _raise_domain(exc)

    @router.post(
        f"{prefix}/{{resource_id}}/grade-passback", response_model=LtiGradePassbackResponse
    )
    async def grade_passback_item(
        resource_id: str,
        body: LtiGradePassbackRequest,
        principal: VerifiedPrincipal = Depends(require_r42_principal(("member",))),
    ) -> LtiGradePassbackResponse:
        try:
            return get_f08_service().submit_grade_passback(
                tenant_id=principal.tenant_id,
                actor_id=principal.actor_id,
                resource_id=resource_id,
                request=body,
            )
        except R42DomainError as exc:
            _raise_domain(exc)

    @router.post(f"{prefix}/{{resource_id}}/isolate-run", response_model=LtiIsolateRunResponse)
    async def isolate_run_item(
        resource_id: str,
        body: LtiIsolateRunRequest,
        principal: VerifiedPrincipal = Depends(require_r42_principal(("member",))),
    ) -> LtiIsolateRunResponse:
        try:
            return get_f08_service().run_isolate(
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
            gen = get_f08_service().stream_deployment_events(
                tenant_id=principal.tenant_id,
                resource_id=resource_id,
            )
            return StreamingResponse(gen, media_type="text/event-stream", headers=NO_STORE_HEADERS)
        except R42DomainError as exc:
            _raise_domain(exc)


_register_routes(PRIMARY_PREFIX)
_register_routes(ALIAS_PREFIX)
