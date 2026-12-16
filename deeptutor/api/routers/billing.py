"""Billing plan catalog and entitlement inspection/management API."""

from __future__ import annotations

from typing import Any, Literal

from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import JSONResponse
from jwt import InvalidTokenError
from pydantic import BaseModel, Field, SecretStr

from deeptutor.api.routers.auth import require_admin, require_signed_in
from deeptutor.multi_user import referrals
from deeptutor.multi_user.audit import log_admin_action
from deeptutor.multi_user.context import get_current_user
from deeptutor.multi_user.identity import get_user_by_id
from deeptutor.multi_user.plans import (
    PlanEntitlementError,
    list_plan_specs,
    require_capability_entitlement,
    require_feature_entitlement,
    resolve_current_user_entitlements,
    resolve_user_entitlements,
    set_user_plan,
)
from deeptutor.multi_user.usage_metering import current_usage
from deeptutor.services.billing import stripe_client
from deeptutor.services.billing.license_keys import LicenseConfigurationError, verify_license

router = APIRouter()
webhook_router = APIRouter()


class UpdateUserPlanRequest(BaseModel):
    tier: str = Field(..., description="Target plan tier: free, pro, or team")
    status: str = Field("active", description="active, trialing, past_due, or canceled")
    source: str = Field("admin", description="default, admin, stripe, license_key, or referral")
    expires_at: str | None = Field(None, description="Optional ISO-8601 UTC expiration timestamp")
    seat_limit: int | None = Field(
        None, strict=True, ge=1, description="Optional custom team seat cap"
    )
    metadata: dict[str, Any] = Field(default_factory=dict)


class ActivateLicenseRequest(BaseModel):
    license_key: SecretStr


class EntitlementCheckRequest(BaseModel):
    feature: str | None = Field(None, description="Feature key to check (e.g., pro_exports)")
    capability: str | None = Field(None, description="Capability name to check (e.g., deep_solve)")


class RedeemReferralRequest(BaseModel):
    code: str = Field(min_length=1, max_length=64)


@router.get("/referral", dependencies=[Depends(require_signed_in)])
def referral_summary():
    return referrals.summary()


@router.post("/referral/redeem", dependencies=[Depends(require_signed_in)])
def redeem_referral(body: RedeemReferralRequest):
    return referrals.redeem(body.code)


@router.get("/plans")
async def get_billing_plans() -> dict[str, Any]:
    """Return the available subscription plans and their limits."""
    return {"plans": list_plan_specs()}


@router.get("/usage")
def billing_usage() -> dict[str, Any]:
    return current_usage()


@router.get("/me")
async def get_my_billing_plan() -> dict[str, Any]:
    """Return the current authenticated user's plan and effective entitlements."""
    return resolve_current_user_entitlements()


@router.post("/license/activate")
def activate_license(body: ActivateLicenseRequest) -> dict[str, Any]:
    """Apply an offline license to the account in the request context."""
    user = get_current_user()
    try:
        grant = verify_license(body.license_key.get_secret_value(), user.id)
    except InvalidTokenError:
        raise HTTPException(status_code=400, detail="Invalid or expired license key.") from None
    except LicenseConfigurationError:
        raise HTTPException(
            status_code=503, detail="Offline license verification is unavailable."
        ) from None

    saved = set_user_plan(
        user.id,
        grant.tier,
        source="license_key",
        expires_at=grant.expires_at,
        seat_limit=grant.seat_limit,
    )
    return {"plan": saved.to_dict()}


@router.post("/entitlements/check")
async def check_entitlement(body: EntitlementCheckRequest):
    """Check whether the current user is entitled to a feature or capability.

    Returns 200 when allowed, or 402 Payment Required with structured upgrade
    metadata when blocked by the current plan tier.
    """
    if not body.feature and not body.capability:
        raise HTTPException(
            status_code=422,
            detail="Provide at least one of 'feature' or 'capability'.",
        )
    try:
        if body.feature:
            require_feature_entitlement(body.feature)
        if body.capability:
            require_capability_entitlement(body.capability)
    except PlanEntitlementError as exc:
        return JSONResponse(status_code=402, content={"allowed": False, **exc.to_payload()})

    entitlements = resolve_current_user_entitlements()
    return {
        "allowed": True,
        "effective_tier": entitlements["effective_tier"],
        "feature": body.feature,
        "capability": body.capability,
    }


@router.get("/users/{user_id}/plan", dependencies=[Depends(require_admin)])
async def get_admin_user_plan(user_id: str) -> dict[str, Any]:
    """Admin-only view of a target user's plan record and effective entitlements."""
    record = get_user_by_id(user_id)
    if record is None:
        raise HTTPException(status_code=404, detail=f"User '{user_id}' not found")
    _, user_meta = record
    is_admin = user_meta.get("role") == "admin"
    return resolve_user_entitlements(user_id, is_admin=is_admin)


@router.put("/users/{user_id}/plan", dependencies=[Depends(require_admin)])
async def update_admin_user_plan(user_id: str, body: UpdateUserPlanRequest) -> dict[str, Any]:
    """Admin-only update of a target user's subscription tier and billing state."""
    record = get_user_by_id(user_id)
    if record is None:
        raise HTTPException(status_code=404, detail=f"User '{user_id}' not found")
    try:
        saved = set_user_plan(
            user_id,
            body.tier,
            status=body.status,
            source=body.source,
            expires_at=body.expires_at,
            seat_limit=body.seat_limit,
            metadata=body.metadata,
        )
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    except OSError as exc:
        raise HTTPException(503, "Plan storage is temporarily unavailable.") from exc

    log_admin_action(
        "billing.plan.update",
        target_user_id=user_id,
        summary={"tier": saved.tier, "status": saved.status, "source": saved.source},
    )
    _, user_meta = record
    return resolve_user_entitlements(user_id, is_admin=user_meta.get("role") == "admin")


class CheckoutRequest(BaseModel):
    tier: Literal["pro", "team"]


@router.post("/checkout")
def create_checkout(body: CheckoutRequest):
    try:
        return stripe_client.checkout(get_current_user().id, body.tier)
    except ValueError as exc:
        raise HTTPException(409, detail=str(exc)) from exc
    except stripe_client.BillingUnavailable as exc:
        raise HTTPException(503, detail=str(exc)) from exc


@router.post("/portal")
def create_portal():
    try:
        return stripe_client.portal(get_current_user().id)
    except LookupError as exc:
        raise HTTPException(409, detail=str(exc)) from exc
    except stripe_client.BillingUnavailable as exc:
        raise HTTPException(503, detail=str(exc)) from exc


@webhook_router.post("/webhooks/stripe")
async def stripe_webhook(request: Request):
    from starlette.concurrency import run_in_threadpool

    try:
        event = stripe_client.verify_event(
            await request.body(), request.headers.get("stripe-signature", "")
        )
        await run_in_threadpool(stripe_client.apply_event, event)
    except stripe_client.BillingUnavailable as exc:
        raise HTTPException(503, detail=str(exc)) from exc
    except (ValueError, KeyError, TypeError, OverflowError) as exc:
        raise HTTPException(400, detail="Invalid Stripe webhook.") from exc
    return {"received": True}
