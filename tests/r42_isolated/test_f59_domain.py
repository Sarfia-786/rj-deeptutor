import os

FEATURE = "F59"
DATA = {"graph_name": "Edition", "base_nodes": ["A", "B"], "max_delta_layers": 1}


def test_three_way_commit_and_restore(api):
    rid = api.create(DATA)
    main = {"branch_name": "main"}
    new = {"branch_name": "draft"}
    original = api.act(
        rid, "commit", **main, delta_ops=[{"key": "edge", "source": "A", "target": "B"}]
    )
    clone = api.act(rid, "clone-branch", **new)
    assert clone["snapshot_id"] == original["snapshot_id"]
    result = api.act(
        rid, "commit", **new, delta_ops=[{"key": "A", "value": "source"}, {"key": "Z"}]
    )
    assert result["compacted"]
    api.act(rid, "commit", **main, delta_ops=[{"key": "A", "value": "target"}, {"key": "C"}])
    assert api.act(rid, "diff", **new)["conflicts"] == ["A"]
    api.send("POST", rid + "/merge", new, status=409)
    api.send("POST", rid + "/merge", new, actor="bob", status=403)
    api.act(rid, "merge", **new, resolution="source")
    merged = api.act(rid, "snapshot", **main)
    assert set(merged["graph"]) == {"A", "B", "C", "Z", "edge"}
    assert merged["index"]["A"] == [["edge", "B"]] and merged["graph"]["A"]["value"] == "source"
    restored = api.act(rid, "rollback", **main, snapshot_id=original["snapshot_id"])
    for key in ("index_hash", "source_hash"):
        assert original[key] == restored[key]
    assert merged["snapshot_id"] in api.act(rid, "snapshot", **main)["history"]
    assert "Z" in api.act(rid, "snapshot", **new)["graph"]


def test_branch_edges_atomicity(api):
    rid = api.create(DATA | {"default_branch": "text"})
    route = rid + "/clone-branch"
    api.send(
        "POST",
        route,
        {"branch_name": "study", "delta_ops": [{"key": "a", "source": "A", "target": "404"}]},
        status=409,
    )
    assert len(api.send("GET", rid + "/branches")["items"]) == 1
    result = api.act(
        rid, "clone-branch", branch_name="study", delta_ops=[{"key": "B", "op": "delete"}]
    )
    assert result["parent_branch"] == "text"
    assert "B" not in api.act(rid, "snapshot", branch_name="study")["graph"]
    api.send("POST", route, {"branch_name": "study"}, status=409)
    api.send(
        "POST",
        rid + "/rollback",
        {"branch_name": "text", "snapshot_id": result["snapshot_id"]},
        status=404,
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
