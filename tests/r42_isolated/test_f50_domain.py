import os

FEATURE = "F50"
DATA = {"fsm_name": "Hints"}
TURN = {
    "session_id": "task",
    "problem_prompt": "6×7",
    "student_attempt": "35",
    "final_answer": "42",
    "frustration_score": 0.9,
}


def test_hint_order_privacy_and_lock(api):
    rid = api.create(DATA)
    path = rid + "/next-hint"
    first = api.send("POST", path, TURN, idem="one")
    assert first == api.send("POST", path, TURN, idem="one")
    assert first["stage"] == "DIAGNOSE" and first["frustration_escalated"]
    api.send("POST", path, TURN | {"current_stage_index": 0}, status=409)
    api.send("PUT", rid, {"teacher_lock_no_spoil": False, "expected_version": 2}, status=403)
    for stage in ("CONCEPT_NUDGE", "WORKED_ANALOGY", "STEP_SCAFFOLD", "STEP_SCAFFOLD"):
        r = api.send("POST", path, TURN)
        assert r["stage"] == stage and "42" not in r["hint_text"]
    assert api.send("POST", path, TURN, actor="bob")["stage"] == "DIAGNOSE"
    teacher = api.create(DATA | {"teacher_lock_no_spoil": False}, role="tutor")
    for i in range(4):
        r = api.act(teacher, "next-hint", **TURN)
        assert (r["hint_text"] == "42") == (i == 3)


def test_mounted_contract_and_storage(api):
    assert api.client.get(api.path).status_code == 401
    contract = api.send(suffix="/contract")
    assert contract["create"]["$id"] == f"urn:deeptutor:R42-{FEATURE}:v1:create"
    assert contract == api.send(suffix="/contract", prefix=api.alias)
    assert contract["create"]["additionalProperties"] is False
    api.send("POST", "", DATA | {"tenant_id": "other"}, status=422)
    api.send("POST", "", DATA, idem="", status=400)
    rid = api.create(DATA, idem="create")
    assert api.send("POST", "", DATA, idem="create")["resource_id"] == rid[1:]
    assert api.send()[0]["version"] == 1
    assert api.send("GET", rid, prefix=api.alias)["resource_id"] == rid[1:]
    key = next(k for k in DATA if k.endswith("_name"))
    api.send("POST", "", DATA | {key: "changed"}, idem="create", status=409)
    api.send("PUT", rid, {"expected_version": 1}, status=422)
    api.send("PUT", rid, {"expected_version": 1, "status": "unknown"}, status=422)
    assert api.send(school="outside") == []
    api.send("GET", rid, school="other", status=403 if not os.getenv("R42_DATABASE_URL") else 404)
    api.send("PUT", rid, {"status": "paused", "expected_version": 2}, status=409)
    assert api.send("PUT", rid, {"status": "paused", "expected_version": 1})["version"] == 2
    api.send("GET", "/ledger", status=403)
    assert api.send("GET", "/ledger", role="admin")["entry_count"] == 2
    assert "signature_hmac" in api.send("GET", rid + "/stream")
    api.send("DELETE", rid, status=403)
    api.send("DELETE", rid, role="admin")
    api.send("GET", rid, status=410)
    api.send("POST", "", DATA, idem="create", status=410)


def test_competing_turns_and_task_switch(api):
    from concurrent.futures import ThreadPoolExecutor

    rid = api.create(DATA)

    def submit(attempt):
        return api.send(
            "POST",
            rid + "/next-hint",
            TURN | {"current_stage_index": 0, "student_attempt": attempt},
            status=(200, 409),
        )

    with ThreadPoolExecutor(2) as pool:
        answers = list(pool.map(submit, ["40", "41"]))
    assert [a["stage"] for a in answers if "stage" in a] == ["DIAGNOSE"]
    api.send("POST", rid + "/next-hint", TURN | {"final_answer": "99"}, status=409)
    assert api.send("GET", "/ledger", role="admin")["entry_count"] == 2
    assert "student_attempt" not in api.send("GET", rid + "/stream")
