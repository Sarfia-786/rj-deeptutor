from concurrent.futures import ThreadPoolExecutor
import os

FEATURE = "F45"
DATA = {"store_name": "Time"}
FACT = {"subject": "A", "predicate": "is", "object_value": "old", "doc_mtime": 1.0}


def test_history_boundaries_replay(api):
    rid = api.create(DATA)
    first = api.send("POST", rid + "/ingest-fact", FACT, idem="first")
    assert first == api.send("POST", rid + "/ingest-fact", FACT, idem="first")
    assert first["fallback_used"]
    api.act(rid, "ingest-fact", **(FACT | {"valid_from": 2, "valid_to": 5, "object_value": "new"}))
    for at, value in [(1, "old"), (2, "new"), (5, "old")]:
        assert (
            api.act(rid, "time-travel", subject="A", as_of=at)["facts"][0]["object_value"] == value
        )
    assert (
        api.act(rid, "time-travel", subject="A", as_of=2, known_at=first["ingested_at"])["facts"][
            0
        ]["object_value"]
        == "old"
    )
    assert len(api.send("GET", rid + "/history")["items"]) == 2


def test_strict_conflicts(api):
    rid = api.create(DATA | {"conflict_policy": "strict_reject"})
    with ThreadPoolExecutor(2) as pool:
        results = list(
            pool.map(
                lambda _: api.send("POST", rid + "/ingest-fact", FACT, status=(200, 409)), range(2)
            )
        )
    assert sum("ingested_at" in r for r in results) == 1
    api.send("POST", rid + "/ingest-fact", FACT, status=409)
    assert len(api.send("GET", rid + "/history")["items"]) == 1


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
