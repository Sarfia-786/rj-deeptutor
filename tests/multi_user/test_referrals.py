from concurrent.futures import ThreadPoolExecutor
from dataclasses import replace
import sqlite3

from fastapi import FastAPI
from fastapi.testclient import TestClient
import pytest

from deeptutor.api.module_routes import mount_module_routes
from deeptutor.api.router_loader import RouterLoader
from deeptutor.api.routers import auth as auth_router
from deeptutor.core.errors import AccessError
from deeptutor.multi_user import plans, referrals
from deeptutor.multi_user import usage_metering as meter
from deeptutor.services import auth


@pytest.fixture(autouse=True)
def ledger(mu_isolated_root, monkeypatch):
    monkeypatch.setattr(meter, "owned_knowledge_base_count", lambda: 0)
    monkeypatch.setitem(
        plans.PLAN_CATALOG, "free", replace(plans.PLAN_CATALOG["free"], daily_turn_limit=1)
    )


def test_rewards_admission_refund_rollover_and_replay(as_user, monkeypatch):
    today = ("2026-05-10", "2026-05-11T00:00:00Z")
    monkeypatch.setattr(meter, "utc_usage_window", lambda: today)
    with as_user("owner"):
        code = referrals.summary()["code"]
        meter.reserve_turn()
    with as_user("learner"):
        assert referrals.summary()["can_redeem"]
        receipt = referrals.redeem("  " + code.lower() + "  ")
        assert receipt == {"reward_turns": 5, "reset_at": today[1]}
        assert referrals.summary()["redemption"] == receipt
        assert not referrals.summary()["can_redeem"]
        assert meter.current_usage()["turns"] == {"used": 0, "limit": 6}
        for _ in range(6):
            last = meter.reserve_turn()
        with pytest.raises(meter.QuotaExceeded) as exc:
            meter.reserve_turn()
        assert exc.value.payload["limit"] == 6
        meter.refund_turn(last)
        meter.reserve_turn()
    with as_user("owner", username="renamed"):
        assert referrals.summary()["code"] == code
        assert referrals.summary()["successful_referrals"] == 1
        assert meter.current_usage()["turns"] == {"used": 1, "limit": 6}
        meter.reserve_turn()
    tomorrow = ("2026-05-11", "2026-05-12T00:00:00Z")
    monkeypatch.setattr(meter, "utc_usage_window", lambda: tomorrow)
    for user in ("owner", "learner"):
        with as_user(user):
            assert meter.current_usage()["turns"] == {"used": 0, "limit": 1}
            assert referrals.summary()["bonus_turns_today"] == 0
    with as_user("learner"):
        assert referrals.redeem(code) == receipt
        assert meter.current_usage()["turns"]["limit"] == 1


def test_conflicts_self_referral_and_existing_learners(as_user):
    with as_user("alice"):
        alice = referrals.summary()["code"]
        with pytest.raises(AccessError) as exc:
            referrals.redeem(alice)
        assert exc.value.status_code == 400
    with as_user("bob"):
        bob = referrals.summary()["code"]
        assert alice != bob
        with pytest.raises(AccessError) as exc:
            referrals.redeem("UNKNOWN")
        assert exc.value.status_code == 404
        referrals.redeem(alice)
    with as_user("third"):
        third = referrals.summary()["code"]
    with as_user("bob"):
        with pytest.raises(AccessError) as exc:
            referrals.redeem(third)
        assert exc.value.status_code == 409
        assert referrals.summary()["bonus_turns_today"] == 5
    with as_user("alice"):
        with pytest.raises(AccessError) as exc:
            referrals.redeem(bob)
        assert exc.value.status_code == 409
    with as_user("regular"):
        meter.reserve_turn()
        assert not referrals.summary()["can_redeem"]
        with pytest.raises(AccessError) as exc:
            referrals.redeem(third)
        assert exc.value.status_code == 409
    with as_user("third"):
        assert referrals.summary()["bonus_turns_today"] == 0


def test_concurrent_retries_and_competing_codes(as_user):
    with as_user("a"):
        a = referrals.summary()["code"]
    with as_user("b"):
        b = referrals.summary()["code"]

    def redeem(code):
        with as_user("new"):
            try:
                return code, referrals.redeem(code)
            except AccessError as exc:
                assert exc.status_code == 409
                return code, None

    with ThreadPoolExecutor(8) as pool:
        attempts = list(pool.map(redeem, [a, b] * 8))
    winners = [(code, r) for code, r in attempts if r is not None]
    assert len(winners) == 8 and all(w == winners[0] for w in winners)
    for account, code in (("a", a), ("b", b)):
        with as_user(account):
            assert referrals.summary()["successful_referrals"] == int(code == winners[0][0])
            assert referrals.summary()["bonus_turns_today"] == (5 if code == winners[0][0] else 0)
    with as_user("new"):
        assert meter.current_usage()["turns"]["limit"] == 6


