"""Regression checks shared by all mounted domain commands."""

from concurrent.futures import ThreadPoolExecutor
import secrets
from threading import Barrier
from types import SimpleNamespace

import pytest

from core.r42_actions import Command, Operations
from core.r42_features import FEATURES
from core.r42_prod_runtime import R42DomainError
from deeptutor.api.r42_domain.learning import learner, paths, record


def test_transaction_replay_restart_and_abort(tmp_path, monkeypatch):
    monkeypatch.delenv("R42_DATABASE_URL", raising=False)
    monkeypatch.setenv("R42_EVENT_SIGNING_SECRET", secrets.token_hex(32))
    feature = FEATURES["R42-F42"]

    def connect():
        return Operations(
            feature_id="R42-F42",
            state_table=feature.state,
            ledger_table=feature.ledger,
            event_type="graph.edited",
            source_uri=feature.path,
            db_path=str(tmp_path / "ops.db"),
        )

    who = {"tenant_id": "t", "actor_id": "a", "idempotency_key": "first", "payload": {"count": 0}}
    command = Command("increment", "once", "a", ("member",), 1)
    barrier = Barrier(2)

    def write(row):
        row.payload["count"] += 1
        return {"new": row.payload["count"]}

    def worker(db):
        barrier.wait(timeout=10)
        row, created = db.create(**who)
        return created, db.apply("t", row.resource_id, command, {}, write)

    left, right = connect(), connect()
    with ThreadPoolExecutor(2) as pool:
        a, b = pool.map(worker, [left, right])
    assert a[0] != b[0] and a[1] == b[1] and a[1]["new"] == 1
    left.close()
    right.close()
    db = connect()
    rid = a[1]["resource_id"]
    assert db.apply("t", rid, command, {}, write) == a[1]
    for actor, body in [("a", {"delta": 5}), ("b", {})]:
        with pytest.raises(R42DomainError) as conflict:
            db.apply(
                "t",
                rid,
                Command("increment", "once", actor, ("member",), 1),
                body,
                write,
                private=True,
            )
        assert conflict.value.status_code == (404 if actor == "b" else 409)
    with pytest.raises(R42DomainError, match="changed"):
        db.apply("t", rid, Command("increment", "again", "a", ("member",), 1), {}, write)
    monkeypatch.delenv("R42_EVENT_SIGNING_SECRET")
    with pytest.raises(R42DomainError, match="independent"):
        db.apply("t", rid, Command("increment", "again", "a", ("member",), 2), {}, write)
    assert db.get(tenant_id="t", resource_id=rid).payload == {"count": 1}
    assert db.ledger_summary(tenant_id="t")["entry_count"] == 2
    with db.transaction("t") as c:
        assert c.execute("SELECT COUNT(*) FROM r42_operation_receipts").fetchone()[0] == 1
        assert c.execute("SELECT COUNT(*) FROM r42_outbox_events").fetchone()[0] == 2
    db.close()


def test_prerequisite_integrity_and_learner_boundary():
    edges = [{"prerequisite": a, "concept": b} for a, b in ("AB", "BC", "AC")]
    assert paths(edges, "C") == {"A": ["C", "A"], "B": ["C", "B"], "C": ["C"]}
    for e in [edges[0], {"prerequisite": "C", "concept": "A"}]:
        with pytest.raises(R42DomainError):
            paths(edges + [e], "C")
    user = SimpleNamespace(actor_id="a")
    assert learner(user, None) == "a"
    with pytest.raises(R42DomainError):
        learner(user, "b")
    scores = {"A": record({}, "A", False)}
    assert scores["A"]["strikes"] == 1
    assert record(scores, "A", True)["strikes"] == 0
