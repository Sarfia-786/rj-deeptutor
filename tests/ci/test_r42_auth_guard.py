"""Positive and negative regression tests for centralized fail-closed R42 auth guard."""

from __future__ import annotations

import secrets
import time

from fastapi import Depends, FastAPI
from fastapi.testclient import TestClient
import pytest

from deeptutor.api.r42_auth_guard import (
    SQLiteApiKeyRepository,
    VerifiedPrincipal,
    enforce_tenant_match,
    mint_hs256_token,
    require_r42_principal,
    set_api_key_repository,
    verify_hs256_token,
)

TEST_SECRET = secrets.token_bytes(24).hex().encode()
REVOKED_KEY = secrets.token_urlsafe(32)


def _build_test_app() -> FastAPI:
    app = FastAPI()

    @app.get("/api/v2/test/viewer")
    async def viewer_ep(
        principal: VerifiedPrincipal = Depends(require_r42_principal(("viewer",))),
    ) -> dict[str, object]:
        return {
            "actor_id": principal.actor_id,
            "tenant_id": principal.tenant_id,
            "roles": list(principal.roles),
            "auth_method": principal.auth_method,
        }

    @app.post("/api/v2/test/admin/{target_tenant}")
    async def admin_ep(
        target_tenant: str,
        principal: VerifiedPrincipal = Depends(require_r42_principal(("admin",))),
    ) -> dict[str, str]:
        enforce_tenant_match(principal, target_tenant)
        return {"status": "ok", "tenant_id": target_tenant}

    return app


@pytest.fixture()
def auth_client(monkeypatch: pytest.MonkeyPatch, tmp_path):
    monkeypatch.setenv("R42_AUTH_SECRET", TEST_SECRET.decode("utf-8"))
    repo = SQLiteApiKeyRepository(str(tmp_path / "auth_keys.db"))
    repo.register_key(
        key_id="key-admin-1",
        raw_key="dt_live_admin_secret_key_0001",
        tenant_id="tenant-alpha",
        actor_id="actor-admin",
        roles=("admin",),
    )
    repo.register_key(
        key_id="key-viewer-1",
        raw_key="dt_live_viewer_secret_key_0002",
        tenant_id="tenant-alpha",
        actor_id="actor-viewer",
        roles=("viewer",),
    )
    repo.register_key(
        key_id="key-empty-roles",
        raw_key="dt_live_empty_roles_key_0003",
        tenant_id="tenant-alpha",
        actor_id="actor-norole",
        roles=(),
    )
    repo.register_key(
        key_id="key-expired",
        raw_key="dt_live_expired_secret_key_0004",
        tenant_id="tenant-alpha",
        actor_id="actor-old",
        roles=("admin",),
        expires_at=time.time() - 10,
    )
    repo.register_key(
        key_id="key-revoked",
        raw_key=REVOKED_KEY,
        tenant_id="tenant-alpha",
        actor_id="actor-rev",
        roles=("admin",),
    )
    repo.revoke_key("key-revoked", "tenant-alpha")
    set_api_key_repository(repo)
    client = TestClient(_build_test_app())
    yield client, repo
    repo.close()
    set_api_key_repository(None)


def test_missing_and_spoofed_headers_return_401_no_store(auth_client) -> None:
    client, _ = auth_client
    r1 = client.get("/api/v2/test/viewer")
    assert r1.status_code == 401
    assert r1.json()["detail"]["code"] == "UNAUTHENTICATED"
    assert r1.headers.get("cache-control") == "no-store"

    # Spoofed raw headers alone MUST NEVER authenticate
    r2 = client.get(
        "/api/v2/test/viewer",
        headers={
            "x-tenant-id": "tenant-alpha",
            "x-actor-id": "actor-admin",
            "x-actor-roles": "owner,admin",
            "x-actor-permissions": "*",
        },
    )
    assert r2.status_code == 401
    assert r2.json()["detail"]["code"] == "UNAUTHENTICATED"


def test_valid_sqlite_api_key_and_revoked_or_expired_rejection(auth_client) -> None:
    client, _ = auth_client
    ok = client.get(
        "/api/v2/test/viewer",
        headers={"X-API-Key": "dt_live_viewer_secret_key_0002", "x-tenant-id": "tenant-alpha"},
    )
    assert ok.status_code == 200
    assert ok.json()["auth_method"] == "api_key"
    assert ok.headers.get("cache-control") == "no-store"

    expired = client.get(
        "/api/v2/test/viewer", headers={"X-API-Key": "dt_live_expired_secret_key_0004"}
    )
    assert expired.status_code == 401

    revoked = client.get("/api/v2/test/viewer", headers={"X-API-Key": REVOKED_KEY})
    assert revoked.status_code == 401


def test_bearer_jwt_and_session_cookie_and_tamper_rejection(auth_client) -> None:
    client, _ = auth_client
    token = mint_hs256_token(
        actor_id="u-1",
        tenant_id="tenant-alpha",
        roles=("admin",),
        secret=TEST_SECRET,
    )
    r_bearer = client.get("/api/v2/test/viewer", headers={"Authorization": f"Bearer {token}"})
    assert r_bearer.status_code == 200
    assert r_bearer.json()["auth_method"] == "bearer_jwt"

    client.cookies.set("dt_token", token)
    r_cookie = client.get("/api/v2/test/viewer")
    assert r_cookie.status_code == 200
    assert r_cookie.json()["auth_method"] == "session_cookie"

    tampered = token[:-4] + "AAAA"
    assert verify_hs256_token(tampered, TEST_SECRET) is None
    r_tampered = client.get("/api/v2/test/viewer", headers={"Authorization": f"Bearer {tampered}"})
    assert r_tampered.status_code == 401


def test_tenant_header_mismatch_and_cross_tenant_and_rbac_return_403(auth_client) -> None:
    client, _ = auth_client
    # Mismatched x-tenant-id header -> 403 TENANT_HEADER_MISMATCH
    r_mismatch = client.get(
        "/api/v2/test/viewer",
        headers={"X-API-Key": "dt_live_admin_secret_key_0001", "x-tenant-id": "tenant-beta"},
    )
    assert r_mismatch.status_code == 403
    assert r_mismatch.json()["detail"]["code"] == "TENANT_HEADER_MISMATCH"

    # Cross-tenant target -> 403 TENANT_MISMATCH
    r_cross = client.post(
        "/api/v2/test/admin/tenant-beta",
        headers={"X-API-Key": "dt_live_admin_secret_key_0001"},
    )
    assert r_cross.status_code == 403
    assert r_cross.json()["detail"]["code"] == "TENANT_MISMATCH"

    # Empty roles -> 403 FORBIDDEN_ROLE
    r_norole = client.get(
        "/api/v2/test/viewer",
        headers={"X-API-Key": "dt_live_empty_roles_key_0003"},
    )
    assert r_norole.status_code == 403
    assert r_norole.json()["detail"]["code"] == "FORBIDDEN_ROLE"

    # Insufficient role (viewer calling admin endpoint) -> 403 FORBIDDEN_ROLE
    r_low = client.post(
        "/api/v2/test/admin/tenant-alpha",
        headers={"X-API-Key": "dt_live_viewer_secret_key_0002"},
    )
    assert r_low.status_code == 403
    assert r_low.json()["detail"]["code"] == "FORBIDDEN_ROLE"

    # Same-tenant admin -> 200
    r_ok = client.post(
        "/api/v2/test/admin/tenant-alpha",
        headers={"X-API-Key": "dt_live_admin_secret_key_0001"},
    )
    assert r_ok.status_code == 200
