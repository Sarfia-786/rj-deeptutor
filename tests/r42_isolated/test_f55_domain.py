from concurrent.futures import ThreadPoolExecutor
import os
from threading import Barrier

import jsonschema

FEATURE = "F55"
RULE = {"subject_type": "Course", "predicate": "teaches", "object_type": "Skill"}
DATA = {
    "ontology_name": "Academy",
    "allowed_entity_types": ["Course", "Skill"],
    "allowed_predicates": ["teaches"],
    "rules": [RULE],
}
VALID = RULE | {"subject": "Mathematics", "object_value": "Addition"}
BAD = VALID | {"subject_type": "Skill"}


def test_compiler_and_review(api):
    rid = api.create(DATA)
    spec = api.act(rid, "compile")
    validator = jsonschema.Draft202012Validator(spec["schema"])
    assert validator.is_valid(VALID) and not validator.is_valid(BAD)
    report = api.act(rid, "validate-triples", triples=[VALID, BAD], schema_hash=spec["schema_hash"])
    assert report["valid_triples"] == [VALID] and report["validity_ratio"] == 0.5
    qid = report["quarantine_ids"][0]
    route = rid + "/quarantine/" + qid + "/review"
    api.send("GET", rid + "/quarantine", status=403)
    api.send("POST", route, {"decision": "approved"}, status=403)
    api.send("POST", route, {"decision": "approved"}, role="editor", status=422)
    api.send("POST", route, {"decision": "ignore"}, role="editor", status=422)
    ok = api.send("POST", route, {"decision": "approved", "correction": VALID}, role="editor")
    assert ok["approved_triple"] == VALID and ok["triple"] == BAD
    api.send(
        "PUT", rid, {"expected_version": ok["version"], "allowed_predicates": ["teaches", "covers"]}
    )
    api.send(
        "POST",
        rid + "/validate-triples",
        {"schema_hash": spec["schema_hash"], "triples": [VALID]},
        status=409,
    )
    api.send("POST", "", DATA | {"allowed_predicates": ["covers"]}, status=422)


def test_review_race(api):
    rid = api.create(DATA)
    qid = api.act(rid, "validate-triples", triples=[BAD])["quarantine_ids"][0]
    gate = Barrier(2)

    def decide(actor):
        gate.wait(timeout=10)
        result = api.send(
            "POST",
            rid + "/review",
            {"quarantine_id": qid, "decision": "rejected"},
            actor=actor,
            role="editor",
            status=(200, 409),
        )
        return result.get("reviewer")

    with ThreadPoolExecutor(2) as workers:
        results = list(workers.map(decide, ["Fred", "Rose"]))
    (item,) = api.send("GET", rid + "/quarantine", role="admin")["items"]
    assert (
        results.count(None) == 1 and item["reviewer"] in results and item["decision"] == "rejected"
    )
    assert api.send("GET", "/ledger", role="admin")["entry_count"] == 3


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
