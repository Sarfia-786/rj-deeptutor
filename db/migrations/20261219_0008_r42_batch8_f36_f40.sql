-- R42 Batch 8 (R42-F36 .. R42-F40) Complete 100% Production SQL Migration
-- Idempotent IF NOT EXISTS schema for normalized state, immutable usage ledgers,
-- multi-region replication events, cross-org federation grants, standalone web route audits,
-- offline desktop delta-sync logs, and P6 StrataIQ platform bridge hops.

-- R42-F36: Active-Active Multi-Region Geo-Replication
CREATE TABLE IF NOT EXISTS rj_deeptutor_regional_shard_directory_f36 (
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
CREATE INDEX IF NOT EXISTS idx_f36_state_tenant
    ON rj_deeptutor_regional_shard_directory_f36 (tenant_id, deleted_at);

CREATE TABLE IF NOT EXISTS rj_deeptutor_infra_f36_usage_ledger (
    ledger_id TEXT PRIMARY KEY,
    tenant_id TEXT NOT NULL,
    actor_id TEXT NOT NULL,
    resource_id TEXT NOT NULL,
    operation TEXT NOT NULL,
    units INTEGER NOT NULL CHECK (units >= 0),
    cost_micro_usd INTEGER NOT NULL CHECK (cost_micro_usd >= 0),
    created_at REAL NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_f36_ledger_tenant
    ON rj_deeptutor_infra_f36_usage_ledger (tenant_id, created_at);

CREATE TABLE IF NOT EXISTS r42_f36_replication_events (
    repl_id TEXT PRIMARY KEY,
    tenant_id TEXT NOT NULL,
    resource_id TEXT NOT NULL,
    source_region TEXT NOT NULL,
    target_region TEXT NOT NULL,
    ttfb_ms REAL NOT NULL,
    payload_sha256 TEXT NOT NULL,
    fallback_used INTEGER NOT NULL DEFAULT 0,
    created_at REAL NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_f36_repl_tenant
    ON r42_f36_replication_events (tenant_id, resource_id, created_at);

-- R42-F37: Cross-Org Federated Sharing & Data Marketplace
CREATE TABLE IF NOT EXISTS rj_deeptutor_ecosystem_federation_links_f37 (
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
CREATE INDEX IF NOT EXISTS idx_f37_state_tenant
    ON rj_deeptutor_ecosystem_federation_links_f37 (tenant_id, deleted_at);

CREATE TABLE IF NOT EXISTS rj_deeptutor_enterprise_f37_usage_ledger (
    ledger_id TEXT PRIMARY KEY,
    tenant_id TEXT NOT NULL,
    actor_id TEXT NOT NULL,
    resource_id TEXT NOT NULL,
    operation TEXT NOT NULL,
    units INTEGER NOT NULL CHECK (units >= 0),
    cost_micro_usd INTEGER NOT NULL CHECK (cost_micro_usd >= 0),
    created_at REAL NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_f37_ledger_tenant
    ON rj_deeptutor_enterprise_f37_usage_ledger (tenant_id, created_at);

CREATE TABLE IF NOT EXISTS r42_f37_handshake_grants (
    grant_id TEXT PRIMARY KEY,
    tenant_id TEXT NOT NULL,
    resource_id TEXT NOT NULL,
    partner_org_id TEXT NOT NULL,
    negotiated_caps_json TEXT NOT NULL,
    grant_hmac_sha256 TEXT NOT NULL,
    negotiation_ms REAL NOT NULL,
    created_at REAL NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_f37_grants_tenant
    ON r42_f37_handshake_grants (tenant_id, resource_id, created_at);

-- R42-F38: Standalone Web Application
CREATE TABLE IF NOT EXISTS rj_deeptutor_web_workspace_sessions_f38 (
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
CREATE INDEX IF NOT EXISTS idx_f38_state_tenant
    ON rj_deeptutor_web_workspace_sessions_f38 (tenant_id, deleted_at);

CREATE TABLE IF NOT EXISTS rj_deeptutor_web_f38_usage_ledger (
    ledger_id TEXT PRIMARY KEY,
    tenant_id TEXT NOT NULL,
    actor_id TEXT NOT NULL,
    resource_id TEXT NOT NULL,
    operation TEXT NOT NULL,
    units INTEGER NOT NULL CHECK (units >= 0),
    cost_micro_usd INTEGER NOT NULL CHECK (cost_micro_usd >= 0),
    created_at REAL NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_f38_ledger_tenant
    ON rj_deeptutor_web_f38_usage_ledger (tenant_id, created_at);

CREATE TABLE IF NOT EXISTS r42_f38_route_audits (
    audit_id TEXT PRIMARY KEY,
    tenant_id TEXT NOT NULL,
    resource_id TEXT NOT NULL,
    route_path TEXT NOT NULL,
    lcp_ms REAL NOT NULL,
    cls_score REAL NOT NULL,
    inp_ms REAL NOT NULL,
    wcag_critical_count INTEGER NOT NULL CHECK (wcag_critical_count >= 0),
    created_at REAL NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_f38_audits_tenant
    ON r42_f38_route_audits (tenant_id, resource_id, created_at);

-- R42-F39: Standalone Desktop Application
CREATE TABLE IF NOT EXISTS rj_deeptutor_desktop_sync_state_f39 (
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
CREATE INDEX IF NOT EXISTS idx_f39_state_tenant
    ON rj_deeptutor_desktop_sync_state_f39 (tenant_id, deleted_at);

CREATE TABLE IF NOT EXISTS rj_deeptutor_desktop_f39_usage_ledger (
    ledger_id TEXT PRIMARY KEY,
    tenant_id TEXT NOT NULL,
    actor_id TEXT NOT NULL,
    resource_id TEXT NOT NULL,
    operation TEXT NOT NULL,
    units INTEGER NOT NULL CHECK (units >= 0),
    cost_micro_usd INTEGER NOT NULL CHECK (cost_micro_usd >= 0),
    created_at REAL NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_f39_ledger_tenant
    ON rj_deeptutor_desktop_f39_usage_ledger (tenant_id, created_at);

CREATE TABLE IF NOT EXISTS r42_f39_delta_sync_log (
    sync_id TEXT PRIMARY KEY,
    tenant_id TEXT NOT NULL,
    resource_id TEXT NOT NULL,
    device_id TEXT NOT NULL,
    from_seq INTEGER NOT NULL,
    to_seq INTEGER NOT NULL,
    conflict_count INTEGER NOT NULL CHECK (conflict_count >= 0),
    created_at REAL NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_f39_sync_tenant
    ON r42_f39_delta_sync_log (tenant_id, resource_id, to_seq);

-- R42-F40: Final Platform Integration (P6: StrataIQ Intelligence Cloud)
CREATE TABLE IF NOT EXISTS rj_deeptutor_platform_integration_bindings_f40 (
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
CREATE INDEX IF NOT EXISTS idx_f40_state_tenant
    ON rj_deeptutor_platform_integration_bindings_f40 (tenant_id, deleted_at);

CREATE TABLE IF NOT EXISTS rj_deeptutor_platform_f40_usage_ledger (
    ledger_id TEXT PRIMARY KEY,
    tenant_id TEXT NOT NULL,
    actor_id TEXT NOT NULL,
    resource_id TEXT NOT NULL,
    operation TEXT NOT NULL,
    units INTEGER NOT NULL CHECK (units >= 0),
    cost_micro_usd INTEGER NOT NULL CHECK (cost_micro_usd >= 0),
    created_at REAL NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_f40_ledger_tenant
    ON rj_deeptutor_platform_f40_usage_ledger (tenant_id, created_at);

CREATE TABLE IF NOT EXISTS r42_f40_bridge_hops (
    hop_id TEXT PRIMARY KEY,
    tenant_id TEXT NOT NULL,
    resource_id TEXT NOT NULL,
    source_repo TEXT NOT NULL,
    target_repo TEXT NOT NULL,
    event_type TEXT NOT NULL,
    hop_overhead_ms REAL NOT NULL,
    fallback_used INTEGER NOT NULL DEFAULT 0,
    created_at REAL NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_f40_hops_tenant
    ON r42_f40_bridge_hops (tenant_id, resource_id, created_at);
