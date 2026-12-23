import os

import pytest

FEATURE = "F42"
DATA = {
    "graph_name": "DAG",
    "edges": [
        {"src": "A", "dst": "B"},
        {"src": "B", "dst": "C"},
        {"src": "A", "dst": "hidden", "weight": 10.0},
    ],
    "restricted_nodes": ["hidden"],
}


def test_filtered_ppr_with_dangling_seed_restart(api):
    rid = api.create(DATA)
    rows = api.act(rid, "query-ppr", seed_nodes=["A"])["ranked_nodes"]
    assert [r["node"] for r in rows] == ["A", "B", "C"]
    assert [r["score"] for r in rows] == pytest.approx(
        [0.85**i / (1 + 0.85 + 0.85**2) for i in range(3)]
    )
    api.send("POST", rid + "/query-ppr", {"seed_nodes": ["hidden"]}, status=404)
    api.send(
        "POST", rid + "/query-ppr", {"seed_nodes": ["A"], "allow_restricted": True}, status=422
    )
    assert "hidden" in str(
        api.send("POST", rid + "/query-ppr", {"seed_nodes": ["A"]}, role="admin")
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


def test_cycle_mass_and_access_change(api):
    rid = api.create(
        DATA
        | {
            "edges": [
                {"src": "A", "dst": "B"},
                {"src": "B", "dst": "A"},
                {"src": "A", "dst": "hidden"},
            ]
        }
    )
    query = {"seed_nodes": ["A"]}
    call = rid + "/query-ppr"
    result = api.send("POST", call, query, idem="rank")
    scores = {r["node"]: r["score"] for r in result["ranked_nodes"]}
    assert scores == pytest.approx({"A": 1 / 1.85, "B": 0.85 / 1.85})
    api.send("PUT", rid, {"expected_version": 1, "restricted_nodes": []}, status=403)
    api.send("PUT", rid, {"expected_version": 1, "restricted_nodes": ["hidden", "A"]}, role="admin")
    api.send("POST", call, query, idem="rank", status=409)
    api.send("POST", call, query, status=404)
