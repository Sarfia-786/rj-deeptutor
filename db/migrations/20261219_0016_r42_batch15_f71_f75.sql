-- Batch 15 (R42-F71..R42-F75) normalized production schema migration
-- Part of #29 (R42-F71, R42-F72, R42-F73, R42-F74, R42-F75)

-- =====================================================================
-- R42-F71: Automated Knowledge-Decay & Contradiction
-- =====================================================================
CREATE TABLE IF NOT EXISTS r42_f71_knowledge_decay_state (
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
CREATE INDEX IF NOT EXISTS idx_r42_f71_state_tenant
    ON r42_f71_knowledge_decay_state (tenant_id, deleted_at, updated_at);

CREATE TABLE IF NOT EXISTS r42_f71_usage_ledger (
    ledger_id TEXT PRIMARY KEY,
    tenant_id TEXT NOT NULL,
    actor_id TEXT NOT NULL,
    resource_id TEXT NOT NULL,
    operation TEXT NOT NULL,
    units INTEGER NOT NULL DEFAULT 1,
    cost_micro_usd INTEGER NOT NULL DEFAULT 0,
    created_at REAL NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_r42_f71_ledger_tenant
    ON r42_f71_usage_ledger (tenant_id, created_at);

CREATE TABLE IF NOT EXISTS r42_f71_decay_audits (
    audit_id TEXT PRIMARY KEY,
    tenant_id TEXT NOT NULL,
    resource_id TEXT NOT NULL,
    actor_id TEXT NOT NULL,
    stale_edges_json TEXT NOT NULL,
    contradictions_json TEXT NOT NULL,
    deprecated_edge_id TEXT,
    newer_source_cite TEXT,
    latency_ms REAL NOT NULL,
    created_at REAL NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_r42_f71_audits_tenant
    ON r42_f71_decay_audits (tenant_id, resource_id, created_at);

-- =====================================================================
-- R42-F72: Voice-Driven Socratic STEM Tutor Mode
-- =====================================================================
CREATE TABLE IF NOT EXISTS r42_f72_voice_tutor_state (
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
CREATE INDEX IF NOT EXISTS idx_r42_f72_state_tenant
    ON r42_f72_voice_tutor_state (tenant_id, deleted_at, updated_at);

CREATE TABLE IF NOT EXISTS r42_f72_usage_ledger (
    ledger_id TEXT PRIMARY KEY,
    tenant_id TEXT NOT NULL,
    actor_id TEXT NOT NULL,
    resource_id TEXT NOT NULL,
    operation TEXT NOT NULL,
    units INTEGER NOT NULL DEFAULT 1,
    cost_micro_usd INTEGER NOT NULL DEFAULT 0,
    created_at REAL NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_r42_f72_ledger_tenant
    ON r42_f72_usage_ledger (tenant_id, created_at);

CREATE TABLE IF NOT EXISTS r42_f72_voice_turns (
    turn_id TEXT PRIMARY KEY,
    tenant_id TEXT NOT NULL,
    resource_id TEXT NOT NULL,
    actor_id TEXT NOT NULL,
    locale TEXT NOT NULL,
    hint_level INTEGER NOT NULL,
    transcript_sha256 TEXT NOT NULL,
    ssml_response TEXT NOT NULL,
    spoiled_answer INTEGER NOT NULL DEFAULT 0,
    latency_ms REAL NOT NULL,
    created_at REAL NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_r42_f72_turns_tenant
    ON r42_f72_voice_turns (tenant_id, resource_id, created_at);

-- =====================================================================
-- R42-F73: E2EE Confidential Legal/M&A Graph Vault
-- =====================================================================
CREATE TABLE IF NOT EXISTS r42_f73_e2ee_vault_state (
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
CREATE INDEX IF NOT EXISTS idx_r42_f73_state_tenant
    ON r42_f73_e2ee_vault_state (tenant_id, deleted_at, updated_at);

CREATE TABLE IF NOT EXISTS r42_f73_usage_ledger (
    ledger_id TEXT PRIMARY KEY,
    tenant_id TEXT NOT NULL,
    actor_id TEXT NOT NULL,
    resource_id TEXT NOT NULL,
    operation TEXT NOT NULL,
    units INTEGER NOT NULL DEFAULT 1,
    cost_micro_usd INTEGER NOT NULL DEFAULT 0,
    created_at REAL NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_r42_f73_ledger_tenant
    ON r42_f73_usage_ledger (tenant_id, created_at);

CREATE TABLE IF NOT EXISTS r42_f73_vault_chunks (
    chunk_id TEXT PRIMARY KEY,
    tenant_id TEXT NOT NULL,
    resource_id TEXT NOT NULL,
    actor_id TEXT NOT NULL,
    blind_node_id TEXT NOT NULL,
    blind_neighbors_json TEXT NOT NULL,
    nonce_b64 TEXT NOT NULL,
    ciphertext_b64 TEXT NOT NULL,
    ciphertext_sha256 TEXT NOT NULL,
    created_at REAL NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_r42_f73_chunks_tenant
    ON r42_f73_vault_chunks (tenant_id, resource_id, blind_node_id);

-- =====================================================================
-- R42-F74: Live CDC Graph Sync from R26/R21/Notion
-- =====================================================================
CREATE TABLE IF NOT EXISTS r42_f74_cdc_sync_state (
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
CREATE INDEX IF NOT EXISTS idx_r42_f74_state_tenant
    ON r42_f74_cdc_sync_state (tenant_id, deleted_at, updated_at);

CREATE TABLE IF NOT EXISTS r42_f74_usage_ledger (
    ledger_id TEXT PRIMARY KEY,
    tenant_id TEXT NOT NULL,
    actor_id TEXT NOT NULL,
    resource_id TEXT NOT NULL,
    operation TEXT NOT NULL,
    units INTEGER NOT NULL DEFAULT 1,
    cost_micro_usd INTEGER NOT NULL DEFAULT 0,
    created_at REAL NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_r42_f74_ledger_tenant
    ON r42_f74_usage_ledger (tenant_id, created_at);

CREATE TABLE IF NOT EXISTS r42_f74_cdc_events (
    event_id TEXT PRIMARY KEY,
    tenant_id TEXT NOT NULL,
    resource_id TEXT NOT NULL,
    actor_id TEXT NOT NULL,
    source_system TEXT NOT NULL,
    operation TEXT NOT NULL,
    entity_key TEXT NOT NULL,
    r22_acl_roles_json TEXT NOT NULL,
    sync_status TEXT NOT NULL,
    latency_ms REAL NOT NULL,
    created_at REAL NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_r42_f74_events_tenant
    ON r42_f74_cdc_events (tenant_id, resource_id, sync_status);

-- =====================================================================
-- R42-F75: Independent Web Application
-- =====================================================================
CREATE TABLE IF NOT EXISTS r42_f75_standalone_saas_state (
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
CREATE INDEX IF NOT EXISTS idx_r42_f75_state_tenant
    ON r42_f75_standalone_saas_state (tenant_id, deleted_at, updated_at);

CREATE TABLE IF NOT EXISTS r42_f75_usage_ledger (
    ledger_id TEXT PRIMARY KEY,
    tenant_id TEXT NOT NULL,
    actor_id TEXT NOT NULL,
    resource_id TEXT NOT NULL,
    operation TEXT NOT NULL,
    units INTEGER NOT NULL DEFAULT 1,
    cost_micro_usd INTEGER NOT NULL DEFAULT 0,
    created_at REAL NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_r42_f75_ledger_tenant
    ON r42_f75_usage_ledger (tenant_id, created_at);

CREATE TABLE IF NOT EXISTS r42_f75_saas_jobs (
    job_id TEXT PRIMARY KEY,
    tenant_id TEXT NOT NULL,
    resource_id TEXT NOT NULL,
    actor_id TEXT NOT NULL,
    corpus_name TEXT NOT NULL,
    document_count INTEGER NOT NULL,
    total_mb REAL NOT NULL,
    chunk_workers INTEGER NOT NULL,
    worker_pool_mode TEXT NOT NULL,
    job_status TEXT NOT NULL,
    latency_ms REAL NOT NULL,
    created_at REAL NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_r42_f75_jobs_tenant
    ON r42_f75_saas_jobs (tenant_id, resource_id, created_at);
