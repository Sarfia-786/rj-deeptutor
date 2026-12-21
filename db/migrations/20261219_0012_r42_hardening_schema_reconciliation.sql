-- Migration 0012: R42 Batch 1-11 Hardening & Schema Reconciliation
-- Part of #28, #29, #32

CREATE TABLE IF NOT EXISTS r42_f38_web_workspace_prefs (
    resource_id TEXT PRIMARY KEY,
    tenant_id TEXT NOT NULL,
    user_id TEXT NOT NULL,
    prefs_json TEXT NOT NULL DEFAULT '{}',
    updated_at REAL NOT NULL
);

CREATE TABLE IF NOT EXISTS r42_f39_desktop_device_cursors (
    device_id TEXT PRIMARY KEY,
    tenant_id TEXT NOT NULL,
    resource_id TEXT NOT NULL,
    last_seq INTEGER NOT NULL DEFAULT 0,
    pending_ops_json TEXT NOT NULL DEFAULT '[]',
    updated_at REAL NOT NULL
);

CREATE TABLE IF NOT EXISTS r42_f40_platform_bindings_ext (
    binding_id TEXT PRIMARY KEY,
    tenant_id TEXT NOT NULL,
    resource_id TEXT NOT NULL,
    platform_id TEXT NOT NULL,
    binding_status TEXT NOT NULL DEFAULT 'active',
    zed_token TEXT NOT NULL DEFAULT '',
    updated_at REAL NOT NULL
);

CREATE TABLE IF NOT EXISTS r42_jwt_revocations (
    jti TEXT PRIMARY KEY,
    tenant_id TEXT NOT NULL,
    revoked_at REAL NOT NULL,
    expires_at REAL NOT NULL
);
