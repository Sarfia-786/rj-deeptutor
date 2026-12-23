"""Session-bound tutoring stages. Never store the answer, draft or raw attempt."""

import re
import unicodedata
import uuid

from pydantic import Field

from core.r42_prod_runtime import compute_sha256_hex
from deeptutor.api.r42_domain import Action, Input, Name, Revision, check

STAGES = ("DIAGNOSE", "CONCEPT_NUDGE", "WORKED_ANALOGY", "STEP_SCAFFOLD")


class Create(Input):
    fsm_name: Name
    teacher_lock_no_spoil: bool = True
    frustration_threshold: float = Field(default=0.75, ge=0.3, le=0.99)


class Update(Revision):
    teacher_lock_no_spoil: bool | None = None
    frustration_threshold: float | None = None


class Turn(Action):
    session_id: Name
    problem_prompt: str = Field(min_length=1, max_length=4096)
    final_answer: str = Field(min_length=1, max_length=512)
    student_attempt: str = Field(min_length=1, max_length=2048)
    current_stage_index: int | None = Field(default=None, ge=0, le=3)
    frustration_score: float = Field(default=0.2, ge=0, le=1)


def validate_settings(s, user):
    if not s["teacher_lock_no_spoil"]:
        check(user.has_any_role(("tutor",)), "Teacher permission required", 403)


def check_change(row, s, user):
    if s["teacher_lock_no_spoil"] != row.payload["teacher_lock_no_spoil"]:
        check(user.has_any_role(("tutor",)), "Teacher permission required", 403)


def summary(row, user):
    return {**{k: row.payload[k] for k in Create.model_fields}, "config_sha256": row.payload_sha256}


def clean(s):
    return re.sub(r"[\W_]+", "", unicodedata.normalize("NFKC", s).casefold())


def hint(row, req, user):
    s = row.payload
    key = compute_sha256_hex([user.actor_id, req.session_id])
    fingerprint = compute_sha256_hex([req.problem_prompt, req.final_answer])
    state = s.setdefault("_sessions", {}).setdefault(
        key, {"stage": 0, "task": fingerprint, "attempts": 0}
    )
    check(fingerprint == state["task"], "Start a new session for a different task", 409)
    stage = state["stage"]
    check(req.current_stage_index in (None, stage), "Stage has advanced", 409)
    answer = clean(req.final_answer)
    check(answer, "Answer must include a letter or number")
    repeated = state.get("last") == compute_sha256_hex(clean(req.student_attempt))
    correct = answer == clean(req.student_attempt)
    math_task = bool(re.search(r"[=+*/×÷]", req.problem_prompt))
    high = req.frustration_score >= s["frustration_threshold"]
    prompts = (
        "Identify the unknown and the given quantities."
        if math_task
        else "Which part of the question have you already established?",
        "Which inverse operation would preserve the equality?"
        if math_task
        else "State the rule connecting your evidence to the goal.",
        "Try the same operation on a simpler equation with a different unknown."
        if math_task
        else "Test your rule on a familiar example. What changes?",
        "Undo one operation on both sides, then check by substitution."
        if math_task
        else "Write one inference, cite its premise, then check the conclusion.",
    )
    text = prompts[stage]
    if correct:
        text = "Check your reasoning independently. Which step justifies the result?"
    elif repeated:
        text = "Try another representation. " + text
    elif high:
        text = "Take one small step. " + text
    reveal = stage == 3 and not s["teacher_lock_no_spoil"] and state["attempts"] >= 3
    if reveal:
        text = req.final_answer
    elif answer in clean(text):
        text = "Recheck your assumptions." if answer not in "recheckyourassumptions" else "↻"
    state.update(
        stage=min(3, stage + 1),
        attempts=state["attempts"] + 1,
        last=compute_sha256_hex(clean(req.student_attempt)),
    )
    return dict(
        turn_id=uuid.uuid4().hex,
        session_id=req.session_id,
        stage=STAGES[stage],
        next_stage_index=state["stage"],
        hint_text=text,
        spoiler_blocked=not reveal,
        frustration_escalated=high and not correct,
        attempts=state["attempts"],
        fallback_used=False,
    )


actions = {"next-hint": (Turn, hint)}
