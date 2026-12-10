"""SQLite schema (plan section 4)."""
SCHEMA = """
CREATE TABLE IF NOT EXISTS jobs (
  job_id TEXT PRIMARY KEY NOT NULL, principal_id TEXT NOT NULL,
  idempotency_key TEXT NOT NULL, request_hash TEXT NOT NULL,
  status TEXT NOT NULL CHECK (status IN ('needs_input','queued','running',
    'cancel_requested','needs_review','completed','failed','cancelled')),
  version INTEGER NOT NULL CHECK (version >= 1),
  plan_hash TEXT NOT NULL CHECK (length(plan_hash) = 64),
  plan_json TEXT NOT NULL CHECK (json_valid(plan_json)),
  result_json TEXT CHECK (result_json IS NULL OR json_valid(result_json)),
  created_at INTEGER NOT NULL, updated_at INTEGER NOT NULL,
  UNIQUE (principal_id, idempotency_key)) STRICT;
CREATE TABLE IF NOT EXISTS approvals (
  approval_id TEXT PRIMARY KEY NOT NULL,
  job_id TEXT NOT NULL REFERENCES jobs(job_id),
  plan_hash TEXT NOT NULL CHECK (length(plan_hash) = 64),
  principal_id TEXT NOT NULL, approved_at INTEGER NOT NULL,
  expires_at INTEGER NOT NULL CHECK (expires_at > approved_at),
  used_at INTEGER, revoked_at INTEGER) STRICT;
CREATE INDEX IF NOT EXISTS approvals_lookup ON approvals(job_id, plan_hash, expires_at);
CREATE TABLE IF NOT EXISTS run_attempts (
  attempt_id TEXT PRIMARY KEY NOT NULL,
  job_id TEXT NOT NULL REFERENCES jobs(job_id),
  attempt_no INTEGER NOT NULL CHECK (attempt_no >= 1),
  state TEXT NOT NULL CHECK (state IN ('claimed','started','unknown','done')),
  external_id TEXT, lease_token TEXT NOT NULL, lease_until INTEGER NOT NULL,
  UNIQUE (job_id, attempt_no)) STRICT;
CREATE UNIQUE INDEX IF NOT EXISTS one_active_attempt ON run_attempts(job_id)
  WHERE state IN ('claimed','started','unknown');
CREATE TABLE IF NOT EXISTS events (
  sequence INTEGER PRIMARY KEY AUTOINCREMENT, event_id TEXT NOT NULL UNIQUE,
  job_id TEXT NOT NULL REFERENCES jobs(job_id), job_version INTEGER NOT NULL,
  kind TEXT NOT NULL, schema_version INTEGER NOT NULL CHECK (schema_version >= 1),
  payload_json TEXT NOT NULL CHECK (json_valid(payload_json)),
  occurred_at INTEGER NOT NULL, UNIQUE (job_id, job_version)) STRICT;
CREATE TABLE IF NOT EXISTS subscriber_versions (
  subscriber_id TEXT NOT NULL, subscriber_revision TEXT NOT NULL,
  config_json TEXT NOT NULL CHECK (json_valid(config_json)),
  PRIMARY KEY (subscriber_id, subscriber_revision)) STRICT;
CREATE TABLE IF NOT EXISTS active_subscribers (
  subscriber_id TEXT PRIMARY KEY NOT NULL, subscriber_revision TEXT NOT NULL,
  FOREIGN KEY (subscriber_id, subscriber_revision)
    REFERENCES subscriber_versions(subscriber_id, subscriber_revision)) STRICT;
CREATE TABLE IF NOT EXISTS outbox (
  event_id TEXT NOT NULL REFERENCES events(event_id), subscriber_id TEXT NOT NULL,
  subscriber_revision TEXT NOT NULL,
  state TEXT NOT NULL CHECK (state IN ('pending','leased','delivered','dead')),
  attempts INTEGER NOT NULL DEFAULT 0 CHECK (attempts >= 0),
  next_at INTEGER NOT NULL, lease_token TEXT, lease_until INTEGER,
  last_error_code TEXT, PRIMARY KEY (event_id, subscriber_id),
  FOREIGN KEY (subscriber_id, subscriber_revision)
    REFERENCES subscriber_versions(subscriber_id, subscriber_revision),
  CHECK ((state = 'leased' AND lease_token IS NOT NULL AND lease_until IS NOT NULL)
     OR (state <> 'leased' AND lease_token IS NULL AND lease_until IS NULL))) STRICT;
CREATE INDEX IF NOT EXISTS outbox_due ON outbox(state, next_at, lease_until);
CREATE TABLE IF NOT EXISTS proposals (
  proposal_id TEXT PRIMARY KEY NOT NULL, principal_id TEXT NOT NULL,
  proposal_json TEXT NOT NULL CHECK (json_valid(proposal_json)),
  created_at INTEGER NOT NULL, expires_at INTEGER NOT NULL) STRICT;
"""
