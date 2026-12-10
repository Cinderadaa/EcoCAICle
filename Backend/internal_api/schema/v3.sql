-- Corporate OAuth callback transactions and opaque application sessions.
-- OAuth access/refresh tokens are deliberately not persisted.
CREATE TABLE IF NOT EXISTS corporate_oauth_transactions (
    state_hash TEXT PRIMARY KEY,
    binding_hash TEXT NOT NULL,
    code_verifier TEXT NOT NULL,
    redirect_uri TEXT NOT NULL,
    expires_at INTEGER NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_corporate_oauth_transactions_expiry
    ON corporate_oauth_transactions(expires_at);

CREATE TABLE IF NOT EXISTS corporate_sessions (
    token_hash TEXT PRIMARY KEY,
    subject TEXT NOT NULL,
    username TEXT NOT NULL,
    roles_json TEXT NOT NULL CHECK (json_valid(roles_json)),
    csrf_token TEXT NOT NULL,
    expires_at INTEGER NOT NULL,
    created_at TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ', 'now'))
);
CREATE INDEX IF NOT EXISTS idx_corporate_sessions_expiry ON corporate_sessions(expires_at);
