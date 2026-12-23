"""Traverse only the edges authorised for the verified member."""

from collections import defaultdict
import os
from time import perf_counter
from typing import Literal
import uuid

import httpx
from pydantic import Field

from core.r42_prod_runtime import compute_sha256_hex
from deeptutor.api.r42_domain import Action, Input, Name, Revision, admin, check


class Edge(Input):
    src: Name
    dst: Name
    required_role: Literal["member", "tutor", "editor", "admin", "owner"] = "member"


class Create(Input):
    graph_name: Name
    max_hops: int = Field(default=3, ge=1, le=3)
    degree_cap: int = Field(default=25, ge=1, le=100)
    edges: list[Edge] = Field(min_length=1, max_length=2000)
    authority: Literal["session", "r22"] = "session"


class Update(Revision):
    max_hops: int | None = None
    degree_cap: int | None = None
    edges: list[Edge] | None = None


class Walk(Action):
    start_node: Name
    zed_token: Name | None = None


def validate_settings(s, user):
    check(len(set((e["src"], e["dst"]) for e in s["edges"])) == len(s["edges"]), "Duplicate edge")


def summary(row, user):
    s = row.payload
    return dict(
        graph_name=s["graph_name"],
        max_hops=s["max_hops"],
        degree_cap=s["degree_cap"],
        **(
            {"edge_count": len(s["edges"]), "config_sha256": row.payload_sha256}
            if admin(user)
            else {}
        ),
    )


def authorize(row, user, edges):
    if row.payload["authority"] == "session":
        token = compute_sha256_hex(
            [row.version, row.tenant_id, row.resource_id, user.actor_id, user.roles]
        )
        return token, edges
    url = os.getenv("R42_R22_URL", "")
    key = os.getenv("R42_R22_TOKEN")
    check(url.startswith("https://") and key, "R22 authorization is unavailable", 503)
    try:
        reply = httpx.post(
            url,
            headers={"Authorization": "Bearer " + key},
            timeout=2,
            follow_redirects=False,
            json={
                "tenant_id": row.tenant_id,
                "actor_id": user.actor_id,
                "resource_id": row.resource_id,
                "edges": edges,
                "consistency": "fully_consistent",
            },
        )
        reply.raise_for_status()
        decision = reply.json()
    except (httpx.HTTPError, ValueError):
        check(False, "R22 authorization failed", 503)
    check(isinstance(decision, dict), "Invalid authorization decision", 503)
    token = decision.get("zed_token")
    allowed = decision.get("allowed")
    check(
        isinstance(token, str)
        and 0 < len(token) <= 128
        and isinstance(allowed, list)
        and len(allowed) == len(edges)
        and all(type(v) is bool for v in allowed),
        "Invalid authorization decision",
        503,
    )
    return token, [e for e, ok in zip(edges, allowed, strict=True) if ok]


def walk(row, req, user):
    began = perf_counter()
    s = row.payload
    local = [e for e in s["edges"] if user.has_any_role((e["required_role"],))]
    token, edges = authorize(row, user, local)
    check(req.zed_token in (None, token), "Stale authorization snapshot", 409)
    graph = defaultdict(list)
    for edge in edges:
        graph[edge["src"]].append(edge["dst"])
    visited = {req.start_node}
    frontier = [req.start_node]
    reached = []
    for _ in range(s["max_hops"]):
        following = []
        for n in frontier:
            for child in sorted(graph[n])[: s["degree_cap"]]:
                if child not in visited:
                    visited.add(child)
                    following.append(child)
        reached.extend(following)
        frontier = following
    if s["authority"] == "r22":
        _, latest = authorize(row, user, local)
        check(latest == edges, "Access changed during traversal", 409)
    elapsed = (perf_counter() - began) * 1000
    return dict(
        walk_id=uuid.uuid4().hex,
        zed_token=token,
        reachable_nodes=reached,
        overhead_ms=elapsed,
        fallback_used=False,
        sla_met=elapsed < 10,
    )


actions = {"traverse": (Walk, walk)}


def verify_replay(row, body, user, saved):
    if row.payload["authority"] == "r22":
        latest = walk(row, body, user)
        check(
            latest["reachable_nodes"] == saved["reachable_nodes"],
            "Access changed since the first request",
            409,
        )
