"""Hosted Stripe sessions and local, signed subscription event reconciliation."""

from __future__ import annotations

from contextlib import closing, contextmanager
from datetime import datetime, timezone
import hashlib
import hmac
import json
import os
import sqlite3
import time
from urllib.parse import quote, urlsplit

import httpx

from deeptutor.multi_user import paths, plans
from deeptutor.services.file_io import interprocess_file_lock


class BillingUnavailable(RuntimeError):
    pass


def setting(name):
    value = os.environ.get("DEEPTUTOR_STRIPE_" + name, "").strip()
    if not value:
        raise BillingUnavailable(f"Configure DEEPTUTOR_STRIPE_{name}.")
    return value


def _prices():
    return {
        tier: os.getenv(f"DEEPTUTOR_STRIPE_{tier.upper()}_PRICE_ID", "").strip()
        for tier in ("pro", "team")
    }


def _return_url():
    url = setting("APP_URL").rstrip("/")
    parts = urlsplit(url)
    if parts.scheme not in ("http", "https") or not parts.netloc or parts.query or parts.fragment:
        raise BillingUnavailable("Invalid Stripe application URL.")
    return url + "/settings/billing"


def _stripe(method, path, *, data=None, idempotency_key=None):
    headers = {"Authorization": "Bearer " + setting("SECRET_KEY")}
    if idempotency_key:
        headers["Idempotency-Key"] = idempotency_key
    try:
        response = httpx.request(
            method, "https://api.stripe.com/v1/" + path, data=data, headers=headers, timeout=12
        )
        response.raise_for_status()
        return response.json()
    except (httpx.HTTPError, ValueError) as exc:
        raise BillingUnavailable("Stripe could not complete the request.") from exc


@contextmanager
def _store():
    paths.SYSTEM_ROOT.mkdir(parents=True, exist_ok=True)
    with closing(sqlite3.connect(paths.SYSTEM_ROOT / "stripe.sqlite3", timeout=15)) as db, db:
        db.execute(
            "CREATE TABLE IF NOT EXISTS customers (user_id TEXT PRIMARY KEY, customer TEXT UNIQUE)"
        )
        db.execute("CREATE TABLE IF NOT EXISTS events (id TEXT PRIMARY KEY)")
        db.execute(
            "CREATE TABLE IF NOT EXISTS subscriptions (id TEXT PRIMARY KEY, user_id TEXT, stamp INTEGER, ended INTEGER)"
        )
        # An account can have overlapping subscriptions. Keep a grant per
        # subscription so an older cancellation can never revoke a newer one.
        db.execute(
            "CREATE TABLE IF NOT EXISTS subscription_grants ("
            "id TEXT PRIMARY KEY, started INTEGER NOT NULL, tier TEXT NOT NULL, "
            "status TEXT NOT NULL, expires TEXT NOT NULL)"
        )
        yield db


def _customer(user_id):
    with _store() as db:
        row = db.execute("SELECT customer FROM customers WHERE user_id=?", (user_id,)).fetchone()
        return row[0] if row else None


def _checkout_customer(user_id, account):
    customer = _customer(user_id)
    if customer:
        return customer
    # Retries after a lost response must link the same Customer. Persist the
    # association before Stripe can ever accept a payment for this account.
    customer = _stripe(
        "POST",
        "customers",
        data={"metadata[deeptutor_user_id]": user_id},
        idempotency_key="deeptutor-customer-" + account,
    )["id"]
    with _store() as db:
        db.execute("INSERT OR IGNORE INTO customers VALUES (?,?)", (user_id, customer))
    linked = _customer(user_id)
    if not linked:
        raise BillingUnavailable("Stripe customer association failed.")
    return linked


def checkout(user_id, tier):
    prices = _prices()
    price = prices.get(tier)
    if not price or prices["pro"] == prices["team"]:
        raise BillingUnavailable("Stripe checkout is unavailable for this tier.")
    url = _return_url()
    account = hashlib.sha256(user_id.encode()).hexdigest()
    # Serialize this account only, including across API workers. No SQLite
    # transaction is held across a Stripe request or while waiting for a webhook.
    with interprocess_file_lock(paths.SYSTEM_ROOT / ("stripe-checkout-" + account)):
        saved = plans.get_user_plan(user_id)
        if saved.source == "stripe" and saved.effective_tier() != "free":
            raise ValueError("Manage your existing subscription in the customer portal.")
        customer = _checkout_customer(user_id, account)
        return _open_checkout(user_id, customer, price, url)


