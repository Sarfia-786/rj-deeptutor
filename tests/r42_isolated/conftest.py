"""Exercise actual mounted HTTP routes, signed identities and both database profiles."""

from importlib import import_module
import secrets
from types import SimpleNamespace

from fastapi import FastAPI
from fastapi.testclient import TestClient
import pytest

from core.r42_features import FEATURES
from deeptutor.api.r42_auth_guard import mint_hs256_token, set_api_key_repository
from deeptutor.api.r42_routes import mount_r42_routes


@pytest.fixture
def api(request, tmp_path, monkeypatch):
    key = "R42-" + request.module.FEATURE
    secret = secrets.token_hex(32)
    monkeypatch.setenv("R42_ENABLED_FEATURES", key)
    monkeypatch.setenv("R42_AUTH_SECRET", secret)
    monkeypatch.setenv("R42_EVENT_SIGNING_SECRET", secrets.token_hex(32))
    monkeypatch.setenv("R42_AUTH_DB_PATH", str(tmp_path / "auth.sqlite"))
    monkeypatch.setenv("R42_PROD_DB_PATH", str(tmp_path / "records.sqlite"))
    set_api_key_repository(None)
    tenant = secrets.token_hex(10)
    app = FastAPI()
    mount_r42_routes(app)
    path = FEATURES[key].path
    alias = import_module("deeptutor.api.routers." + FEATURES[key].module).ALIAS_PREFIX
    with TestClient(app) as client:

        def send(
            method="GET",
            suffix="",
            data=None,
            actor="alice",
            role="member",
            school=tenant,
            idem=None,
            status=200,
            prefix=path,
        ):
            token = mint_hs256_token(
                actor_id=actor, tenant_id=school, roles=(role,), secret=secret.encode()
            )
            r = client.request(
                method,
                prefix + suffix,
                json=data,
                headers={
                    "Authorization": "Bearer " + token,
                    "Idempotency-Key": idem if idem is not None else secrets.token_hex(16),
                },
            )
            assert r.status_code in (status if isinstance(status, tuple) else (status,)), (
                r.status_code,
                r.text[:512],
            )
            return r.json() if not suffix.endswith("/stream") else r.text

        def create(data, **kw):
            return "/" + send("POST", "", data, status=201, **kw)["resource_id"]

        def act(record, name, **data):
            return send("POST", record + "/" + name, data)

        yield SimpleNamespace(
            send=send, create=create, act=act, client=client, path=path, tenant=tenant, alias=alias
        )
    set_api_key_repository(None)
