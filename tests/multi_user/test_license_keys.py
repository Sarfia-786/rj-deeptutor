"""Exercise license issuance, verification, and persisted entitlements over HTTP."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
from pathlib import Path
import subprocess
import sys

from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from fastapi import FastAPI
from fastapi.testclient import TestClient
import jwt
import pytest

from deeptutor.api.routers.billing import router
from deeptutor.multi_user import paths, plans
from deeptutor.services.billing.license_keys import AUDIENCE, ISSUER

ACTIVATE = "/api/billing/license/activate"


@pytest.fixture
def client(mu_isolated_root, monkeypatch):
    monkeypatch.delenv("DEEPTUTOR_LICENSE_PUBLIC_KEY_FILE", raising=False)
    monkeypatch.delenv("DEEPTUTOR_LICENSE_HMAC_KEY_FILE", raising=False)
    app = FastAPI()
    app.include_router(router, prefix="/api/billing")
    return TestClient(app)


@pytest.fixture
def signing_key(client):
    key = Ed25519PrivateKey.generate()
    paths.SYSTEM_ROOT.mkdir(exist_ok=True)
    (paths.SYSTEM_ROOT / "license-public.pem").write_bytes(
        key.public_key().public_bytes(
            serialization.Encoding.PEM, serialization.PublicFormat.SubjectPublicKeyInfo
        )
    )
    return key


def claims():
    return {
        "iss": ISSUER,
        "aud": AUDIENCE,
        "sub": "u_buyer",
        "tier": "pro",
        "seat_limit": 1,
        "term": "annual",
        "exp": int((datetime.now(timezone.utc) + timedelta(days=365)).timestamp()),
    }


@pytest.mark.parametrize("lifetime", [False, True])
def test_issued_license_activates_and_persists(client, signing_key, as_user, tmp_path, lifetime):
    pem = tmp_path / "issuer.pem"
    pem.write_bytes(
        signing_key.private_bytes(
            serialization.Encoding.PEM,
            serialization.PrivateFormat.PKCS8,
            serialization.NoEncryption(),
        )
    )
    expiry = (datetime.now(timezone.utc) + timedelta(days=365)).replace(microsecond=0).isoformat()
    tier, seats = ("team", 12) if lifetime else ("pro", 1)
    issuer = Path(__file__).resolve().parents[2] / "scripts" / "issue_offline_license.py"
    args = ["--lifetime"] if lifetime else ["--expires-at", expiry]
    token = subprocess.check_output(
        [
            sys.executable,
            str(issuer),
            "--private-key",
            str(pem),
            "--user-id",
            "u_buyer",
            "--tier",
            tier,
            "--seats",
            str(seats),
            *args,
        ],
        text=True,
    ).strip()
    with as_user("u_buyer"):
        for _ in range(2):
            response = client.post(ACTIVATE, json={"license_key": token})
            assert response.status_code == 200, response.text
            plan = response.json()["plan"]
            assert (plan["user_id"], plan["tier"], plan["source"]) == (
                "u_buyer",
                tier,
                "license_key",
            )
            assert plan["seat_limit"] == seats
            assert plan["expires_at"] == (None if lifetime else expiry)
        me = client.get("/api/billing/me").json()
        assert me["effective_tier"] == tier
        assert me["limits"]["max_team_seats"] == seats
    assert plans.get_user_plan("u_buyer").to_dict() == plan
    assert token not in plans.PLANS_FILE.read_text()
    assert plans.get_user_plan("u_other").tier == "free"


@pytest.mark.parametrize(
    "overrides",
    [
        {"exp": 1},
        {"exp": None},
        {"exp": "invalid"},
        {"exp": 10**50},
        {"tier": "admin"},
        {"seat_limit": True},
        {"seat_limit": 0},
        {"seat_limit": 1.5},
        {"term": "forever"},
        {"term": "lifetime"},
        {"sub": "u_other"},
        {"iss": "another-issuer"},
        {"aud": "login"},
    ],
)
def test_invalid_claims_leave_plan_untouched(client, signing_key, as_user, overrides):
    original = plans.set_user_plan("u_buyer", "team", source="admin", seat_limit=11)
    token = jwt.encode(claims() | overrides, signing_key, algorithm="EdDSA")
    with as_user("u_buyer"):
        result = client.post(ACTIVATE, json={"license_key": token})
        assert result.status_code == 400, result.text
        assert token not in result.text
    assert plans.get_user_plan("u_buyer") == original


def test_annual_license_requires_expiry(client, signing_key, as_user):
    payload = claims()
    del payload["exp"]
    token = jwt.encode(payload, signing_key, algorithm="EdDSA")
    with as_user("u_buyer"):
        assert client.post(ACTIVATE, json={"license_key": token}).status_code == 400


def test_modified_payload_untrusted_signature_and_malformed_key(client, signing_key, as_user):
    token = jwt.encode(claims(), signing_key, algorithm="EdDSA")
    other = jwt.encode(
        claims() | {"seat_limit": 8}, Ed25519PrivateKey.generate(), algorithm="EdDSA"
    )
    changed_payload = other.rsplit(".", 1)[0] + "." + token.rsplit(".", 1)[1]
    with as_user("u_buyer"):
        for invalid in (changed_payload, other, "malformed", ""):
            assert client.post(ACTIVATE, json={"license_key": invalid}).status_code == 400
    assert not plans.PLANS_FILE.exists()


def test_hmac_requires_dedicated_operator_configuration(
    client, signing_key, as_user, tmp_path, monkeypatch
):
    secret = tmp_path / "secret"
    secret.write_bytes(b"x" * 32)
    token = jwt.encode(claims(), secret.read_bytes(), algorithm="HS256")
    ed_token = jwt.encode(claims(), signing_key, algorithm="EdDSA")
    with as_user("u_buyer"):
        assert client.post(ACTIVATE, json={"license_key": token}).status_code == 400
        monkeypatch.setenv("DEEPTUTOR_LICENSE_HMAC_KEY_FILE", str(secret))
        assert client.post(ACTIVATE, json={"license_key": ed_token}).status_code == 400
        assert client.post(ACTIVATE, json={"license_key": token}).status_code == 200


def test_unconfigured_verifier_preserves_existing_plan(client, as_user):
    record = plans.set_user_plan("u_buyer", "team", source="admin")
    with as_user("u_buyer"):
        assert client.post(ACTIVATE, json={"license_key": "unconfigured"}).status_code == 503
    assert plans.get_user_plan("u_buyer") == record


def test_production_route_requires_account_session(signing_key, monkeypatch):
    from deeptutor.api.module_routes import mount_module_routes
    from deeptutor.api.router_loader import RouterLoader
    from deeptutor.api.routers import auth as auth_router
    from deeptutor.services import auth

    app = FastAPI()
    mount_module_routes(app, RouterLoader(app, lazy=True))
    monkeypatch.setattr(auth_router, "AUTH_ENABLED", True)
    monkeypatch.setattr(auth, "AUTH_SECRET", "test-session-key-different-from-license-key")
    monkeypatch.setattr(auth, "POCKETBASE_ENABLED", False)
    session = auth.create_token("buyer", user_id="u_buyer")
    body = {"license_key": jwt.encode(claims(), signing_key, algorithm="EdDSA")}
    client = TestClient(app)
    assert client.post(ACTIVATE, json=body).status_code == 401
    result = client.post(ACTIVATE, json=body, headers={"Authorization": f"Bearer {session}"})
    assert result.status_code == 200, result.text
    assert result.json()["plan"]["user_id"] == "u_buyer"


def test_activation_preserves_damaged_store(client, signing_key, as_user):
    plans.PLANS_FILE.write_bytes(b"incomplete JSON")
    body = {"license_key": jwt.encode(claims(), signing_key, algorithm="EdDSA")}
    with as_user("u_buyer"), pytest.raises(OSError, match="existing plan store"):
        client.post(ACTIVATE, json=body)
    assert plans.PLANS_FILE.read_bytes() == b"incomplete JSON"


def _write_licensed_plan(user_id):
    plans.set_user_plan(user_id, "team", source="license_key", seat_limit=3)


def test_independent_workers_preserve_all_licensed_accounts(mu_isolated_root, monkeypatch):
    from concurrent.futures import ProcessPoolExecutor
    import multiprocessing

    monkeypatch.setenv("DEEPTUTOR_HOME", str(mu_isolated_root))
    users = [f"u_license_{i}" for i in range(32)]
    with ProcessPoolExecutor(4, mp_context=multiprocessing.get_context("spawn")) as workers:
        list(workers.map(_write_licensed_plan, users))
    assert all(plans.get_user_plan(uid).source == "license_key" for uid in users)


@pytest.mark.parametrize("mode", ["unreadable", "wrong-format", "short-hmac", "ambiguous"])
def test_bad_operator_configuration_returns_503(
    client, signing_key, as_user, tmp_path, monkeypatch, mode
):
    path = tmp_path / "key"
    if mode != "unreadable":
        path.write_bytes(b"not a usable verifier")
    if mode in {"short-hmac", "ambiguous"}:
        monkeypatch.setenv("DEEPTUTOR_LICENSE_HMAC_KEY_FILE", str(path))
    if mode != "short-hmac":
        monkeypatch.setenv("DEEPTUTOR_LICENSE_PUBLIC_KEY_FILE", str(path))
    with as_user("u_buyer"):
        result = client.post(
            ACTIVATE, json={"license_key": jwt.encode(claims(), signing_key, algorithm="EdDSA")}
        )
    assert result.status_code == 503
    assert not plans.PLANS_FILE.exists()


def test_annual_team_license_releases_seats_at_expiry(client, signing_key, as_user):
    grant = claims() | {"tier": "team", "seat_limit": 12}
    body = {"license_key": jwt.encode(grant, signing_key, algorithm="EdDSA")}
    with as_user("u_buyer"):
        assert client.post(ACTIVATE, json=body).status_code == 200
        assert client.get("/api/billing/me").json()["limits"]["max_team_seats"] == 12
        expires = datetime.fromtimestamp(grant["exp"], timezone.utc)
        after = plans.resolve_current_user_entitlements(now=expires)
        assert after["effective_tier"] == "free"
        assert after["limits"] == plans.resolve_user_entitlements("new_account")["limits"]
        assert not after["features"]["team_workspaces"]
