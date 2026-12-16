from concurrent.futures import ThreadPoolExecutor

from fastapi import FastAPI
from fastapi.testclient import TestClient
import pytest

from deeptutor.api.routers import auth as auth_router
from deeptutor.api.routers import public_shares
from deeptutor.core.errors import AccessError
from deeptutor.learning.models import LearningModule, LearningProgress
from deeptutor.learning.storage import LearningStore
from deeptutor.services import auth
from deeptutor.services.notebook.service import get_notebook_manager
from tests.multi_user.conftest import as_user as as_user
from tests.multi_user.conftest import make_user as make_user
from tests.multi_user.conftest import mu_isolated_root as mu_isolated_root

MANAGE = "/api/share-links"
PUBLIC = "/api/shares/"


@pytest.fixture
def client(mu_isolated_root, monkeypatch):
    from deeptutor.api.main import access_error_handler

    monkeypatch.setattr(auth_router, "AUTH_ENABLED", True)
    monkeypatch.setattr(auth, "AUTH_SECRET", "test-only-key-for-study-share-requests")
    monkeypatch.setattr(auth, "POCKETBASE_ENABLED", False)
    app = FastAPI()
    app.add_exception_handler(AccessError, access_error_handler)
    app.include_router(public_shares.router, prefix=MANAGE)
    app.include_router(public_shares.public_router, prefix=PUBLIC.rstrip("/"))
    return TestClient(app)


def session(user):
    return {"Authorization": "Bearer " + auth.create_token(user, user_id=user)}


def test_publish_review_read_and_revoke(client, as_user):
    owner, outsider = session("teacher"), session("learner")
    with as_user("teacher"):
        nb = get_notebook_manager()
        key = nb.create_notebook("Plant cells", description="Review for exam")["id"]
        nb.add_record(
            [key],
            "chat",
            "Osmosis",
            "internal prompt",
            """Water moves through a membrane.

[Reference](https://example.org/private?x=hidden)

<script>internal_script()</script>

<div hidden>hidden note</div>

API_KEY = sample-sensitive-value
""",
            metadata={"internal": "metadata value"},
        )
    source = {"source": "notebooks", "key": key}
    assert client.post(MANAGE + "/preview", json=source).status_code == 401
    assert client.post(MANAGE + "/preview", json=source, headers=outsider).status_code == 404
    preview = client.post(MANAGE + "/preview", json=source, headers=owner)
    assert preview.status_code == 200, preview.text
    snapshot = preview.json()["snapshot"]
    approved = {**source, "fingerprint": preview.json()["fingerprint"]}
    assert set(snapshot) == {"kind", "title", "description", "sections"}
    assert snapshot["kind"] == "Notebook"
    assert snapshot["sections"] == [
        {"heading": "Osmosis", "body": "Water moves through a membrane.\n\nReference\n\n[redacted]"}
    ]
    assert client.post(MANAGE, json=approved).status_code == 401
    assert client.post(MANAGE, json=approved, headers=outsider).status_code == 404

    def publish(_):
        response = client.post(MANAGE, json=approved, headers=owner)
        assert response.status_code == 201, response.text
        return response.json()["token"]

    with ThreadPoolExecutor(3) as pool:
        tokens = list(pool.map(publish, range(3)))
    assert len(set(tokens)) == 1
    token = tokens[0]
    public = client.get(PUBLIC + token)
    assert public.status_code == 200 and public.json() == snapshot
    assert public.headers["cache-control"] == "no-store"
    assert client.get(MANAGE, headers=outsider).json() == []
    assert client.get(MANAGE).status_code == 401
    assert client.delete(MANAGE + "/" + token, headers=outsider).status_code == 404
    assert client.delete(MANAGE + "/" + token).status_code == 401
    assert client.post(PUBLIC + token, json={}).status_code == 405
    with as_user("teacher"):
        get_notebook_manager().update_notebook(key, name="Private revision")
    assert client.get(PUBLIC + token).json()["title"] == "Plant cells"
    assert client.post(MANAGE, json=approved, headers=owner).status_code == 409
    assert len(client.get(MANAGE, headers=owner).json()) == 1
    assert client.delete(MANAGE + "/" + token, headers=owner).status_code == 204
    gone = client.get(PUBLIC + token)
    assert gone.status_code == 404 and gone.headers["cache-control"] == "no-store"
    assert client.get(PUBLIC + "missing").status_code == 404


