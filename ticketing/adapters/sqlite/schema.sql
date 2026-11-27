PRAGMA foreign_keys = ON;

CREATE TABLE IF NOT EXISTS audit_entry (
  id            TEXT PRIMARY KEY,
  at            TEXT NOT NULL,
  actor_id      TEXT,
  actor_account TEXT,
  actor_role    TEXT,
  action        TEXT NOT NULL,
  target_type   TEXT NOT NULL,
  target_id     TEXT NOT NULL,
  before_json   TEXT,
  after_json    TEXT,
  result        TEXT NOT NULL,
  ip            TEXT,
  CHECK (actor_id IS NOT NULL OR actor_account IS NOT NULL)
);

CREATE INDEX IF NOT EXISTS idx_audit_at ON audit_entry(at);
CREATE INDEX IF NOT EXISTS idx_audit_actor ON audit_entry(actor_id);
CREATE INDEX IF NOT EXISTS idx_audit_target ON audit_entry(target_type, target_id);

PRAGMA user_version = 1;
