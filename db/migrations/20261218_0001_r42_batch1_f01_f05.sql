-- R42 Batch 1 (R42-F01 .. R42-F05) Production SQL Migration
-- Idempotent IF NOT EXISTS schema for normalized state, immutable usage ledgers,
-- idempotency deduplication, CloudEvents 1.0 outbox, and hashed API key store.

CREATE TABLE IF NOT EXISTS r42_api_keys (
    key_id TEXT PRIMARY KEY,
    lookup_hash TEXT NOT NULL UNIQUE,
    tenant_id TEXT NOT NULL,
    actor_id TEXT NOT NULL,
    roles_json TEXT NOT NULL,
    revoked INTEGER NOT NULL DEFAULT 0,
    expires_at REAL,
    created_at REAL NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_r42_api_keys_tenant ON r42_api_keys (tenant_id, revoked);

CREATE TABLE IF NOT EXISTS r42_idempotency_keys (
    feature_id TEXT NOT NULL,
    tenant_id TEXT NOT NULL,
    idempotency_key TEXT NOT NULL,
    payload_sha256 TEXT NOT NULL,
    resource_id TEXT NOT NULL,
    created_at REAL NOT NULL,
    PRIMARY KEY (feature_id, tenant_id, idempotency_key)
);

CREATE TABLE IF NOT EXISTS r42_outbox_events (
    event_id TEXT PRIMARY KEY,
    feature_id TEXT NOT NULL,
    tenant_id TEXT NOT NULL,
    resource_id TEXT NOT NULL,
    event_type TEXT NOT NULL,
    cloudevent_json TEXT NOT NULL,
    signature_hmac TEXT NOT NULL,
    created_at REAL NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_r42_outbox_tenant_res
    ON r42_outbox_events (feature_id, tenant_id, resource_id, created_at);

-- R42-F01: Multi-Tenant LightRAG 2.0 Graph Core
CREATE TABLE IF NOT EXISTS rj_deeptutor_core_f01_state_f01 (
    resource_id TEXT PRIMARY KEY,
    tenant_id TEXT NOT NULL,
    actor_id TEXT NOT NULL,
    version INTEGER NOT NULL DEFAULT 1,
    status TEXT NOT NULL DEFAULT 'active',
    payload_json TEXT NOT NULL,
    payload_sha256 TEXT NOT NULL,
    deleted_at REAL,
    created_at REAL NOT NULL,
    updated_at REAL NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_f01_state_tenant
    ON rj_deeptutor_core_f01_state_f01 (tenant_id, deleted_at);

CREATE TABLE IF NOT EXISTS rj_deeptutor_core_f01_usage_ledger (
    ledger_id TEXT PRIMARY KEY,
    tenant_id TEXT NOT NULL,
    actor_id TEXT NOT NULL,
    resource_id TEXT NOT NULL,
    operation TEXT NOT NULL,
    units INTEGER NOT NULL CHECK (units >= 0),
    cost_micro_usd INTEGER NOT NULL CHECK (cost_micro_usd >= 0),
    created_at REAL NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_f01_ledger_tenant
    ON rj_deeptutor_core_f01_usage_ledger (tenant_id, created_at);

-- R42-F02: Ecosystem Graph RAG gRPC/MCP Service
CREATE TABLE IF NOT EXISTS rj_deeptutor_core_f02_state_f02 (
    resource_id TEXT PRIMARY KEY,
    tenant_id TEXT NOT NULL,
    actor_id TEXT NOT NULL,
    version INTEGER NOT NULL DEFAULT 1,
    status TEXT NOT NULL DEFAULT 'active',
    payload_json TEXT NOT NULL,
    payload_sha256 TEXT NOT NULL,
    deleted_at REAL,
    created_at REAL NOT NULL,
    updated_at REAL NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_f02_state_tenant
    ON rj_deeptutor_core_f02_state_f02 (tenant_id, deleted_at);

CREATE TABLE IF NOT EXISTS rj_deeptutor_core_f02_usage_ledger (
    ledger_id TEXT PRIMARY KEY,
    tenant_id TEXT NOT NULL,
    actor_id TEXT NOT NULL,
    resource_id TEXT NOT NULL,
    operation TEXT NOT NULL,
    units INTEGER NOT NULL CHECK (units >= 0),
    cost_micro_usd INTEGER NOT NULL CHECK (cost_micro_usd >= 0),
    created_at REAL NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_f02_ledger_tenant
    ON rj_deeptutor_core_f02_usage_ledger (tenant_id, created_at);

-- R42-F03: R22 Node-Level ReBAC Graph Partitioning
CREATE TABLE IF NOT EXISTS rj_deeptutor_core_f03_state_f03 (
    resource_id TEXT PRIMARY KEY,
    tenant_id TEXT NOT NULL,
    actor_id TEXT NOT NULL,
    version INTEGER NOT NULL DEFAULT 1,
    status TEXT NOT NULL DEFAULT 'active',
    payload_json TEXT NOT NULL,
    payload_sha256 TEXT NOT NULL,
    deleted_at REAL,
    created_at REAL NOT NULL,
    updated_at REAL NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_f03_state_tenant
    ON rj_deeptutor_core_f03_state_f03 (tenant_id, deleted_at);

CREATE TABLE IF NOT EXISTS rj_deeptutor_core_f03_usage_ledger (
    ledger_id TEXT PRIMARY KEY,
    tenant_id TEXT NOT NULL,
    actor_id TEXT NOT NULL,
    resource_id TEXT NOT NULL,
    operation TEXT NOT NULL,
    units INTEGER NOT NULL CHECK (units >= 0),
    cost_micro_usd INTEGER NOT NULL CHECK (cost_micro_usd >= 0),
    created_at REAL NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_f03_ledger_tenant
    ON rj_deeptutor_core_f03_usage_ledger (tenant_id, created_at);

-- R42-F04: R09 Programmatic Math/STEM Video Gen
CREATE TABLE IF NOT EXISTS rj_deeptutor_core_f04_state_f04 (
    resource_id TEXT PRIMARY KEY,
    tenant_id TEXT NOT NULL,
    actor_id TEXT NOT NULL,
    version INTEGER NOT NULL DEFAULT 1,
    status TEXT NOT NULL DEFAULT 'active',
    payload_json TEXT NOT NULL,
    payload_sha256 TEXT NOT NULL,
    deleted_at REAL,
    created_at REAL NOT NULL,
    updated_at REAL NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_f04_state_tenant
    ON rj_deeptutor_core_f04_state_f04 (tenant_id, deleted_at);

CREATE TABLE IF NOT EXISTS rj_deeptutor_core_f04_usage_ledger (
    ledger_id TEXT PRIMARY KEY,
    tenant_id TEXT NOT NULL,
    actor_id TEXT NOT NULL,
    resource_id TEXT NOT NULL,
    operation TEXT NOT NULL,
    units INTEGER NOT NULL CHECK (units >= 0),
    cost_micro_usd INTEGER NOT NULL CHECK (cost_micro_usd >= 0),
    created_at REAL NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_f04_ledger_tenant
    ON rj_deeptutor_core_f04_usage_ledger (tenant_id, created_at);

-- R42-F05: Symbolic SymPy/Lean4 Proof Verifier
CREATE TABLE IF NOT EXISTS rj_deeptutor_core_f05_state_f05 (
    resource_id TEXT PRIMARY KEY,
    tenant_id TEXT NOT NULL,
    actor_id TEXT NOT NULL,
    version INTEGER NOT NULL DEFAULT 1,
    status TEXT NOT NULL DEFAULT 'active',
    payload_json TEXT NOT NULL,
    payload_sha256 TEXT NOT NULL,
    deleted_at REAL,
    created_at REAL NOT NULL,
    updated_at REAL NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_f05_state_tenant
    ON rj_deeptutor_core_f05_state_f05 (tenant_id, deleted_at);

CREATE TABLE IF NOT EXISTS rj_deeptutor_core_f05_usage_ledger (
    ledger_id TEXT PRIMARY KEY,
    tenant_id TEXT NOT NULL,
    actor_id TEXT NOT NULL,
    resource_id TEXT NOT NULL,
    operation TEXT NOT NULL,
    units INTEGER NOT NULL CHECK (units >= 0),
    cost_micro_usd INTEGER NOT NULL CHECK (cost_micro_usd >= 0),
    created_at REAL NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_f05_ledger_tenant
    ON rj_deeptutor_core_f05_usage_ledger (tenant_id, created_at);
