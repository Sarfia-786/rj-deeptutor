-- R42 Batch 6 (R42-F26 .. R42-F30) Complete 100% Production SQL Migration
-- Idempotent IF NOT EXISTS schema for normalized state, immutable usage ledgers,
-- DKIM/MTA-STS email dispatches, SCIM/ReBAC hash-chained audit logs,
-- LightRAG 2-hop graph edges, streaming voice/TTS audio chunks, and OCR page extractions.

-- R42-F26: R25 Branded Email Edge & Inbound Reply Pipe
CREATE TABLE IF NOT EXISTS rj_deeptutor_comms_delivery_log_f26 (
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
CREATE INDEX IF NOT EXISTS idx_f26_state_tenant
    ON rj_deeptutor_comms_delivery_log_f26 (tenant_id, deleted_at);

CREATE TABLE IF NOT EXISTS rj_deeptutor_comms_f26_usage_ledger (
    ledger_id TEXT PRIMARY KEY,
    tenant_id TEXT NOT NULL,
    actor_id TEXT NOT NULL,
    resource_id TEXT NOT NULL,
    operation TEXT NOT NULL,
    units INTEGER NOT NULL CHECK (units >= 0),
    cost_micro_usd INTEGER NOT NULL CHECK (cost_micro_usd >= 0),
    created_at REAL NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_f26_ledger_tenant
    ON rj_deeptutor_comms_f26_usage_ledger (tenant_id, created_at);

CREATE TABLE IF NOT EXISTS r42_f26_email_dispatches (
    dispatch_id TEXT PRIMARY KEY,
    tenant_id TEXT NOT NULL,
    resource_id TEXT NOT NULL,
    recipient TEXT NOT NULL,
    subject TEXT NOT NULL,
    dkim_signature TEXT NOT NULL,
    reply_token TEXT NOT NULL,
    relay_mode TEXT NOT NULL,
    enqueue_ms REAL NOT NULL,
    created_at REAL NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_f26_dispatches_tenant
    ON r42_f26_email_dispatches (tenant_id, resource_id, created_at);

-- R42-F27: SSO (SAML/OIDC), SCIM & Immutable Audit Log
CREATE TABLE IF NOT EXISTS rj_deeptutor_enterprise_scim_sync_f27 (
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
CREATE INDEX IF NOT EXISTS idx_f27_state_tenant
    ON rj_deeptutor_enterprise_scim_sync_f27 (tenant_id, deleted_at);

CREATE TABLE IF NOT EXISTS rj_deeptutor_enterprise_f27_usage_ledger (
    ledger_id TEXT PRIMARY KEY,
    tenant_id TEXT NOT NULL,
    actor_id TEXT NOT NULL,
    resource_id TEXT NOT NULL,
    operation TEXT NOT NULL,
    units INTEGER NOT NULL CHECK (units >= 0),
    cost_micro_usd INTEGER NOT NULL CHECK (cost_micro_usd >= 0),
    created_at REAL NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_f27_ledger_tenant
    ON rj_deeptutor_enterprise_f27_usage_ledger (tenant_id, created_at);

CREATE TABLE IF NOT EXISTS r42_f27_scim_audit_chain (
    audit_id TEXT PRIMARY KEY,
    tenant_id TEXT NOT NULL,
    resource_id TEXT NOT NULL,
    seq_no INTEGER NOT NULL,
    action TEXT NOT NULL,
    tuples_json TEXT NOT NULL,
    prev_sha256 TEXT NOT NULL,
    entry_sha256 TEXT NOT NULL,
    created_at REAL NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_f27_audit_tenant
    ON r42_f27_scim_audit_chain (tenant_id, resource_id, seq_no);

-- R42-F28: R42 LightRAG Multi-Hop Context Enrichment
CREATE TABLE IF NOT EXISTS rj_deeptutor_graph_sync_entities_f28 (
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
CREATE INDEX IF NOT EXISTS idx_f28_state_tenant
    ON rj_deeptutor_graph_sync_entities_f28 (tenant_id, deleted_at);

CREATE TABLE IF NOT EXISTS rj_deeptutor_graph_f28_usage_ledger (
    ledger_id TEXT PRIMARY KEY,
    tenant_id TEXT NOT NULL,
    actor_id TEXT NOT NULL,
    resource_id TEXT NOT NULL,
    operation TEXT NOT NULL,
    units INTEGER NOT NULL CHECK (units >= 0),
    cost_micro_usd INTEGER NOT NULL CHECK (cost_micro_usd >= 0),
    created_at REAL NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_f28_ledger_tenant
    ON rj_deeptutor_graph_f28_usage_ledger (tenant_id, created_at);

CREATE TABLE IF NOT EXISTS r42_f28_graph_edges (
    edge_id TEXT PRIMARY KEY,
    tenant_id TEXT NOT NULL,
    resource_id TEXT NOT NULL,
    src_entity TEXT NOT NULL,
    relation TEXT NOT NULL,
    dst_entity TEXT NOT NULL,
    weight REAL NOT NULL DEFAULT 1.0,
    context_text TEXT NOT NULL,
    created_at REAL NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_f28_edges_tenant
    ON r42_f28_graph_edges (tenant_id, resource_id, src_entity);

-- R42-F29: R02 Multilingual TTS & R10 Voice Command Mode
CREATE TABLE IF NOT EXISTS rj_deeptutor_audio_media_sessions_f29 (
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
CREATE INDEX IF NOT EXISTS idx_f29_state_tenant
    ON rj_deeptutor_audio_media_sessions_f29 (tenant_id, deleted_at);

CREATE TABLE IF NOT EXISTS rj_deeptutor_audio_f29_usage_ledger (
    ledger_id TEXT PRIMARY KEY,
    tenant_id TEXT NOT NULL,
    actor_id TEXT NOT NULL,
    resource_id TEXT NOT NULL,
    operation TEXT NOT NULL,
    units INTEGER NOT NULL CHECK (units >= 0),
    cost_micro_usd INTEGER NOT NULL CHECK (cost_micro_usd >= 0),
    created_at REAL NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_f29_ledger_tenant
    ON rj_deeptutor_audio_f29_usage_ledger (tenant_id, created_at);

CREATE TABLE IF NOT EXISTS r42_f29_audio_chunks (
    chunk_id TEXT PRIMARY KEY,
    tenant_id TEXT NOT NULL,
    resource_id TEXT NOT NULL,
    language_code TEXT NOT NULL,
    codec TEXT NOT NULL,
    chunk_count INTEGER NOT NULL CHECK (chunk_count >= 0),
    audio_sha256 TEXT NOT NULL,
    ttfa_ms REAL NOT NULL,
    created_at REAL NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_f29_chunks_tenant
    ON r42_f29_audio_chunks (tenant_id, resource_id, created_at);

-- R42-F30: R34 Neural OCR & R43 Attachment Ingestion
CREATE TABLE IF NOT EXISTS rj_deeptutor_ocr_extraction_jobs_f30 (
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
CREATE INDEX IF NOT EXISTS idx_f30_state_tenant
    ON rj_deeptutor_ocr_extraction_jobs_f30 (tenant_id, deleted_at);

CREATE TABLE IF NOT EXISTS rj_deeptutor_ocr_f30_usage_ledger (
    ledger_id TEXT PRIMARY KEY,
    tenant_id TEXT NOT NULL,
    actor_id TEXT NOT NULL,
    resource_id TEXT NOT NULL,
    operation TEXT NOT NULL,
    units INTEGER NOT NULL CHECK (units >= 0),
    cost_micro_usd INTEGER NOT NULL CHECK (cost_micro_usd >= 0),
    created_at REAL NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_f30_ledger_tenant
    ON rj_deeptutor_ocr_f30_usage_ledger (tenant_id, created_at);

CREATE TABLE IF NOT EXISTS r42_f30_ocr_pages (
    page_id TEXT PRIMARY KEY,
    tenant_id TEXT NOT NULL,
    resource_id TEXT NOT NULL,
    page_number INTEGER NOT NULL CHECK (page_number >= 1),
    engine_selected TEXT NOT NULL,
    confidence REAL NOT NULL,
    markdown_sha256 TEXT NOT NULL,
    latency_ms REAL NOT NULL,
    created_at REAL NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_f30_pages_tenant
    ON r42_f30_ocr_pages (tenant_id, resource_id, page_number);
