import os

FEATURE = "F54"
DATA = {"chain_name": "Transport"}
PATH = {
    "claim": "A joins B; B joins C",
    "hops": [
        {"entity": a, "edge": "joins", "target_entity": b, "chunk_id": a} for a, b in ("AB", "BC")
    ],
}


def test_citation_permissions_and_revocation(api):
    rid = api.create(DATA)
    call = rid + "/build-proof"
    assert not api.act(rid, "build-proof", **PATH)["grounded"]
    for a, b in ("AB", "BC"):
        api.act(
            rid,
            "index-evidence",
            source_id="map",
            chunk_id=a,
            content=f"{a} joins {b}.",
            readers=["alice"],
        )
    ok = api.send("POST", call, PATH, idem="proof")
    assert ok["grounded"] and [v["source_id"] for v in ok["grounded_hops"]] == ["map", "map"]
    assert api.send("POST", call, PATH, idem="proof") == ok
    assert not api.send("POST", call, PATH, actor="bob")["grounded_hops"]
    assert not api.act(rid, "build-proof", **(PATH | {"claim": "A joins Z"}))["claim"]
    api.send("POST", rid + "/revoke-chunk", {"chunk_id": "B"}, actor="bob", status=403)
    api.act(rid, "revoke-chunk", chunk_id="B")
    assert api.act(rid, "build-proof", **PATH)["pruned_claims"] == 1
    assert api.send("GET", rid + "/proofs")["items"][1] == {
        "audit_id": ok["audit_id"],
        "grounded": False,
        "invalidated": True,
    }
    api.send("POST", call, PATH, idem="proof", status=409)


def test_contradiction_and_revision(api):
    rid = api.create(DATA | {"prune_unsupported": False})
    api.act(rid, "index-evidence", source_id="map", chunk_id="A", content="A joins B")
    api.act(rid, "index-evidence", source_id="map", chunk_id="B", content="B joins C\nB joins D")
    result = api.act(rid, "build-proof", **PATH)
    assert not result["grounded"] and result["backing_ratio"] == 0.5
    api.act(
        rid,
        "index-evidence",
        source_id="map",
        chunk_id="B",
        content="B joins C",
        expected_version=result["version"],
    )
    stale = PATH | {"hops": [PATH["hops"][0], PATH["hops"][1] | {"revision": 3}]}
    assert not api.act(rid, "build-proof", **stale)["grounded"]
    assert api.act(rid, "build-proof", **PATH)["grounded"]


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