def _open_checkout(user_id, customer, price, url):
    # Stripe is the source of truth for open, expired and completed sessions.
    # Use the preceding session ID instead of a clock bucket for idempotency.
    recent = _stripe("GET", "checkout/sessions?customer=" + quote(customer, safe="") + "&limit=1")[
        "data"
    ]
    previous = recent[0] if recent else {}
    last_id = previous.get("id")
    if previous:
        if previous.get("client_reference_id") != user_id or previous.get("mode") != "subscription":
            raise BillingUnavailable("Unexpected Stripe checkout association.")
        if previous["status"] == "open":
            if (
                previous.get("metadata", {}).get("deeptutor_price") == price
                and previous.get("success_url") == url
            ):
                return {"url": previous["url"]}
            # A tier switch invalidates the old link first. If completion wins
            # this race, Stripe refuses expiration and no second link is issued.
            _stripe("POST", "checkout/sessions/" + quote(last_id, safe="") + "/expire")
        elif previous["status"] == "complete":
            with _store() as db:
                ended = db.execute(
                    "SELECT 1 FROM subscriptions WHERE id=? AND user_id=? AND ended=1",
                    (previous["subscription"], user_id),
                ).fetchone()
            if not ended:
                raise ValueError(
                    "Your subscription is pending or active. Check billing before retrying."
                )
        elif previous["status"] != "expired":
            raise BillingUnavailable("Unexpected Stripe checkout state.")
    data = {
        "mode": "subscription",
        "customer": customer,
        "line_items[0][price]": price,
        "line_items[0][quantity]": "1",
        "success_url": url,
        "cancel_url": url,
        "client_reference_id": user_id,
        "metadata[deeptutor_price]": price,
        "subscription_data[metadata][deeptutor_user_id]": user_id,
    }
    key = hashlib.sha256(json.dumps([user_id, price, customer, url, last_id]).encode()).hexdigest()
    return {"url": _stripe("POST", "checkout/sessions", data=data, idempotency_key=key)["url"]}


def portal(user_id):
    customer = _customer(user_id)
    with _store() as db:
        subscribed = db.execute(
            "SELECT 1 FROM subscriptions WHERE user_id=?", (user_id,)
        ).fetchone()
    if not customer or not subscribed:
        raise LookupError("No Stripe customer is linked to this account.")
    return {
        "url": _stripe(
            "POST",
            "billing_portal/sessions",
            data={"customer": customer, "return_url": _return_url()},
        )["url"]
    }


def verify_event(raw: bytes, header: str):
    secret = setting("WEBHOOK_SECRET").encode()
    fields = [item.strip().partition("=") for item in header.split(",")]
    timestamps = [value for key, _, value in fields if key == "t"]
    if len(timestamps) != 1 or not timestamps[0].isascii() or not timestamps[0].isdigit():
        raise ValueError("Invalid signature timestamp.")
    stamp = timestamps[0]
    if abs(time.time() - int(stamp)) > 300:
        raise ValueError("Expired webhook signature.")
    expected = hmac.new(secret, stamp.encode() + b"." + raw, hashlib.sha256).hexdigest()
    if not any(
        hmac.compare_digest(expected.encode(), val.encode())
        for key, _, val in fields
        if key == "v1"
    ):
        raise ValueError("Invalid webhook signature.")
    event = json.loads(raw)
    if not isinstance(event, dict) or not isinstance(event.get("id"), str) or not event["id"]:
        raise ValueError("Invalid event.")
    return event


def _remember_current_grant(db, saved):
    """Seed the existing active grant when upgrading a pre-grants database."""
    current = saved.metadata.get("stripe_subscription")
    if (
        saved.source != "stripe"
        or not current
        or not saved.expires_at
        or saved.effective_tier() == "free"
    ):
        return
    db.execute(
        "INSERT OR IGNORE INTO subscription_grants "
        "SELECT id, stamp, ?, ?, ? FROM subscriptions WHERE id=? AND user_id=? AND ended=0",
        (saved.tier, saved.status, saved.expires_at, current, saved.user_id),
    )


