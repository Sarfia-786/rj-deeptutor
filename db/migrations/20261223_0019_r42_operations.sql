-- Persist action results with the same commit as state, usage and outbox.
CREATE TABLE IF NOT EXISTS r42_operation_receipts (
    tenant_id TEXT NOT NULL,
    feature_id TEXT NOT NULL,
    resource_id TEXT NOT NULL,
    actor_id TEXT NOT NULL,
    key_hash TEXT NOT NULL,
    request_hash TEXT NOT NULL,
    result_json TEXT NOT NULL,
    version INTEGER NOT NULL,
    created_at REAL NOT NULL,
    PRIMARY KEY (tenant_id, feature_id, resource_id, actor_id, key_hash)
);
