"""Real signed sessions and R42 contracts at the shared application boundary."""

import secrets
import time

from fastapi import FastAPI, WebSocket, WebSocketDisconnect
from fastapi.testclient import TestClient
import pytest

from core.r42_database import database_path
from core.r42_features import FEATURES
from deeptutor.api.r42_auth_guard import (
    SQLiteApiKeyRepository,
    get_api_key_repository,
    mint_hs256_token,
    set_api_key_repository,
    verify_hs256_token,
)
from deeptutor.api.r42_routes import _bind_socket, mount_r42_routes, selected_features

CATALOG = "/api/v2/r42/catalog"


@pytest.fixture()
def service(tmp_path, monkeypatch):
    monkeypatch.delenv("R42_ENABLED_FEATURES", raising=False)
    monkeypatch.setenv("R42_AUTH_SECRET", secrets.token_hex(24))
    monkeypatch.setenv("R42_EVENT_SIGNING_SECRET", secrets.token_hex(24))
    monkeypatch.setenv("R42_AUTH_DB_PATH", str(tmp_path / "auth.db"))
    set_api_key_repository(None)
    repo = get_api_key_repository()
    app = FastAPI()
    mount_r42_routes(app)
    with TestClient(app) as client:
        yield client, repo
    repo.close()
    set_api_key_repository(None)


def _token(tenant="tenant-1", **kwargs):
    import os

    return mint_hs256_token(
        tenant_id=tenant,
        actor_id="user",
        roles=("member",),
        secret=os.environ["R42_AUTH_SECRET"].encode(),
        **kwargs,
    )


def test_catalog_has_no_uninstalled_routes_or_anonymous_access(service):
    client, repo = service
    assert client.get(CATALOG).status_code == 401
    assert client.get(FEATURES["R42-F01"].path).status_code == 404
    h = {"Authorization": "Bearer " + _token(jti="session")}
    allowed = client.get(CATALOG, headers=h)
    assert allowed.json() == {"features": [], "tenant": "tenant-1"}
    assert allowed.headers["cache-control"] == "no-store"
    assert client.get(CATALOG, headers=h | {"X-API-Key": "unknown"}).status_code == 401
    assert (
        client.get(CATALOG, headers=[("authorization", h["Authorization"])] * 2).status_code == 400
    )
    repo.revoke_token("tenant-1", "session", time.time() + 120)
    assert client.get(CATALOG, headers=h).status_code == 401
    assert (
        client.get(
            CATALOG, headers={"Authorization": "Bearer " + _token(ttl_seconds=-1)}
        ).status_code
        == 401
    )


def test_native_account_session_is_personal_and_cannot_select_another_tenant(service, monkeypatch):
    from deeptutor.services import auth

    client, _ = service
    monkeypatch.setattr(auth, "POCKETBASE_ENABLED", False)
    monkeypatch.setattr(auth, "AUTH_ENABLED", True)
    monkeypatch.setattr(auth, "AUTH_SECRET", secrets.token_hex(32))
    token = auth.create_token("learner", "user", "account-7")
    client.cookies.set("dt_token", token)
    assert client.get(CATALOG).json()["tenant"] == "personal:account-7"
    assert client.get(CATALOG, headers={"x-tenant-id": "school"}).status_code == 403
    other = client.get(CATALOG, headers={"x-actor-roles": "owner", "x-actor-id": "someone"})
    assert other.json()["tenant"] == "personal:account-7"


