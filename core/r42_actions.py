"""Serialise one feature operation, its receipt, debit and signed audit event."""

from dataclasses import dataclass
import hashlib
import json
import time

from core.r42_prod_runtime import (
    R42DomainError,
    SQLiteR42FeatureRepository,
    canonical_json,
    compute_sha256_hex,
)


@dataclass(frozen=True)
class Command:
    name: str
    key: str
    actor: str
    roles: tuple[str, ...]
    expected_version: int | None = None


def invalid(message: str, code: int = 422):
    raise R42DomainError(code, "OPERATION_REJECTED", message)


def check_size(data: dict) -> str:
    text = canonical_json(data)
    if len(text.encode()) > 2_000_000:
        invalid("Record exceeds the two megabyte limit", 413)
    return text


class Operations(SQLiteR42FeatureRepository):
    def apply(self, tenant, rid, command, inputs, operation, *, private=False, verify_replay=None):
        """The callback mutates the transaction-local payload and returns a JSON result."""
        if not command.key.strip() or len(command.key) > 255:
            invalid("A valid Idempotency-Key is required", 400)
        self.circuit_breaker.check(tenant)
        self.rate_limiter.consume(tenant)
        key = hashlib.sha256(command.key.encode()).hexdigest()
        digest = compute_sha256_hex([command.name, command.roles, command.expected_version, inputs])
        identity = (tenant, self.feature_id, rid, command.actor, key)
        with self.transaction(tenant, write=True) as db:
            row = db.execute(
                self._sql(
                    "SELECT * FROM {state} WHERE tenant_id=? AND resource_id=?", lock_row=True
                ),
                (tenant, rid),
            ).fetchone()
            if not row or (private and row["actor_id"] != command.actor):
                invalid("Record not found", 404)
            if row["deleted_at"] is not None:
                invalid("Deleted record", 410)
            item = self._row_to_resource(row)
            receipt = db.execute(
                """SELECT result_json,request_hash,version FROM r42_operation_receipts
                WHERE tenant_id=? AND feature_id=? AND resource_id=? AND actor_id=? AND key_hash=?""",
                identity,
            ).fetchone()
            if receipt:
                if receipt["request_hash"] != digest or receipt["version"] != item.version:
                    invalid("The operation key or record revision has changed", 409)
                saved = json.loads(receipt["result_json"])
                if verify_replay is not None:
                    verify_replay(item, saved)
                return saved
            if command.expected_version is not None and item.version != command.expected_version:
                invalid("The record changed", 409)
            if item.status != "active":
                invalid("Inactive record", 409)
            result = operation(item)
            payload = check_size(item.payload)
            now = time.time()
            version = item.version
            payload_hash = compute_sha256_hex(item.payload)
            if payload_hash != item.payload_sha256:
                version += 1
                changed = db.execute(
                    self._sql("""UPDATE {state} SET payload_json=?,payload_sha256=?,updated_at=?,version=?
                WHERE tenant_id=? AND resource_id=? AND version=? AND deleted_at IS NULL"""),
                    (payload, payload_hash, now, version, tenant, rid, item.version),
                )
                if changed.rowcount != 1:
                    invalid("Concurrent update", 409)
            response = {**result, "resource_id": rid, "tenant_id": tenant, "version": version}
            encoded = check_size(response)
            db.execute(
                """INSERT INTO r42_operation_receipts
            (tenant_id,feature_id,resource_id,actor_id,key_hash,request_hash,result_json,version,created_at)
            VALUES (?,?,?,?,?,?,?,?,?)""",
                (*identity, digest, encoded, version, now),
            )
            self._append_ledger_locked(
                db,
                tenant_id=tenant,
                resource_id=rid,
                actor_id=command.actor,
                operation=command.name,
                units=1,
                cost_micro_usd=0,
            )
            self._emit_outbox_locked(
                db,
                tenant_id=tenant,
                resource_id=rid,
                action=command.name,
                data={
                    "version": version,
                    "request_hash": digest,
                    "result_hash": compute_sha256_hex(response),
                },
            )
            return response
