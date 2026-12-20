-- Batch 13 (R42-F61..R42-F65) normalized production schema migration
-- Part of #29 (R42-F61, R42-F62, R42-F63, R42-F64, R42-F65)

-- =====================================================================
-- R42-F61: Live Interactive Code-Execution Tutor Lab
-- =====================================================================
CREATE TABLE IF NOT EXISTS r42_f61_code_lab_state (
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
CREATE INDEX IF NOT EXISTS idx_r42_f61_state_tenant
    ON r42_f61_code_lab_state (tenant_id, deleted_at, updated_at);

CREATE TABLE IF NOT EXISTS r42_f61_usage_ledger (
    ledger_id TEXT PRIMARY KEY,
    tenant_id TEXT NOT NULL,
    actor_id TEXT NOT NULL,
    resource_id TEXT NOT NULL,
    operation TEXT NOT NULL,
    units INTEGER NOT NULL DEFAULT 1,
    cost_micro_usd INTEGER NOT NULL DEFAULT 0,
    created_at REAL NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_r42_f61_ledger_tenant
    ON r42_f61_usage_ledger (tenant_id, created_at);

CREATE TABLE IF NOT EXISTS r42_f61_code_traces (
    trace_id TEXT PRIMARY KEY,
    tenant_id TEXT NOT NULL,
    resource_id TEXT NOT NULL,
    actor_id TEXT NOT NULL,
    code_sha256 TEXT NOT NULL,
    steps_executed INTEGER NOT NULL DEFAULT 0,
    loop_guard_triggered INTEGER NOT NULL DEFAULT 0,
    ast_explanation TEXT NOT NULL,
    latency_ms REAL NOT NULL,
    created_at REAL NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_r42_f61_traces_tenant
    ON r42_f61_code_traces (tenant_id, resource_id, created_at);

-- =====================================================================
-- R42-F62: Handwriting & LaTeX Equation Step Grader
-- =====================================================================
CREATE TABLE IF NOT EXISTS r42_f62_equation_grader_state (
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
CREATE INDEX IF NOT EXISTS idx_r42_f62_state_tenant
    ON r42_f62_equation_grader_state (tenant_id, deleted_at, updated_at);

CREATE TABLE IF NOT EXISTS r42_f62_usage_ledger (
    ledger_id TEXT PRIMARY KEY,
    tenant_id TEXT NOT NULL,
    actor_id TEXT NOT NULL,
    resource_id TEXT NOT NULL,
    operation TEXT NOT NULL,
    units INTEGER NOT NULL DEFAULT 1,
    cost_micro_usd INTEGER NOT NULL DEFAULT 0,
    created_at REAL NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_r42_f62_ledger_tenant
    ON r42_f62_usage_ledger (tenant_id, created_at);

CREATE TABLE IF NOT EXISTS r42_f62_graded_steps (
    grade_id TEXT PRIMARY KEY,
    tenant_id TEXT NOT NULL,
    resource_id TEXT NOT NULL,
    actor_id TEXT NOT NULL,
    steps_json TEXT NOT NULL,
    partial_credit_score REAL NOT NULL,
    requires_tex_confirmation INTEGER NOT NULL DEFAULT 0,
    raw_photo_purged INTEGER NOT NULL DEFAULT 1,
    latency_ms REAL NOT NULL,
    created_at REAL NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_r42_f62_grades_tenant
    ON r42_f62_graded_steps (tenant_id, resource_id, created_at);

-- =====================================================================
-- R42-F63: MCP GraphRAG & Curriculum Tool Server
-- =====================================================================
CREATE TABLE IF NOT EXISTS r42_f63_mcp_server_state (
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
CREATE INDEX IF NOT EXISTS idx_r42_f63_state_tenant
    ON r42_f63_mcp_server_state (tenant_id, deleted_at, updated_at);

CREATE TABLE IF NOT EXISTS r42_f63_usage_ledger (
    ledger_id TEXT PRIMARY KEY,
    tenant_id TEXT NOT NULL,
    actor_id TEXT NOT NULL,
    resource_id TEXT NOT NULL,
    operation TEXT NOT NULL,
    units INTEGER NOT NULL DEFAULT 1,
    cost_micro_usd INTEGER NOT NULL DEFAULT 0,
    created_at REAL NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_r42_f63_ledger_tenant
    ON r42_f63_usage_ledger (tenant_id, created_at);

CREATE TABLE IF NOT EXISTS r42_f63_mcp_invocations (
    invocation_id TEXT PRIMARY KEY,
    tenant_id TEXT NOT NULL,
    resource_id TEXT NOT NULL,
    actor_id TEXT NOT NULL,
    tool_name TEXT NOT NULL,
    hops_used INTEGER NOT NULL DEFAULT 0,
    cycle_detected INTEGER NOT NULL DEFAULT 0,
    hop_capped INTEGER NOT NULL DEFAULT 0,
    result_json TEXT NOT NULL,
    latency_ms REAL NOT NULL,
    created_at REAL NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_r42_f63_invocations_tenant
    ON r42_f63_mcp_invocations (tenant_id, resource_id, created_at);

-- =====================================================================
-- R42-F64: R19/R06 Career-Skill & Gap Graph Engine
-- =====================================================================
CREATE TABLE IF NOT EXISTS r42_f64_career_skills_state (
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
CREATE INDEX IF NOT EXISTS idx_r42_f64_state_tenant
    ON r42_f64_career_skills_state (tenant_id, deleted_at, updated_at);

CREATE TABLE IF NOT EXISTS r42_f64_usage_ledger (
    ledger_id TEXT PRIMARY KEY,
    tenant_id TEXT NOT NULL,
    actor_id TEXT NOT NULL,
    resource_id TEXT NOT NULL,
    operation TEXT NOT NULL,
    units INTEGER NOT NULL DEFAULT 1,
    cost_micro_usd INTEGER NOT NULL DEFAULT 0,
    created_at REAL NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_r42_f64_ledger_tenant
    ON r42_f64_usage_ledger (tenant_id, created_at);

CREATE TABLE IF NOT EXISTS r42_f64_skill_gaps (
    gap_id TEXT PRIMARY KEY,
    tenant_id TEXT NOT NULL,
    resource_id TEXT NOT NULL,
    actor_id TEXT NOT NULL,
    target_role TEXT NOT NULL,
    matched_skills_json TEXT NOT NULL,
    transferable_skills_json TEXT NOT NULL,
    missing_skills_json TEXT NOT NULL,
    blind_mode INTEGER NOT NULL DEFAULT 1,
    esco_sync_recommended INTEGER NOT NULL DEFAULT 0,
    latency_ms REAL NOT NULL,
    created_at REAL NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_r42_f64_gaps_tenant
    ON r42_f64_skill_gaps (tenant_id, resource_id, created_at);

-- =====================================================================
-- R42-F65: R32 UBO & Supply-Chain Graph Resolver
-- =====================================================================
CREATE TABLE IF NOT EXISTS r42_f65_ubo_resolver_state (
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
CREATE INDEX IF NOT EXISTS idx_r42_f65_state_tenant
    ON r42_f65_ubo_resolver_state (tenant_id, deleted_at, updated_at);

CREATE TABLE IF NOT EXISTS r42_f65_usage_ledger (
    ledger_id TEXT PRIMARY KEY,
    tenant_id TEXT NOT NULL,
    actor_id TEXT NOT NULL,
    resource_id TEXT NOT NULL,
    operation TEXT NOT NULL,
    units INTEGER NOT NULL DEFAULT 1,
    cost_micro_usd INTEGER NOT NULL DEFAULT 0,
    created_at REAL NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_r42_f65_ledger_tenant
    ON r42_f65_usage_ledger (tenant_id, created_at);

CREATE TABLE IF NOT EXISTS r42_f65_ubo_traces (
    trace_id TEXT PRIMARY KEY,
    tenant_id TEXT NOT NULL,
    resource_id TEXT NOT NULL,
    actor_id TEXT NOT NULL,
    root_entity TEXT NOT NULL,
    hops_explored INTEGER NOT NULL,
    ubo_scores_json TEXT NOT NULL,
    risk_score REAL NOT NULL,
    sparse_filing_fallback INTEGER NOT NULL DEFAULT 0,
    latency_ms REAL NOT NULL,
    created_at REAL NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_r42_f65_traces_tenant
    ON r42_f65_ubo_traces (tenant_id, resource_id, created_at);
