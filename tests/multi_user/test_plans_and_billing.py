"""Tests for freemium plan catalog, persistence, entitlements, and billing API."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone

from fastapi import FastAPI
from fastapi.testclient import TestClient
import pytest

from deeptutor.api.routers import billing as billing_router
from deeptutor.api.routers.auth import require_admin
from deeptutor.multi_user.plans import (
    PLAN_CATALOG,
    PlanEntitlementError,
    get_plan_spec,
    get_user_plan,
    has_feature_entitlement,
    is_capability_entitled,
    list_plan_specs,
    minimum_tier_for_capability,
    minimum_tier_for_feature,
    normalize_plan_tier,
    require_capability_entitlement,
    require_feature_entitlement,
    resolve_current_user_entitlements,
    set_user_plan,
)


def test_plan_catalog_and_normalization():
    specs = list_plan_specs()
    assert [s["tier"] for s in specs] == ["free", "pro", "team"]
    assert PLAN_CATALOG["free"].monthly_price_usd == 0
    assert PLAN_CATALOG["pro"].daily_turn_limit > PLAN_CATALOG["free"].daily_turn_limit
    assert PLAN_CATALOG["team"].max_team_seats > PLAN_CATALOG["pro"].max_team_seats

    assert normalize_plan_tier("PRO") == "pro"
    assert normalize_plan_tier(" team ") == "team"
    assert normalize_plan_tier("enterprise") == "free"
    assert normalize_plan_tier(None) == "free"
    assert get_plan_spec("unknown").tier == "free"


def test_default_free_user_entitlements(as_user, mu_isolated_root):
    with as_user("u_free"):
        ent = resolve_current_user_entitlements()
        assert ent["effective_tier"] == "free"
        assert ent["is_admin"] is False
        assert ent["limits"]["daily_turn_limit"] == PLAN_CATALOG["free"].daily_turn_limit
        assert has_feature_entitlement("public_shares") is True
        assert has_feature_entitlement("pro_exports") is False
        assert has_feature_entitlement("team_workspaces") is False
        assert is_capability_entitled("chat") is True
        assert is_capability_entitled("deep_solve") is False

        with pytest.raises(PlanEntitlementError) as exc_info:
            require_feature_entitlement("pro_exports")
        payload = exc_info.value.to_payload()
        assert payload["code"] == "plan_upgrade_required"
        assert payload["current_tier"] == "free"
        assert payload["required_tier"] == "pro"
        assert payload["feature"] == "pro_exports"

        with pytest.raises(PlanEntitlementError) as cap_exc:
            require_capability_entitlement("deep_research")
        assert cap_exc.value.to_payload()["capability"] == "deep_research"
        assert cap_exc.value.to_payload()["required_tier"] == "pro"


def test_admin_bypasses_free_plan_restrictions(as_user, mu_isolated_root):
    with as_user("u_admin", role="admin"):
        ent = resolve_current_user_entitlements()
        assert ent["is_admin"] is True
        assert ent["effective_tier"] == "team"
        assert has_feature_entitlement("pro_exports") is True
        assert has_feature_entitlement("team_workspaces") is True
        assert is_capability_entitled("deep_solve") is True
        require_feature_entitlement("team_workspaces")
        require_capability_entitlement("math_animator")


def test_set_and_load_pro_and_team_plans(as_user, mu_isolated_root):
    future = (datetime.now(timezone.utc) + timedelta(days=30)).isoformat()
    saved = set_user_plan(
        "u_alice",
        "pro",
        status="active",
        source="stripe",
        expires_at=future,
        metadata={"customer_id": "cus_123"},
    )
    assert saved.tier == "pro"
    assert saved.source == "stripe"

    loaded = get_user_plan("u_alice")
    assert loaded.tier == "pro"
    assert loaded.metadata == {"customer_id": "cus_123"}

    with as_user("u_alice"):
        assert has_feature_entitlement("pro_exports") is True
        assert has_feature_entitlement("byok_keypool") is True
        assert has_feature_entitlement("team_workspaces") is False
        assert is_capability_entitled("deep_solve") is True

    set_user_plan("u_alice", "team", seat_limit=25, source="admin")
    with as_user("u_alice"):
        ent = resolve_current_user_entitlements()
        assert ent["effective_tier"] == "team"
        assert ent["limits"]["max_team_seats"] == 25
        assert has_feature_entitlement("team_workspaces") is True


def test_expired_and_canceled_plans_degrade_to_free(as_user, mu_isolated_root):
    past = (datetime.now(timezone.utc) - timedelta(hours=1)).isoformat()
    set_user_plan("u_expired", "pro", status="trialing", expires_at=past)
    set_user_plan("u_canceled", "team", status="canceled")

    with as_user("u_expired"):
        assert resolve_current_user_entitlements()["effective_tier"] == "free"
        assert has_feature_entitlement("pro_exports") is False

    with as_user("u_canceled"):
        assert resolve_current_user_entitlements()["effective_tier"] == "free"
        assert has_feature_entitlement("team_workspaces") is False


def test_set_user_plan_validation(mu_isolated_root):
    with pytest.raises(ValueError, match="Unsupported plan tier"):
        set_user_plan("u_bob", "platinum")
    with pytest.raises(ValueError, match="Unsupported plan status"):
        set_user_plan("u_bob", "pro", status="unknown")
    with pytest.raises(ValueError, match="Invalid ISO-8601"):
        set_user_plan("u_bob", "pro", expires_at="not-a-date")
    with pytest.raises(ValueError, match="seat_limit"):
        set_user_plan("u_bob", "team", seat_limit=0)


def test_minimum_tier_helpers():
    assert minimum_tier_for_feature("public_shares") == "free"
    assert minimum_tier_for_feature("pro_exports") == "pro"
    assert minimum_tier_for_feature("team_workspaces") == "team"
    assert minimum_tier_for_capability("chat") == "free"
    assert minimum_tier_for_capability("deep_solve") == "pro"


def test_billing_router_http_endpoints(as_user, mu_isolated_root, monkeypatch):
    app = FastAPI()
    app.include_router(billing_router.router, prefix="/api/billing")
    app.dependency_overrides[require_admin] = lambda: None
    client = TestClient(app)

    monkeypatch.setattr(
        billing_router,
        "get_user_by_id",
        lambda uid: ("alice", {"role": "user"}) if uid == "u_alice" else None,
    )

    resp = client.get("/api/billing/plans")
    assert resp.status_code == 200
    assert [p["tier"] for p in resp.json()["plans"]] == ["free", "pro", "team"]

    with as_user("u_alice"):
        me = client.get("/api/billing/me")
        assert me.status_code == 200
        assert me.json()["effective_tier"] == "free"

        blocked = client.post(
            "/api/billing/entitlements/check",
            json={"feature": "pro_exports"},
        )
        assert blocked.status_code == 402
        assert blocked.json()["allowed"] is False
        assert blocked.json()["code"] == "plan_upgrade_required"
        assert blocked.json()["required_tier"] == "pro"

        allowed = client.post(
            "/api/billing/entitlements/check",
            json={"capability": "chat"},
        )
        assert allowed.status_code == 200
        assert allowed.json()["allowed"] is True

    with as_user("u_admin", role="admin"):
        upd = client.put(
            "/api/billing/users/u_alice/plan",
            json={"tier": "pro", "status": "active", "source": "admin"},
        )
        assert upd.status_code == 200
        assert upd.json()["effective_tier"] == "pro"

        missing = client.get("/api/billing/users/u_missing/plan")
        assert missing.status_code == 404

    with as_user("u_alice"):
        now_allowed = client.post(
            "/api/billing/entitlements/check",
            json={"feature": "pro_exports", "capability": "deep_solve"},
        )
        assert now_allowed.status_code == 200
        assert now_allowed.json()["allowed"] is True
        assert now_allowed.json()["effective_tier"] == "pro"
