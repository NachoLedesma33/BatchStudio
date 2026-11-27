-- Dueño de cada sesión y tokens de acceso para modo cloud.
-- En local todos los datos siguen perteneciendo a "local".
ALTER TABLE sessions ADD COLUMN owner_id TEXT NOT NULL DEFAULT 'local';

CREATE TABLE IF NOT EXISTS api_tokens (
  token_hash    TEXT PRIMARY KEY,
  session_id    TEXT NOT NULL REFERENCES sessions(id) ON DELETE CASCADE,
  created_at    TEXT NOT NULL,
  revoked_at    TEXT
);

CREATE INDEX IF NOT EXISTS idx_sessions_owner ON sessions(owner_id);
CREATE INDEX IF NOT EXISTS idx_tokens_session ON api_tokens(session_id);
