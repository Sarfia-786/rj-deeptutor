-- Windows are shared by all workers, including after a restart.
CREATE TABLE IF NOT EXISTS r42_guard_windows (
    feature_id TEXT NOT NULL,
    tenant_id TEXT NOT NULL,
    kind TEXT NOT NULL,
    observed_at REAL NOT NULL
);
CREATE INDEX IF NOT EXISTS r42_guard_lookup ON r42_guard_windows
    (feature_id, tenant_id, kind, observed_at);
CREATE INDEX IF NOT EXISTS r42_guard_expiry ON r42_guard_windows (observed_at);
