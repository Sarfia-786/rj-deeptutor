-- Batch 14 (R42-F66..R42-F70) normalized production schema migration
-- Part of #29 (R42-F66, R42-F67, R42-F68, R42-F69, R42-F70)

-- =====================================================================
-- R42-F66: R22/R21 VoC-to-Feature Impact Graph
-- =====================================================================
CREATE TABLE IF NOT EXISTS r42_f66_voc_impact_state (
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
CREATE INDEX IF NOT EXISTS idx_r42_f66_state_tenant
    ON r42_f66_voc_impact_state (tenant_id, deleted_at, updated_at);

CREATE TABLE IF NOT EXISTS r42_f66_usage_ledger (
    ledger_id TEXT PRIMARY KEY,
    tenant_id TEXT NOT NULL,
    actor_id TEXT NOT NULL,
    resource_id TEXT NOT NULL,
    operation TEXT NOT NULL,
    units INTEGER NOT NULL DEFAULT 1,
    cost_micro_usd INTEGER NOT NULL DEFAULT 0,
    created_at REAL NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_r42_f66_ledger_tenant
    ON r42_f66_usage_ledger (tenant_id, created_at);

CREATE TABLE IF NOT EXISTS r42_f66_voc_impacts (
    impact_id TEXT PRIMARY KEY,
    tenant_id TEXT NOT NULL,
    resource_id TEXT NOT NULL,
    actor_id TEXT NOT NULL,
    ranked_features_json TEXT NOT NULL,
    total_arr_linked REAL NOT NULL,
    account_anchor_fallback INTEGER NOT NULL DEFAULT 0,
    latency_ms REAL NOT NULL,
    created_at REAL NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_r42_f66_impacts_tenant
    ON r42_f66_voc_impacts (tenant_id, resource_id, created_at);

-- =====================================================================
-- R42-F67: R41 Open-Notebook Deep-Synthesis Hook
-- =====================================================================
CREATE TABLE IF NOT EXISTS r42_f67_notebook_hook_state (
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
CREATE INDEX IF NOT EXISTS idx_r42_f67_state_tenant
    ON r42_f67_notebook_hook_state (tenant_id, deleted_at, updated_at);

CREATE TABLE IF NOT EXISTS r42_f67_usage_ledger (
    ledger_id TEXT PRIMARY KEY,
    tenant_id TEXT NOT NULL,
    actor_id TEXT NOT NULL,
    resource_id TEXT NOT NULL,
    operation TEXT NOT NULL,
    units INTEGER NOT NULL DEFAULT 1,
    cost_micro_usd INTEGER NOT NULL DEFAULT 0,
    created_at REAL NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_r42_f67_ledger_tenant
    ON r42_f67_usage_ledger (tenant_id, created_at);

CREATE TABLE IF NOT EXISTS r42_f67_notebook_syntheses (
    synthesis_id TEXT PRIMARY KEY,
    tenant_id TEXT NOT NULL,
    resource_id TEXT NOT NULL,
    actor_id TEXT NOT NULL,
    notebook_id TEXT NOT NULL,
    entities_json TEXT NOT NULL,
    edges_json TEXT NOT NULL,
    async_stream_mode INTEGER NOT NULL DEFAULT 0,
    latency_ms REAL NOT NULL,
    created_at REAL NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_r42_f67_syntheses_tenant
    ON r42_f67_notebook_syntheses (tenant_id, resource_id, created_at);

-- =====================================================================
-- R42-F68: Sovereign Air-Gapped Local GraphRAG
-- =====================================================================
CREATE TABLE IF NOT EXISTS r42_f68_airgap_state (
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
CREATE INDEX IF NOT EXISTS idx_r42_f68_state_tenant
    ON r42_f68_airgap_state (tenant_id, deleted_at, updated_at);

CREATE TABLE IF NOT EXISTS r42_f68_usage_ledger (
    ledger_id TEXT PRIMARY KEY,
    tenant_id TEXT NOT NULL,
    actor_id TEXT NOT NULL,
    resource_id TEXT NOT NULL,
    operation TEXT NOT NULL,
    units INTEGER NOT NULL DEFAULT 1,
    cost_micro_usd INTEGER NOT NULL DEFAULT 0,
    created_at REAL NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_r42_f68_ledger_tenant
    ON r42_f68_usage_ledger (tenant_id, created_at);

CREATE TABLE IF NOT EXISTS r42_f68_airgap_queries (
    query_id TEXT PRIMARY KEY,
    tenant_id TEXT NOT NULL,
    resource_id TEXT NOT NULL,
    actor_id TEXT NOT NULL,
    local_endpoint TEXT NOT NULL,
    grammar_guided_fallback INTEGER NOT NULL DEFAULT 0,
    result_json TEXT NOT NULL,
    latency_ms REAL NOT NULL,
    created_at REAL NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_r42_f68_queries_tenant
    ON r42_f68_airgap_queries (tenant_id, resource_id, created_at);

-- =====================================================================
-- R42-F69: Classroom Roster, LTI 1.3 & LMS Sync
-- =====================================================================
CREATE TABLE IF NOT EXISTS r42_f69_lti_sync_state (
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
CREATE INDEX IF NOT EXISTS idx_r42_f69_state_tenant
    ON r42_f69_lti_sync_state (tenant_id, deleted_at, updated_at);

CREATE TABLE IF NOT EXISTS r42_f69_usage_ledger (
    ledger_id TEXT PRIMARY KEY,
    tenant_id TEXT NOT NULL,
    actor_id TEXT NOT NULL,
    resource_id TEXT NOT NULL,
    operation TEXT NOT NULL,
    units INTEGER NOT NULL DEFAULT 1,
    cost_micro_usd INTEGER NOT NULL DEFAULT 0,
    created_at REAL NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_r42_f69_ledger_tenant
    ON r42_f69_usage_ledger (tenant_id, created_at);

CREATE TABLE IF NOT EXISTS r42_f69_lti_sync_jobs (
    job_id TEXT PRIMARY KEY,
    tenant_id TEXT NOT NULL,
    resource_id TEXT NOT NULL,
    actor_id TEXT NOT NULL,
    idempotency_key TEXT NOT NULL,
    lms_provider TEXT NOT NULL,
    student_hash TEXT NOT NULL,
    score REAL NOT NULL,
    sync_status TEXT NOT NULL,
    retry_count INTEGER NOT NULL DEFAULT 0,
    latency_ms REAL NOT NULL,
    created_at REAL NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_r42_f69_jobs_tenant
    ON r42_f69_lti_sync_jobs (tenant_id, resource_id, idempotency_key);

-- =====================================================================
-- R42-F70: Per-Node/Edge & Query-Token Metering
-- =====================================================================
CREATE TABLE IF NOT EXISTS r42_f70_metering_state (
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
CREATE INDEX IF NOT EXISTS idx_r42_f70_state_tenant
    ON r42_f70_metering_state (tenant_id, deleted_at, updated_at);

CREATE TABLE IF NOT EXISTS r42_f70_usage_ledger (
    ledger_id TEXT PRIMARY KEY,
    tenant_id TEXT NOT NULL,
    actor_id TEXT NOT NULL,
    resource_id TEXT NOT NULL,
    operation TEXT NOT NULL,
    units INTEGER NOT NULL DEFAULT 1,
    cost_micro_usd INTEGER NOT NULL DEFAULT 0,
    created_at REAL NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_r42_f70_ledger_tenant
    ON r42_f70_usage_ledger (tenant_id, created_at);

CREATE TABLE IF NOT EXISTS r42_f70_meter_events (
    meter_id TEXT PRIMARY KEY,
    tenant_id TEXT NOT NULL,
    resource_id TEXT NOT NULL,
    actor_id TEXT NOT NULL,
    nodes_traversed INTEGER NOT NULL,
    edges_traversed INTEGER NOT NULL,
    query_tokens INTEGER NOT NULL,
    billed_micro_usd INTEGER NOT NULL,
    budget_capped INTEGER NOT NULL DEFAULT 0,
    r20_billing_event_id TEXT NOT NULL,
    latency_ms REAL NOT NULL,
    created_at REAL NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_r42_f70_meter_tenant
    ON r42_f70_meter_events (tenant_id, resource_id, created_at);