def _reconcile(db, saved, customer, changed_id, ended, granting):
    # An unrelated deletion should never replace a manual or offline license.
    if saved.source != "stripe" and not granting:
        return
    winner = db.execute(
        "SELECT g.id, g.tier, g.status, g.expires FROM subscription_grants g "
        "JOIN subscriptions s ON g.id=s.id WHERE s.user_id=? AND s.ended=0 "
        "AND g.expires>? ORDER BY g.started DESC, s.stamp DESC, g.tier DESC, g.id DESC LIMIT 1",
        (saved.user_id, datetime.now(timezone.utc).isoformat()),
    ).fetchone()
    if winner:
        sub_id, tier, status, expires = winner
    elif saved.source == "stripe" and saved.metadata.get("stripe_subscription") == changed_id:
        sub_id, tier, status, expires = (
            changed_id,
            "free",
            "canceled" if ended else "past_due",
            None,
        )
    else:
        return
    metadata = {"stripe_subscription": sub_id, "stripe_customer": customer}
    if (saved.tier, saved.status, saved.expires_at, saved.metadata, saved.source) != (
        tier,
        status,
        expires,
        metadata,
        "stripe",
    ):
        plans.set_user_plan(
            saved.user_id,
            tier,
            status=status,
            source="stripe",
            expires_at=expires,
            metadata=metadata,
        )


def apply_event(event):
    kind = event["type"]
    if kind not in {
        "checkout.session.completed",
        "customer.subscription.updated",
        "customer.subscription.deleted",
    }:
        return
    with _store() as db:
        if db.execute("SELECT 1 FROM events WHERE id=?", (event["id"],)).fetchone():
            return
    obj = event["data"]["object"]
    deleted = kind == "customer.subscription.deleted"
    if kind == "checkout.session.completed":
        if obj.get("mode") != "subscription" or not obj.get("client_reference_id"):
            return
        subscription = _stripe("GET", "subscriptions/" + quote(obj["subscription"], safe=""))
        if subscription.get("metadata", {}).get("deeptutor_user_id") != obj[
            "client_reference_id"
        ] or subscription.get("customer") != obj.get("customer"):
            raise ValueError("Stripe account association mismatch.")
    else:
        subscription = obj
    uid = subscription.get("metadata", {}).get("deeptutor_user_id")
    if not uid:
        return  # A different product may use the same Stripe account.
    sub_id, customer, stamp = subscription["id"], subscription["customer"], event["created"]
    if not all(isinstance(s, str) and s for s in (sub_id, customer, uid)) or type(stamp) is not int:
        raise ValueError("Invalid subscription identity.")
    with _store() as db:
        db.execute("BEGIN IMMEDIATE")
        if db.execute("SELECT 1 FROM events WHERE id=?", (event["id"],)).fetchone():
            return
        previous = db.execute(
            "SELECT user_id,stamp,ended FROM subscriptions WHERE id=?", (sub_id,)
        ).fetchone()
        if previous and previous[0] != uid:
            raise ValueError("Subscription ownership changed.")
        if previous and (previous[2] or previous[1] > stamp):
            db.execute("INSERT INTO events VALUES (?)", (event["id"],))
            return
        db.execute("INSERT OR IGNORE INTO customers VALUES (?,?)", (uid, customer))
        linked = db.execute("SELECT customer FROM customers WHERE user_id=?", (uid,)).fetchone()
        if not linked or linked[0] != customer:
            raise ValueError("Stripe customer is already linked to another account.")
        saved = plans.get_user_plan(uid)
        items = subscription.get("items", {}).get("data", [])
        prices = _prices()
        if not any(prices.values()) or (prices["pro"] and prices["pro"] == prices["team"]):
            raise BillingUnavailable("Configure distinct Stripe price IDs.")
        tiers = [
            (tier, item)
            for item in items
            for tier, price in prices.items()
            if price and item.get("price", {}).get("id") == price
        ]
        status = subscription.get("status")
        active = status in {"active", "trialing"} and not deleted
        _remember_current_grant(db, saved)
        ended = deleted or status == "canceled"
        granting = False
        if tiers and active:
            tier, item = next((row for row in tiers if row[0] == "team"), tiers[0])
            end = item.get("current_period_end") or subscription.get("current_period_end")
            started = subscription.get("created", previous[1] if previous else stamp)
            if type(end) is not int or type(started) is not int:
                raise ValueError("Subscription period is invalid.")
            expires = datetime.fromtimestamp(end, timezone.utc).isoformat()
            granting = end > time.time()
            db.execute(
                "INSERT INTO subscription_grants VALUES (?,?,?,?,?) ON CONFLICT(id) DO UPDATE SET "
                "tier=excluded.tier,status=excluded.status,expires=excluded.expires",
                (sub_id, started, tier, status, expires),
            )
        else:
            db.execute("DELETE FROM subscription_grants WHERE id=?", (sub_id,))
        db.execute(
            "INSERT OR REPLACE INTO subscriptions VALUES (?,?,?,?)",
            (sub_id, uid, stamp, int(ended)),
        )
        _reconcile(db, saved, customer, sub_id, ended, granting)
        db.execute("INSERT INTO events VALUES (?)", (event["id"],))
