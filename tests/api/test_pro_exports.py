import asyncio
import csv
from io import BytesIO, StringIO
import sqlite3
from zipfile import ZipFile

from docx import Document
from fastapi import FastAPI
from fastapi.testclient import TestClient
from pypdf import PdfReader
import pytest

from deeptutor.api.routers import exports
from deeptutor.learning.models import LearningModule, LearningProgress
from deeptutor.learning.storage import LearningStore
from deeptutor.multi_user import plans
from deeptutor.multi_user.usage_metering import current_usage
from deeptutor.services.notebook.service import get_notebook_manager
from deeptutor.services.session import get_sqlite_session_store
from tests.multi_user.conftest import as_user as as_user
from tests.multi_user.conftest import make_user as make_user
from tests.multi_user.conftest import mu_isolated_root as mu_isolated_root


@pytest.fixture
def client():
    app = FastAPI()
    app.include_router(exports.router, prefix="/api/exports")
    return TestClient(app)


@pytest.mark.parametrize(("role", "tier"), [("user", "pro"), ("user", "team"), ("admin", "free")])
def test_downloads_reopen_and_reproduce(client, as_user, role, tier):
    with as_user("account", role=role):
        if tier != "free":
            plans.set_user_plan("account", tier)
        nb = get_notebook_manager()
        key = nb.create_notebook("Biology & chemistry")["id"]
        nb.add_record([key], "chat", "Osmosis, explained", "", "Water moves\nacross a membrane.")
        for fmt in ("csv", "tsv", "pdf", "docx", "apkg"):
            url = f"/api/exports/notebooks/{key}?format={fmt}"
            response = client.get(url)
            assert response.status_code == 200
            data = response.content
            assert client.get(url).content == data
            assert response.headers["Content-Disposition"].endswith("." + fmt)
            if fmt in {"csv", "tsv"}:
                lines = data.decode().split("\n", 2)
                assert list(
                    csv.reader(StringIO(lines[2]), delimiter="," if fmt == "csv" else "\t")
                ) == [["Osmosis, explained", "Water moves\nacross a membrane."]]
            elif fmt == "pdf":
                assert "Osmosis, explained" in PdfReader(BytesIO(data)).pages[0].extract_text()
            elif fmt == "docx":
                assert any("Water moves" in p.text for p in Document(BytesIO(data)).paragraphs)
            else:
                with ZipFile(BytesIO(data)) as archive:
                    db = sqlite3.connect(":memory:")
                    try:
                        db.deserialize(archive.read("collection.anki2"))
                        assert db.execute("select count(*) from cards").fetchone() == (1,)
                        assert (
                            "Water moves<br>across"
                            in db.execute("select flds from notes").fetchone()[0]
                        )
                    finally:
                        db.close()
        assert current_usage()["pro_exports"]["used"] == 10


def test_ownership_missing_and_free_gating(client, as_user):
    with as_user("teacher"):
        key = get_notebook_manager().create_notebook("Private")["id"]
    with as_user("student"):
        url = f"/api/exports/notebooks/{key}?format=docx"
        result = client.get(url)
        assert result.status_code == 402
        assert result.json()["code"] == "plan_upgrade_required"
        plans.set_user_plan("student", "team")
        assert client.get(url).status_code == 404
        assert client.get("/api/exports/question-banks/missing?format=csv").status_code == 404
        assert current_usage()["pro_exports"]["used"] == 0


def test_questions_and_mastery_use_saved_content(client, as_user):
    async def seed():
        store = get_sqlite_session_store()
        await store.ensure_notebook_session("lesson", "Lesson")
        await store.upsert_notebook_entries(
            "lesson",
            [
                {
                    "question_id": "q1",
                    "question": "Capital of France?",
                    "correct_answer": "Paris",
                    "question_type": "short_answer",
                }
            ],
        )

    with as_user("student"):
        plans.set_user_plan("student", "pro")
        asyncio.run(seed())
        store = LearningStore()
        store.save(
            LearningProgress(
                book_id="geography",
                name="Geography",
                modules=[
                    LearningModule(
                        id="europe", name="Europe", order=0, objective="Identify capitals"
                    )
                ],
            )
        )
        assert "Paris" in client.get("/api/exports/question-banks/all?format=csv").text
        assert (
            "Identify capitals"
            in client.get("/api/exports/mastery-paths/geography?format=tsv").text
        )


def test_long_docx_title_and_mixed_language_pdf(client, as_user):
    with as_user("reader"):
        plans.set_user_plan("reader", "pro")
        nb = get_notebook_manager()
        title = "Study guide " * 23 + "化学"
        key = nb.create_notebook(title)["id"]
        nb.add_record([key], "chat", "細胞 & <DNA>", "", "Water 水分子与细胞 かな 세포")
        url = f"/api/exports/notebooks/{key}?format="
        word = client.get(url + "docx")
        assert word.status_code == 200
        document = Document(BytesIO(word.content))
        assert document.core_properties.title == title[:255]
        assert document.paragraphs[0].text == title
        pdf = client.get(url + "pdf")
        assert pdf.status_code == 200
        assert client.get(url + "pdf").content == pdf.content
        text = "".join(page.extract_text() for page in PdfReader(BytesIO(pdf.content)).pages)
        for term in ("化学", "細胞", "<DNA>", "Water", "水分子与细胞", "かな", "세포"):
            assert term in text
        assert "\x00" not in text
