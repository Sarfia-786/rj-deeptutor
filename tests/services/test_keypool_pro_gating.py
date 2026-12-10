from concurrent.futures import ThreadPoolExecutor
import json
import os

from fastapi import FastAPI
from fastapi.testclient import TestClient
import pytest

from deeptutor.api.module_routes import mount_module_routes
from deeptutor.api.router_loader import RouterLoader
from deeptutor.api.routers import auth as auth_router
from deeptutor.core.errors import AccessError
from deeptutor.multi_user import plans
from deeptutor.services import auth, byok
from deeptutor.services.model_selection.runtime import activate_llm_selection, reset_llm_selection
from deeptutor.services.model_selection.tasks import TaskKind, task_llm_scope
from tests.multi_user.conftest import as_user as as_user
from tests.multi_user.conftest import make_user as make_user
from tests.multi_user.conftest import mu_isolated_root as mu_isolated_root


def test_authenticated_write_gate_and_metadata(mu_isolated_root, monkeypatch):
    from deeptutor.api.main import access_error_handler, plan_entitlement_handler

    monkeypatch.setattr(auth_router, "AUTH_ENABLED", True)
    monkeypatch.setattr(auth, "AUTH_SECRET", "only-for-testing-local-byok-requests")
    monkeypatch.setattr(auth, "POCKETBASE_ENABLED", False)
    app = FastAPI()
    app.add_exception_handler(AccessError, access_error_handler)
    app.add_exception_handler(plans.PlanEntitlementError, plan_entitlement_handler)
    mount_module_routes(app, RouterLoader(app, lazy=True))
    api = TestClient(app)
    learner = {"Authorization": "Bearer " + auth.create_token("reader", user_id="reader")}
    base = "/api/settings/byok"
    path = base + "/groq"
    assert api.get(base).status_code == 401
    body = {"model": "large", "keys": ["fixture-one"]}
    saved = api.put(path, json=body, headers=learner)
    assert saved.status_code == 200
    assert saved.json()["key_count"] == 1
    for denied in ({"keys": ["fixture-one", "fixture-two"]}, {"economy_model": "small"}):
        response = api.put(path, json={**body, **denied}, headers=learner)
        assert response.status_code == 402
        assert response.json()["code"] == "plan_upgrade_required"
        assert "fixture-" not in response.text
    assert api.get(base, headers=learner).json()["providers"] == [saved.json()]
    invalid = api.put(path, json={"keys": ["fixture-should-never-be-echoed"]}, headers=learner)
    assert invalid.status_code == 422 and "fixture-" not in invalid.text
    assert api.delete(path, headers=learner).status_code == 204
    assert api.get(base, headers=learner).json()["providers"] == []


@pytest.mark.parametrize(("tier", "role"), [("pro", "user"), ("team", "user"), ("free", "admin")])
def test_paid_rotation_selection_and_background_scope(as_user, tier, role):
    from deeptutor.multi_user.personal_models import merge_personal_llm_profiles
    from deeptutor.services.llm.config import get_llm_config
    from deeptutor.services.llm.failover import chain_from_config
    from deeptutor.services.model_selection import apply_llm_selection_to_catalog

    with as_user("learner", role=role):
        plans.set_user_plan("learner", tier)
        row = byok.save("groq", "large", "small", ["test-a", "test-b"])
        ref = row["profile_id"]
        selection = {"profile_id": ref, "model_id": "primary"}
        # The turn-preparation step validates this selection before activation.
        catalog = apply_llm_selection_to_catalog(merge_personal_llm_profiles({}), selection)
        assert catalog["services"]["llm"]["active_profile_id"] == ref
        config, token = activate_llm_selection(selection)
        try:
            assert config.api_key == ref and config.model == "large"
            assert [candidate.config for candidate in chain_from_config(config)] == [config]
            assert byok.client_keys(ref, "groq", config.effective_url, config.model) == [
                "test-a",
                "test-b",
            ]
            with task_llm_scope(TaskKind.SESSION_TITLE) as task:
                assert task.model == "small" and task.api_key == ref
                assert get_llm_config() is task
            assert get_llm_config() is config
        finally:
            reset_llm_selection(token)