def test_cookie_write_checks_origin_through_native_proxy(service, monkeypatch):
    from fastapi import Depends

    from deeptutor.api.r42_auth_guard import require_r42_principal
    from deeptutor.api.routers import auth

    client, _ = service
    accepted = []

    @client.app.post("/write")
    def write(identity=Depends(require_r42_principal(("member",)))):
        accepted.append(identity.tenant_id)
        return identity.tenant_id

    proxied = {
        "origin": "https://learn.example:8443",
        "x-deeptutor-frontend-host": "learn.example:8443",
        "sec-fetch-site": "same-origin",
    }
    with TestClient(client.app, client=("127.0.0.1", 4321)) as browser:
        browser.cookies.set("dt_token", _token())
        monkeypatch.setattr(auth, "TRUSTED_FRONTEND_PROXY_IPS", frozenset())
        assert browser.post("/write", headers=proxied).status_code == 403
        monkeypatch.setattr(auth, "TRUSTED_FRONTEND_PROXY_IPS", frozenset({"127.0.0.1"}))
        for malicious in (
            {},
            {"origin": "null"},
            {"origin": "https://testserver"},
            {"origin": "http://["},
            {"origin": "https://learn.example:8443", "x-forwarded-host": "learn.example:8443"},
            proxied | {"origin": "https://cross.example:8443"},
            proxied | {"origin": "https://learn.example"},
            proxied | {"origin": "https://learn.example:8443/path"},
            proxied | {"sec-fetch-site": "cross-site"},
            [*proxied.items(), ("origin", "https://other.example")],
            [*proxied.items(), ("x-deeptutor-frontend-host", "other.example")],
        ):
            assert browser.post("/write", headers=malicious).status_code == 403
        assert not accepted
        assert browser.post("/write", headers=proxied).json() == "tenant-1"
        assert browser.post("/write", headers={"origin": "http://testserver"}).status_code == 200
        assert accepted == ["tenant-1", "tenant-1"]


def test_api_key_reassignment_and_revival_are_refused(service):
    client, repo = service
    key = secrets.token_hex(24)
    kwargs = dict(key_id="k", raw_key=key, tenant_id="school", actor_id="user", roles=("member",))
    repo.register_key(**kwargs)
    with pytest.raises(ValueError):
        repo.register_key(**(kwargs | {"tenant_id": "foreign"}))
    assert client.get(CATALOG, headers={"X-API-Key": key}).json()["tenant"] == "school"
    assert repo.revoke_key("k", "school")
    with pytest.raises(ValueError):
        repo.register_key(**kwargs)
    assert repo.lookup_by_raw_key(key) is None
    for patch in ({"raw_key": "short"}, {"roles": ("unknown",)}, {"expires_at": float("nan")}):
        with pytest.raises(ValueError):
            repo.register_key(**(kwargs | patch))


def test_socket_identity_is_bound_for_every_message(service):
    client, repo = service

    async def echo(websocket, resource_id):
        await websocket.accept()
        try:
            while True:
                await websocket.send_json(await websocket.receive_json())
        except WebSocketDisconnect:
            return

    client.app.add_api_websocket_route("/ws/{resource_id}", _bind_socket(echo))
    headers = {"Authorization": "Bearer " + _token(jti="ws")}
    for auth in ({}, headers | {"Origin": "https://foreign.example"}):
        with pytest.raises(WebSocketDisconnect), client.websocket_connect("/ws/one", headers=auth):
            pytest.fail("Unauthenticated or cross-site socket admitted")
    with client.websocket_connect("/ws/one", headers=headers) as socket:
        socket.send_json({"n": 1})
        assert socket.receive_json() == {"n": 1, "tenant_id": "tenant-1", "actor_id": "user"}
        socket.send_json({"tenant_id": "different"})
        with pytest.raises(WebSocketDisconnect) as denied:
            socket.receive_json()
        assert denied.value.code == 1008
    with client.websocket_connect("/ws/one", headers=headers) as socket:
        repo.revoke_token("tenant-1", "ws", time.time() + 100)
        socket.send_json({"n": 2})
        with pytest.raises(WebSocketDisconnect):
            socket.receive_json()


