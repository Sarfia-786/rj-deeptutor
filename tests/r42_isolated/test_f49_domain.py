import os

FEATURE = "F49"
DATA = {
    "graph_name": "Diamond",
    "edges": [{"prerequisite": a, "concept": b} for a, b in ("AB", "AC", "BD", "CD")],
}


def test_diamond_requires_evidence(api):
    rid = api.create(DATA)
    api.act(rid, "record-attempt", concept="D", correct=False)
    assert not api.act(rid, "backtrace", failed_concept="D")["confirmed"]
    for k in "DAA":
        api.act(rid, "record-attempt", concept=k, correct=False)
    trace = api.act(rid, "backtrace", failed_concept="D")
    assert trace["backtrace_path"] == ["D", "B", "A"]
    assert trace["confirmed"] and trace["probes_used"] <= 3
    assert api.send("GET", rid + "/traces")["items"][-1]["trace_id"] == trace["trace_id"]
    api.send("GET", rid + "/traces", actor="bob", status=404)
    api.send(
        "PUT",
        rid,
        {"expected_version": 7, "edges": DATA["edges"] + [{"prerequisite": "D", "concept": "A"}]},
        status=422,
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
