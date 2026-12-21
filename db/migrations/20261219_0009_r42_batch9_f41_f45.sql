-- R42 Batch 9 (R42-F41 .. R42-F45) Complete 100% Production SQL Migration (Issue #29)
-- Idempotent IF NOT EXISTS schema for normalized state, immutable usage ledgers,
-- LazyGraphRAG community syntheses, HippoRAG2 PPR queries, symbolic STEM verification runs,
-- R22 ReBAC edge-filtered walks, and bi-temporal versioned facts.

-- R42-F41: LazyGraphRAG Query-Time Community Synth
CREATE TABLE IF NOT EXISTS rj_deeptutor_lazygraphrag_index_f41 (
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
CREATE INDEX IF NOT EXISTS idx_f41_state_tenant
    ON rj_deeptutor_lazygraphrag_index_f41 (tenant_id, deleted_at);

CREATE TABLE IF NOT EXISTS rj_deeptutor_lazygraphrag_f41_usage_ledger (
    ledger_id TEXT PRIMARY KEY,
    tenant_id TEXT NOT NULL,
    actor_id TEXT NOT NULL,
    resource_id TEXT NOT NULL,
    operation TEXT NOT NULL,
    units INTEGER NOT NULL CHECK (units >= 0),
    cost_micro_usd INTEGER NOT NULL CHECK (cost_micro_usd >= 0),
    created_at REAL NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_f41_ledger_tenant
    ON rj_deeptutor_lazygraphrag_f41_usage_ledger (tenant_id, created_at);

CREATE TABLE IF NOT EXISTS r42_f41_community_syntheses (
    synth_id TEXT PRIMARY KEY,
    tenant_id TEXT NOT NULL,
    resource_id TEXT NOT NULL,
    query_sha256 TEXT NOT NULL,
    communities_visited INTEGER NOT NULL CHECK (communities_visited >= 0),
    tokens_used INTEGER NOT NULL CHECK (tokens_used >= 0),
    cost_ratio REAL NOT NULL,
    fallback_used INTEGER NOT NULL DEFAULT 0,
    created_at REAL NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_f41_synth_tenant
    ON r42_f41_community_syntheses (tenant_id, resource_id, created_at);

-- R42-F42: HippoRAG2 Personalized PageRank Retr
CREATE TABLE IF NOT EXISTS rj_deeptutor_hipporag2_graphs_f42 (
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
CREATE INDEX IF NOT EXISTS idx_f42_state_tenant
    ON rj_deeptutor_hipporag2_graphs_f42 (tenant_id, deleted_at);

CREATE TABLE IF NOT EXISTS rj_deeptutor_hipporag2_f42_usage_ledger (
    ledger_id TEXT PRIMARY KEY,
    tenant_id TEXT NOT NULL,
    actor_id TEXT NOT NULL,
    resource_id TEXT NOT NULL,
    operation TEXT NOT NULL,
    units INTEGER NOT NULL CHECK (units >= 0),
    cost_micro_usd INTEGER NOT NULL CHECK (cost_micro_usd >= 0),
    created_at REAL NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_f42_ledger_tenant
    ON rj_deeptutor_hipporag2_f42_usage_ledger (tenant_id, created_at);

CREATE TABLE IF NOT EXISTS r42_f42_ppr_queries (
    query_id TEXT PRIMARY KEY,
    tenant_id TEXT NOT NULL,
    resource_id TEXT NOT NULL,
    seed_count INTEGER NOT NULL CHECK (seed_count >= 0),
    returned_nodes INTEGER NOT NULL CHECK (returned_nodes >= 0),
    latency_ms REAL NOT NULL,
    tokens_estimated INTEGER NOT NULL CHECK (tokens_estimated >= 0),
    created_at REAL NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_f42_ppr_tenant
    ON r42_f42_ppr_queries (tenant_id, resource_id, created_at);

-- R42-F43: SymPy/Z3/Lean4 Symbolic STEM Verifier
CREATE TABLE IF NOT EXISTS rj_deeptutor_symbolic_verifiers_f43 (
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
CREATE INDEX IF NOT EXISTS idx_f43_state_tenant
    ON rj_deeptutor_symbolic_verifiers_f43 (tenant_id, deleted_at);

CREATE TABLE IF NOT EXISTS rj_deeptutor_verifier_f43_usage_ledger (
    ledger_id TEXT PRIMARY KEY,
    tenant_id TEXT NOT NULL,
    actor_id TEXT NOT NULL,
    resource_id TEXT NOT NULL,
    operation TEXT NOT NULL,
    units INTEGER NOT NULL CHECK (units >= 0),
    cost_micro_usd INTEGER NOT NULL CHECK (cost_micro_usd >= 0),
    created_at REAL NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_f43_ledger_tenant
    ON rj_deeptutor_verifier_f43_usage_ledger (tenant_id, created_at);

CREATE TABLE IF NOT EXISTS r42_f43_verification_runs (
    run_id TEXT PRIMARY KEY,
    tenant_id TEXT NOT NULL,
    resource_id TEXT NOT NULL,
    engine TEXT NOT NULL,
    steps_checked INTEGER NOT NULL CHECK (steps_checked >= 0),
    all_sound INTEGER NOT NULL DEFAULT 0,
    elapsed_ms REAL NOT NULL,
    created_at REAL NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_f43_runs_tenant
    ON r42_f43_verification_runs (tenant_id, resource_id, created_at);

-- R42-F44: R22 ReBAC Edge-Filtered Graph Walk
CREATE TABLE IF NOT EXISTS rj_deeptutor_rebac_walks_f44 (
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
CREATE INDEX IF NOT EXISTS idx_f44_state_tenant
    ON rj_deeptutor_rebac_walks_f44 (tenant_id, deleted_at);

CREATE TABLE IF NOT EXISTS rj_deeptutor_rebac_f44_usage_ledger (
    ledger_id TEXT PRIMARY KEY,
    tenant_id TEXT NOT NULL,
    actor_id TEXT NOT NULL,
    resource_id TEXT NOT NULL,
    operation TEXT NOT NULL,
    units INTEGER NOT NULL CHECK (units >= 0),
    cost_micro_usd INTEGER NOT NULL CHECK (cost_micro_usd >= 0),
    created_at REAL NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_f44_ledger_tenant
    ON rj_deeptutor_rebac_f44_usage_ledger (tenant_id, created_at);

CREATE TABLE IF NOT EXISTS r42_f44_walk_audits (
    walk_id TEXT PRIMARY KEY,
    tenant_id TEXT NOT NULL,
    resource_id TEXT NOT NULL,
    zed_token TEXT NOT NULL,
    visited_count INTEGER NOT NULL CHECK (visited_count >= 0),
    pruned_count INTEGER NOT NULL CHECK (pruned_count >= 0),
    overhead_ms REAL NOT NULL,
    created_at REAL NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_f44_walks_tenant
    ON r42_f44_walk_audits (tenant_id, resource_id, created_at);

-- R42-F45: Bi-Temporal Fact & Conflict Versioning
CREATE TABLE IF NOT EXISTS rj_deeptutor_bitemporal_stores_f45 (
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
CREATE INDEX IF NOT EXISTS idx_f45_state_tenant
    ON rj_deeptutor_bitemporal_stores_f45 (tenant_id, deleted_at);

CREATE TABLE IF NOT EXISTS rj_deeptutor_bitemporal_f45_usage_ledger (
    ledger_id TEXT PRIMARY KEY,
    tenant_id TEXT NOT NULL,
    actor_id TEXT NOT NULL,
    resource_id TEXT NOT NULL,
    operation TEXT NOT NULL,
    units INTEGER NOT NULL CHECK (units >= 0),
    cost_micro_usd INTEGER NOT NULL CHECK (cost_micro_usd >= 0),
    created_at REAL NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_f45_ledger_tenant
    ON rj_deeptutor_bitemporal_f45_usage_ledger (tenant_id, created_at);

CREATE TABLE IF NOT EXISTS r42_f45_temporal_facts (
    fact_id TEXT PRIMARY KEY,
    tenant_id TEXT NOT NULL,
    resource_id TEXT NOT NULL,
    subject TEXT NOT NULL,
    predicate TEXT NOT NULL,
    object_value TEXT NOT NULL,
    valid_from REAL NOT NULL,
    valid_to REAL,
    ingested_at REAL NOT NULL,
    superseded_by TEXT
);
CREATE INDEX IF NOT EXISTS idx_f45_facts_tenant
    ON r42_f45_temporal_facts (tenant_id, resource_id, subject, predicate, valid_from);
