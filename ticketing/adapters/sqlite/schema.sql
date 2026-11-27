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

CREATE TABLE IF NOT EXISTS event (
  id                    TEXT PRIMARY KEY,
  organizer_id          TEXT NOT NULL REFERENCES app_user(id),
  title                 TEXT NOT NULL,
  category              TEXT NOT NULL,
  location              TEXT NOT NULL,
  description           TEXT NOT NULL DEFAULT '',
  cover_url             TEXT,
  start_at              TEXT,
  end_at                TEXT,
  sale_start_at         TEXT NOT NULL,
  registration_deadline TEXT NOT NULL,
  status                TEXT NOT NULL,
  visibility            TEXT NOT NULL,
  delisting_reason      TEXT,
  review_note           TEXT,
  reviewed_by           TEXT REFERENCES app_user(id),
  reviewed_at           TEXT,
  min_price             TEXT,
  published_at          TEXT,
  created_at            TEXT NOT NULL,
  updated_at            TEXT NOT NULL,
  revision              INTEGER NOT NULL DEFAULT 0,
  version               INTEGER NOT NULL DEFAULT 0
);

CREATE INDEX IF NOT EXISTS idx_event_organizer ON event(organizer_id);
CREATE INDEX IF NOT EXISTS idx_event_status ON event(status, visibility, start_at);
CREATE INDEX IF NOT EXISTS idx_event_location ON event(location, start_at);
CREATE INDEX IF NOT EXISTS idx_event_min_price ON event(min_price);

CREATE TABLE IF NOT EXISTS event_session (
  id               TEXT PRIMARY KEY,
  event_id         TEXT NOT NULL REFERENCES event(id),
  start_at         TEXT NOT NULL,
  end_at           TEXT NOT NULL,
  location         TEXT NOT NULL,
  capacity         INTEGER NOT NULL,
  booked_count     INTEGER NOT NULL DEFAULT 0,
  next_waitlist_no INTEGER NOT NULL DEFAULT 0,
  settled_at       TEXT,
  version          INTEGER NOT NULL DEFAULT 0,
  CHECK (booked_count <= capacity),
  CHECK (booked_count >= 0)
);

CREATE INDEX IF NOT EXISTS idx_session_event ON event_session(event_id);
CREATE INDEX IF NOT EXISTS idx_session_end ON event_session(end_at, settled_at);

CREATE TABLE IF NOT EXISTS ticket_type (
  id         TEXT PRIMARY KEY,
  session_id TEXT NOT NULL REFERENCES event_session(id),
  name       TEXT NOT NULL,
  price      TEXT NOT NULL,
  quota      INTEGER NOT NULL,
  sold_count INTEGER NOT NULL DEFAULT 0,
  CHECK (sold_count <= quota),
  CHECK (sold_count >= 0)
);

CREATE INDEX IF NOT EXISTS idx_ticket_session ON ticket_type(session_id);

CREATE TABLE IF NOT EXISTS registration (
  id              TEXT PRIMARY KEY,
  event_id        TEXT NOT NULL REFERENCES event(id),
  session_id      TEXT NOT NULL REFERENCES event_session(id),
  ticket_type_id  TEXT NOT NULL REFERENCES ticket_type(id),
  participant_id  TEXT NOT NULL REFERENCES app_user(id),
  purchaser_id    TEXT NOT NULL REFERENCES app_user(id),
  status          TEXT NOT NULL,
  waitlist_no     INTEGER,
  seat_no         INTEGER,
  payment_status  TEXT NOT NULL,
  payment_ref     TEXT NOT NULL,
  qr_nonce        TEXT NOT NULL,
  created_at      TEXT NOT NULL,
  updated_at      TEXT NOT NULL,
  version         INTEGER NOT NULL DEFAULT 0,
  CHECK (status IN ('waitlisted','registered','checked_in','absent','cancelled','invalidated')),
  CHECK (payment_status IN ('paid','refunded'))
);

CREATE INDEX IF NOT EXISTS idx_registration_session_status ON registration(session_id, status);
CREATE INDEX IF NOT EXISTS idx_registration_participant ON registration(participant_id);
CREATE INDEX IF NOT EXISTS idx_registration_purchaser ON registration(purchaser_id);
CREATE INDEX IF NOT EXISTS idx_registration_event_status ON registration(event_id, status);

CREATE UNIQUE INDEX IF NOT EXISTS uq_registration_active
  ON registration(session_id, participant_id)
  WHERE status IN ('waitlisted','registered','checked_in','absent');