def test_production_rejects_missing_dependencies_and_volatile_paths(monkeypatch, tmp_path):
    monkeypatch.setenv("DEEPTUTOR_ENV", "production")
    for key in ("R42_PROD_DB_PATH", "R42_AUTH_DB_PATH"):
        for path in ("", ":memory:", "file:temp", "relative.db"):
            monkeypatch.setenv(key, path)
            with pytest.raises(RuntimeError):
                database_path(key)
        assert database_path(key, str(tmp_path / key)) == str(tmp_path / key)
    with pytest.raises(RuntimeError):
        SQLiteApiKeyRepository()
    for invalid in ("R42-F81", "R42-F01,R42-F01", "all"):
        monkeypatch.setenv("R42_ENABLED_FEATURES", invalid)
        with pytest.raises(RuntimeError):
            selected_features()
    monkeypatch.setenv("R42_ENABLED_FEATURES", "r42-f02, R42-F01")
    assert selected_features() == ["R42-F01", "R42-F02"]
    monkeypatch.delenv("R42_AUTH_SECRET", raising=False)
    from fastapi import HTTPException

    with pytest.raises(HTTPException) as err:
        mount_r42_routes(FastAPI())
    assert err.value.status_code == 503


def test_invalid_signed_claim_shapes_fail_closed():
    import jwt

    secret = secrets.token_bytes(40)
    good = dict(sub="user", tenant_id="tenant", roles=["member"], exp=time.time() + 100, jti="u")
    for patch in (
        {"exp": "nan"},
        {"exp": float("nan")},
        {"nbf": time.time() + 10},
        {"sub": 7},
        {"roles": [{"name": "member"}]},
        {"jti": ""},
    ):
        signed = jwt.encode(good | patch, secret, algorithm="HS256")
        assert verify_hs256_token(signed, secret) is None


def test_authenticated_feature_mount_and_namespace_checks(service, monkeypatch):
    import sys
    from types import ModuleType

    from fastapi import APIRouter, Depends

    from core.r42_prod_runtime import SQLiteR42FeatureRepository
    from deeptutor.api.r42_auth_guard import require_r42_principal

    spec = FEATURES["R42-F01"]
    repo = SQLiteR42FeatureRepository(
        feature_id="R42-F01",
        state_table=spec.state,
        ledger_table=spec.ledger,
        event_type="catalog",
        source_uri=spec.path,
        db_path=":memory:",
    )
    module = ModuleType("deeptutor.api.routers." + spec.module)
    module.router = APIRouter()
    module.PRIMARY_PREFIX = spec.path
    module.ALIAS_PREFIX = "/api/v2/r42/f01/graph-core"

    @module.router.get(spec.path)
    def records(identity=Depends(require_r42_principal())):
        return repo.list_active(tenant_id=identity.tenant_id)

    @module.router.post(spec.path + "/{resource_id}/read-version")
    def version(resource_id: str, identity=Depends(require_r42_principal())):
        return repo.get(tenant_id=identity.tenant_id, resource_id=resource_id).version

    module.router.add_api_route(
        spec.path + "/{resource_id}/billing-webhook", version, methods=["POST"]
    )
    monkeypatch.setitem(sys.modules, module.__name__, module)
    monkeypatch.setenv("R42_ENABLED_FEATURES", "R42-F01")
    live = FastAPI()
    mount_r42_routes(live)
    client = TestClient(live)
    assert client.get(spec.path).status_code == 401
    h = {"Authorization": "Bearer " + _token()}
    assert client.get(CATALOG, headers=h).json()["features"] == [
        {"id": "R42-F01", "batch": 1, "path": spec.path, "actions": ["read-version"]}
    ]
    record, _ = repo.create(
        tenant_id="tenant-1", actor_id="user", idempotency_key="catalog", payload={"name": "Angles"}
    )
    assert client.get(spec.path, headers=h).json()[0]["resource_id"] == record.resource_id
    assert (
        client.get(spec.path, headers={"Authorization": "Bearer " + _token("other")}).json() == []
    )
    action = f"{spec.path}/{record.resource_id}/read-version"
    assert client.post(action).status_code == 401
    assert client.post(action, headers=h).json() == 1
    module.ALIAS_PREFIX = "/wrong"
    with pytest.raises(RuntimeError, match="contract"):
        mount_r42_routes(FastAPI())
    module.ALIAS_PREFIX = "/api/v2/r42/f01/graph-core"
    module.router.add_api_route("/outside", records, methods=["GET"])
    with pytest.raises(RuntimeError, match="outside"):
        mount_r42_routes(FastAPI())
    repo.close()
