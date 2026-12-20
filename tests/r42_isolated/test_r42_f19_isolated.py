"""Isolated production verification test for R42-F19 (zero-friction-importer-interactive-templates)."""

from __future__ import annotations

import importlib
from pathlib import Path

from fastapi import FastAPI
from fastapi.testclient import TestClient

from deeptutor.api.r42_auth_guard import mint_hs256_token


def test_r42_f19_isolated_auth_and_routes(monkeypatch, tmp_path: Path) -> None:
    secret = b"r42-isolated-test-secret-0123456789abcdef"
    monkeypatch.setenv("R42_AUTH_SECRET", secret.decode("utf-8"))
    monkeypatch.setenv("R42_DB_PATH", str(tmp_path / "r42_f19.db"))
    monkeypatch.setenv("DEEPTUTOR_R42_DB_PATH", str(tmp_path / "r42_f19.db"))

    mod = importlib.import_module("deeptutor.api.routers.r42_f19_onboarding_importer")
    app = FastAPI()
    app.include_router(mod.router)
    client = TestClient(app)

    prefix = mod.PRIMARY_PREFIX
    # 1. Fail-closed auth check (missing token -> 401)
    unauth = client.get(prefix)
    assert unauth.status_code == 401

    # 2. Valid HMAC-SHA256 bearer token check
    token = mint_hs256_token(
        actor_id="usr-isolated",
        tenant_id="tenant-iso",
        roles=("member", "admin", "owner"),
        secret=secret,
    )
    headers = {"Authorization": f"Bearer {token}"}
    authed = client.get(prefix, headers=headers)
    assert authed.status_code == 200

    # 3. Healthz route check if exposed
    paths = {getattr(r, "path", "") for r in mod.router.routes}
    if f"{prefix}/healthz" in paths:
        hz = client.get(f"{prefix}/healthz", headers=headers)
        assert hz.status_code == 200
