from datetime import datetime, timezone
import hashlib
import hmac
import json
import time

from fastapi import FastAPI
from fastapi.testclient import TestClient
import httpx
import pytest

from deeptutor.api.routers import billing
from deeptutor.multi_user.plans import get_user_plan, set_user_plan
from deeptutor.services.billing import stripe_client as stripe


@pytest.fixture
def client(mu_isolated_root, monkeypatch):
    for name, value in {
        "APP_URL": "https://tutor.example",
        "SECRET_KEY": "test-key",
        "WEBHOOK_SECRET": "test-signature",
        "PRO_PRICE_ID": "price_pro",
        "TEAM_PRICE_ID": "price_team",
    }.items():
        monkeypatch.setenv("DEEPTUTOR_STRIPE_" + name, value)
    app = FastAPI()
    for router in (billing.router, billing.webhook_router):
        app.include_router(router, prefix="/api/billing")
    return TestClient(app)


def subscription(price="price_pro"):
    return {
        "id": "sub_test",
        "customer": "cus_test",
        "metadata": {"deeptutor_user_id": "buyer"},
        "status": "active",
        "items": {"data": [{"price": {"id": price}, "current_period_end": 2000000000}]},
    }


def deliver(client, kind, obj, *, eid="evt_1", created=100, timestamp=None):
    raw = json.dumps(
        {"id": eid, "created": created, "type": kind, "data": {"object": obj}}
    ).encode()
    stamp = str(int(time.time()) if timestamp is None else timestamp)
    digest = hmac.new(b"test-signature", stamp.encode() + b"." + raw, hashlib.sha256).hexdigest()
    return client.post(
        "/api/billing/webhooks/stripe",
        content=raw,
        headers={"Stripe-Signature": f"t={stamp},v1={digest}"},
    )


def test_checkout_activation_portal_update_and_delete(client, as_user, monkeypatch):
    calls = []

    def request(method, url, **kw):
        calls.append((method, url, kw))
        payload = subscription() if method == "GET" else {"url": "https://stripe.example/session"}
        return httpx.Response(200, json=payload, request=httpx.Request(method, url))

    monkeypatch.setattr(httpx, "request", request)
    with as_user("buyer"):
        result = client.post("/api/billing/checkout", json={"tier": "pro"})
        assert result.status_code == 200
        fields = calls[-1][2]["data"]
        assert fields["line_items[0][price]"] == "price_pro"
        assert fields["subscription_data[metadata][deeptutor_user_id]"] == "buyer"
        assert fields["success_url"] == "https://tutor.example/settings/billing"
        assert client.post("/api/billing/portal").status_code == 409
        checkout = {
            "mode": "subscription",
            "subscription": "sub_test",
            "client_reference_id": "buyer",
            "customer": "cus_test",
        }
        assert deliver(client, "checkout.session.completed", checkout).status_code == 200
        assert client.post("/api/billing/checkout", json={"tier": "team"}).status_code == 409
        first = get_user_plan("buyer")
        assert (first.tier, first.source, first.expires_at) == (
            "pro",
            "stripe",
            datetime.fromtimestamp(2000000000, timezone.utc).isoformat(),
        )
        assert deliver(client, "checkout.session.completed", checkout).status_code == 200
        assert get_user_plan("buyer") == first
        assert len([c for c in calls if c[0] == "GET"]) == 1
        assert client.post("/api/billing/portal").status_code == 200
        assert calls[-1][2]["data"]["customer"] == "cus_test"
        assert (
            deliver(
                client,
                "customer.subscription.updated",
                subscription("price_team"),
                eid="evt_2",
                created=150,
            ).status_code
            == 200
        )
        assert get_user_plan("buyer").tier == "team"
        assert (
            deliver(
                client, "customer.subscription.deleted", subscription(), eid="evt_3", created=160
            ).status_code
            == 200
        )
        assert (
            deliver(
                client, "customer.subscription.updated", subscription(), eid="evt_old", created=130
            ).status_code
            == 200
        )
        assert get_user_plan("buyer").effective_tier() == "free"
    with as_user("other"):
        assert client.post("/api/billing/portal").status_code == 409


def test_reject_unverified_or_expired_signature(client):
    assert client.post("/api/billing/webhooks/stripe", content=b"{}").status_code == 400
    assert (
        deliver(client, "customer.subscription.updated", subscription(), timestamp=100).status_code
        == 400
    )
    assert get_user_plan("buyer").source == "default"


def test_unrelated_deletion_preserves_license_and_duplicate_is_safe(client):
    saved = set_user_plan("buyer", "team", source="license_key")
    for _ in range(2):
        assert deliver(client, "customer.subscription.deleted", subscription()).status_code == 200
    assert get_user_plan("buyer") == saved


def test_transient_stripe_failure_is_retryable(client, monkeypatch):
    def fail(*args, **kwargs):
        raise httpx.ConnectError("offline")

    monkeypatch.setattr(httpx, "request", fail)
    obj = {
        "mode": "subscription",
        "subscription": "sub_test",
        "customer": "cus_test",
        "client_reference_id": "buyer",
    }
    assert deliver(client, "checkout.session.completed", obj).status_code == 503
    monkeypatch.setattr(stripe, "_stripe", lambda *a, **kw: subscription())
    assert deliver(client, "checkout.session.completed", obj).status_code == 200
    assert get_user_plan("buyer").tier == "pro"


@pytest.mark.parametrize("new_first", [False, True])
@pytest.mark.parametrize("remove_new", [False, True])
def test_overlapping_subscriptions_reconcile_by_account(client, new_first, remove_new):
    old = dict(subscription("price_pro"), created=80)
    new = dict(subscription("price_team"), id="sub_team", created=180)
    updates = [(old, 100), (new, 200)]
    kind = "customer.subscription.updated"
    for data, stamp in reversed(updates) if new_first else updates:
        assert deliver(client, kind, data, eid=data["id"], created=stamp).status_code == 200
    winner = get_user_plan("buyer")
    assert winner.effective_tier() == "team"
    for stamp in (150, 210):
        assert deliver(client, kind, old, eid=str(stamp), created=stamp).status_code == 200
        assert get_user_plan("buyer") == winner
    removed = new if remove_new else old
    for _ in range(2):
        assert (
            deliver(
                client, "customer.subscription.deleted", removed, eid="del", created=230
            ).status_code
            == 200
        )
        assert get_user_plan("buyer").effective_tier() == ("pro" if remove_new else "team")
    assert deliver(client, kind, removed, eid="old-replay", created=220).status_code == 200
    assert get_user_plan("buyer").effective_tier() == ("pro" if remove_new else "team")


def test_legacy_grant_survives_late_update_and_expired_fallback_is_ignored(client):
    kind = "customer.subscription.updated"
    current = dict(subscription("price_team"), id="sub_current")
    assert deliver(client, kind, current, eid="new", created=200).status_code == 200
    with stripe._store() as db:
        db.execute("DROP TABLE subscription_grants")
    assert deliver(client, kind, subscription(), eid="old", created=100).status_code == 200
    assert get_user_plan("buyer").effective_tier() == "team"
    expired = subscription()
    expired["items"]["data"][0]["current_period_end"] = 1
    assert deliver(client, kind, expired, eid="expire", created=210).status_code == 200
    assert (
        deliver(
            client, "customer.subscription.deleted", current, eid="del", created=220
        ).status_code
        == 200
    )
    assert get_user_plan("buyer").effective_tier() == "free"
