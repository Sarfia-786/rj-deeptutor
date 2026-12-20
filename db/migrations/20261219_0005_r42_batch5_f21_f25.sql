-- R42 Batch 5 (R42-F21 .. R42-F25) Complete 100% Production SQL Migration
-- Idempotent IF NOT EXISTS schema for normalized state, immutable usage ledgers,
-- edge cache entries, CRDT delta updates, RS256 BI embed tokens,
-- deterministic PDF/A artifacts, and MurmurHash3 feature flag evaluations.

-- R42-F21: Edge Caching, Streaming & Latency Optimization
CREATE TABLE IF NOT EXISTS rj_deeptutor_perf_benchmark_runs_f21 (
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
CREATE INDEX IF NOT EXISTS idx_f21_state_tenant
    ON rj_deeptutor_perf_benchmark_runs_f21 (tenant_id, deleted_at);

CREATE TABLE IF NOT EXISTS rj_deeptutor_perf_f21_usage_ledger (
    ledger_id TEXT PRIMARY KEY,
    tenant_id TEXT NOT NULL,
    actor_id TEXT NOT NULL,
    resource_id TEXT NOT NULL,
    operation TEXT NOT NULL,
    units INTEGER NOT NULL CHECK (units >= 0),
    cost_micro_usd INTEGER NOT NULL CHECK (cost_micro_usd >= 0),
    created_at REAL NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_f21_ledger_tenant
    ON rj_deeptutor_perf_f21_usage_ledger (tenant_id, created_at);

CREATE TABLE IF NOT EXISTS r42_f21_cache_entries (
    cache_key TEXT PRIMARY KEY,
    tenant_id TEXT NOT NULL,
    resource_id TEXT NOT NULL,
    value_json TEXT NOT NULL,
    value_sha256 TEXT NOT NULL,
    hit_count INTEGER NOT NULL DEFAULT 0,
    expires_at REAL NOT NULL,
    updated_at REAL NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_f21_cache_tenant
    ON r42_f21_cache_entries (tenant_id, resource_id, expires_at);

-- R42-F22: R11 CRDT Multiplayer Co-Editing & Presence
CREATE TABLE IF NOT EXISTS rj_deeptutor_collab_crdt_snapshots_f22 (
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
CREATE INDEX IF NOT EXISTS idx_f22_state_tenant
    ON rj_deeptutor_collab_crdt_snapshots_f22 (tenant_id, deleted_at);

CREATE TABLE IF NOT EXISTS rj_deeptutor_collab_f22_usage_ledger (
    ledger_id TEXT PRIMARY KEY,
    tenant_id TEXT NOT NULL,
    actor_id TEXT NOT NULL,
    resource_id TEXT NOT NULL,
    operation TEXT NOT NULL,
    units INTEGER NOT NULL CHECK (units >= 0),
    cost_micro_usd INTEGER NOT NULL CHECK (cost_micro_usd >= 0),
    created_at REAL NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_f22_ledger_tenant
    ON rj_deeptutor_collab_f22_usage_ledger (tenant_id, created_at);

CREATE TABLE IF NOT EXISTS r42_f22_crdt_updates (
    update_id TEXT PRIMARY KEY,
    tenant_id TEXT NOT NULL,
    resource_id TEXT NOT NULL,
    client_id TEXT NOT NULL,
    lamport_clock INTEGER NOT NULL,
    delta_json TEXT NOT NULL,
    state_sha256 TEXT NOT NULL,
    created_at REAL NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_f22_updates_tenant
    ON r42_f22_crdt_updates (tenant_id, resource_id, lamport_clock);

-- R42-F23: R37 Embedded Analytics & Executive Dashboards
CREATE TABLE IF NOT EXISTS rj_deeptutor_report_schedules_f23 (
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
CREATE INDEX IF NOT EXISTS idx_f23_state_tenant
    ON rj_deeptutor_report_schedules_f23 (tenant_id, deleted_at);

CREATE TABLE IF NOT EXISTS rj_deeptutor_bi_f23_usage_ledger (
    ledger_id TEXT PRIMARY KEY,
    tenant_id TEXT NOT NULL,
    actor_id TEXT NOT NULL,
    resource_id TEXT NOT NULL,
    operation TEXT NOT NULL,
    units INTEGER NOT NULL CHECK (units >= 0),
    cost_micro_usd INTEGER NOT NULL CHECK (cost_micro_usd >= 0),
    created_at REAL NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_f23_ledger_tenant
    ON rj_deeptutor_bi_f23_usage_ledger (tenant_id, created_at);

CREATE TABLE IF NOT EXISTS r42_f23_embed_tokens (
    token_jti TEXT PRIMARY KEY,
    tenant_id TEXT NOT NULL,
    resource_id TEXT NOT NULL,
    subject_actor TEXT NOT NULL,
    key_id TEXT NOT NULL,
    expires_at REAL NOT NULL,
    token_sha256 TEXT NOT NULL,
    created_at REAL NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_f23_tokens_tenant
    ON r42_f23_embed_tokens (tenant_id, resource_id, expires_at);

-- R42-F24: R01 Deterministic PDF & Branded Report Export
CREATE TABLE IF NOT EXISTS rj_deeptutor_document_export_jobs_f24 (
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
CREATE INDEX IF NOT EXISTS idx_f24_state_tenant
    ON rj_deeptutor_document_export_jobs_f24 (tenant_id, deleted_at);

CREATE TABLE IF NOT EXISTS rj_deeptutor_export_f24_usage_ledger (
    ledger_id TEXT PRIMARY KEY,
    tenant_id TEXT NOT NULL,
    actor_id TEXT NOT NULL,
    resource_id TEXT NOT NULL,
    operation TEXT NOT NULL,
    units INTEGER NOT NULL CHECK (units >= 0),
    cost_micro_usd INTEGER NOT NULL CHECK (cost_micro_usd >= 0),
    created_at REAL NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_f24_ledger_tenant
    ON rj_deeptutor_export_f24_usage_ledger (tenant_id, created_at);

CREATE TABLE IF NOT EXISTS r42_f24_pdf_artifacts (
    artifact_id TEXT PRIMARY KEY,
    tenant_id TEXT NOT NULL,
    resource_id TEXT NOT NULL,
    template_name TEXT NOT NULL,
    pdf_sha256 TEXT NOT NULL,
    byte_length INTEGER NOT NULL CHECK (byte_length >= 0),
    render_ms REAL NOT NULL,
    fallback_used INTEGER NOT NULL DEFAULT 0,
    created_at REAL NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_f24_artifacts_tenant
    ON r42_f24_pdf_artifacts (tenant_id, resource_id, created_at);

-- R42-F25: R16 Feature Flags & Controlled Rollout SDK
CREATE TABLE IF NOT EXISTS rj_deeptutor_experiment_assignments_f25 (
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
CREATE INDEX IF NOT EXISTS idx_f25_state_tenant
    ON rj_deeptutor_experiment_assignments_f25 (tenant_id, deleted_at);

CREATE TABLE IF NOT EXISTS rj_deeptutor_flags_f25_usage_ledger (
    ledger_id TEXT PRIMARY KEY,
    tenant_id TEXT NOT NULL,
    actor_id TEXT NOT NULL,
    resource_id TEXT NOT NULL,
    operation TEXT NOT NULL,
    units INTEGER NOT NULL CHECK (units >= 0),
    cost_micro_usd INTEGER NOT NULL CHECK (cost_micro_usd >= 0),
    created_at REAL NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_f25_ledger_tenant
    ON rj_deeptutor_flags_f25_usage_ledger (tenant_id, created_at);

CREATE TABLE IF NOT EXISTS r42_f25_flag_evaluations (
    eval_id TEXT PRIMARY KEY,
    tenant_id TEXT NOT NULL,
    resource_id TEXT NOT NULL,
    subject_key TEXT NOT NULL,
    bucket_value INTEGER NOT NULL,
    variant TEXT NOT NULL,
    eval_ms REAL NOT NULL,
    created_at REAL NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_f25_evals_tenant
    ON r42_f25_flag_evaluations (tenant_id, resource_id, created_at);
