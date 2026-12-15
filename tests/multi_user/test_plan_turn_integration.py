"""Plan, BYOK, quota and submission replay on the actual HTTP admission path."""

from fastapi import FastAPI
from fastapi.testclient import TestClient

from deeptutor.api.routers import sessions
from deeptutor.multi_user import plans, usage_metering
from deeptutor.runtime.coordination import MemoryCoordinator
from deeptutor.services import byok
from deeptutor.services.session.sqlite_store import SQLiteSessionStore
from deeptutor.services.session.turn_runtime import TurnRuntimeManager
from tests.app.test_lost_ack_resend_reuses_session import (
    _PausableEngine,
    _payload,
    _service,
)
from tests.app.test_lost_ack_resend_reuses_session import (
    _workspace_root as _workspace_root,
)
from tests.app.test_lost_ack_resend_reuses_session import (
    llm_and_context as llm_and_context,
)


def test_personal_key_does_not_unlock_paid_mode(tmp_path, as_user, monkeypatch, llm_and_context):
    from deeptutor.api.main import plan_entitlement_handler, quota_exceeded_handler

    async def no_title(*args, **kwargs):
        return None

    monkeypatch.setattr(TurnRuntimeManager, "_maybe_generate_session_title", no_title)
    engine = _PausableEngine()
    engine.finish_without_waiting = True
    store = SQLiteSessionStore(tmp_path / "chat.sqlite3")
    turns = _service(store, MemoryCoordinator(), "one", engine)
    monkeypatch.setattr(sessions, "_turn_application_service", lambda: turns)
    app = FastAPI()
    app.include_router(sessions.router, prefix="/api/sessions")
    app.add_exception_handler(plans.PlanEntitlementError, plan_entitlement_handler)
    app.add_exception_handler(usage_metering.QuotaExceeded, quota_exceeded_handler)
    with as_user("student"), TestClient(app) as client:
        profile = byok.save("openai", "test-model", None, ["synthetic-test-only"])
        data = {
            **_payload(),
            "capability": "deep_solve",
            "llm_selection": {"profile_id": profile["profile_id"], "model_id": "primary"},
        }
        denied = client.post("/api/sessions/turns", json=data)
        assert denied.status_code == 402
        assert denied.json()["code"] == "plan_upgrade_required"
        assert denied.json()["required_tier"] == "pro"
        assert usage_metering.current_usage()["turns"]["used"] == 0
        assert not engine.started

        plans.set_user_plan("student", "pro")
        admitted = client.post("/api/sessions/turns", json=data)
        assert admitted.status_code == 200, admitted.text
        replay = client.post("/api/sessions/turns", json=data)
        assert replay.status_code == 200
        assert replay.json()["turn"]["turn_id"] == admitted.json()["turn"]["turn_id"]
        assert usage_metering.current_usage()["turns"]["used"] == 1
