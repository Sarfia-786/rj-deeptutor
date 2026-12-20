-- Migration 0013: R42 Batch 12 (R42-F56 through R42-F60)
-- Part of #29 (R42-F56, R42-F57, R42-F58, R42-F59, R42-F60)
-- Part of #32

-- =====================================================================
-- R42-F56: Cross-Repo Portfolio Knowledge Fabric
-- =====================================================================
CREATE TABLE IF NOT EXISTS r42_f56_portfolio_fabric_state (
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
CREATE INDEX IF NOT EXISTS idx_r42_f56_state_tenant
    ON r42_f56_portfolio_fabric_state (tenant_id, deleted_at, updated_at);

CREATE TABLE IF NOT EXISTS r42_f56_portfolio_fabric_usage_ledger (
    ledger_id TEXT PRIMARY KEY,
    tenant_id TEXT NOT NULL,
    actor_id TEXT NOT NULL,
    resource_id TEXT NOT NULL,
    operation TEXT NOT NULL,
    units INTEGER NOT NULL DEFAULT 1,
    cost_micro_usd INTEGER NOT NULL DEFAULT 0,
    created_at REAL NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_r42_f56_ledger_tenant
    ON r42_f56_portfolio_fabric_usage_ledger (tenant_id, created_at);

CREATE TABLE IF NOT EXISTS r42_f56_fabric_hops (
    hop_id TEXT PRIMARY KEY,
    tenant_id TEXT NOT NULL,
    resource_id TEXT NOT NULL,
    source_uri TEXT NOT NULL,
    target_uri TEXT NOT NULL,
    repo_namespace TEXT NOT NULL,
    latency_ms REAL NOT NULL,
    schema_clash_resolved INTEGER NOT NULL DEFAULT 0,
    created_at REAL NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_r42_f56_hops_tenant
    ON r42_f56_fabric_hops (tenant_id, resource_id, created_at);

-- =====================================================================
-- R42-F57: Interactive Manim/Code-Sim STEM Visualizer
-- =====================================================================
CREATE TABLE IF NOT EXISTS r42_f57_stem_visualizer_state (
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
CREATE INDEX IF NOT EXISTS idx_r42_f57_state_tenant
    ON r42_f57_stem_visualizer_state (tenant_id, deleted_at, updated_at);

CREATE TABLE IF NOT EXISTS r42_f57_stem_visualizer_usage_ledger (
    ledger_id TEXT PRIMARY KEY,
    tenant_id TEXT NOT NULL,
    actor_id TEXT NOT NULL,
    resource_id TEXT NOT NULL,
    operation TEXT NOT NULL,
    units INTEGER NOT NULL DEFAULT 1,
    cost_micro_usd INTEGER NOT NULL DEFAULT 0,
    created_at REAL NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_r42_f57_ledger_tenant
    ON r42_f57_stem_visualizer_usage_ledger (tenant_id, created_at);

CREATE TABLE IF NOT EXISTS r42_f57_stem_visuals (
    visual_id TEXT PRIMARY KEY,
    tenant_id TEXT NOT NULL,
    resource_id TEXT NOT NULL,
    engine TEXT NOT NULL,
    ast_valid INTEGER NOT NULL DEFAULT 1,
    csp_nonce TEXT NOT NULL,
    render_ms REAL NOT NULL,
    fallback_used INTEGER NOT NULL DEFAULT 0,
    created_at REAL NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_r42_f57_visuals_tenant
    ON r42_f57_stem_visuals (tenant_id, resource_id, created_at);

-- =====================================================================
-- R42-F58: Automated GraphRAG-Bench & RAGAS CI
-- =====================================================================
CREATE TABLE IF NOT EXISTS r42_f58_bench_ci_state (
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
CREATE INDEX IF NOT EXISTS idx_r42_f58_state_tenant
    ON r42_f58_bench_ci_state (tenant_id, deleted_at, updated_at);

CREATE TABLE IF NOT EXISTS r42_f58_bench_ci_usage_ledger (
    ledger_id TEXT PRIMARY KEY,
    tenant_id TEXT NOT NULL,
    actor_id TEXT NOT NULL,
    resource_id TEXT NOT NULL,
    operation TEXT NOT NULL,
    units INTEGER NOT NULL DEFAULT 1,
    cost_micro_usd INTEGER NOT NULL DEFAULT 0,
    created_at REAL NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_r42_f58_ledger_tenant
    ON r42_f58_bench_ci_usage_ledger (tenant_id, created_at);

CREATE TABLE IF NOT EXISTS r42_f58_eval_runs (
    eval_id TEXT PRIMARY KEY,
    tenant_id TEXT NOT NULL,
    resource_id TEXT NOT NULL,
    precision_score REAL NOT NULL,
    recall_score REAL NOT NULL,
    faithfulness_score REAL NOT NULL,
    exact_match_score REAL NOT NULL,
    regression_detected INTEGER NOT NULL DEFAULT 0,
    created_at REAL NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_r42_f58_runs_tenant
    ON r42_f58_eval_runs (tenant_id, resource_id, created_at);

-- =====================================================================
-- R42-F59: Multi-Tenant Graph Snapshot & Branching
-- =====================================================================
CREATE TABLE IF NOT EXISTS r42_f59_graph_branching_state (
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
CREATE INDEX IF NOT EXISTS idx_r42_f59_state_tenant
    ON r42_f59_graph_branching_state (tenant_id, deleted_at, updated_at);

CREATE TABLE IF NOT EXISTS r42_f59_graph_branching_usage_ledger (
    ledger_id TEXT PRIMARY KEY,
    tenant_id TEXT NOT NULL,
    actor_id TEXT NOT NULL,
    resource_id TEXT NOT NULL,
    operation TEXT NOT NULL,
    units INTEGER NOT NULL DEFAULT 1,
    cost_micro_usd INTEGER NOT NULL DEFAULT 0,
    created_at REAL NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_r42_f59_ledger_tenant
    ON r42_f59_graph_branching_usage_ledger (tenant_id, created_at);

CREATE TABLE IF NOT EXISTS r42_f59_graph_branches (
    branch_id TEXT PRIMARY KEY,
    resource_id TEXT NOT NULL,
    tenant_id TEXT NOT NULL,
    actor_id TEXT NOT NULL,
    branch_name TEXT NOT NULL,
    parent_branch TEXT NOT NULL,
    delta_ops_json TEXT NOT NULL,
    delta_count INTEGER NOT NULL DEFAULT 0,
    compacted INTEGER NOT NULL DEFAULT 0,
    fallback_used INTEGER NOT NULL DEFAULT 0,
    clone_ms REAL NOT NULL,
    sla_met INTEGER NOT NULL DEFAULT 1,
    created_at REAL NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_r42_f59_branches_tenant
    ON r42_f59_graph_branches (tenant_id, resource_id, created_at);

-- =====================================================================
-- R42-F60: 646-Language Cross-Lingual Entity Linking
-- =====================================================================
CREATE TABLE IF NOT EXISTS r42_f60_cross_lingual_state (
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
CREATE INDEX IF NOT EXISTS idx_r42_f60_state_tenant
    ON r42_f60_cross_lingual_state (tenant_id, deleted_at, updated_at);

CREATE TABLE IF NOT EXISTS r42_f60_cross_lingual_usage_ledger (
    ledger_id TEXT PRIMARY KEY,
    tenant_id TEXT NOT NULL,
    actor_id TEXT NOT NULL,
    resource_id TEXT NOT NULL,
    operation TEXT NOT NULL,
    units INTEGER NOT NULL DEFAULT 1,
    cost_micro_usd INTEGER NOT NULL DEFAULT 0,
    created_at REAL NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_r42_f60_ledger_tenant
    ON r42_f60_cross_lingual_usage_ledger (tenant_id, created_at);

CREATE TABLE IF NOT EXISTS r42_f60_entity_links (
    link_id TEXT PRIMARY KEY,
    tenant_id TEXT NOT NULL,
    resource_id TEXT NOT NULL,
    surface_form TEXT NOT NULL,
    locale TEXT NOT NULL,
    canonical_qid TEXT NOT NULL,
    confidence REAL NOT NULL,
    disambiguated_by_context INTEGER NOT NULL DEFAULT 0,
    created_at REAL NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_r42_f60_links_tenant
    ON r42_f60_entity_links (tenant_id, resource_id, created_at);
