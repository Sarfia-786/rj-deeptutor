"""FastAPI router for R42-F72 Voice-Driven Socratic STEM Tutor Mode."""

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
from pedagogy.voice_tutor import (
    VoiceTurnRequest,
    VoiceTurnResponse,
    VoiceTutorCreateRequest,
    VoiceTutorResponse,
    VoiceTutorUpdateRequest,
    get_f72_service,
)

PRIMARY_PREFIX = "/api/v2/rj_deeptutor/voice-driven-socratic-stem-tutor-mode"
ALIAS_PREFIX = "/api/v2/r42/f72/voice-tutor"

router = APIRouter(tags=["r42-f72"])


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
        response_model=VoiceTutorResponse,
        status_code=status.HTTP_201_CREATED,
    )
    def create_item(
        body: VoiceTutorCreateRequest,
        response: Response,
        principal: VerifiedPrincipal = Depends(require_r42_principal()),
        idempotency_key: str | None = Header(default=None, alias="Idempotency-Key"),
    ) -> VoiceTutorResponse:
        _apply_no_store(response)
        if not idempotency_key or not idempotency_key.strip():
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="Idempotency-Key header is required",
                headers=NO_STORE_HEADERS,
            )
        try:
            res, created = get_f72_service().create(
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

    @router.get(prefix, response_model=list[VoiceTutorResponse])
    def list_items(
        response: Response,
        principal: VerifiedPrincipal = Depends(require_r42_principal()),
    ) -> list[VoiceTutorResponse]:
        _apply_no_store(response)
        try:
            return get_f72_service().list_active(tenant_id=principal.tenant_id)
        except R42DomainError as exc:
            _raise_domain_error(exc)
            raise

    @router.get(f"{prefix}/{{resource_id}}", response_model=VoiceTutorResponse)
    def get_item(
        resource_id: str,
        response: Response,
        principal: VerifiedPrincipal = Depends(require_r42_principal()),
    ) -> VoiceTutorResponse:
        _apply_no_store(response)
        try:
            return get_f72_service().get(
                tenant_id=principal.tenant_id,
                resource_id=resource_id,
            )
        except R42DomainError as exc:
            _raise_domain_error(exc)
            raise

    @router.put(f"{prefix}/{{resource_id}}", response_model=VoiceTutorResponse)
    def update_item(
        resource_id: str,
        body: VoiceTutorUpdateRequest,
        response: Response,
        principal: VerifiedPrincipal = Depends(require_r42_principal()),
    ) -> VoiceTutorResponse:
        _apply_no_store(response)
        try:
            return get_f72_service().update(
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
            return get_f72_service().soft_delete(
                tenant_id=principal.tenant_id,
                actor_id=principal.actor_id,
                resource_id=resource_id,
            )
        except R42DomainError as exc:
            _raise_domain_error(exc)
            raise

    @router.post(
        f"{prefix}/{{resource_id}}/voice-turn",
        response_model=VoiceTurnResponse,
    )
    def voice_turn(
        resource_id: str,
        body: VoiceTurnRequest,
        response: Response,
        principal: VerifiedPrincipal = Depends(require_r42_principal()),
    ) -> VoiceTurnResponse:
        _apply_no_store(response)
        try:
            return get_f72_service().voice_turn(
                tenant_id=principal.tenant_id,
                actor_id=principal.actor_id,
                resource_id=resource_id,
                request=body,
            )
        except R42DomainError as exc:
            _raise_domain_error(exc)
            raise

    @router.get(f"{prefix}/{{resource_id}}/audit-log")
    def get_audit_log(
        resource_id: str,
        response: Response,
        principal: VerifiedPrincipal = Depends(require_r42_principal()),
    ) -> list[dict[str, Any]]:
        _apply_no_store(response)
        try:
            return get_f72_service().get_audit_log(
                tenant_id=principal.tenant_id,
                actor_roles=set(principal.roles),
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
            get_f72_service().get(tenant_id=principal.tenant_id, resource_id=resource_id)
        except R42DomainError as exc:
            _raise_domain_error(exc)
            raise
        return StreamingResponse(
            get_f72_service().stream_events(
                tenant_id=principal.tenant_id,
                resource_id=resource_id,
            ),
            media_type="text/event-stream",
            headers=NO_STORE_HEADERS,
        )


_mount_routes(PRIMARY_PREFIX)
_mount_routes(ALIAS_PREFIX)
