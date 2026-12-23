"""Compile ontology constraints and resolve quarantined triples under the same lock."""

from typing import Literal
from uuid import uuid4

from fastapi import Depends, Header
from pydantic import Field

from core.r42_prod_runtime import compute_sha256_hex
from deeptutor.api.r42_auth_guard import require_r42_principal

from . import Action, Input, Name, Revision, check


class Rule(Input):
    subject_type: Name
    predicate: Name
    object_type: Name


class Triple(Rule):
    subject: Name
    object_value: Name


class Create(Input):
    ontology_name: Name
    allowed_entity_types: list[Name] = Field(min_length=1, max_length=128)
    allowed_predicates: list[Name] = Field(min_length=1, max_length=128)
    rules: list[Rule] = Field(default_factory=list, max_length=256)


class Update(Revision):
    allowed_entity_types: list[Name] | None = None
    allowed_predicates: list[Name] | None = None
    rules: list[Rule] | None = None


class Batch(Action):
    triples: list[Triple] = Field(min_length=1, max_length=100)
    schema_hash: Name | None = None


class Decision(Action):
    decision: Literal["approved", "rejected"]
    correction: Triple | None = None


class Review(Decision):
    quarantine_id: Name


def validate_settings(s, user):
    for k in ("allowed_entity_types", "allowed_predicates"):
        check(len(set(s[k])) == len(s[k]), "Duplicate symbol")
    check(len({tuple(sorted(r.items())) for r in s["rules"]}) == len(s["rules"]), "Duplicate rule")
    for rule in s["rules"]:
        check(not errors(s, rule), "Unknown ontology symbol")


def errors(s, triple):
    reasons = [
        k for k in ("subject_type", "object_type") if triple[k] not in s["allowed_entity_types"]
    ]
    if triple["predicate"] not in s["allowed_predicates"]:
        reasons.append("predicate")
    if s["rules"] and not any(all(triple[k] == v for k, v in rule.items()) for rule in s["rules"]):
        reasons.append("domain_range")
    return reasons


def schema(row, user):
    s = row.payload
    spec = Triple.model_json_schema()
    for key in ("subject_type", "object_type", "predicate"):
        spec["properties"][key]["enum"] = s[
            "allowed_predicates" if key == "predicate" else "allowed_entity_types"
        ]
    if s["rules"]:
        spec["anyOf"] = [
            {"properties": {k: {"const": v} for k, v in r.items()}} for r in s["rules"]
        ]
    return {"schema_hash": compute_sha256_hex(spec), "schema": spec, "version": row.version}


def summary(row, user):
    s = row.payload
    return dict(
        ontology_name=s["ontology_name"],
        entity_type_count=len(s["allowed_entity_types"]),
        predicate_count=len(s["allowed_predicates"]),
        schema_hash=schema(row, user)["schema_hash"],
    )


def validate_batch(row, body, user):
    s = row.payload
    digest = schema(row, user)["schema_hash"]
    check(not body.schema_hash or body.schema_hash == digest, "Extraction schema changed", 409)
    valid = []
    blocked = []
    for entry in body.triples:
        triple = entry.model_dump()
        reasons = errors(s, triple)
        if reasons:
            qid = uuid4().hex
            s.setdefault("quarantine", {})[qid] = {
                "quarantine_id": qid,
                "triple": triple,
                "violations": reasons,
                "schema_hash": digest,
                "submitted_by": user.actor_id,
                "decision": "pending",
            }
            blocked.append(qid)
        else:
            valid.append(triple)
    ratio = len(valid) / len(body.triples)
    return {
        "valid_triples": valid,
        "quarantined_count": len(blocked),
        "quarantine_ids": blocked,
        "validity_ratio": ratio,
        "sla_met": ratio > 0.92,
        "fallback_used": False,
        "schema_hash": digest,
    }


def reviewer(user):
    check(user.has_any_role(("editor",)), "Reviewer role required", 403)


def quarantine(row, user):
    reviewer(user)
    return {"items": list(row.payload.get("quarantine", {}).values())}


def review(row, body, user):
    reviewer(user)
    entry = row.payload.get("quarantine", {}).get(body.quarantine_id)
    check(entry, "Unknown quarantine item", 404)
    check(entry["decision"] == "pending", "Review already recorded", 409)
    correction = body.correction.model_dump() if body.correction else None
    if body.decision == "approved":
        approved = correction or entry["triple"]
        check(
            not errors(row.payload, approved),
            "An approved triple must conform to the current schema",
        )
        entry["approved_triple"] = approved
    else:
        check(not correction, "A rejection cannot include a correction")
    entry.update(
        reviewer=user.actor_id,
        decision=body.decision,
        reviewed_schema=schema(row, user)["schema_hash"],
        review_revision=row.version + 1,
    )
    return entry.copy()


def register_routes(router, item, action):
    submit = action("review", Review, review)

    @router.post(item + "/quarantine/{quarantine_id}/review")
    def review_item(
        resource_id: str,
        quarantine_id: Name,
        body: Decision,
        user=Depends(require_r42_principal(("editor",))),
        idem: str = Header("", alias="Idempotency-Key"),
    ):
        return submit(
            resource_id, Review(**body.model_dump(), quarantine_id=quarantine_id), user, idem
        )


actions = {
    "compile": (Action, lambda row, body, user: schema(row, user)),
    "validate-triples": (Batch, validate_batch),
    "review": (Review, review),
}
views = {"quarantine": quarantine, "schema": schema}
