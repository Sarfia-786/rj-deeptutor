-- R42 Batch 4 (R42-F16 .. R42-F20) Complete 100% Production SQL Migration
-- Idempotent IF NOT EXISTS schema for normalized state, immutable usage ledgers,
-- frozen OpenAPI/gRPC SDK contracts, storage partition backup snapshots,
-- AES-256-GCM zero-knowledge vault envelopes, onboarding import jobs,
-- and Stripe/windowed usage metering events.

-- R42-F16: Frozen v1.0 OpenAPI/gRPC & Typed Client SDKs
CREATE TABLE IF NOT EXISTS rj_deeptutor_api_key_grants_f16 (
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
CREATE INDEX IF NOT EXISTS idx_f16_state_tenant
    ON rj_deeptutor_api_key_grants_f16 (tenant_id, deleted_at);

CREATE TABLE IF NOT EXISTS rj_deeptutor_api_f16_usage_ledger (
    ledger_id TEXT PRIMARY KEY,
    tenant_id TEXT NOT NULL,
    actor_id TEXT NOT NULL,
    resource_id TEXT NOT NULL,
    operation TEXT NOT NULL,
    units INTEGER NOT NULL CHECK (units >= 0),
    cost_micro_usd INTEGER NOT NULL CHECK (cost_micro_usd >= 0),
    created_at REAL NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_f16_ledger_tenant
    ON rj_deeptutor_api_f16_usage_ledger (tenant_id, created_at);

CREATE TABLE IF NOT EXISTS r42_f16_frozen_contracts (
    contract_id TEXT PRIMARY KEY,
    tenant_id TEXT NOT NULL,
    resource_id TEXT NOT NULL,
    sdk_version TEXT NOT NULL,
    target_language TEXT NOT NULL,
    schema_sha256 TEXT NOT NULL,
    artifact_json TEXT NOT NULL,
    created_at REAL NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_f16_contracts_tenant
    ON r42_f16_frozen_contracts (tenant_id, resource_id, created_at);

-- R42-F17: Postgres/Object-Store Partitioning & Backup
CREATE TABLE IF NOT EXISTS rj_deeptutor_storage_partition_catalog_f17 (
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
CREATE INDEX IF NOT EXISTS idx_f17_state_tenant
    ON rj_deeptutor_storage_partition_catalog_f17 (tenant_id, deleted_at);

CREATE TABLE IF NOT EXISTS rj_deeptutor_storage_f17_usage_ledger (
    ledger_id TEXT PRIMARY KEY,
    tenant_id TEXT NOT NULL,
    actor_id TEXT NOT NULL,
    resource_id TEXT NOT NULL,
    operation TEXT NOT NULL,
    units INTEGER NOT NULL CHECK (units >= 0),
    cost_micro_usd INTEGER NOT NULL CHECK (cost_micro_usd >= 0),
    created_at REAL NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_f17_ledger_tenant
    ON rj_deeptutor_storage_f17_usage_ledger (tenant_id, created_at);

CREATE TABLE IF NOT EXISTS r42_f17_backup_snapshots (
    backup_id TEXT PRIMARY KEY,
    tenant_id TEXT NOT NULL,
    resource_id TEXT NOT NULL,
    partition_name TEXT NOT NULL,
    row_count INTEGER NOT NULL CHECK (row_count >= 0),
    manifest_sha256 TEXT NOT NULL,
    storage_uri TEXT NOT NULL,
    status TEXT NOT NULL,
    created_at REAL NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_f17_backups_tenant
    ON r42_f17_backup_snapshots (tenant_id, resource_id, created_at);

-- R42-F18: R08 Zero-Knowledge E2EE Sensitive Vault Mode
CREATE TABLE IF NOT EXISTS rj_deeptutor_security_audit_ledger_f18 (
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
CREATE INDEX IF NOT EXISTS idx_f18_state_tenant
    ON rj_deeptutor_security_audit_ledger_f18 (tenant_id, deleted_at);

CREATE TABLE IF NOT EXISTS rj_deeptutor_security_f18_usage_ledger (
    ledger_id TEXT PRIMARY KEY,
    tenant_id TEXT NOT NULL,
    actor_id TEXT NOT NULL,
    resource_id TEXT NOT NULL,
    operation TEXT NOT NULL,
    units INTEGER NOT NULL CHECK (units >= 0),
    cost_micro_usd INTEGER NOT NULL CHECK (cost_micro_usd >= 0),
    created_at REAL NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_f18_ledger_tenant
    ON rj_deeptutor_security_f18_usage_ledger (tenant_id, created_at);

CREATE TABLE IF NOT EXISTS r42_f18_vault_envelopes (
    envelope_id TEXT PRIMARY KEY,
    tenant_id TEXT NOT NULL,
    resource_id TEXT NOT NULL,
    key_version INTEGER NOT NULL DEFAULT 1,
    nonce_b64 TEXT NOT NULL,
    ciphertext_b64 TEXT NOT NULL,
    aad_sha256 TEXT NOT NULL,
    created_at REAL NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_f18_envelopes_tenant
    ON r42_f18_vault_envelopes (tenant_id, resource_id, created_at);

-- R42-F19: Zero-Friction Importer & Interactive Templates
CREATE TABLE IF NOT EXISTS rj_deeptutor_onboarding_progress_f19 (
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
CREATE INDEX IF NOT EXISTS idx_f19_state_tenant
    ON rj_deeptutor_onboarding_progress_f19 (tenant_id, deleted_at);

CREATE TABLE IF NOT EXISTS rj_deeptutor_onboarding_f19_usage_ledger (
    ledger_id TEXT PRIMARY KEY,
    tenant_id TEXT NOT NULL,
    actor_id TEXT NOT NULL,
    resource_id TEXT NOT NULL,
    operation TEXT NOT NULL,
    units INTEGER NOT NULL CHECK (units >= 0),
    cost_micro_usd INTEGER NOT NULL CHECK (cost_micro_usd >= 0),
    created_at REAL NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_f19_ledger_tenant
    ON rj_deeptutor_onboarding_f19_usage_ledger (tenant_id, created_at);

CREATE TABLE IF NOT EXISTS r42_f19_import_jobs (
    job_id TEXT PRIMARY KEY,
    tenant_id TEXT NOT NULL,
    resource_id TEXT NOT NULL,
    source_format TEXT NOT NULL,
    row_count INTEGER NOT NULL CHECK (row_count >= 0),
    duplicate_count INTEGER NOT NULL CHECK (duplicate_count >= 0),
    inferred_columns_json TEXT NOT NULL,
    status TEXT NOT NULL,
    created_at REAL NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_f19_jobs_tenant
    ON r42_f19_import_jobs (tenant_id, resource_id, created_at);

-- R42-F20: Stripe/Usage Metering & Self-Serve Billing
CREATE TABLE IF NOT EXISTS rj_deeptutor_billing_entitlements_f20 (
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
CREATE INDEX IF NOT EXISTS idx_f20_state_tenant
    ON rj_deeptutor_billing_entitlements_f20 (tenant_id, deleted_at);

CREATE TABLE IF NOT EXISTS rj_deeptutor_billing_f20_usage_ledger (
    ledger_id TEXT PRIMARY KEY,
    tenant_id TEXT NOT NULL,
    actor_id TEXT NOT NULL,
    resource_id TEXT NOT NULL,
    operation TEXT NOT NULL,
    units INTEGER NOT NULL CHECK (units >= 0),
    cost_micro_usd INTEGER NOT NULL CHECK (cost_micro_usd >= 0),
    created_at REAL NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_f20_ledger_tenant
    ON rj_deeptutor_billing_f20_usage_ledger (tenant_id, created_at);

CREATE TABLE IF NOT EXISTS r42_f20_usage_events (
    tenant_id TEXT NOT NULL,
    resource_id TEXT NOT NULL,
    event_key TEXT NOT NULL,
    metric_name TEXT NOT NULL,
    window_bucket TEXT NOT NULL,
    quantity INTEGER NOT NULL CHECK (quantity >= 0),
    created_at REAL NOT NULL,
    PRIMARY KEY (tenant_id, resource_id, event_key)
);
CREATE INDEX IF NOT EXISTS idx_f20_events_window
    ON r42_f20_usage_events (tenant_id, resource_id, metric_name, window_bucket);
