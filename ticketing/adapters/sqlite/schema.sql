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

CREATE TABLE IF NOT EXISTS app_user (
  id                 TEXT PRIMARY KEY,
  account            TEXT NOT NULL UNIQUE,
  display_name       TEXT NOT NULL,
  password_hash      TEXT NOT NULL,
  phone              TEXT NOT NULL DEFAULT '',
  roles_json         TEXT NOT NULL,
  is_active          INTEGER NOT NULL DEFAULT 1,
  failed_login_count INTEGER NOT NULL DEFAULT 0,
  locked_until       TEXT,
  created_at         TEXT NOT NULL,
  version            INTEGER NOT NULL DEFAULT 0
);

CREATE TABLE IF NOT EXISTS auth_session (
  token_hash     TEXT PRIMARY KEY,
  user_id        TEXT NOT NULL REFERENCES app_user(id),
  issued_at      TEXT NOT NULL,
  last_active_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS organizer_application (
  id           TEXT PRIMARY KEY,
  applicant_id TEXT NOT NULL REFERENCES app_user(id),
  reason       TEXT NOT NULL,
  status       TEXT NOT NULL,
  submitted_at TEXT NOT NULL,
  reviewed_by  TEXT REFERENCES app_user(id),
  review_note  TEXT,
  reviewed_at  TEXT
);

CREATE INDEX IF NOT EXISTS idx_application_status ON organizer_application(status);

CREATE TABLE IF NOT EXISTS blacklist_entry (
  organizer_id   TEXT NOT NULL REFERENCES app_user(id),
  participant_id TEXT NOT NULL REFERENCES app_user(id),
  reason         TEXT NOT NULL,
  created_at     TEXT NOT NULL,
  PRIMARY KEY (organizer_id, participant_id)
);

CREATE TABLE IF NOT EXISTS session_assignment (
  session_id   TEXT NOT NULL,
  inspector_id TEXT NOT NULL REFERENCES app_user(id),
  assigned_by  TEXT NOT NULL REFERENCES app_user(id),
  assigned_at  TEXT NOT NULL,
  revoked_at   TEXT,
  PRIMARY KEY (session_id, inspector_id)
);

PRAGMA user_version = 1;
