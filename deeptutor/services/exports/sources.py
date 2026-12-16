"""Read study material through the active user and workspace's source stores."""

import asyncio
from dataclasses import dataclass
from typing import Literal

from deeptutor.modules.catalog import require_module

Source = Literal["notebooks", "question-banks", "mastery-paths"]


@dataclass(frozen=True)
class Card:
    key: str
    front: str
    back: str


@dataclass(frozen=True)
class Guide:
    title: str
    description: str
    cards: list[Card]


def _notebook(key: str) -> Guide | None:
    require_module("notebook")
    from deeptutor.services.notebook.service import get_notebook_manager

    manager = get_notebook_manager()
    if not any(row["id"] == key for row in manager.list_notebooks()):
        return None
    notebook = manager.get_notebook(key)
    if not notebook:
        return None
    cards = [
        Card(
            str(row.get("id") or i),
            row.get("title") or "Untitled",
            "\n\n".join(filter(None, (row.get("summary"), row.get("output")))),
        )
        for i, row in enumerate(notebook.get("records", []))
    ]
    return Guide(notebook["name"], notebook.get("description") or "", cards)


def _mastery(key: str) -> Guide | None:
    require_module("mastery")
    from deeptutor.learning.policy import path_display_name
    from deeptutor.learning.storage import LearningStore

    store = LearningStore()
    if key not in store.list_all() or (progress := store.load(key)) is None:
        return None
    topic = store.get_topic(key, progress=progress)
    cards = []
    for module in sorted(progress.modules, key=lambda m: m.order):
        points = "\n".join(point.name for point in module.knowledge_points)
        cards.append(
            Card(module.id, module.name, "\n\n".join(filter(None, [module.objective, points])))
        )
    return Guide(path_display_name(progress), topic.metadata.goal if topic else "", cards)


async def _questions(key: str) -> Guide | None:
    require_module("questions")
    from deeptutor.services.session import get_sqlite_session_store

    store = get_sqlite_session_store()
    category_id, title = None, "Question Bank"
    if key != "all":
        category = next(
            (row for row in await store.list_categories() if str(row["id"]) == key), None
        )
        if category is None:
            return None
        category_id, title = category["id"], category["name"]
    cards = []
    while True:
        page = await store.list_notebook_entries(
            category_id=category_id, offset=len(cards), limit=200, sort="oldest"
        )
        for entry in page["items"]:
            choices = "\n".join(f"{k}. {v}" for k, v in (entry.get("options") or {}).items())
            front = "\n".join(filter(None, [entry["question"], choices]))
            back = "\n\n".join(
                filter(None, [entry.get("correct_answer"), entry.get("explanation")])
            )
            cards.append(Card(str(entry["id"]), front, back))
        if not page["items"] or len(cards) >= page["total"]:
            return Guide(title, "", cards)


async def read_guide(source: Source, key: str) -> Guide | None:
    if not key.strip() or key in {".", ".."} or any(c in key for c in ("/", "\\", "\x00")):
        return None
    if source == "question-banks":
        return await _questions(key)
    return await asyncio.to_thread(_notebook if source == "notebooks" else _mastery, key)
