-- R42 Batch 10 Migration (R42-F46 .. R42-F50) — Issue #29
-- Idempotent IF NOT EXISTS schema for normalized state, immutable usage ledgers,
-- delta entity resolution logs, query routing decisions, BKT/FSRS mastery states,
-- prerequisite-gap root-cause traces, and Socratic hint FSM turns.

-- ============================================================================
-- R42-F46: Incremental Delta Entity-Resolution
-- ============================================================================
CREATE TABLE IF NOT EXISTS rj_deeptutor_delta_resolvers_f46 (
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
CREATE INDEX IF NOT EXISTS idx_f46_state_tenant
    ON rj_deeptutor_delta_resolvers_f46 (tenant_id, deleted_at);

CREATE TABLE IF NOT EXISTS rj_deeptutor_delta_f46_usage_ledger (
    ledger_id TEXT PRIMARY KEY,
    tenant_id TEXT NOT NULL,
    actor_id TEXT NOT NULL,
    resource_id TEXT NOT NULL,
    operation TEXT NOT NULL,
    units INTEGER NOT NULL CHECK (units >= 0),
    cost_micro_usd INTEGER NOT NULL CHECK (cost_micro_usd >= 0),
    created_at REAL NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_f46_ledger_tenant
    ON rj_deeptutor_delta_f46_usage_ledger (tenant_id, created_at);

CREATE TABLE IF NOT EXISTS r42_f46_merge_logs (
    merge_id TEXT PRIMARY KEY,
    tenant_id TEXT NOT NULL,
    resource_id TEXT NOT NULL,
    incoming_entity TEXT NOT NULL,
    canonical_entity TEXT NOT NULL,
    entity_type TEXT NOT NULL,
    cosine_similarity REAL NOT NULL,
    merged INTEGER NOT NULL,
    elapsed_ms REAL NOT NULL,
    created_at REAL NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_r42_f46_merge_tenant
    ON r42_f46_merge_logs (tenant_id, resource_id, created_at);

-- ============================================================================
-- R42-F47: Adaptive Query-Complexity Router
-- ============================================================================
CREATE TABLE IF NOT EXISTS rj_deeptutor_query_routers_f47 (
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
CREATE INDEX IF NOT EXISTS idx_f47_state_tenant
    ON rj_deeptutor_query_routers_f47 (tenant_id, deleted_at);

CREATE TABLE IF NOT EXISTS rj_deeptutor_router_f47_usage_ledger (
    ledger_id TEXT PRIMARY KEY,
    tenant_id TEXT NOT NULL,
    actor_id TEXT NOT NULL,
    resource_id TEXT NOT NULL,
    operation TEXT NOT NULL,
    units INTEGER NOT NULL CHECK (units >= 0),
    cost_micro_usd INTEGER NOT NULL CHECK (cost_micro_usd >= 0),
    created_at REAL NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_f47_ledger_tenant
    ON rj_deeptutor_router_f47_usage_ledger (tenant_id, created_at);

CREATE TABLE IF NOT EXISTS r42_f47_route_decisions (
    decision_id TEXT PRIMARY KEY,
    tenant_id TEXT NOT NULL,
    resource_id TEXT NOT NULL,
    query_sha256 TEXT NOT NULL,
    selected_tier TEXT NOT NULL,
    confidence REAL NOT NULL,
    route_latency_ms REAL NOT NULL,
    fallback_used INTEGER NOT NULL,
    created_at REAL NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_r42_f47_route_tenant
    ON r42_f47_route_decisions (tenant_id, resource_id, created_at);

-- ============================================================================
-- R42-F48: Bayesian Knowledge Tracing + FSRS Graph
-- ============================================================================
CREATE TABLE IF NOT EXISTS rj_deeptutor_bkt_fsrs_graphs_f48 (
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
CREATE INDEX IF NOT EXISTS idx_f48_state_tenant
    ON rj_deeptutor_bkt_fsrs_graphs_f48 (tenant_id, deleted_at);

CREATE TABLE IF NOT EXISTS rj_deeptutor_bkt_f48_usage_ledger (
    ledger_id TEXT PRIMARY KEY,
    tenant_id TEXT NOT NULL,
    actor_id TEXT NOT NULL,
    resource_id TEXT NOT NULL,
    operation TEXT NOT NULL,
    units INTEGER NOT NULL CHECK (units >= 0),
    cost_micro_usd INTEGER NOT NULL CHECK (cost_micro_usd >= 0),
    created_at REAL NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_f48_ledger_tenant
    ON rj_deeptutor_bkt_f48_usage_ledger (tenant_id, created_at);

CREATE TABLE IF NOT EXISTS r42_f48_mastery_states (
    state_id TEXT PRIMARY KEY,
    tenant_id TEXT NOT NULL,
    resource_id TEXT NOT NULL,
    learner_id TEXT NOT NULL,
    concept_id TEXT NOT NULL,
    p_mastery REAL NOT NULL,
    fsrs_stability_days REAL NOT NULL,
    next_review_days REAL NOT NULL,
    updated_at REAL NOT NULL,
    UNIQUE(tenant_id, resource_id, learner_id, concept_id)
);
CREATE INDEX IF NOT EXISTS idx_r42_f48_mastery_learner
    ON r42_f48_mastery_states (tenant_id, resource_id, learner_id);

-- ============================================================================
-- R42-F49: Prerequisite-Gap Root-Cause Backtracer
-- ============================================================================
CREATE TABLE IF NOT EXISTS rj_deeptutor_gap_backtracers_f49 (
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
CREATE INDEX IF NOT EXISTS idx_f49_state_tenant
    ON rj_deeptutor_gap_backtracers_f49 (tenant_id, deleted_at);

CREATE TABLE IF NOT EXISTS rj_deeptutor_gap_f49_usage_ledger (
    ledger_id TEXT PRIMARY KEY,
    tenant_id TEXT NOT NULL,
    actor_id TEXT NOT NULL,
    resource_id TEXT NOT NULL,
    operation TEXT NOT NULL,
    units INTEGER NOT NULL CHECK (units >= 0),
    cost_micro_usd INTEGER NOT NULL CHECK (cost_micro_usd >= 0),
    created_at REAL NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_f49_ledger_tenant
    ON rj_deeptutor_gap_f49_usage_ledger (tenant_id, created_at);

CREATE TABLE IF NOT EXISTS r42_f49_gap_traces (
    trace_id TEXT PRIMARY KEY,
    tenant_id TEXT NOT NULL,
    resource_id TEXT NOT NULL,
    learner_id TEXT NOT NULL,
    failed_concept TEXT NOT NULL,
    root_gap_concept TEXT NOT NULL,
    probes_used INTEGER NOT NULL,
    confirmed INTEGER NOT NULL,
    created_at REAL NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_r42_f49_gap_tenant
    ON r42_f49_gap_traces (tenant_id, resource_id, learner_id);

-- ============================================================================
-- R42-F50: Socratic Scaffolded Hint FSM (No-Spoil)
-- ============================================================================
CREATE TABLE IF NOT EXISTS rj_deeptutor_socratic_fsms_f50 (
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
CREATE INDEX IF NOT EXISTS idx_f50_state_tenant
    ON rj_deeptutor_socratic_fsms_f50 (tenant_id, deleted_at);

CREATE TABLE IF NOT EXISTS rj_deeptutor_socratic_f50_usage_ledger (
    ledger_id TEXT PRIMARY KEY,
    tenant_id TEXT NOT NULL,
    actor_id TEXT NOT NULL,
    resource_id TEXT NOT NULL,
    operation TEXT NOT NULL,
    units INTEGER NOT NULL CHECK (units >= 0),
    cost_micro_usd INTEGER NOT NULL CHECK (cost_micro_usd >= 0),
    created_at REAL NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_f50_ledger_tenant
    ON rj_deeptutor_socratic_f50_usage_ledger (tenant_id, created_at);

CREATE TABLE IF NOT EXISTS r42_f50_hint_turns (
    turn_id TEXT PRIMARY KEY,
    tenant_id TEXT NOT NULL,
    resource_id TEXT NOT NULL,
    session_id TEXT NOT NULL,
    stage TEXT NOT NULL,
    spoiler_blocked INTEGER NOT NULL,
    frustration_escalated INTEGER NOT NULL,
    created_at REAL NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_r42_f50_turns_session
    ON r42_f50_hint_turns (tenant_id, resource_id, session_id);
