"""Permission-filtered, degree-normalized personalized PageRank on a stored graph."""

from collections import defaultdict
import math
from time import perf_counter
import uuid

from pydantic import Field

from deeptutor.api.r42_domain import Action, Input, Name, Revision, admin, check


class Edge(Input):
    src: Name
    dst: Name
    weight: float = Field(default=1.0, gt=0, le=10)


class Create(Input):
    graph_name: Name
    damping: float = Field(default=0.85, gt=0.1, lt=0.99)
    edges: list[Edge] = Field(min_length=1, max_length=500)
    restricted_nodes: list[Name] = Field(default_factory=list, max_length=1000)


class Update(Revision):
    damping: float | None = None
    restricted_nodes: list[Name] | None = None
    edges: list[Edge] | None = None


class Query(Action):
    seed_nodes: list[Name] = Field(min_length=1, max_length=20)
    top_k: int = Field(default=5, ge=1, le=25)


def validate_settings(s, user):
    nodes = {e[k] for e in s["edges"] for k in ("src", "dst")}
    check(set(s["restricted_nodes"]) <= nodes, "Unknown restricted node")
    check(len({(e["src"], e["dst"]) for e in s["edges"]}) == len(s["edges"]), "Duplicate edge")


def filtered(s, user):
    hidden = set() if admin(user) else set(s["restricted_nodes"])
    return [e for e in s["edges"] if e["src"] not in hidden and e["dst"] not in hidden]


def summary(row, user):
    s = row.payload
    return {
        "graph_name": s["graph_name"],
        "damping": s["damping"],
        "edge_count": len(filtered(s, user)),
        **(
            {"restricted_count": len(s["restricted_nodes"]), "config_sha256": row.payload_sha256}
            if admin(user)
            else {}
        ),
    }


def rank(edges, seeds, damping):
    graph = defaultdict(dict)
    for edge in edges:
        graph[edge["src"]][edge["dst"]] = edge["weight"]
    sums = {n: math.fsum(row.values()) for n, row in graph.items()}
    base = {n: 1 / len(seeds) for n in seeds}
    current = base
    for _ in range(2500):
        following = defaultdict(float)
        restart = 1 - damping
        for node, weight in current.items():
            if node not in sums:
                restart += damping * weight
            else:
                for target, cost in graph[node].items():
                    following[target] += damping * weight * cost / sums[node]
        for node, w in base.items():
            following[node] += restart * w
        if math.fsum(abs(following[n] - current.get(n, 0)) for n in following) < 1e-10:
            return following
        current = following
    return None


def query(row, req, user):
    start = perf_counter()
    edges = filtered(row.payload, user)
    nodes = {e[k] for e in edges for k in ("src", "dst")}
    seeds = sorted(set(req.seed_nodes))
    check(set(seeds) <= nodes, "Seed unavailable", 404)
    scores = rank(edges, seeds, row.payload["damping"])
    degraded = scores is None
    if degraded:
        scores = defaultdict(float)
        for edge in edges:
            if edge["src"] in seeds:
                scores[edge["dst"]] += edge["weight"]
        total = math.fsum(scores.values())
        scores = (
            {k: v / total for k, v in scores.items()}
            if total
            else {n: 1 / len(seeds) for n in seeds}
        )
    ordered = sorted(scores.items(), key=lambda p: (-p[1], p[0]))
    results = []
    budget = 0
    for node, score in ordered[: req.top_k]:
        cost = len(node.encode()) + 32
        if budget + cost >= 1500:
            break
        results.append({"node": node, "score": score})
        budget += cost
    elapsed = (perf_counter() - start) * 1000
    return dict(
        query_id=uuid.uuid4().hex,
        ranked_nodes=results,
        tokens_estimated=budget,
        latency_ms=elapsed,
        fallback_used=degraded,
        sla_met=elapsed < 180 and not degraded,
    )


actions = {"query-ppr": (Query, query)}


def check_change(row, s, user):
    removed = set(row.payload["restricted_nodes"]) - set(s["restricted_nodes"])
    check(not removed or admin(user), "Only administrators can remove node restrictions", 403)