def test_failed_second_credit_rolls_back_and_retry_succeeds(as_user):
    with as_user("sponsor"):
        code = referrals.summary()["code"]
    with meter.usage_ledger() as db:
        db.execute("""CREATE TRIGGER simulate_failure BEFORE INSERT ON usage
                   WHEN NEW.user_id='learner' BEGIN SELECT RAISE(ABORT,'test interruption'); END""")
    with as_user("learner"):
        with pytest.raises(sqlite3.IntegrityError):
            referrals.redeem(code)
        assert referrals.summary()["can_redeem"]
    with as_user("sponsor"):
        assert referrals.summary()["bonus_turns_today"] == 0
        assert referrals.summary()["successful_referrals"] == 0
    with meter.usage_ledger() as db:
        db.execute("DROP TRIGGER simulate_failure")
    with as_user("learner"):
        assert referrals.redeem(code)["reward_turns"] == 5


def test_authenticated_api_and_paid_plan_preservation(monkeypatch):
    from deeptutor.api.main import access_error_handler

    monkeypatch.setattr(auth_router, "AUTH_ENABLED", True)
    monkeypatch.setattr(auth, "AUTH_SECRET", "test-only-key-for-referral-requests")
    monkeypatch.setattr(auth, "POCKETBASE_ENABLED", False)
    app = FastAPI()
    app.add_exception_handler(AccessError, access_error_handler)
    mount_module_routes(app, RouterLoader(app, lazy=True))
    api = TestClient(app)
    root = "/api/billing/referral"

    def headers(uid):
        return {"Authorization": "Bearer " + auth.create_token(uid, user_id=uid)}

    assert api.get(root).status_code == 401
    assert api.post(root + "/redeem", json={"code": "X"}).status_code == 401
    plans.set_user_plan("paid", "team", source="license_key", seat_limit=4)
    before = plans.get_user_plan("paid").to_dict()
    code = api.get(root, headers=headers("paid")).json()["code"]
    response = api.post(root + "/redeem", json={"code": code}, headers=headers("student"))
    assert response.status_code == 200
    assert (
        api.get("/api/billing/usage", headers=headers("paid")).json()["turns"]["limit"]
        == plans.PLAN_CATALOG["team"].daily_turn_limit + 5
    )
    assert plans.get_user_plan("paid").to_dict() == before
    monkeypatch.setattr(auth_router, "AUTH_ENABLED", False)
    assert api.get(root).status_code == 401
    assert api.post(root + "/redeem", json={"code": code}).status_code == 401


@pytest.mark.parametrize("location", ["account", "workspace", "archived"])
@pytest.mark.asyncio
async def test_pre_metering_history_is_not_a_new_learner(as_user, location):
    from deeptutor.services.session import get_sqlite_session_store
    from deeptutor.services.workspace import ContentWorkspaceService
    from deeptutor.services.workspace.context import workspace_context

    with as_user("sponsor"):
        code = referrals.summary()["code"]
    with as_user("existing"):
        workspaces = ContentWorkspaceService()
        key = (
            None
            if location == "account"
            else workspaces.create_workspace("Lessons")["workspace_id"]
        )
        with workspace_context(key):
            history = get_sqlite_session_store()
            lesson = await history.create_session("Biology")
            assert referrals.summary()["can_redeem"]
            await history.add_message(lesson["id"], "user", "What is a cell?", capability="chat")
        if location == "archived":
            workspaces.update_workspace(key, archived=True)
        assert not referrals.summary()["can_redeem"]
        with pytest.raises(AccessError) as blocked:
            referrals.redeem(code)
        assert blocked.value.status_code == 409
        assert referrals.summary()["bonus_turns_today"] == 0
    with as_user("sponsor"):
        assert referrals.summary()["successful_referrals"] == 0
        assert referrals.summary()["bonus_turns_today"] == 0
    with as_user("new"):
        assert referrals.redeem(code)["reward_turns"] == 5


def test_unreadable_history_does_not_grant_a_reward(as_user):
    from deeptutor.multi_user import paths

    with as_user("sponsor"):
        code = referrals.summary()["code"]
    with as_user("existing"):
        path = paths.get_account_path_service().get_chat_history_db()
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(b"damaged history")
        assert not referrals.summary()["can_redeem"]
        with pytest.raises(AccessError) as blocked:
            referrals.redeem(code)
        assert blocked.value.status_code == 409
        assert path.read_bytes() == b"damaged history"
