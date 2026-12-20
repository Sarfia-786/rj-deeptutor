"""FastAPI router for R42-F20 Stripe/Usage Metering & Self-Serve Billing."""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends, Header, HTTPException, Response, status
from fastapi.responses import StreamingResponse

from billing.metering.stripe_usage_metering_self_serve_billing_adapter import (
    BillingPlanCreateRequest,
    BillingPlanResponse,
    BillingPlanUpdateRequest,
    EntitlementCheckRequest,
    EntitlementCheckResponse,
    StripeWebhookRequest,
    StripeWebhookResponse,
    UsageMeterRequest,
    UsageMeterResponse,
    get_f20_service,
)
from core.r42_prod_runtime import R42DomainError
from deeptutor.api.r42_auth_guard import (
    NO_STORE_HEADERS,
    VerifiedPrincipal,
    require_r42_principal,
)

PRIMARY_PREFIX = "/api/v2/rj_deeptutor/stripe-usage-metering-self-serve-billing"
ALIAS_PREFIX = "/api/v2/r42/f20/billing-metering"

router = APIRouter(tags=["r42-f20-billing-metering"])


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
        return get_f20_service().healthz(tenant_id=principal.tenant_id)

    @router.get(f"{prefix}/ledger")
    async def ledger(
        principal: VerifiedPrincipal = Depends(require_r42_principal(("member",))),
    ) -> dict[str, Any]:
        return get_f20_service().get_ledger_summary(tenant_id=principal.tenant_id)

    @router.post(f"{prefix}", response_model=BillingPlanResponse)
    async def create_item(
        body: BillingPlanCreateRequest,
        response: Response,
        idempotency_key: str | None = Header(default=None, alias="Idempotency-Key"),
        principal: VerifiedPrincipal = Depends(require_r42_principal(("member",))),
    ) -> BillingPlanResponse:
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
            res, created = get_f20_service().create_plan(
                tenant_id=principal.tenant_id,
                actor_id=principal.actor_id,
                idempotency_key=idempotency_key.strip(),
                request=body,
            )
            response.status_code = status.HTTP_201_CREATED if created else status.HTTP_200_OK
            return res
        except R42DomainError as exc:
            _raise_domain(exc)

    @router.get(f"{prefix}", response_model=list[BillingPlanResponse])
    async def list_items(
        principal: VerifiedPrincipal = Depends(require_r42_principal(("member",))),
    ) -> list[BillingPlanResponse]:
        try:
            return get_f20_service().list_plans(tenant_id=principal.tenant_id)
        except R42DomainError as exc:
            _raise_domain(exc)

    @router.get(f"{prefix}/{{resource_id}}", response_model=BillingPlanResponse)
    async def get_item(
        resource_id: str,
        principal: VerifiedPrincipal = Depends(require_r42_principal(("member",))),
    ) -> BillingPlanResponse:
        try:
            return get_f20_service().get_plan(
                tenant_id=principal.tenant_id, resource_id=resource_id
            )
        except R42DomainError as exc:
            _raise_domain(exc)

    @router.put(f"{prefix}/{{resource_id}}", response_model=BillingPlanResponse)
    async def update_item(
        resource_id: str,
        body: BillingPlanUpdateRequest,
        principal: VerifiedPrincipal = Depends(require_r42_principal(("member",))),
    ) -> BillingPlanResponse:
        try:
            return get_f20_service().update_plan(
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
            return get_f20_service().delete_plan(
                tenant_id=principal.tenant_id,
                actor_id=principal.actor_id,
                resource_id=resource_id,
            )
        except R42DomainError as exc:
            _raise_domain(exc)

    @router.post(f"{prefix}/{{resource_id}}/meter", response_model=UsageMeterResponse)
    async def meter_item(
        resource_id: str,
        body: UsageMeterRequest,
        principal: VerifiedPrincipal = Depends(require_r42_principal(("member",))),
    ) -> UsageMeterResponse:
        try:
            return get_f20_service().meter_usage(
                tenant_id=principal.tenant_id, resource_id=resource_id, request=body
            )
        except R42DomainError as exc:
            _raise_domain(exc)

    @router.post(
        f"{prefix}/{{resource_id}}/entitlement-check", response_model=EntitlementCheckResponse
    )
    async def entitlement_check_item(
        resource_id: str,
        body: EntitlementCheckRequest,
        principal: VerifiedPrincipal = Depends(require_r42_principal(("member",))),
    ) -> EntitlementCheckResponse:
        try:
            return get_f20_service().check_entitlement(
                tenant_id=principal.tenant_id, resource_id=resource_id, request=body
            )
        except R42DomainError as exc:
            _raise_domain(exc)

    @router.post(f"{prefix}/{{resource_id}}/stripe-webhook", response_model=StripeWebhookResponse)
    async def stripe_webhook_item(
        resource_id: str,
        body: StripeWebhookRequest,
        principal: VerifiedPrincipal = Depends(require_r42_principal(("member",))),
    ) -> StripeWebhookResponse:
        try:
            return get_f20_service().verify_stripe_webhook(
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
            gen = get_f20_service().stream_plan_events(
                tenant_id=principal.tenant_id, resource_id=resource_id
            )
            return StreamingResponse(gen, media_type="text/event-stream", headers=NO_STORE_HEADERS)
        except R42DomainError as exc:
            _raise_domain(exc)


_register_routes(PRIMARY_PREFIX)
_register_routes(ALIAS_PREFIX)
