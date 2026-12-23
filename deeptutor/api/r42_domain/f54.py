"""Evidence must state the whole proposition. A citation ID alone proves nothing."""

import unicodedata
from uuid import uuid4

from pydantic import Field

from core.r42_prod_runtime import compute_sha256_hex

from . import Action, Input, Name, Revision, check, owner


class Create(Input):
    chain_name: Name
    prune_unsupported: bool = True
    max_hops: int = Field(4, ge=1, le=8)


class Update(Revision):
    prune_unsupported: bool | None = None
    max_hops: int | None = Field(None, ge=1, le=8)


class Citation(Action):
    chunk_id: Name
    source_id: Name
    content: str = Field(
        min_length=1,
        max_length=32000,
        description="One exact fact per line, in subject predicate object order.",
    )
    readers: list[Name] = Field(
        default_factory=list, max_length=128, description="Empty grants tenant access."
    )


class Revoke(Action):
    chunk_id: Name


class Hop(Input):
    entity: Name
    edge: Name
    target_entity: Name
    chunk_id: Name | None = None
    revision: int | None = Field(None, ge=1)


class Proof(Action):
    claim: str = Field(
        min_length=1,
        max_length=4096,
        description="Join the exact statements in path order with a semicolon.",
    )
    hops: list[Hop] = Field(min_length=1, max_length=16)


def validate_settings(data, user):
    check(bool(data["chain_name"]))


def summary(row, user):
    return {k: row.payload[k] for k in Create.model_fields}


def index(row, body, user):
    owner(row, user)
    chunks = row.payload.setdefault("chunks", {})
    prior = chunks.get(body.chunk_id)
    check(not prior or prior["source_id"] == body.source_id, "A citation cannot change source", 409)
    if prior:
        check(body.expected_version is not None, "Supply a record revision for replacement", 409)
    chunk = body.model_dump(exclude={"expected_version"})
    chunk.update(revision=row.version + 1, digest=compute_sha256_hex(body.content))
    chunks[body.chunk_id] = chunk
    return reference(chunk)


def reference(chunk):
    return {key: chunk[key] for key in ("source_id", "chunk_id", "revision", "digest")}


def revoke(row, body, user):
    owner(row, user)
    chunk = row.payload.get("chunks", {}).get(body.chunk_id)
    check(chunk and "content" in chunk, "Missing citation", 404)
    del chunk["content"]
    return {"revoked": body.chunk_id}


def normalize(text):
    return " ".join(unicodedata.normalize("NFC", text).split()).rstrip(".")


def accessible(chunk, user):
    return (
        chunk and "content" in chunk and (not chunk["readers"] or user.actor_id in chunk["readers"])
    )


def build(row, body, user):
    state = row.payload
    check(len(body.hops) <= state["max_hops"], "Chain exceeds configured limit")
    path = []
    claims = []
    previous = None
    for h in body.hops:
        fact = normalize(f"{h.entity} {h.edge} {h.target_entity}")
        claims.append(fact)
        evidence = state.get("chunks", {}).get(h.chunk_id)
        if previous and normalize(h.entity) != previous:
            break
        if not accessible(evidence, user) or (h.revision and h.revision != evidence["revision"]):
            break
        lines = {normalize(s) for s in evidence["content"].splitlines()}
        prefix = normalize(f"{h.entity} {h.edge}") + " "
        if fact not in lines or any(s != fact and s.startswith(prefix) for s in lines):
            break
        path.append(h.model_dump() | reference(evidence))
        previous = normalize(h.target_entity)
    claim_matches = claims == [normalize(x) for x in body.claim.split(";")]
    supported = len(path) == len(body.hops) and claim_matches
    if not supported and state["prune_unsupported"]:
        path = []
    audit = {
        "audit_id": uuid4().hex,
        "grounded": supported,
        "grounded_hops": path,
        "claim": body.claim if supported or not state["prune_unsupported"] else None,
        "pruned_claims": int(not supported and state["prune_unsupported"]),
        "backing_ratio": len(path) / len(body.hops),
        "fallback_used": False,
        "sla_met": supported,
    }
    state.setdefault("proofs", []).append(
        {"actor": user.actor_id, "claim_digest": compute_sha256_hex(body.claim), **audit}
    )
    return audit


def history(row, user):
    chunks = row.payload.get("chunks", {})
    items = []
    for audit in row.payload.get("proofs", []):
        if audit["actor"] != user.actor_id:
            continue
        if all(
            accessible(chunks.get(h["chunk_id"]), user)
            and chunks[h["chunk_id"]]["revision"] == h["revision"]
            for h in audit["grounded_hops"]
        ):
            items.append(audit)
        else:
            items.append({"audit_id": audit["audit_id"], "grounded": False, "invalidated": True})
    return {"items": items}


actions = {
    "index-evidence": (Citation, index),
    "revoke-chunk": (Revoke, revoke),
    "build-proof": (Proof, build),
}
views = {"proofs": history}
