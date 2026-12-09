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
        yield db


def _customer(user_id):
    with _store() as db:
        row = db.execute("SELECT customer FROM customers WHERE user_id=?", (user_id,)).fetchone()
        return row[0] if row else None


def checkout(user_id, tier):
    saved = plans.get_user_plan(user_id)
    if saved.source == "stripe" and saved.effective_tier() != "free":
        raise ValueError("Manage your existing subscription in the customer portal.")
    price = _prices().get(tier)
    if not price:
        raise BillingUnavailable("Stripe checkout is unavailable for this tier.")
    url = _return_url()
    data = {
        "mode": "subscription",
        "line_items[0][price]": price,
        "line_items[0][quantity]": "1",
        "success_url": url,
        "cancel_url": url,
        "client_reference_id": user_id,
        "subscription_data[metadata][deeptutor_user_id]": user_id,
    }
    customer = _customer(user_id)
    if customer:
        data["customer"] = customer
    key = hashlib.sha256(
        json.dumps([user_id, price, customer, url, int(time.time()) // 300]).encode()
    ).hexdigest()
    return {"url": _stripe("POST", "checkout/sessions", data=data, idempotency_key=key)["url"]}


def portal(user_id):
    customer = _customer(user_id)
    if not customer:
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
        if tiers and active:
            tier, item = next((row for row in tiers if row[0] == "team"), tiers[0])
            end = item.get("current_period_end") or subscription.get("current_period_end")
            if type(end) is not int:
                raise ValueError("Subscription period end is missing.")
            expires = datetime.fromtimestamp(end, timezone.utc).isoformat()
            plans.set_user_plan(
                uid,
                tier,
                status=status,
                source="stripe",
                expires_at=expires,
                metadata={"stripe_subscription": sub_id, "stripe_customer": customer},
            )
        elif saved.source == "stripe" and saved.metadata.get("stripe_subscription") == sub_id:
            plans.set_user_plan(
                uid,
                "free",
                status="canceled" if deleted or status == "canceled" else "past_due",
                source="stripe",
                metadata={"stripe_subscription": sub_id, "stripe_customer": customer},
            )
        db.execute(
            "INSERT OR REPLACE INTO subscriptions VALUES (?,?,?,?)",
            (sub_id, uid, stamp, int(deleted or status == "canceled")),
        )
        db.execute("INSERT INTO events VALUES (?)", (event["id"],))
