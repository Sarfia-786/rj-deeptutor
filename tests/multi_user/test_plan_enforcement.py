"""Regression tests for plan storage and admission across server workers."""

from concurrent.futures import ProcessPoolExecutor
import multiprocessing
from types import SimpleNamespace

from fastapi import FastAPI
from fastapi.testclient import TestClient
import pytest

from deeptutor.multi_user import paths, plans


def _assign_plan(path, account):
    # Spawned workers must use the same isolated store.
    paths.SYSTEM_ROOT = path.parent
    plans.PLANS_FILE = path
    plans.set_user_plan(account, "team")


def test_concurrent_plan_writes(mu_isolated_root):
    accounts = [f"learner-{i}" for i in range(30)]
    with ProcessPoolExecutor(4, mp_context=multiprocessing.get_context("spawn")) as pool:
        jobs = [pool.submit(_assign_plan, plans.PLANS_FILE, account) for account in accounts]
        for job in jobs:
            job.result(timeout=60)
    assert all(plans.get_user_plan(uid).tier == "team" for uid in accounts)


@pytest.mark.parametrize("data", [b"{", b'{"users": []}', b'{"users": {"alice": 42}}'])
def test_damaged_store_denies_paid_access_and_preserves_records(mu_isolated_root, data):
    plans.PLANS_FILE.parent.mkdir(parents=True, exist_ok=True)
    plans.PLANS_FILE.write_bytes(data)
    assert plans.get_user_plan("alice").effective_tier() == "free"
    with pytest.raises(OSError):
        plans.set_user_plan("bob", "pro")
    assert plans.PLANS_FILE.read_bytes() == data


@pytest.mark.parametrize(
    "values",
    [
        {},
        {"status": "unknown"},
        {"status": "active", "expires_at": "invalid"},
        {"status": "active", "expires_at": False},
        {"status": "active", "expires_at": "0001-01-01T00:00:00+12:00"},
        {"status": "active", "seat_limit": True},
    ],
)
def test_invalid_grants_never_become_paid(values):
    assert (
        plans.UserPlanRecord.from_dict("buyer", {"tier": "team", **values}).effective_tier()
        == "free"
    )


@pytest.mark.parametrize(
    "changes",
    [
        {"status": "canceled"},
        {"status": "past_due"},
        {"expires_at": "2000-01-01T00:00:00Z"},
    ],
)
def test_inactive_subscription_loses_custom_seats(mu_isolated_root, changes):
    plans.set_user_plan("owner", "team", seat_limit=12, **changes)
    for admin, tier in [(False, "free"), (True, "team")]:
        result = plans.resolve_user_entitlements("owner", is_admin=admin)
        assert result["effective_tier"] == tier
        assert result["limits"]["max_team_seats"] == plans.PLAN_CATALOG[tier].max_team_seats


def test_billing_routes_enforce_auth_and_admin_permissions(mu_isolated_root, monkeypatch):
    from deeptutor.api.module_routes import mount_module_routes
    from deeptutor.api.router_loader import RouterLoader
    from deeptutor.api.routers import auth as auth_router
    from deeptutor.services import auth

    monkeypatch.setattr(auth_router, "AUTH_ENABLED", True)
    monkeypatch.setattr(auth, "AUTH_SECRET", "disposable-test-session-secret-32-characters")
    monkeypatch.setattr(auth, "POCKETBASE_ENABLED", False)
    app = FastAPI()
    mount_module_routes(app, RouterLoader(app, lazy=True))
    token = auth.create_token("buyer", user_id="buyer")
    headers = {"Authorization": f"Bearer {token}"}
    with TestClient(app) as client:
        assert client.get("/api/billing/me").status_code == 401
        assert client.get("/api/billing/me", headers=headers).json()["effective_tier"] == "free"
        url = "/api/billing/users/buyer/plan"
        assert client.get(url, headers=headers).status_code == 403
        assert client.put(url, headers=headers, json={"tier": "team"}).status_code == 403


@pytest.mark.parametrize(
    ("command", "denied"),
    [
        (
            {
                "type": "start_turn",
                "content": "Explain gravity",
                "capability": "deep_solve",
                "auto_route": False,
            },
            "deep_solve",
        ),
        (
            {
                "type": "start_turn",
                "content": "Generate quiz questions about water",
                "capability": "chat",
                "auto_route": True,
            },
            "deep_question",
        ),
        ({"type": "regenerate", "session_id": "previous"}, "deep_solve"),
    ],
)
def test_ws_rejects_unpaid_mode_without_disconnect(as_user, tmp_path, monkeypatch, command, denied):
    from deeptutor.api.routers import auth, unified_ws
    from deeptutor.services.session.sqlite_store import SQLiteSessionStore
    from deeptutor.services.session.turn_runtime import TurnRuntimeManager

    async def authenticated(ws):
        return None

    async def regenerate(session_id, **kwargs):
        plans.require_capability_entitlement("deep_solve")

    monkeypatch.setattr(auth, "ws_require_auth", authenticated)
    runtime = TurnRuntimeManager(SQLiteSessionStore(tmp_path / "chat.db"))
    app = FastAPI()
    turns = SimpleNamespace(start_turn=runtime.start_turn, regenerate_last_turn=regenerate)
    app.state.application_container = SimpleNamespace(turns=turns)
    app.include_router(unified_ws.router)
    with as_user("buyer"), TestClient(app).websocket_connect("/ws") as socket:
        socket.send_json({"protocol_version": "2.0", **command})
        frame = socket.receive_json()
        assert frame["type"] == "protocol_error", frame
        assert frame["error_code"] == "plan_upgrade_required", frame
        assert frame["capability"] == denied
        assert frame["required_tier"] == "pro"
        assert frame["retryable"] is False
        socket.send_json({"type": "ping", "protocol_version": "2.0"})
        assert socket.receive_json()["type"] == "pong"
