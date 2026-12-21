-- R42 Batch 2 (R42-F06 .. R42-F10) Complete 100% Production SQL Migration
-- Idempotent IF NOT EXISTS schema for normalized state, immutable usage ledgers,
-- temporal snapshots, durable dispatch deduplication, LTI 1.3 nonce replay protection,
-- ReBAC outbox replay tracking, and zero-PII DLP audit logs.

-- R42-F06: Temporal Knowledge-Graph Versioning
CREATE TABLE IF NOT EXISTS rj_deeptutor_core_f06_state_f06 (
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
CREATE INDEX IF NOT EXISTS idx_f06_state_tenant
    ON rj_deeptutor_core_f06_state_f06 (tenant_id, deleted_at);

CREATE TABLE IF NOT EXISTS rj_deeptutor_core_f06_usage_ledger (
    ledger_id TEXT PRIMARY KEY,
    tenant_id TEXT NOT NULL,
    actor_id TEXT NOT NULL,
    resource_id TEXT NOT NULL,
    operation TEXT NOT NULL,
    units INTEGER NOT NULL CHECK (units >= 0),
    cost_micro_usd INTEGER NOT NULL CHECK (cost_micro_usd >= 0),
    created_at REAL NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_f06_ledger_tenant
    ON rj_deeptutor_core_f06_usage_ledger (tenant_id, created_at);

CREATE TABLE IF NOT EXISTS r42_f06_temporal_versions (
    snapshot_id TEXT PRIMARY KEY,
    resource_id TEXT NOT NULL,
    tenant_id TEXT NOT NULL,
    version INTEGER NOT NULL,
    valid_from_epoch REAL NOT NULL,
    valid_to_epoch REAL,
    ranked_nodes_json TEXT NOT NULL,
    audit_checksum TEXT NOT NULL,
    created_at REAL NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_f06_versions_lookup
    ON r42_f06_temporal_versions (tenant_id, resource_id, valid_from_epoch);

-- R42-F07: R10/R02 Socratic Voice Tutoring Loop
CREATE TABLE IF NOT EXISTS rj_deeptutor_core_f07_state_f07 (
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
CREATE INDEX IF NOT EXISTS idx_f07_state_tenant
    ON rj_deeptutor_core_f07_state_f07 (tenant_id, deleted_at);

CREATE TABLE IF NOT EXISTS rj_deeptutor_core_f07_usage_ledger (
    ledger_id TEXT PRIMARY KEY,
    tenant_id TEXT NOT NULL,
    actor_id TEXT NOT NULL,
    resource_id TEXT NOT NULL,
    operation TEXT NOT NULL,
    units INTEGER NOT NULL CHECK (units >= 0),
    cost_micro_usd INTEGER NOT NULL CHECK (cost_micro_usd >= 0),
    created_at REAL NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_f07_ledger_tenant
    ON rj_deeptutor_core_f07_usage_ledger (tenant_id, created_at);

CREATE TABLE IF NOT EXISTS r42_f07_dispatch_deliveries (
    tenant_id TEXT NOT NULL,
    resource_id TEXT NOT NULL,
    dispatch_key TEXT NOT NULL,
    target_pool TEXT NOT NULL,
    attempt_count INTEGER NOT NULL DEFAULT 1,
    delivery_status TEXT NOT NULL,
    fallback_used INTEGER NOT NULL DEFAULT 0,
    socratic_prompt TEXT NOT NULL,
    signature_hmac TEXT NOT NULL,
    created_at REAL NOT NULL,
    PRIMARY KEY (tenant_id, resource_id, dispatch_key)
);

-- R42-F08: LTI 1.3 University & LMS Integration
CREATE TABLE IF NOT EXISTS rj_deeptutor_core_f08_state_f08 (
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
CREATE INDEX IF NOT EXISTS idx_f08_state_tenant
    ON rj_deeptutor_core_f08_state_f08 (tenant_id, deleted_at);

CREATE TABLE IF NOT EXISTS rj_deeptutor_core_f08_usage_ledger (
    ledger_id TEXT PRIMARY KEY,
    tenant_id TEXT NOT NULL,
    actor_id TEXT NOT NULL,
    resource_id TEXT NOT NULL,
    operation TEXT NOT NULL,
    units INTEGER NOT NULL CHECK (units >= 0),
    cost_micro_usd INTEGER NOT NULL CHECK (cost_micro_usd >= 0),
    created_at REAL NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_f08_ledger_tenant
    ON rj_deeptutor_core_f08_usage_ledger (tenant_id, created_at);

CREATE TABLE IF NOT EXISTS r42_f08_used_nonces (
    tenant_id TEXT NOT NULL,
    client_id TEXT NOT NULL,
    nonce_hmac TEXT NOT NULL,
    used_at REAL NOT NULL,
    PRIMARY KEY (tenant_id, client_id, nonce_hmac)
);

CREATE TABLE IF NOT EXISTS r42_f08_grade_passbacks (
    passback_id TEXT PRIMARY KEY,
    tenant_id TEXT NOT NULL,
    resource_id TEXT NOT NULL,
    lineitem_id TEXT NOT NULL,
    student_sub_sha256 TEXT NOT NULL,
    score_given REAL NOT NULL,
    score_maximum REAL NOT NULL,
    status TEXT NOT NULL,
    created_at REAL NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_f08_passbacks_tenant
    ON r42_f08_grade_passbacks (tenant_id, resource_id, created_at);

-- R42-F09: R22 Authzed ReBAC & Tenant Isolation
CREATE TABLE IF NOT EXISTS rj_deeptutor_reliability_incidents_f09 (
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
CREATE INDEX IF NOT EXISTS idx_f09_state_tenant
    ON rj_deeptutor_reliability_incidents_f09 (tenant_id, deleted_at);

CREATE TABLE IF NOT EXISTS rj_deeptutor_reliability_f09_usage_ledger (
    ledger_id TEXT PRIMARY KEY,
    tenant_id TEXT NOT NULL,
    actor_id TEXT NOT NULL,
    resource_id TEXT NOT NULL,
    operation TEXT NOT NULL,
    units INTEGER NOT NULL CHECK (units >= 0),
    cost_micro_usd INTEGER NOT NULL CHECK (cost_micro_usd >= 0),
    created_at REAL NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_f09_ledger_tenant
    ON rj_deeptutor_reliability_f09_usage_ledger (tenant_id, created_at);

CREATE TABLE IF NOT EXISTS r42_f09_outbox_replays (
    replay_id TEXT PRIMARY KEY,
    tenant_id TEXT NOT NULL,
    resource_id TEXT NOT NULL,
    replayed_event_count INTEGER NOT NULL,
    status TEXT NOT NULL,
    created_at REAL NOT NULL
);

-- R42-F10: R38 Unified AI Router & DLP Guardrails
CREATE TABLE IF NOT EXISTS rj_deeptutor_ai_routing_traces_f10 (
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
CREATE INDEX IF NOT EXISTS idx_f10_state_tenant
    ON rj_deeptutor_ai_routing_traces_f10 (tenant_id, deleted_at);

CREATE TABLE IF NOT EXISTS rj_deeptutor_ai_f10_usage_ledger (
    ledger_id TEXT PRIMARY KEY,
    tenant_id TEXT NOT NULL,
    actor_id TEXT NOT NULL,
    resource_id TEXT NOT NULL,
    operation TEXT NOT NULL,
    units INTEGER NOT NULL CHECK (units >= 0),
    cost_micro_usd INTEGER NOT NULL CHECK (cost_micro_usd >= 0),
    created_at REAL NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_f10_ledger_tenant
    ON rj_deeptutor_ai_f10_usage_ledger (tenant_id, created_at);

CREATE TABLE IF NOT EXISTS r42_f10_dlp_audit_log (
    audit_id TEXT PRIMARY KEY,
    tenant_id TEXT NOT NULL,
    resource_id TEXT NOT NULL,
    action_taken TEXT NOT NULL,
    selected_model TEXT NOT NULL,
    findings_json TEXT NOT NULL,
    prompt_fingerprint_sha256 TEXT NOT NULL,
    router_overhead_ms REAL NOT NULL,
    created_at REAL NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_f10_dlp_audit_tenant
    ON r42_f10_dlp_audit_log (tenant_id, resource_id, created_at);
