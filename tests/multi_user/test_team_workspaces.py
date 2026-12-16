from concurrent.futures import ThreadPoolExecutor

from fastapi import FastAPI
from fastapi.testclient import TestClient
import pytest

from deeptutor.api.routers.workspaces import router
from deeptutor.knowledge.manager import KnowledgeBaseManager
from deeptutor.multi_user import paths, plans, workspaces

ROOT = "/api/team-workspaces"


@pytest.fixture
def client(mu_isolated_root):
    from deeptutor.api.main import (
        access_error_handler,
        plan_entitlement_handler,
        quota_exceeded_handler,
    )
    from deeptutor.core.errors import AccessError
    from deeptutor.multi_user.usage_metering import QuotaExceeded

    app = FastAPI()
    app.add_exception_handler(plans.PlanEntitlementError, plan_entitlement_handler)
    app.add_exception_handler(QuotaExceeded, quota_exceeded_handler)
    app.add_exception_handler(AccessError, access_error_handler)
    app.include_router(router, prefix=ROOT)
    return TestClient(app)


def create(client, seats=3):
    plans.set_user_plan("teacher", "team", seat_limit=seats)
    created = client.post(ROOT, json={"name": "Physics"})
    assert created.status_code == 201
    return ROOT + "/" + created.json()["id"]


def invite(client, room, role="member"):
    invited = client.post(room + "/invites", json={"role": role})
    assert invited.status_code == 201, invited.text
    return invited.json()["invite_url"].split("#")[1]


def join(client, token):
    return client.post(ROOT + "/join", json={"token": token})


def test_crud_and_spent_invitation(client, as_user):
    with as_user("teacher"):
        denied = client.post(ROOT, json={"name": "Free class"})
        assert denied.status_code == 402
        assert denied.json()["code"] == "plan_upgrade_required"
        assert denied.json()["required_tier"] == "team"
        assert denied.json()["upgrade_url"] == "/settings/billing"
        room = create(client)
        assert client.patch(room, json={"name": "Electronics"}).status_code == 204
        assert client.get(ROOT).json()[0]["name"] == "Electronics"
        token = invite(client, room)
    with as_user("student"):
        assert client.get(room).status_code == 404
        assert join(client, token).json()["role"] == "member"
        assert join(client, token).status_code == 200
        assert client.get(room).json()["seats_used"] == 2
        assert client.patch(room, json={"name": "Changed"}).status_code == 403
        assert client.post(room + "/invites", json={}).status_code == 403
    with as_user("outsider"):
        assert join(client, token).status_code == 410
    with as_user("teacher"):
        assert (
            client.patch(room + "/members/student", json={"role": "instructor"}).status_code == 204
        )
        assert client.delete(room + "/members/teacher").status_code == 403
        assert client.delete(room + "/members/student").status_code == 204
    with as_user("student"):
        assert client.get(room).status_code == 404
        assert join(client, token).status_code == 410
    with as_user("teacher"):
        assert client.delete(room).status_code == 204
        assert client.get(ROOT).json() == []


def test_last_seat_reserved_once_across_classrooms(client, as_user):
    with as_user("teacher"):
        a = create(client, 2)
        b = client.post(ROOT, json={"name": "Chemistry"}).json()["id"]

    def claim(i):
        with as_user("teacher"):
            return client.post((a if i % 2 else ROOT + "/" + b) + "/invites", json={})

    with ThreadPoolExecutor(6) as pool:
        results = list(pool.map(claim, range(8)))
    assert sorted(x.status_code for x in results) == [201] + [402] * 7
    assert next(x for x in results if x.status_code == 402).json()["limit"] == 2
    token = next(x for x in results if x.status_code == 201).json()["invite_url"].split("#")[1]

    def redeem(i):
        with as_user("student" + str(i)):
            return join(client, token).status_code

    with ThreadPoolExecutor(5) as pool:
        assert sorted(pool.map(redeem, range(5))) == [200] + [410] * 4


