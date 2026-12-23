"""Incremental typed entity matching with persistent blocking and reversible links."""

from collections import Counter
import hashlib
import math
from time import perf_counter
import unicodedata

from pydantic import Field

from core.r42_prod_runtime import compute_sha256_hex
from deeptutor.api.r42_domain import Action, Input, Name, Revision, check, owner


class Seed(Input):
    canonical_name: Name
    entity_type: Name
    embedding: list[float] | None = Field(default=None, min_length=2, max_length=2048)


class Create(Input):
    resolver_name: Name
    cosine_threshold: float = Field(default=0.88, ge=0.88, le=1)
    type_lock: bool = True
    seed_entities: list[Seed] = Field(min_length=1, max_length=200)


class Update(Revision):
    cosine_threshold: float | None = None


class Entity(Input):
    name: Name
    entity_type: Name
    source_id: Name
    embedding: list[float] | None = Field(default=None, min_length=2, max_length=2048)


class Resolve(Action):
    incoming_entities: list[Entity] = Field(min_length=1, max_length=100)


class Undo(Action):
    merge_id: Name


def norm(s):
    return " ".join(unicodedata.normalize("NFKC", s).casefold().split())


def vector(name, embedding):
    text = " " + norm(name) + " "
    grams = Counter(text[i : i + 3] for i in range(len(text) - 2))
    values = grams if not embedding else {str(i): x for i, x in enumerate(embedding)}
    length = math.hypot(*values.values())
    check(math.isfinite(length) and length > 0, "Invalid embedding")
    return {k: v / length for k, v in values.items()}


def blocks(name, kind, vec):
    text = norm(name)
    grams = {text[i : i + 2] for i in range(max(1, len(text) - 1))}
    keys = ["name:" + text, "prefix:" + text[:2]]
    for seed in range(8):
        keys.append(
            "hash:" + min(hashlib.blake2s((str(seed) + g).encode()).hexdigest()[:10] for g in grams)
        )
    keys.extend("axis:" + i for i in sorted(vec, key=lambda i: -abs(vec[i]))[:4])
    return [compute_sha256_hex([norm(kind), k])[:20] for k in keys]


def validate_settings(s, user):
    check(s["type_lock"], "Cross-type merges are forbidden")
    seeds = s["seed_entities"]
    check(
        len({(norm(e["canonical_name"]), norm(e["entity_type"])) for e in seeds}) == len(seeds),
        "Duplicate seed",
    )
    check(len({len(e["embedding"] or []) for e in seeds}) == 1, "Mismatched dimensions")
    for e in seeds:
        vector(e["canonical_name"], e["embedding"])


def summary(row, user):
    s = row.payload
    return dict(
        resolver_name=s["resolver_name"],
        cosine_threshold=s["cosine_threshold"],
        type_lock=True,
        seed_count=len(s["seed_entities"]),
        config_sha256=row.payload_sha256,
    )


def index(s, name, kind, embedding):
    uid = compute_sha256_hex([norm(name), norm(kind)])
    if uid not in s["_entities"]:
        vec = vector(name, embedding)
        s["_entities"][uid] = dict(name=name, kind=kind, vector=vec)
        for b in blocks(name, kind, vec):
            s["_blocks"].setdefault(b, []).append(uid)
    return uid


def resolve(row, req, user):
    owner(row, user)
    clock = perf_counter()
    s = row.payload
    if "_entities" not in s:
        s.update(_entities={}, _links={}, _blocks={})
        for seed in s["seed_entities"]:
            index(s, seed["canonical_name"], seed["entity_type"], seed.get("embedding"))
    results = []
    for e in req.incoming_entities:
        check(
            len(e.embedding or []) == len(s["seed_entities"][0].get("embedding") or []),
            "Mismatched dimensions",
        )
        uid = compute_sha256_hex([e.source_id, norm(e.name), norm(e.entity_type)])
        existing = s["_links"].get(uid)
        if existing:
            check(
                existing["input_hash"] == compute_sha256_hex(e.model_dump()), "Source changed", 409
            )
            results.append(existing)
            continue
        query = vector(e.name, e.embedding)
        candidates = {
            i for key in blocks(e.name, e.entity_type, query) for i in s["_blocks"].get(key, [])
        }
        matches = []
        for i in candidates:
            candidate = s["_entities"][i]
            if norm(candidate["kind"]) != norm(e.entity_type):
                continue
            score = math.fsum(x * candidate["vector"].get(k, 0) for k, x in query.items())
            matches.append((min(1, score), i))
        matches.sort(reverse=True)
        score, best = matches[0] if matches else (0, None)
        tied = len(matches) > 1 and math.isclose(score, matches[1][0], abs_tol=1e-10)
        merged = not tied and score >= s["cosine_threshold"]
        chosen = best if merged else index(s, e.name, e.entity_type, e.embedding)
        item = dict(
            merge_id=uid,
            incoming_entity=e.name,
            entity_type=e.entity_type,
            source_id=e.source_id,
            canonical_entity=s["_entities"][chosen]["name"],
            cosine_similarity=score,
            merged=merged,
            ambiguous=tied,
            input_hash=compute_sha256_hex(e.model_dump()),
        )
        if merged:
            s.setdefault("_originals", {})[uid] = e.embedding
        s["_links"][uid] = item
        results.append(item)
    count = sum(r["merged"] for r in results)
    ms = (perf_counter() - clock) * 1000
    return dict(
        decisions=results,
        merged_count=count,
        new_count=len(results) - count,
        elapsed_ms=ms,
        sla_met=ms < 500,
        fallback_used=False,
    )


def undo(row, req, user):
    owner(row, user)
    link = row.payload.get("_links", {}).get(req.merge_id)
    check(link, "Merge not found", 404)
    check(link["merged"], "No active merge", 409)
    index(
        row.payload,
        link["incoming_entity"],
        link["entity_type"],
        row.payload["_originals"].pop(req.merge_id),
    )
    link.update(
        previous_entity=link["canonical_entity"],
        canonical_entity=link["incoming_entity"],
        merged=False,
        reversed=True,
    )
    return link


def links(row, user):
    owner(row, user)
    return {"items": list(row.payload.get("_links", {}).values())}


actions = {"resolve-delta": (Resolve, resolve), "undo-merge": (Undo, undo)}
views = {"links": links}
