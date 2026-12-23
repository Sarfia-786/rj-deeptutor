"""Use Bayesian evidence and a spaced repetition forgetting curve per learner."""

import math

from pydantic import Field

from core.r42_prod_runtime import compute_sha256_hex
from deeptutor.api.r42_domain import Action, Input, Name, Revision
from deeptutor.api.r42_domain.learning import Edge, graph, learner, paths, record

PRIVATE = True


class Create(Input):
    curriculum_name: Name
    edges: list[Edge] = Field(default_factory=list, max_length=512)
    target_retention: float = Field(default=0.9, ge=0.75, le=0.98)
    p_init: float = Field(default=0.25, gt=0.01, lt=0.95)
    p_transit: float = Field(default=0.18, gt=0.01, lt=0.95)
    p_slip: float = Field(default=0.1, gt=0.01, lt=0.45)
    p_guess: float = Field(default=0.2, gt=0.01, lt=0.45)


class Update(Revision):
    target_retention: float | None = None
    edges: list[Edge] | None = None


class Attempt(Action):
    learner_id: Name | None = None
    concept_id: Name
    correct: bool


def validate_settings(s, user):
    graph(s["edges"])


def summary(row, user):
    return {
        **{
            k: row.payload[k]
            for k in ("curriculum_name", "target_retention", "p_init", "p_transit")
        },
        "config_sha256": row.payload_sha256,
    }


def posterior(s, prior, right):
    likelihood = 1 - s["p_slip"] if right else s["p_slip"]
    other = s["p_guess"] if right else 1 - s["p_guess"]
    known = prior * likelihood / (prior * likelihood + (1 - prior) * other)
    return known + (1 - known) * s["p_transit"]


def schedule(previous, now, correct, target):
    # FSRS-4.5 retention function and binary Again/Good stability updates.
    stability = previous.get("stability")
    difficulty = previous.get("difficulty", 5.0)
    if stability is None:
        stability = 3.173 if correct else 0.4
    else:
        elapsed = max(0, now - previous["at"]) / 86400
        recall = (1 + 19 / 81 * elapsed / stability) ** -0.5
        if correct:
            growth = (
                math.exp(1.54575)
                * (11 - difficulty)
                * stability ** (-0.1192)
                * math.expm1(1.01925 * (1 - recall))
            )
            stability *= 1 + growth
        else:
            stability = min(
                stability,
                1.9395
                * difficulty ** (-0.11)
                * ((stability + 1) ** 0.29605 - 1)
                * math.exp(2.2698 * (1 - recall)),
            )
    difficulty = max(1, min(10, 0.99 * (difficulty + (0 if correct else 1.72)) + 0.05))
    stability = max(0.01, min(stability, 3650.0))
    interval = stability * 81 / 19 * (target**-2 - 1)
    return stability, difficulty, interval


def update(row, req, user):
    who = learner(user, req.learner_id)
    s = row.payload
    key = req.concept_id
    routes = paths(s.get("edges", []), key)
    scores = s.setdefault("_scores", {})
    prev = scores.get(key, {})
    state = record(scores, key, req.correct)
    value = posterior(s, prev.get("mastery", s["p_init"]), req.correct)
    stability, difficulty, days = schedule(prev, state["at"], req.correct, s["target_retention"])
    state.update(
        stability=stability, difficulty=difficulty, mastery=value, due_at=state["at"] + 86400 * days
    )
    scores[key] = state
    propagated = {}
    for ancestor, path in routes.items():
        if ancestor == key:
            continue
        item = scores.setdefault(ancestor, {})
        prior = item.get("mastery", s["p_init"])
        # Indirect evidence carries less weight than a direct observation.
        item["mastery"] = prior + (posterior(s, prior, req.correct) - prior) * 0.5 ** (
            len(path) - 1
        )
        propagated[ancestor] = item["mastery"]
    left = max(0, 5 - sum(item.get("attempts", 0) for item in scores.values()))
    return dict(
        state_id=compute_sha256_hex([row.resource_id, who, key]),
        learner_id=who,
        concept_id=key,
        p_mastery=value,
        fsrs_stability_days=stability,
        next_review_days=days,
        due_at=state["due_at"],
        predicted_recall_at_review=(1 + 19 / 81 * days / stability) ** -0.5,
        diagnostic_questions_recommended=left,
        attempts=state["attempts"],
        prerequisite_mastery=propagated,
        fallback_used=False,
    )


def reviews(row, user):
    scores = row.payload.get("_scores", {})
    return {
        "items": sorted(
            [dict(concept_id=k, **v) for k, v in scores.items() if "due_at" in v],
            key=lambda x: x["due_at"],
        )
    }


actions = {"update-mastery": (Attempt, update)}
views = {"reviews": reviews}
