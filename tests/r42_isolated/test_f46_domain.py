import os

FEATURE = "F46"
DATA = {
    "resolver_name": "ABC",
    "seed_entities": [
        {"canonical_name": "Alpha", "entity_type": "person", "embedding": [1.0, 0.0]}
    ],
}


def test_delta_type_lock_and_reverse(api):
    rid = api.create(DATA)
    e = {"name": "A", "entity_type": "person", "source_id": "doc", "embedding": [0.98, 0.02]}
    result = api.act(rid, "resolve-delta", incoming_entities=[e, e | {"entity_type": "city"}])
    assert result["merged_count"] == 1
    link = result["decisions"][0]
    assert link["canonical_entity"] == "Alpha"
    assert api.act(rid, "undo-merge", merge_id=link["merge_id"])["canonical_entity"] == "A"
    assert api.send("GET", rid + "/links")["items"][0]["source_id"] == "doc"
    api.send("POST", rid + "/undo-merge", {"merge_id": link["merge_id"]}, status=409)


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


def test_tied_candidates_and_embedding_boundaries(api):
    pair = DATA["seed_entities"] + [DATA["seed_entities"][0] | {"canonical_name": "Alfred"}]
    rid = api.create(DATA | {"seed_entities": pair})
    entry = {"name": "A", "entity_type": "person", "source_id": "doc", "embedding": [1.0, 0.0]}
    dec = api.act(rid, "resolve-delta", incoming_entities=[entry])["decisions"][0]
    assert dec["ambiguous"] and not dec["merged"]
    normal = api.create(DATA)
    edge = entry | {"embedding": [0.88, (1 - 0.88**2) ** 0.5]}
    merged = api.act(normal, "resolve-delta", incoming_entities=[edge])["decisions"][0]
    assert merged["merged"] and merged["canonical_entity"] == "Alpha"
    api.act(normal, "undo-merge", merge_id=merged["merge_id"])
    next_item = api.act(
        normal,
        "resolve-delta",
        incoming_entities=[edge | {"source_id": "other", "name": "Another"}],
    )
    assert next_item["decisions"][0]["canonical_entity"] == "A"
    api.send("POST", normal + "/resolve-delta", {"incoming_entities": [entry]}, status=409)
    api.send(
        "POST",
        normal + "/resolve-delta",
        {"incoming_entities": [entry | {"embedding": [1.0, 0.0, 1.0]}]},
        status=422,
    )
