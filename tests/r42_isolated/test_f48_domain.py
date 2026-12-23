import os

import pytest

FEATURE = "F48"
DATA = {"curriculum_name": "Analysis", "edges": [{"prerequisite": "A", "concept": "B"}]}


def test_learner_belief_and_target(api):
    rid = api.create(DATA)
    key = rid + "/update-mastery"
    body = {"concept_id": "B", "correct": True}
    result = api.send("POST", key, body, idem="again")
    p = 0.25 * 0.9 / (0.25 * 0.9 + 0.75 * 0.2)
    assert result["p_mastery"] == pytest.approx(p + (1 - p) * 0.18)
    assert result["next_review_days"] == pytest.approx(result["fsrs_stability_days"])
    assert result["prerequisite_mastery"]["A"] > 0.25
    assert api.send("POST", key, body, idem="again") == result
    assert api.send("GET", rid + "/reviews")["items"][0]["due_at"] == result["due_at"]
    api.send("POST", key, body | {"learner_id": "eve"}, status=403)
    assert api.send(actor="eve") == []
    api.send(
        "PUT",
        rid,
        {"expected_version": 2, "edges": DATA["edges"] + [{"prerequisite": "B", "concept": "A"}]},
        status=422,
    )
    for _ in range(4):
        latest = api.act(rid, "update-mastery", concept_id="B", correct=False)
    assert (
        latest["diagnostic_questions_recommended"] == 0
        and latest["p_mastery"] < result["p_mastery"]
    )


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


def test_parallel_answers_are_serialized(api):
    from concurrent.futures import ThreadPoolExecutor

    rid = api.create(DATA)

    def submit(right):
        return api.act(rid, "update-mastery", concept_id="A", correct=right)

    with ThreadPoolExecutor(2) as pool:
        results = sorted(pool.map(submit, [True, False]), key=lambda r: r["attempts"])
    assert [r["diagnostic_questions_recommended"] for r in results] == [4, 3]
    (reviewed,) = api.send("GET", rid + "/reviews")["items"]
    assert reviewed["attempts"] == 2 and reviewed["correct"] == 1
    assert reviewed["due_at"] - reviewed["at"] == pytest.approx(
        results[1]["next_review_days"] * 86400
    )
    assert results[1]["predicted_recall_at_review"] == pytest.approx(0.9)
