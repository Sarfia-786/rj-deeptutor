from concurrent.futures import ThreadPoolExecutor
from dataclasses import replace

from fastapi import FastAPI
from fastapi.testclient import TestClient
import pytest

from deeptutor.api.routers import billing, sessions
from deeptutor.multi_user import plans
from deeptutor.multi_user import usage_metering as meter


@pytest.fixture(autouse=True)
def usage_environment(mu_isolated_root, monkeypatch):
    monkeypatch.setattr(meter, "owned_knowledge_base_count", lambda: 0)
    monkeypatch.setitem(
        plans.PLAN_CATALOG, "free", replace(plans.PLAN_CATALOG["free"], daily_turn_limit=2)
    )


def test_utc_rollover_and_refund(as_user, monkeypatch):
    with as_user("student"):
        monkeypatch.setattr(
            meter, "utc_usage_window", lambda: ("2026-12-09", "2026-12-10T00:00:00Z")
        )
        old = meter.reserve_turn()
        meter.reserve_turn()
        with pytest.raises(meter.QuotaExceeded) as blocked:
            meter.reserve_turn()
        assert blocked.value.payload["reset_at"] == "2026-12-10T00:00:00Z"
        monkeypatch.setattr(
            meter, "utc_usage_window", lambda: ("2026-12-10", "2026-12-11T00:00:00Z")
        )
        assert meter.current_usage()["turns"]["used"] == 0
        meter.reserve_turn()
        meter.refund_turn(old)
        assert meter.current_usage()["turns"] == {"used": 1, "limit": 2}


def test_concurrent_admission_is_account_scoped(as_user):
    def submit(_):
        with as_user("alice"):
            try:
                meter.reserve_turn()
            except meter.QuotaExceeded:
                return False
            return True

    with ThreadPoolExecutor(6) as pool:
        assert sum(pool.map(submit, range(15))) == 2
    with as_user("bob"):
        assert meter.current_usage()["turns"]["used"] == 0


def test_kb_and_export_entitlements(as_user, monkeypatch):
    monkeypatch.setattr(meter, "owned_knowledge_base_count", lambda: 2)
    with as_user("learner"):
        with pytest.raises(meter.QuotaExceeded) as blocked, meter.knowledge_base_slot():
            pytest.fail("Free plan admitted a third KB")
        assert blocked.value.status_code == 402
        with pytest.raises(plans.PlanEntitlementError):
            meter.record_pro_export()
        plans.set_user_plan("learner", "pro")
        with meter.knowledge_base_slot():
            meter.record_pro_export()
        assert meter.current_usage()["pro_exports"] == {"used": 1, "limit": None}
    with as_user("admin", role="admin"):
        assert meter.current_usage()["turns"]["limit"] is None


def test_usage_api_and_http_quota_contract(as_user, monkeypatch):
    from deeptutor.api.main import quota_exceeded_handler

    app = FastAPI()
    app.include_router(billing.router, prefix="/api/billing")
    app.include_router(sessions.router, prefix="/api/sessions")
    app.add_exception_handler(meter.QuotaExceeded, quota_exceeded_handler)

    class Turns:
        async def start_turn(self, body):
            meter.reserve_turn()
            return {"id": "session"}, {"id": "turn"}

    monkeypatch.setattr(sessions, "_turn_application_service", Turns)
    client = TestClient(app)
    with as_user("learner"):
        for _ in range(2):
            assert client.post("/api/sessions/turns", json={"content": "hello"}).status_code == 200
        response = client.post("/api/sessions/turns", json={"content": "hello"})
        assert response.status_code == 429
        assert response.json()["code"] == "quota_exceeded"
        assert response.json()["upgrade_url"] == "/settings/billing"
        usage = client.get("/api/billing/usage").json()
        assert usage["reset_at"] == response.json()["reset_at"]
        assert usage["turns"] == {"used": 2, "limit": 2}