CREATE UNIQUE INDEX IF NOT EXISTS uq_registration_waitlist
  ON registration(session_id, waitlist_no)
  WHERE waitlist_no IS NOT NULL;

CREATE TABLE IF NOT EXISTS check_in (
  id              TEXT PRIMARY KEY,
  registration_id TEXT NOT NULL UNIQUE REFERENCES registration(id),
  inspector_id    TEXT NOT NULL REFERENCES app_user(id),
  checked_in_at   TEXT NOT NULL,
  method          TEXT NOT NULL,
  note            TEXT
);

CREATE TABLE IF NOT EXISTS idempotency_record (
  actor_id     TEXT NOT NULL REFERENCES app_user(id),
  scope        TEXT NOT NULL,
  key          TEXT NOT NULL,
  request_hash TEXT NOT NULL,
  status       TEXT NOT NULL,
  result_json  TEXT,
  created_at   TEXT NOT NULL,
  updated_at   TEXT NOT NULL,
  PRIMARY KEY (actor_id, scope, key)
);

CREATE TABLE IF NOT EXISTS evaluation (
  id             TEXT PRIMARY KEY,
  event_id       TEXT NOT NULL REFERENCES event(id),
  session_id     TEXT NOT NULL REFERENCES event_session(id),
  participant_id TEXT NOT NULL REFERENCES app_user(id),
  rating         INTEGER NOT NULL,
  content        TEXT NOT NULL DEFAULT '',
  created_at     TEXT NOT NULL,
  UNIQUE (session_id, participant_id),
  CHECK (rating BETWEEN 1 AND 5)
);

CREATE INDEX IF NOT EXISTS idx_evaluation_event ON evaluation(event_id);

CREATE TABLE IF NOT EXISTS report (
  id          TEXT PRIMARY KEY,
  event_id    TEXT NOT NULL REFERENCES event(id),
  reporter_id TEXT NOT NULL REFERENCES app_user(id),
  reason      TEXT NOT NULL,
  status      TEXT NOT NULL,
  handled_by  TEXT REFERENCES app_user(id),
  result_note TEXT,
  created_at  TEXT NOT NULL,
  handled_at  TEXT,
  CHECK (status IN ('pending','dismissed','warned','unlisted'))
);

CREATE INDEX IF NOT EXISTS idx_report_status ON report(status);

CREATE TABLE IF NOT EXISTS favorite (
  user_id    TEXT NOT NULL REFERENCES app_user(id),
  event_id   TEXT NOT NULL REFERENCES event(id),
  created_at TEXT NOT NULL,
  PRIMARY KEY (user_id, event_id)
);

CREATE INDEX IF NOT EXISTS idx_favorite_event ON favorite(event_id);

CREATE TABLE IF NOT EXISTS notification_message (
  id           TEXT PRIMARY KEY,
  user_id      TEXT NOT NULL REFERENCES app_user(id),
  type         TEXT NOT NULL,
  event_id     TEXT,
  payload_json TEXT NOT NULL,
  created_at   TEXT NOT NULL,
  read_at      TEXT,
  dedupe_key   TEXT NOT NULL,
  UNIQUE (user_id, type, dedupe_key)
);

CREATE INDEX IF NOT EXISTS idx_notification_user
  ON notification_message(user_id, created_at);

CREATE TABLE IF NOT EXISTS export_request (
  id           TEXT PRIMARY KEY,
  event_id     TEXT NOT NULL REFERENCES event(id),
  requester_id TEXT NOT NULL REFERENCES app_user(id),
  purpose      TEXT NOT NULL,
  scope        TEXT NOT NULL,
  status       TEXT NOT NULL,
  approved_by  TEXT REFERENCES app_user(id),
  created_at   TEXT NOT NULL,
  decided_at   TEXT,
  CHECK (scope IN ('masked','full')),
  CHECK (status IN ('pending','approved','rejected'))
);

CREATE TABLE IF NOT EXISTS outbox_message (
  id              TEXT PRIMARY KEY,
  event_type      TEXT NOT NULL,
  payload_json    TEXT NOT NULL,
  created_at      TEXT NOT NULL,
  published_at    TEXT,
  attempts        INTEGER NOT NULL DEFAULT 0,
  last_error      TEXT,
  next_attempt_at TEXT
);

CREATE INDEX IF NOT EXISTS idx_outbox_pending
  ON outbox_message(published_at, next_attempt_at);

PRAGMA user_version = 1;