def test_revoked_expired_and_downgraded_invites(client, as_user, monkeypatch):
    with as_user("teacher"):
        room = create(client, 2)
        token = invite(client, room)
        info = client.get(room).json()["invites"][0]
        assert client.delete(room + "/invites/" + info["id"]).status_code == 204
        assert join(client, token).status_code == 404
        token = invite(client, room)
        monkeypatch.setattr(workspaces.time, "time", lambda: info["expires"] + 10)
        assert client.get(room).json()["seats_used"] == 1
        assert join(client, token).status_code == 410
        token = invite(client, room)
        plans.set_user_plan("teacher", "free")
    with as_user("student"):
        assert join(client, token).status_code == 402
    with as_user("teacher"):
        assert client.delete(room).status_code == 204


def test_instructor_shares_are_read_only_and_revocable(client, as_user):
    with as_user("teacher"):
        room = create(client, 4)
        instructor = invite(client, room, "instructor")
        member = invite(client, room)
    with as_user("instructor"):
        join(client, instructor).raise_for_status()
        assert client.post(room + "/invites", json={"role": "instructor"}).status_code == 403
        base = paths.get_account_path_service().get_knowledge_bases_root()
        manager = KnowledgeBaseManager(base_dir=str(base))
        files = base / "Mechanics" / "raw"
        files.mkdir(parents=True, exist_ok=True)
        manager.register_knowledge_base("Mechanics")
        (files / "notes.txt").write_text("Conservation of momentum")
        (files / ".private").write_text("private")
        shared = client.post(room + "/shares", json={"name": "Mechanics"})
        assert shared.status_code == 201, shared.text
        url = room + "/shares/" + shared.json()["id"]
    with as_user("stranger"):
        assert client.get(url + "/documents").status_code == 404
    with as_user("learner"):
        join(client, member).raise_for_status()
        assert client.get(url + "/documents").json() == ["notes.txt"]
        assert (
            client.get(url + "/file", params={"name": "notes.txt"}).text
            == "Conservation of momentum"
        )
        assert client.get(url + "/file", params={"name": ".private"}).status_code == 404
        assert (
            client.put(url + "/file", params={"name": "notes.txt"}, content="edit").status_code
            == 405
        )
        assert client.delete(url).status_code == 403
        assert client.post(room + "/shares", json={"name": "Mechanics"}).status_code == 403
    with as_user("teacher"):
        plans.set_user_plan("teacher", "team", seat_limit=2)
    with as_user("learner"):
        assert client.get(url + "/documents").status_code == 402
        assert client.get(url + "/file", params={"name": "notes.txt"}).status_code == 402
    with as_user("teacher"):
        assert client.delete(room + "/members/instructor").status_code == 204
    with as_user("learner"):
        assert client.get(url + "/documents").status_code == 404


def test_seat_reduction_suspends_excess_accounts_across_rooms_and_recovers(client, as_user):
    with as_user("teacher"):
        first = create(client, 5)
        second = create(client, 5)
        one = invite(client, first)
        two = invite(client, second)
        three = invite(client, second, "instructor")
        pending = invite(client, first)
    with as_user("early"):
        join(client, one).raise_for_status()
        join(client, two).raise_for_status()
    with as_user("late"):
        join(client, three).raise_for_status()
    with as_user("teacher"):
        plans.set_user_plan("teacher", "team", seat_limit=2)
        assert client.get(second).status_code == 200
        assert client.post(first + "/invites", json={}).status_code == 402
    with as_user("early"):
        assert len(client.get(ROOT).json()) == 2
        assert client.get(first).status_code == 200
        assert client.get(second).status_code == 200
    with as_user("late"):
        assert client.get(ROOT).json() == []
        assert client.get(second).status_code == 402
        assert client.delete(second + "/members/early").status_code == 402
        assert join(client, three).status_code == 402
    with as_user("waiting"):
        assert join(client, pending).status_code == 402
    with as_user("teacher"):
        plans.set_user_plan("teacher", "team", seat_limit=1)
        assert client.get(first).status_code == 200
    with as_user("early"):
        assert client.get(first).status_code == 402
    with as_user("teacher"):
        plans.set_user_plan("teacher", "team", seat_limit=4)
    with as_user("late"):
        assert client.get(second).json()["role"] == "instructor"
    with as_user("waiting"):
        assert join(client, pending).status_code == 200
