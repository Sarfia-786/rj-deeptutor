"""Trace repeated learner mistakes to the deepest evidenced prerequisite gap."""

import uuid

from pydantic import Field

from deeptutor.api.r42_domain import Action, Input, Name, Revision, check
from deeptutor.api.r42_domain.learning import Edge, graph, learner, paths, record

PRIVATE = True


class Create(Input):
    graph_name: Name
    edges: list[Edge] = Field(min_length=1, max_length=512)
    max_probes: int = Field(default=3, ge=1, le=3)
    confirmation_strikes: int = Field(default=2, ge=2, le=5)


class Update(Revision):
    edges: list[Edge] | None = None
    max_probes: int | None = None
    confirmation_strikes: int | None = None


class Answer(Action):
    concept: Name
    correct: bool
    learner_id: Name | None = None


class Trace(Action):
    failed_concept: Name
    learner_id: Name | None = None


def validate_settings(s, user):
    graph(s["edges"])


def summary(row, user):
    s = row.payload
    return dict(
        graph_name=s["graph_name"],
        edge_count=len(s["edges"]),
        max_probes=s["max_probes"],
        confirmation_strikes=s["confirmation_strikes"],
        config_sha256=row.payload_sha256,
    )


def attempt(row, req, user):
    learner(user, req.learner_id)
    s = row.payload
    check(req.concept in graph(s["edges"]), "Unknown concept")
    scores = s.setdefault("_scores", {})
    state = record(scores, req.concept, req.correct)
    state["mastery"] = (state["correct"] + 1) / (state["attempts"] + 2)
    scores[req.concept] = state
    return {"concept": req.concept, **state}


def trace(row, req, user):
    who = learner(user, req.learner_id)
    s = row.payload
    scores = s.get("_scores", {})
    target = req.failed_concept
    routes = paths(s["edges"], target)
    check(
        scores.get(target, {}).get("strikes", 0) > 0, "Record the unsuccessful attempt first", 409
    )

    def weak(k):
        return (
            scores.get(k, {}).get("strikes", 0) >= s["confirmation_strikes"]
            and scores[k]["mastery"] < 0.5
        )

    confirmed = weak(target)
    probes = (
        sorted(
            (k for k in routes if k != target),
            key=lambda k: (not weak(k), scores.get(k, {}).get("mastery", 0.5), -len(routes[k]), k),
        )[: s["max_probes"]]
        if confirmed
        else []
    )
    candidates = [k for k in probes if weak(k)]
    gap = max(candidates, key=lambda k: len(routes[k]), default=None)
    if (
        confirmed
        and not gap
        and (
            len(routes) == 1
            or all(scores.get(k, {}).get("mastery", 0) > 0.5 for k in routes if k != target)
        )
    ):
        gap = target
    result = dict(
        trace_id=uuid.uuid4().hex,
        learner_id=who,
        failed_concept=target,
        root_gap_concept=gap,
        backtrace_path=routes.get(gap, []),
        probes_used=len(probes),
        confirmed=bool(gap),
        diagnostic_probes=[
            {
                "concept": k,
                "attempts": scores.get(k, {}).get("attempts", 0),
                "mastery": scores.get(k, {}).get("mastery"),
            }
            for k in probes
        ],
        sla_met=bool(gap) and len(probes) <= 3,
        fallback_used=False,
    )
    s.setdefault("_traces", []).append(result)
    return result


def history(row, user):
    return {"items": row.payload.get("_traces", [])}


actions = {"record-attempt": (Answer, attempt), "backtrace": (Trace, trace)}
views = {"traces": history}
