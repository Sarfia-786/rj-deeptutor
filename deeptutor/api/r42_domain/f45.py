"""Two independent time axes with append-only supersession history."""

import time
from typing import Literal
import uuid

from deeptutor.api.r42_domain import Action, Input, Name, Revision, check, owner

Mode = Literal["supersede_newer", "strict_reject"]


class Create(Input):
    store_name: Name
    conflict_policy: Mode = "supersede_newer"


class Update(Revision):
    conflict_policy: Mode | None = None


class Fact(Action):
    subject: Name
    predicate: Name
    object_value: Name
    valid_from: float | None = None
    valid_to: float | None = None
    doc_mtime: float | None = None
    source_id: Name | None = None


class Travel(Action):
    subject: Name
    as_of: float
    known_at: float | None = None


def validate_settings(s, user):
    check(len(s["store_name"]) >= 2, "Name the fact store")


def summary(row, user):
    return {**{k: row.payload[k] for k in Create.model_fields}, "config_sha256": row.payload_sha256}


def boundary(fact):
    return fact["valid_to"] if fact["valid_to"] is not None else float("inf")


def ingest(row, req, user):
    owner(row, user)
    start = req.valid_from if req.valid_from is not None else req.doc_mtime
    check(
        start is not None and (req.valid_to is None or start < req.valid_to),
        "Supply a valid interval or document modification time",
    )
    facts = row.payload.setdefault("_history", [])
    stamp = max(time.time(), facts[-1]["ingested_at"] + 0.000001 if facts else 0)
    record = dict(
        fact_id=uuid.uuid4().hex,
        subject=req.subject,
        predicate=req.predicate,
        object_value=req.object_value,
        valid_from=start,
        valid_to=req.valid_to,
        ingested_at=stamp,
        source_id=req.source_id,
    )
    collisions = [
        f
        for f in facts
        if f["subject"] == req.subject
        and f["predicate"] == req.predicate
        and f["valid_from"] < boundary(record)
        and start < boundary(f)
    ]
    if collisions:
        check(row.payload["conflict_policy"] != "strict_reject", "Overlapping fact", 409)
    record["supersedes"] = [f["fact_id"] for f in collisions]
    facts.append(record)
    return {
        **record,
        "conflicts_resolved": len(collisions),
        "fallback_used": req.valid_from is None,
    }


def travel(row, req, user):
    # The most recently ingested assertion wins only inside the overlapping interval.
    known = [
        f
        for f in row.payload.get("_history", [])
        if f["subject"] == req.subject
        and (req.known_at is None or f["ingested_at"] <= req.known_at)
    ]
    found = {}
    for f in known:
        if f["valid_from"] <= req.as_of < boundary(f):
            found[f["predicate"]] = f
    results = []
    for pred, f in sorted(found.items()):
        valid_from, valid_to = f["valid_from"], boundary(f)
        for later in known:
            if later["predicate"] != pred or later["ingested_at"] <= f["ingested_at"]:
                continue
            if boundary(later) <= req.as_of:
                valid_from = max(valid_from, boundary(later))
            elif later["valid_from"] > req.as_of:
                valid_to = min(valid_to, later["valid_from"])
        results.append(
            {
                **f,
                "valid_from": valid_from,
                "valid_to": None if valid_to == float("inf") else valid_to,
            }
        )
    return dict(subject=req.subject, as_of=req.as_of, known_at=req.known_at, facts=results)


def history(row, user):
    return {"items": row.payload.get("_history", [])}


actions = {"ingest-fact": (Fact, ingest), "time-travel": (Travel, travel)}
views = {"history": history}
