"""Copy-on-write graph revisions with immutable ancestry and three-way merges."""

from time import perf_counter
from typing import Literal

from pydantic import AliasChoices, Field

from core.r42_prod_runtime import compute_sha256_hex as digest

from . import Action, Input, Name, Revision, check, owner


class Create(Input):
    graph_name: Name
    default_branch: Name = "main"
    base_nodes: list[Name] = Field(default_factory=list, max_length=5000)
    max_delta_layers: int = Field(5, ge=1, le=50)


class Update(Revision):
    max_delta_layers: int | None = None


class Delta(Input):
    key: Name = Field(validation_alias=AliasChoices("key", "node_id", "id"))
    op: Literal["set", "delete"] = "set"
    value: Name | None = None
    source: Name | None = None
    target: Name | None = None


class Branch(Action):
    branch_name: Name


class Edit(Branch):
    delta_ops: list[Delta] = Field(min_length=1, max_length=1000)
    compact_deltas: bool = False


class Clone(Branch):
    parent_branch: Name | None = None
    delta_ops: list[Delta] = Field(default_factory=list, max_length=1000)
    compact_deltas: bool = False


class Compare(Branch):
    target_branch: Name | None = None


class Merge(Compare):
    resolution: Literal["abort", "source", "target"] = "abort"


class Restore(Branch):
    snapshot_id: Name


def validate_settings(data, user):
    check(len(set(data["base_nodes"])) == len(data["base_nodes"]), "Duplicate base node")


def summary(row, user):
    return {k: row.payload[k] for k in Create.model_fields}


def state(row):
    s = row.payload
    if "heads" not in s:
        root = {k: {"value": k} for k in s["base_nodes"]}
        first = digest(root)
        s["heads"] = {s["default_branch"]: first}
        s["commits"] = {first: {"parents": [], "snapshot": root, "depth": 0, "order": 0}}
    return s


def head(s, name):
    check(name in s["heads"], "Unknown branch", 404)
    return s["heads"][name]


def materialize(s, sid):
    layers = []
    while True:
        commit = s["commits"][sid]
        if "snapshot" in commit:
            graph = commit["snapshot"].copy()
            break
        layers.append(commit["delta"])
        sid = commit["parents"][0]
    for layer in reversed(layers):
        for key, value in layer.items():
            if value is None:
                graph.pop(key, None)
            else:
                graph[key] = value
    return graph


def index(graph):
    result = {key: [] for key, v in graph.items() if "source" not in v}
    for key in sorted(graph):
        v = graph[key]
        if "source" in v:
            check(v["source"] in result and v["target"] in result, "Dangling edge", 409)
            result[v["source"]].append([key, v["target"]])
    return result


def changed(before, after):
    return {
        k: after.get(k)
        for k in sorted(before.keys() | after.keys())
        if before.get(k) != after.get(k)
    }


def save(s, name, parents, before, after, compact=False):
    adjacency = index(after)
    delta = changed(before, after)
    sid = parents[0]
    depth = s["commits"][sid]["depth"] + 1
    compact = compact or (bool(delta) and depth > s["max_delta_layers"])
    if delta or compact or len(parents) > 1:
        seq = len(s["commits"])
        sid = digest([parents, delta, seq])
        data = {"parents": parents, "depth": 0 if compact else depth, "order": seq}
        data.update({"snapshot": after} if compact else {"delta": delta})
        s["commits"][sid] = data
    s["heads"][name] = sid
    return {
        "snapshot_id": sid,
        "branch_name": name,
        "branch_id": digest(name),
        "delta_count": len(delta),
        "compacted": compact,
        "source_hash": digest(after),
        "index_hash": digest(adjacency),
    }


def write(row, body, user):
    start = perf_counter()
    owner(row, user)
    s = state(row)
    name = body.branch_name
    parent = name
    if isinstance(body, Clone):
        check(name not in s["heads"], "Branch already exists", 409)
        parent = body.parent_branch or s["default_branch"]
    sid = head(s, parent)
    before = materialize(s, sid)
    after = before.copy()
    for op in body.delta_ops:
        if op.op == "delete":
            check(op.key in after and not (op.value or op.source or op.target), "Invalid deletion")
            del after[op.key]
        else:
            check(bool(op.source) == bool(op.target), "Supply both edge endpoints")
            after[op.key] = {"value": op.value or op.key}
            if op.source:
                after[op.key].update(source=op.source, target=op.target)
    result = save(s, name, [sid], before, after, body.compact_deltas)
    elapsed = (perf_counter() - start) * 1000
    return result | {
        "parent_branch": parent,
        "clone_ms": elapsed,
        "sla_met": elapsed < 10000,
        "fallback_used": False,
    }


def ancestors(s, sid):
    seen = set()
    pending = [sid]
    while pending:
        current = pending.pop()
        if current in seen:
            continue
        seen.add(current)
        pending.extend(s["commits"][current]["parents"])
    return seen


def compare(row, body, user):
    if isinstance(body, Merge):
        owner(row, user)
    s = state(row)
    target = body.target_branch or s["default_branch"]
    check(target != body.branch_name, "Choose two different branches")
    a, b = head(s, body.branch_name), head(s, target)
    common = ancestors(s, a) & ancestors(s, b)
    base = max(common, key=lambda k: s["commits"][k]["order"])
    source, dest, prior = (materialize(s, k) for k in (a, b, base))
    changes = changed(prior, source)
    conflicts = [k for k in changes if dest.get(k) not in (prior.get(k), source.get(k))]
    result = {
        "base": base,
        "source": a,
        "target": b,
        "changes": changes,
        "conflicts": conflicts,
        "diff": changed(dest, source),
    }
    if not isinstance(body, Merge):
        return result
    check(not conflicts or body.resolution != "abort", "Resolve conflicts returned by diff", 409)
    after = dest.copy()
    for k, v in changes.items():
        if k in conflicts and body.resolution == "target":
            continue
        if v is None:
            after.pop(k, None)
        else:
            after[k] = v
    return result | save(s, target, [b, a], dest, after)


def rollback(row, body, user):
    owner(row, user)
    s = state(row)
    sid = head(s, body.branch_name)
    check(body.snapshot_id in ancestors(s, sid), "Snapshot is not in this branch", 404)
    return save(
        s, body.branch_name, [sid], materialize(s, sid), materialize(s, body.snapshot_id), True
    )


def snapshot(row, body, user):
    s = state(row)
    sid = head(s, body.branch_name)
    graph = materialize(s, sid)
    adjacency = index(graph)
    return {
        "snapshot_id": sid,
        "graph": graph,
        "index": adjacency,
        "source_hash": digest(graph),
        "index_hash": digest(adjacency),
        "history": sorted(ancestors(s, sid), key=lambda k: s["commits"][k]["order"]),
    }


def branches(row, user):
    s = state(row)
    return {
        "items": [
            {
                "branch_name": k,
                "branch_id": digest(k),
                "snapshot_id": v,
                "depth": s["commits"][v]["depth"],
            }
            for k, v in sorted(s["heads"].items())
        ]
    }


actions = {
    "clone-branch": (Clone, write),
    "commit": (Edit, write),
    "snapshot": (Branch, snapshot),
    "diff": (Compare, compare),
    "merge": (Merge, compare),
    "rollback": (Restore, rollback),
}
views = {"branches": branches}
