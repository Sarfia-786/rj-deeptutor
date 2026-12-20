-- R42 Batch 7 (R42-F31 .. R42-F35) Complete 100% Production SQL Migration
-- Idempotent IF NOT EXISTS schema for normalized state, immutable usage ledgers,
-- sovereign GitOps reconciles, sandboxed plugin hook executions,
-- compiled gzipped i18n bundles, offline PWA mutation queues, and bounded ReAct agent steps.

-- R42-F31: Air-Gapped Sovereign Docker/Helm Bundle
CREATE TABLE IF NOT EXISTS rj_deeptutor_deployment_release_meta_f31 (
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
CREATE INDEX IF NOT EXISTS idx_f31_state_tenant
    ON rj_deeptutor_deployment_release_meta_f31 (tenant_id, deleted_at);

CREATE TABLE IF NOT EXISTS rj_deeptutor_deploy_f31_usage_ledger (
    ledger_id TEXT PRIMARY KEY,
    tenant_id TEXT NOT NULL,
    actor_id TEXT NOT NULL,
    resource_id TEXT NOT NULL,
    operation TEXT NOT NULL,
    units INTEGER NOT NULL CHECK (units >= 0),
    cost_micro_usd INTEGER NOT NULL CHECK (cost_micro_usd >= 0),
    created_at REAL NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_f31_ledger_tenant
    ON rj_deeptutor_deploy_f31_usage_ledger (tenant_id, created_at);

CREATE TABLE IF NOT EXISTS r42_f31_gitops_reconciles (
    reconcile_id TEXT PRIMARY KEY,
    tenant_id TEXT NOT NULL,
    resource_id TEXT NOT NULL,
    release_tag TEXT NOT NULL,
    bundle_sha256 TEXT NOT NULL,
    drift_count INTEGER NOT NULL CHECK (drift_count >= 0),
    boot_estimate_s REAL NOT NULL,
    created_at REAL NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_f31_reconciles_tenant
    ON r42_f31_gitops_reconciles (tenant_id, resource_id, created_at);

-- R42-F32: Sandboxed Plugin & Marketplace Hook Runtime
CREATE TABLE IF NOT EXISTS rj_deeptutor_installed_extensions_f32 (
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
CREATE INDEX IF NOT EXISTS idx_f32_state_tenant
    ON rj_deeptutor_installed_extensions_f32 (tenant_id, deleted_at);

CREATE TABLE IF NOT EXISTS rj_deeptutor_plugins_f32_usage_ledger (
    ledger_id TEXT PRIMARY KEY,
    tenant_id TEXT NOT NULL,
    actor_id TEXT NOT NULL,
    resource_id TEXT NOT NULL,
    operation TEXT NOT NULL,
    units INTEGER NOT NULL CHECK (units >= 0),
    cost_micro_usd INTEGER NOT NULL CHECK (cost_micro_usd >= 0),
    created_at REAL NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_f32_ledger_tenant
    ON rj_deeptutor_plugins_f32_usage_ledger (tenant_id, created_at);

CREATE TABLE IF NOT EXISTS r42_f32_hook_executions (
    exec_id TEXT PRIMARY KEY,
    tenant_id TEXT NOT NULL,
    resource_id TEXT NOT NULL,
    hook_name TEXT NOT NULL,
    capability_used TEXT NOT NULL,
    output_sha256 TEXT NOT NULL,
    cold_start_ms REAL NOT NULL,
    created_at REAL NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_f32_execs_tenant
    ON r42_f32_hook_executions (tenant_id, resource_id, created_at);

-- R42-F33: Full i18n, RTL & Regional Compliance Pack
CREATE TABLE IF NOT EXISTS rj_deeptutor_i18n_override_bundles_f33 (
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
CREATE INDEX IF NOT EXISTS idx_f33_state_tenant
    ON rj_deeptutor_i18n_override_bundles_f33 (tenant_id, deleted_at);

CREATE TABLE IF NOT EXISTS rj_deeptutor_i18n_f33_usage_ledger (
    ledger_id TEXT PRIMARY KEY,
    tenant_id TEXT NOT NULL,
    actor_id TEXT NOT NULL,
    resource_id TEXT NOT NULL,
    operation TEXT NOT NULL,
    units INTEGER NOT NULL CHECK (units >= 0),
    cost_micro_usd INTEGER NOT NULL CHECK (cost_micro_usd >= 0),
    created_at REAL NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_f33_ledger_tenant
    ON rj_deeptutor_i18n_f33_usage_ledger (tenant_id, created_at);

CREATE TABLE IF NOT EXISTS r42_f33_compiled_bundles (
    bundle_id TEXT PRIMARY KEY,
    tenant_id TEXT NOT NULL,
    resource_id TEXT NOT NULL,
    locale TEXT NOT NULL,
    direction TEXT NOT NULL,
    gzip_bytes INTEGER NOT NULL CHECK (gzip_bytes >= 0),
    bundle_sha256 TEXT NOT NULL,
    created_at REAL NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_f33_bundles_tenant
    ON r42_f33_compiled_bundles (tenant_id, resource_id, locale);

-- R42-F34: Offline-First Responsive PWA & Push Alerts
CREATE TABLE IF NOT EXISTS rj_deeptutor_mobile_sync_cursors_f34 (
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
CREATE INDEX IF NOT EXISTS idx_f34_state_tenant
    ON rj_deeptutor_mobile_sync_cursors_f34 (tenant_id, deleted_at);

CREATE TABLE IF NOT EXISTS rj_deeptutor_mobile_f34_usage_ledger (
    ledger_id TEXT PRIMARY KEY,
    tenant_id TEXT NOT NULL,
    actor_id TEXT NOT NULL,
    resource_id TEXT NOT NULL,
    operation TEXT NOT NULL,
    units INTEGER NOT NULL CHECK (units >= 0),
    cost_micro_usd INTEGER NOT NULL CHECK (cost_micro_usd >= 0),
    created_at REAL NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_f34_ledger_tenant
    ON rj_deeptutor_mobile_f34_usage_ledger (tenant_id, created_at);

CREATE TABLE IF NOT EXISTS r42_f34_mutation_queue (
    mutation_id TEXT PRIMARY KEY,
    tenant_id TEXT NOT NULL,
    resource_id TEXT NOT NULL,
    client_seq INTEGER NOT NULL,
    op_type TEXT NOT NULL,
    payload_sha256 TEXT NOT NULL,
    applied_cursor INTEGER NOT NULL,
    created_at REAL NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_f34_mutations_tenant
    ON r42_f34_mutation_queue (tenant_id, resource_id, applied_cursor);

-- R42-F35: Self-Optimizing Autonomous Domain Agent v2
CREATE TABLE IF NOT EXISTS rj_deeptutor_autonomous_agent_runs_f35 (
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
CREATE INDEX IF NOT EXISTS idx_f35_state_tenant
    ON rj_deeptutor_autonomous_agent_runs_f35 (tenant_id, deleted_at);

CREATE TABLE IF NOT EXISTS rj_deeptutor_agent_f35_usage_ledger (
    ledger_id TEXT PRIMARY KEY,
    tenant_id TEXT NOT NULL,
    actor_id TEXT NOT NULL,
    resource_id TEXT NOT NULL,
    operation TEXT NOT NULL,
    units INTEGER NOT NULL CHECK (units >= 0),
    cost_micro_usd INTEGER NOT NULL CHECK (cost_micro_usd >= 0),
    created_at REAL NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_f35_ledger_tenant
    ON rj_deeptutor_agent_f35_usage_ledger (tenant_id, created_at);

CREATE TABLE IF NOT EXISTS r42_f35_agent_steps (
    step_id TEXT PRIMARY KEY,
    tenant_id TEXT NOT NULL,
    resource_id TEXT NOT NULL,
    run_id TEXT NOT NULL,
    step_index INTEGER NOT NULL,
    node_name TEXT NOT NULL,
    reflection_score REAL NOT NULL,
    spinup_ms REAL NOT NULL,
    created_at REAL NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_f35_steps_tenant
    ON r42_f35_agent_steps (tenant_id, resource_id, run_id, step_index);
