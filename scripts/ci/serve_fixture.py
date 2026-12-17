"""Run the real API on loopback with disposable accounts and a local Stripe transport."""

import json
import os
from pathlib import Path
import secrets
import subprocess
import sys
import time

from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
import httpx
import uvicorn


def seed(home):
    from deeptutor.multi_user import identity, paths, plans, usage_metering
    from deeptutor.multi_user.context import (
        reset_current_user,
        set_current_user,
        user_from_token_payload,
    )
    from deeptutor.services import auth, byok
    from deeptutor.services.notebook.service import get_notebook_manager

    assert auth.AUTH_ENABLED and not auth.POCKETBASE_ENABLED
    assert paths.SYSTEM_ROOT == home / "data/system"
    users = {}
    for name in ("admin", "teacher", "student", "learner", "inviter"):
        user = identity.save_user(name, secrets.token_urlsafe())
        uid = user["id"]
        token = auth.create_token(name, user["role"], uid)
        ctx = set_current_user(user_from_token_payload(auth.decode_token(token)))
        try:
            users[name] = {"uid": uid, "token": token}
            if name == "teacher":
                plans.set_user_plan(uid, "team", seat_limit=2)
                manager = get_notebook_manager()
                key = manager.create_notebook("Plant cells")["id"]
                manager.add_record(
                    [key],
                    "chat",
                    "Osmosis",
                    "private prompt",
                    "Water crosses a membrane.\n\nGITHUB_TOKEN=private-fixture\n\n<span hidden>private note</span>",
                )
                users[name]["book"] = key
            if name == "student":
                users[name]["profile"] = byok.save("openai", "test-model", None, ["fixture-key"])[
                    "profile_id"
                ]
                for _ in range(25):
                    usage_metering.reserve_turn()
        finally:
            reset_current_user(ctx)
    key = Ed25519PrivateKey.generate()
    (paths.SYSTEM_ROOT / "license-public.pem").write_bytes(
        key.public_key().public_bytes(
            serialization.Encoding.PEM, serialization.PublicFormat.SubjectPublicKeyInfo
        )
    )
    private = home / "issuer.pem"
    private.write_bytes(
        key.private_bytes(
            serialization.Encoding.PEM,
            serialization.PrivateFormat.PKCS8,
            serialization.NoEncryption(),
        )
    )
    users["license"] = subprocess.check_output(
        [
            sys.executable,
            "scripts/issue_offline_license.py",
            "--private-key",
            str(private),
            "--tier",
            "team",
            "--user-id",
            users["learner"]["uid"],
            "--seats",
            "6",
            "--lifetime",
        ],
        text=True,
    ).strip()
    private.unlink()
    (home / "accounts.json").write_text(json.dumps(users))
    return users["student"]["uid"]


def stripe_transport(uid):
    def request(method, url, *, data, headers, timeout):
        assert headers["Authorization"] == "Bearer " + os.environ["DEEPTUTOR_STRIPE_SECRET_KEY"]
        assert url.startswith("https://api.stripe.com/v1/")
        path = url.removeprefix("https://api.stripe.com/v1/")
        return_url = os.environ["DEEPTUTOR_STRIPE_APP_URL"] + "/settings/billing"
        if path == "customers":
            assert method == "POST" and headers["Idempotency-Key"]
            assert data["metadata[deeptutor_user_id]"] == uid
            result = {"id": "cust_fixture"}
        elif path == "checkout/sessions?customer=cust_fixture&limit=1":
            assert method == "GET"
            result = {"data": []}
        elif path == "checkout/sessions":
            assert (
                method == "POST" and data["mode"] == "subscription" and headers["Idempotency-Key"]
            )
            assert data["line_items[0][price]"] == "fixture_pro"
            assert data["customer"] == "cust_fixture" and data["client_reference_id"] == uid
            assert data["subscription_data[metadata][deeptutor_user_id]"] == uid
            assert data["success_url"] == data["cancel_url"] == return_url
            result = {"url": "https://checkout.example.invalid/authorize"}
        elif path == "subscriptions/sub_fixture":
            assert method == "GET"
            result = {
                "id": "sub_fixture",
                "customer": "cust_fixture",
                "status": "active",
                "created": int(time.time()),
                "metadata": {"deeptutor_user_id": uid},
                "items": {
                    "data": [
                        {
                            "price": {"id": "fixture_pro"},
                            "current_period_end": int(time.time()) + 86400,
                        }
                    ]
                },
            }
        elif path == "billing_portal/sessions":
            assert method == "POST" and data == {
                "customer": "cust_fixture",
                "return_url": return_url,
            }
            result = {"url": "https://portal.example.invalid/manage"}
        else:
            raise AssertionError("Unexpected outbound request")
        return httpx.Response(200, json=result, request=httpx.Request(method, url))

    return request


if __name__ == "__main__":
    home = Path(os.environ["DEEPTUTOR_HOME"]).resolve()
    if (home / "data").exists() or os.getenv("PYTHONOPTIMIZE"):
        raise SystemExit("Run with assertions enabled and a fresh disposable DEEPTUTOR_HOME")
    os.environ["DEEPTUTOR_STRIPE_SECRET_KEY"] = secrets.token_hex(32)
    httpx.request = stripe_transport(seed(home))
    uvicorn.run("deeptutor.api.main:app", host="127.0.0.1", port=int(os.environ["BACKEND_PORT"]))
