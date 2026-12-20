-- R42 Batch 3 (R42-F11 .. R42-F15) Production SQL Migration
-- Idempotent IF NOT EXISTS schema for normalized state & immutable usage ledgers.

-- R42-F11: R07 Telemetry, Error & Usage Metering Hook
CREATE TABLE IF NOT EXISTS rj_deeptutor_telemetry_slo_windows_f11 (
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
CREATE INDEX IF NOT EXISTS idx_f11_state_tenant
    ON rj_deeptutor_telemetry_slo_windows_f11 (tenant_id, deleted_at);

CREATE TABLE IF NOT EXISTS rj_deeptutor_telemetry_f11_usage_ledger (
    ledger_id TEXT PRIMARY KEY,
    tenant_id TEXT NOT NULL,
    actor_id TEXT NOT NULL,
    resource_id TEXT NOT NULL,
    operation TEXT NOT NULL,
    units INTEGER NOT NULL CHECK (units >= 0),
    cost_micro_usd INTEGER NOT NULL CHECK (cost_micro_usd >= 0),
    created_at REAL NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_f11_ledger_tenant
    ON rj_deeptutor_telemetry_f11_usage_ledger (tenant_id, created_at);

-- R42-F12: Typed MCP Server & Tool-Schema Contract
CREATE TABLE IF NOT EXISTS rj_deeptutor_mcp_tool_invocations_f12 (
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
CREATE INDEX IF NOT EXISTS idx_f12_state_tenant
    ON rj_deeptutor_mcp_tool_invocations_f12 (tenant_id, deleted_at);

CREATE TABLE IF NOT EXISTS rj_deeptutor_mcp_f12_usage_ledger (
    ledger_id TEXT PRIMARY KEY,
    tenant_id TEXT NOT NULL,
    actor_id TEXT NOT NULL,
    resource_id TEXT NOT NULL,
    operation TEXT NOT NULL,
    units INTEGER NOT NULL CHECK (units >= 0),
    cost_micro_usd INTEGER NOT NULL CHECK (cost_micro_usd >= 0),
    created_at REAL NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_f12_ledger_tenant
    ON rj_deeptutor_mcp_f12_usage_ledger (tenant_id, created_at);

-- R42-F13: R03 CloudEvents & Durable Workflow Bridge
CREATE TABLE IF NOT EXISTS rj_deeptutor_cloudevents_outbox_f13 (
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
CREATE INDEX IF NOT EXISTS idx_f13_state_tenant
    ON rj_deeptutor_cloudevents_outbox_f13 (tenant_id, deleted_at);

CREATE TABLE IF NOT EXISTS rj_deeptutor_cloudevents_f13_usage_ledger (
    ledger_id TEXT PRIMARY KEY,
    tenant_id TEXT NOT NULL,
    actor_id TEXT NOT NULL,
    resource_id TEXT NOT NULL,
    operation TEXT NOT NULL,
    units INTEGER NOT NULL CHECK (units >= 0),
    cost_micro_usd INTEGER NOT NULL CHECK (cost_micro_usd >= 0),
    created_at REAL NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_f13_ledger_tenant
    ON rj_deeptutor_cloudevents_f13_usage_ledger (tenant_id, created_at);

-- R42-F14: R24 Hybrid Lexical-Vector Search Adapter
CREATE TABLE IF NOT EXISTS rj_deeptutor_search_sync_checkpoints_f14 (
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
CREATE INDEX IF NOT EXISTS idx_f14_state_tenant
    ON rj_deeptutor_search_sync_checkpoints_f14 (tenant_id, deleted_at);

CREATE TABLE IF NOT EXISTS rj_deeptutor_search_f14_usage_ledger (
    ledger_id TEXT PRIMARY KEY,
    tenant_id TEXT NOT NULL,
    actor_id TEXT NOT NULL,
    resource_id TEXT NOT NULL,
    operation TEXT NOT NULL,
    units INTEGER NOT NULL CHECK (units >= 0),
    cost_micro_usd INTEGER NOT NULL CHECK (cost_micro_usd >= 0),
    created_at REAL NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_f14_ledger_tenant
    ON rj_deeptutor_search_f14_usage_ledger (tenant_id, created_at);

-- R42-F15: Automated Contract, Load & Regression CI Suite
CREATE TABLE IF NOT EXISTS rj_deeptutor_ci_quality_snapshots_f15 (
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
CREATE INDEX IF NOT EXISTS idx_f15_state_tenant
    ON rj_deeptutor_ci_quality_snapshots_f15 (tenant_id, deleted_at);

CREATE TABLE IF NOT EXISTS rj_deeptutor_ci_f15_usage_ledger (
    ledger_id TEXT PRIMARY KEY,
    tenant_id TEXT NOT NULL,
    actor_id TEXT NOT NULL,
    resource_id TEXT NOT NULL,
    operation TEXT NOT NULL,
    units INTEGER NOT NULL CHECK (units >= 0),
    cost_micro_usd INTEGER NOT NULL CHECK (cost_micro_usd >= 0),
    created_at REAL NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_f15_ledger_tenant
    ON rj_deeptutor_ci_f15_usage_ledger (tenant_id, created_at);
