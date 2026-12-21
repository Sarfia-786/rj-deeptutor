-- R42 Batch 11 Migration (R42-F51 .. R42-F55) — Issue #29
-- Idempotent IF NOT EXISTS schema for normalized state, immutable usage ledgers,
-- dual-index 2-phase commits, visual diagram edges, viewport LOD snapshots,
-- citation-grounded proof audits, and ontology quarantine queue.

-- ============================================================================
-- R42-F51: R24 Hybrid + R42 Graph Dual-Index Sync
-- ============================================================================
CREATE TABLE IF NOT EXISTS rj_deeptutor_dual_index_syncs_f51 (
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
CREATE INDEX IF NOT EXISTS idx_f51_state_tenant
    ON rj_deeptutor_dual_index_syncs_f51 (tenant_id, deleted_at);

CREATE TABLE IF NOT EXISTS rj_deeptutor_dual_sync_f51_usage_ledger (
    ledger_id TEXT PRIMARY KEY,
    tenant_id TEXT NOT NULL,
    actor_id TEXT NOT NULL,
    resource_id TEXT NOT NULL,
    operation TEXT NOT NULL,
    units INTEGER NOT NULL CHECK (units >= 0),
    cost_micro_usd INTEGER NOT NULL CHECK (cost_micro_usd >= 0),
    created_at REAL NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_f51_ledger_tenant
    ON rj_deeptutor_dual_sync_f51_usage_ledger (tenant_id, created_at);

CREATE TABLE IF NOT EXISTS r42_f51_sync_commits (
    commit_id TEXT PRIMARY KEY,
    tenant_id TEXT NOT NULL,
    resource_id TEXT NOT NULL,
    doc_id TEXT NOT NULL,
    vector_indexed INTEGER NOT NULL,
    graph_indexed INTEGER NOT NULL,
    outbox_recovered INTEGER NOT NULL,
    elapsed_ms REAL NOT NULL,
    created_at REAL NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_r42_f51_commits_tenant
    ON r42_f51_sync_commits (tenant_id, resource_id, created_at);

-- ============================================================================
-- R42-F52: ColQwen2 Visual-PDF & Diagram Grapher
-- ============================================================================
CREATE TABLE IF NOT EXISTS rj_deeptutor_visual_graphers_f52 (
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
CREATE INDEX IF NOT EXISTS idx_f52_state_tenant
    ON rj_deeptutor_visual_graphers_f52 (tenant_id, deleted_at);

CREATE TABLE IF NOT EXISTS rj_deeptutor_visual_f52_usage_ledger (
    ledger_id TEXT PRIMARY KEY,
    tenant_id TEXT NOT NULL,
    actor_id TEXT NOT NULL,
    resource_id TEXT NOT NULL,
    operation TEXT NOT NULL,
    units INTEGER NOT NULL CHECK (units >= 0),
    cost_micro_usd INTEGER NOT NULL CHECK (cost_micro_usd >= 0),
    created_at REAL NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_f52_ledger_tenant
    ON rj_deeptutor_visual_f52_usage_ledger (tenant_id, created_at);

CREATE TABLE IF NOT EXISTS r42_f52_diagram_edges (
    edge_id TEXT PRIMARY KEY,
    tenant_id TEXT NOT NULL,
    resource_id TEXT NOT NULL,
    page_id TEXT NOT NULL,
    source_figure TEXT NOT NULL,
    target_symbol TEXT NOT NULL,
    maxsim_score REAL NOT NULL,
    binary_quantized INTEGER NOT NULL,
    created_at REAL NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_r42_f52_edges_tenant
    ON r42_f52_diagram_edges (tenant_id, resource_id, page_id);

-- ============================================================================
-- R42-F53: Interactive 3D/2D Concept Graph Explorer
-- ============================================================================
CREATE TABLE IF NOT EXISTS rj_deeptutor_graph_explorers_f53 (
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
CREATE INDEX IF NOT EXISTS idx_f53_state_tenant
    ON rj_deeptutor_graph_explorers_f53 (tenant_id, deleted_at);

CREATE TABLE IF NOT EXISTS rj_deeptutor_explorer_f53_usage_ledger (
    ledger_id TEXT PRIMARY KEY,
    tenant_id TEXT NOT NULL,
    actor_id TEXT NOT NULL,
    resource_id TEXT NOT NULL,
    operation TEXT NOT NULL,
    units INTEGER NOT NULL CHECK (units >= 0),
    cost_micro_usd INTEGER NOT NULL CHECK (cost_micro_usd >= 0),
    created_at REAL NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_f53_ledger_tenant
    ON rj_deeptutor_explorer_f53_usage_ledger (tenant_id, created_at);

CREATE TABLE IF NOT EXISTS r42_f53_viewport_snapshots (
    snapshot_id TEXT PRIMARY KEY,
    tenant_id TEXT NOT NULL,
    resource_id TEXT NOT NULL,
    raw_nodes INTEGER NOT NULL,
    rendered_nodes INTEGER NOT NULL,
    estimated_fps REAL NOT NULL,
    lod_active INTEGER NOT NULL,
    created_at REAL NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_r42_f53_snap_tenant
    ON r42_f53_viewport_snapshots (tenant_id, resource_id, created_at);

-- ============================================================================
-- R42-F54: Citation-Grounded Multi-Hop Proof Chain
-- ============================================================================
CREATE TABLE IF NOT EXISTS rj_deeptutor_proof_chains_f54 (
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
CREATE INDEX IF NOT EXISTS idx_f54_state_tenant
    ON rj_deeptutor_proof_chains_f54 (tenant_id, deleted_at);

CREATE TABLE IF NOT EXISTS rj_deeptutor_proof_f54_usage_ledger (
    ledger_id TEXT PRIMARY KEY,
    tenant_id TEXT NOT NULL,
    actor_id TEXT NOT NULL,
    resource_id TEXT NOT NULL,
    operation TEXT NOT NULL,
    units INTEGER NOT NULL CHECK (units >= 0),
    cost_micro_usd INTEGER NOT NULL CHECK (cost_micro_usd >= 0),
    created_at REAL NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_f54_ledger_tenant
    ON rj_deeptutor_proof_f54_usage_ledger (tenant_id, created_at);

CREATE TABLE IF NOT EXISTS r42_f54_proof_audits (
    audit_id TEXT PRIMARY KEY,
    tenant_id TEXT NOT NULL,
    resource_id TEXT NOT NULL,
    supported_hops INTEGER NOT NULL,
    pruned_claims INTEGER NOT NULL,
    backing_ratio REAL NOT NULL,
    created_at REAL NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_r42_f54_audits_tenant
    ON r42_f54_proof_audits (tenant_id, resource_id, created_at);

-- ============================================================================
-- R42-F55: Domain Ontology & Schema Compiler
-- ============================================================================
CREATE TABLE IF NOT EXISTS rj_deeptutor_ontology_compilers_f55 (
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
CREATE INDEX IF NOT EXISTS idx_f55_state_tenant
    ON rj_deeptutor_ontology_compilers_f55 (tenant_id, deleted_at);

CREATE TABLE IF NOT EXISTS rj_deeptutor_ontology_f55_usage_ledger (
    ledger_id TEXT PRIMARY KEY,
    tenant_id TEXT NOT NULL,
    actor_id TEXT NOT NULL,
    resource_id TEXT NOT NULL,
    operation TEXT NOT NULL,
    units INTEGER NOT NULL CHECK (units >= 0),
    cost_micro_usd INTEGER NOT NULL CHECK (cost_micro_usd >= 0),
    created_at REAL NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_f55_ledger_tenant
    ON rj_deeptutor_ontology_f55_usage_ledger (tenant_id, created_at);

CREATE TABLE IF NOT EXISTS r42_f55_quarantine_queue (
    quarantine_id TEXT PRIMARY KEY,
    tenant_id TEXT NOT NULL,
    resource_id TEXT NOT NULL,
    subject_type TEXT NOT NULL,
    predicate TEXT NOT NULL,
    object_type TEXT NOT NULL,
    reason TEXT NOT NULL,
    created_at REAL NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_r42_f55_quarantine_tenant
    ON r42_f55_quarantine_queue (tenant_id, resource_id, created_at);
