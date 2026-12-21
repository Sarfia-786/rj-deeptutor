-- Batch 16 (R42-F76..R42-F80) normalized production schema migration
-- Part of #29 (R42-F76, R42-F77, R42-F78, R42-F79, R42-F80)

-- =====================================================================
-- R42-F76: Independent Tauri Desktop Offline Tutor
-- =====================================================================
CREATE TABLE IF NOT EXISTS r42_f76_tauri_offline_state (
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
CREATE INDEX IF NOT EXISTS idx_r42_f76_state_tenant
    ON r42_f76_tauri_offline_state (tenant_id, deleted_at, updated_at);

CREATE TABLE IF NOT EXISTS r42_f76_usage_ledger (
    ledger_id TEXT PRIMARY KEY,
    tenant_id TEXT NOT NULL,
    actor_id TEXT NOT NULL,
    resource_id TEXT NOT NULL,
    operation TEXT NOT NULL,
    units INTEGER NOT NULL DEFAULT 1,
    cost_micro_usd INTEGER NOT NULL DEFAULT 0,
    created_at REAL NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_r42_f76_ledger_tenant
    ON r42_f76_usage_ledger (tenant_id, created_at);

CREATE TABLE IF NOT EXISTS r42_f76_offline_queries (
    query_id TEXT PRIMARY KEY,
    tenant_id TEXT NOT NULL,
    resource_id TEXT NOT NULL,
    actor_id TEXT NOT NULL,
    model_endpoint TEXT NOT NULL,
    quantized_4bit_fallback INTEGER NOT NULL DEFAULT 0,
    hops_executed INTEGER NOT NULL,
    result_json TEXT NOT NULL,
    latency_ms REAL NOT NULL,
    created_at REAL NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_r42_f76_queries_tenant
    ON r42_f76_offline_queries (tenant_id, resource_id, created_at);

-- =====================================================================
-- R42-F77: Self-Improving Curriculum & Exam Generator
-- =====================================================================
CREATE TABLE IF NOT EXISTS r42_f77_exam_generator_state (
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
CREATE INDEX IF NOT EXISTS idx_r42_f77_state_tenant
    ON r42_f77_exam_generator_state (tenant_id, deleted_at, updated_at);

CREATE TABLE IF NOT EXISTS r42_f77_usage_ledger (
    ledger_id TEXT PRIMARY KEY,
    tenant_id TEXT NOT NULL,
    actor_id TEXT NOT NULL,
    resource_id TEXT NOT NULL,
    operation TEXT NOT NULL,
    units INTEGER NOT NULL DEFAULT 1,
    cost_micro_usd INTEGER NOT NULL DEFAULT 0,
    created_at REAL NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_r42_f77_ledger_tenant
    ON r42_f77_usage_ledger (tenant_id, created_at);

CREATE TABLE IF NOT EXISTS r42_f77_exam_variants (
    variant_id TEXT PRIMARY KEY,
    tenant_id TEXT NOT NULL,
    resource_id TEXT NOT NULL,
    actor_id TEXT NOT NULL,
    student_seed_hash TEXT NOT NULL,
    questions_json TEXT NOT NULL,
    rubric_json TEXT NOT NULL,
    solvable_pct REAL NOT NULL,
    latency_ms REAL NOT NULL,
    created_at REAL NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_r42_f77_variants_tenant
    ON r42_f77_exam_variants (tenant_id, resource_id, created_at);

-- =====================================================================
-- R42-F78: P6 StrataIQ + Portfolio GraphRAG Blueprint
-- =====================================================================
CREATE TABLE IF NOT EXISTS r42_f78_strataiq_blueprint_state (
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
CREATE INDEX IF NOT EXISTS idx_r42_f78_state_tenant
    ON r42_f78_strataiq_blueprint_state (tenant_id, deleted_at, updated_at);

CREATE TABLE IF NOT EXISTS r42_f78_usage_ledger (
    ledger_id TEXT PRIMARY KEY,
    tenant_id TEXT NOT NULL,
    actor_id TEXT NOT NULL,
    resource_id TEXT NOT NULL,
    operation TEXT NOT NULL,
    units INTEGER NOT NULL DEFAULT 1,
    cost_micro_usd INTEGER NOT NULL DEFAULT 0,
    created_at REAL NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_r42_f78_ledger_tenant
    ON r42_f78_usage_ledger (tenant_id, created_at);

CREATE TABLE IF NOT EXISTS r42_f78_portfolio_events (
    event_id TEXT PRIMARY KEY,
    tenant_id TEXT NOT NULL,
    resource_id TEXT NOT NULL,
    actor_id TEXT NOT NULL,
    cloudevent_type TEXT NOT NULL,
    repos_queried_json TEXT NOT NULL,
    r24_local_hybrid_fallback INTEGER NOT NULL DEFAULT 0,
    envelope_json TEXT NOT NULL,
    latency_ms REAL NOT NULL,
    created_at REAL NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_r42_f78_events_tenant
    ON r42_f78_portfolio_events (tenant_id, resource_id, created_at);

-- =====================================================================
-- R42-F79: Open-Weight AI Model Research
-- =====================================================================
CREATE TABLE IF NOT EXISTS r42_f79_open_weight_models_state (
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
CREATE INDEX IF NOT EXISTS idx_r42_f79_state_tenant
    ON r42_f79_open_weight_models_state (tenant_id, deleted_at, updated_at);

CREATE TABLE IF NOT EXISTS r42_f79_usage_ledger (
    ledger_id TEXT PRIMARY KEY,
    tenant_id TEXT NOT NULL,
    actor_id TEXT NOT NULL,
    resource_id TEXT NOT NULL,
    operation TEXT NOT NULL,
    units INTEGER NOT NULL DEFAULT 1,
    cost_micro_usd INTEGER NOT NULL DEFAULT 0,
    created_at REAL NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_r42_f79_ledger_tenant
    ON r42_f79_usage_ledger (tenant_id, created_at);

CREATE TABLE IF NOT EXISTS r42_f79_model_audits (
    audit_id TEXT PRIMARY KEY,
    tenant_id TEXT NOT NULL,
    resource_id TEXT NOT NULL,
    actor_id TEXT NOT NULL,
    tier_or_model TEXT NOT NULL,
    decision TEXT NOT NULL,
    result_json TEXT NOT NULL,
    latency_ms REAL NOT NULL,
    created_at REAL NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_r42_f79_audits_tenant
    ON r42_f79_model_audits (tenant_id, resource_id, created_at);

-- =====================================================================
-- R42-F80: Autonomous Natural-Language AI Execution
-- =====================================================================
CREATE TABLE IF NOT EXISTS r42_f80_autonomous_nl_exec_state (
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
CREATE INDEX IF NOT EXISTS idx_r42_f80_state_tenant
    ON r42_f80_autonomous_nl_exec_state (tenant_id, deleted_at, updated_at);

CREATE TABLE IF NOT EXISTS r42_f80_usage_ledger (
    ledger_id TEXT PRIMARY KEY,
    tenant_id TEXT NOT NULL,
    actor_id TEXT NOT NULL,
    resource_id TEXT NOT NULL,
    operation TEXT NOT NULL,
    units INTEGER NOT NULL DEFAULT 1,
    cost_micro_usd INTEGER NOT NULL DEFAULT 0,
    created_at REAL NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_r42_f80_ledger_tenant
    ON r42_f80_usage_ledger (tenant_id, created_at);

CREATE TABLE IF NOT EXISTS r42_f80_execution_runs (
    run_id TEXT PRIMARY KEY,
    tenant_id TEXT NOT NULL,
    resource_id TEXT NOT NULL,
    actor_id TEXT NOT NULL,
    mcp_tool TEXT NOT NULL,
    nl_instruction TEXT NOT NULL,
    estimated_cost_usd REAL NOT NULL,
    hitl_status TEXT NOT NULL,
    approved_by TEXT,
    checkpoint_sha256 TEXT NOT NULL,
    latency_ms REAL NOT NULL,
    created_at REAL NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_r42_f80_runs_tenant
    ON r42_f80_execution_runs (tenant_id, resource_id, created_at);