def test_mastery_study_guide_and_auth_disabled(client, as_user, monkeypatch):
    with as_user("student"):
        store = LearningStore()
        store.save(
            LearningProgress(
                book_id="algebra-id",
                name="Algebra",
                modules=[
                    LearningModule(
                        id="private-module-id",
                        name="Equations",
                        order=0,
                        objective="Solve equations",
                    )
                ],
            )
        )
    owner = session("student")
    src = {"source": "mastery-paths", "key": "algebra-id"}
    preview = client.post(MANAGE + "/preview", json=src, headers=owner)
    assert preview.status_code == 200, preview.text
    published = client.post(
        MANAGE, json={**src, "fingerprint": preview.json()["fingerprint"]}, headers=owner
    )
    public = client.get(PUBLIC + published.json()["token"])
    assert public.json()["kind"] == "Study guide" and "Solve equations" in public.text
    assert "private-module-id" not in public.text and "algebra-id" not in public.text
    monkeypatch.setattr(auth_router, "AUTH_ENABLED", False)
    assert client.post(MANAGE + "/preview", json=src).status_code == 401
    assert client.get(MANAGE).status_code == 401
    assert client.get(PUBLIC + published.json()["token"]).status_code == 200


def test_public_copy_omits_hidden_content_and_prefixed_credentials(client, as_user):
    owner = session("teacher")
    with as_user("teacher"):
        nb = get_notebook_manager()
        key = nb.create_notebook(
            'Light <span style="display:none">private-title</span>',
            description="AWS_SECRET_ACCESS_KEY=private-value",
        )["id"]
        nb.add_record(
            [key],
            "chat",
            "Lesson",
            "",
            """
Visible <span style="color: green">material</span>

<span style="color:red; DISPLAY: /* comment */ none !important"><b>private-note</b></span>
<span style="visibility: hidden">private-answer</span>
<span style="opacity:0.0">private-zero</span>
<span aria-hidden="TRUE">private-aria</span>
<span class="hidden">private-class</span>

OPENAI_API_KEY = example-placeholder-only

export SERVICE_ACCESS_TOKEN='private-token'

GITHUB_TOKEN=private-github

DEEPTUTOR_STRIPE_WEBHOOK_SECRET=private-webhook

<details><summary>Solution</summary>private-solution</details>

<details open><summary>Discussion</summary>Visible answer</details>

Normal text about API keys.
""",
        )
    source = {"source": "notebooks", "key": key}
    preview = client.post(MANAGE + "/preview", json=source, headers=owner)
    assert preview.status_code == 200
    link = client.post(
        MANAGE, json={**source, "fingerprint": preview.json()["fingerprint"]}, headers=owner
    )
    assert link.status_code == 201
    response = client.get(PUBLIC + link.json()["token"])
    assert response.status_code == 200
    assert response.json() == preview.json()["snapshot"]
    assert "Visible material" in response.text and "Normal text about API keys" in response.text
    assert "Visible answer" in response.text
    assert "private-" not in response.text and "example-placeholder-only" not in response.text


def test_older_stored_snapshots_use_current_credential_redaction():
    from deeptutor.services.shares.snapshots import Snapshot

    old = Snapshot.model_validate(
        {
            "kind": "Notebook",
            "title": "Review",
            "description": "APP_PASSWORD=sample-value",
            "sections": [
                {
                    "heading": "Lesson",
                    "body": "Visible\nOPENAI_API_KEY = sample-value\nGITHUB_TOKEN=sample-value\nWEBHOOK_SECRET=sample-value",
                }
            ],
        }
    )
    assert "sample-value" not in old.model_dump_json()
    assert old.sections[0].body == "Visible" + "\n[redacted]" * 3