def test_isolation_deletion_downgrade_and_endpoint_binding(as_user):
    with as_user("owner"):
        plans.set_user_plan("owner", "team")
        row = byok.save("openrouter", "main", "cheap", ["test-a", "test-b"])
        ref = row["profile_id"]
        assert "test-a" not in json.dumps(byok.profiles())
        assert "test-b" not in json.dumps(byok.list_providers())
        plans.set_user_plan("owner", "free")
        config = byok.resolve(ref, background=True)
        assert config.model == "main"
        assert byok.client_keys(ref, "openrouter", config.base_url, "main") == "test-a"
        with pytest.raises(AccessError):
            byok.client_keys(ref, "openrouter", config.base_url, "cheap")
        with pytest.raises(AccessError):
            byok.client_keys(ref, "openrouter", "https://other.example", "main")
    with as_user("other"):
        assert byok.list_providers() == []
        with pytest.raises(AccessError):
            byok.resolve(ref)
        byok.remove("openrouter")
    with as_user("owner"):
        assert byok.list_providers() == [row]
        byok.remove("openrouter")
        with pytest.raises(AccessError):
            byok.resolve(ref)


def test_concurrent_provider_edits_are_independent(as_user):
    def save(provider):
        with as_user("owner"):
            return byok.save(provider, "model", None, ["test-key"])

    with ThreadPoolExecutor(3) as pool:
        rows = list(pool.map(save, byok.ENDPOINTS))
    with as_user("owner"):
        assert {row["profile_id"] for row in byok.list_providers()} == {
            row["profile_id"] for row in rows
        }


@pytest.mark.asyncio
async def test_actual_provider_retries_429_and_rechecks_cached_pool(as_user, monkeypatch):
    from deeptutor.services.llm.provider_core import openai_compat_provider
    from deeptutor.services.llm.provider_factory import get_runtime_provider
    from deeptutor.services.model_selection.runtime import llm_config_from_resolved

    class RateLimited(Exception):
        status_code = 429

    # Only the SDK transport is stubbed. Exercise the live client factory and real key pool.
    monkeypatch.setattr(openai_compat_provider, "AsyncOpenAI", lambda **kwargs: object())
    attempts = []

    async def transport(**kwargs):
        attempts.append(kwargs["extra_headers"]["Authorization"])
        if len(attempts) == 1:
            raise RateLimited()
        return "ok"

    with as_user("owner"):
        monkeypatch.setenv("OPENAI_API_KEY", "deployment-test-value")
        plans.set_user_plan("owner", "pro")
        ref = byok.save("openai", "model", None, ["test-a", "test-b"])["profile_id"]
        config = llm_config_from_resolved(byok.resolve(ref))
        provider = get_runtime_provider(config)
        assert await provider._create_with_key_rotation(transport, {}) == "ok"
        assert attempts == ["Bearer test-a", "Bearer test-b"]
        plans.set_user_plan("owner", "free")
        limited = get_runtime_provider(config)
        assert limited is not provider
        assert await limited._create_with_key_rotation(transport, {}) == "ok"
        assert attempts[-1] == "Bearer test-a"
        assert os.environ["OPENAI_API_KEY"] == "deployment-test-value"


def test_preexisting_multi_key_catalog_honors_active_account(as_user):
    from deeptutor.services.keypool import account_api_keys

    legacy = ["old-a", "old-b"]
    with as_user("old"):
        assert account_api_keys(legacy) == "old-a"
        plans.set_user_plan("old", "pro")
        assert account_api_keys(legacy) == legacy
    with as_user("other"):
        assert account_api_keys(legacy) == "old-a"
