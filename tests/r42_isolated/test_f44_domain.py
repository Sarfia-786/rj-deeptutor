import os

import httpx

FEATURE = "F44"
DATA = {
    "graph_name": "Walk",
    "edges": [
        {"src": "A", "dst": "B"},
        {"src": "B", "dst": "A"},
        {"src": "B", "dst": "H", "required_role": "admin"},
        {"src": "H", "dst": "C"},
    ],
}


def test_walk_cycle_permission_and_freshness(api):
    rid = api.create(DATA)
    out = api.act(rid, "traverse", start_node="A")
    assert out["reachable_nodes"] == ["B"] and "pruned_edges" not in out
    api.send("POST", rid + "/traverse", {"start_node": "A", "caller_roles": ["admin"]}, status=422)
    api.send("POST", rid + "/traverse", {"start_node": "A", "zed_token": "stale"}, status=409)
    assert api.send("POST", rid + "/traverse", {"start_node": "A"}, role="admin")[
        "reachable_nodes"
    ] == ["B", "H", "C"]


def test_external_decision_fails_closed_and_rechecks(api, monkeypatch):
    rid = api.create(DATA | {"authority": "r22"})
    monkeypatch.delenv("R42_R22_URL", raising=False)
    api.send("POST", rid + "/traverse", {"start_node": "A"}, status=503)
    monkeypatch.setenv("R42_R22_URL", "https://policy.invalid/check")
    monkeypatch.setenv("R42_R22_TOKEN", "test")
    decisions = iter([True, False])

    def permission(url, **kw):
        return httpx.Response(
            200,
            request=httpx.Request("POST", url),
            json={"zed_token": "read", "allowed": [next(decisions)] * len(kw["json"]["edges"])},
        )

    monkeypatch.setattr(httpx, "post", permission)
    api.send("POST", rid + "/traverse", {"start_node": "A"}, status=409)
    assert api.send("GET", "/ledger", role="admin")["entry_count"] == 1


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


def test_depth_degree_and_remote_replay(api, monkeypatch):
    edges = [{"src": a, "dst": b} for a, b in ("AX", "AB", "BC", "CD", "DE")]
    rid = api.create(DATA | {"edges": edges, "degree_cap": 1})
    assert api.act(rid, "traverse", start_node="A")["reachable_nodes"] == ["B", "C", "D"]
    remote = api.create(DATA | {"authority": "r22"})
    monkeypatch.setenv("R42_R22_URL", "https://policy.invalid/check")
    monkeypatch.setenv("R42_R22_TOKEN", "integration")
    allow = True

    def permission(url, **kw):
        assert kw["json"]["tenant_id"] == api.tenant and kw["json"]["actor_id"] == "alice"
        return httpx.Response(
            200,
            request=httpx.Request("POST", url),
            json={"zed_token": "v2", "allowed": [allow] * len(kw["json"]["edges"])},
        )

    monkeypatch.setattr(httpx, "post", permission)
    call = remote + "/traverse"
    assert api.send("POST", call, {"start_node": "A"}, idem="key")["reachable_nodes"] == ["B"]
    allow = False
    api.send("POST", call, {"start_node": "A"}, idem="key", status=409)
    assert not api.act(remote, "traverse", start_node="A")["reachable_nodes"]
