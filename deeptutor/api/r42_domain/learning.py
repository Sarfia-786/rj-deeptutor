"""Cycle-safe prerequisite traversal and student-scoped evidence."""

from collections import defaultdict, deque
from graphlib import CycleError, TopologicalSorter
import time

from deeptutor.api.r42_domain import Input, Name, check


class Edge(Input):
    prerequisite: Name
    concept: Name


def graph(edges):
    parents = defaultdict(set)
    for edge in edges:
        parents[edge["concept"]].add(edge["prerequisite"])
    check(sum(map(len, parents.values())) == len(edges), "Duplicate prerequisites")
    try:
        nodes = list(TopologicalSorter(parents).static_order())
    except CycleError:
        check(False, "Prerequisites must form a DAG")
    return {node: sorted(parents[node]) for node in nodes}


def paths(edges, target):
    parents = graph(edges)
    if parents:
        check(target in parents, "Unknown concept")
    routes = {target: [target]}
    queue = deque([target])
    while queue:
        key = queue.popleft()
        for ancestor in parents.get(key, []):
            if ancestor not in routes:
                routes[ancestor] = routes[key] + [ancestor]
                queue.append(ancestor)
    return routes


def learner(user, requested):
    check(
        requested is None or user.actor_id == requested,
        "Only the signed-in learner can submit attempts",
        403,
    )
    return user.actor_id


def record(scores, concept, correct):
    current = scores.get(concept, {})
    attempts = current.get("attempts", 0) + 1
    strikes = 0 if correct else current.get("strikes", 0) + 1
    return dict(
        attempts=attempts,
        strikes=strikes,
        correct=current.get("correct", 0) + int(correct),
        at=time.time(),
    )
