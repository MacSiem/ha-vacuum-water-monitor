-- Lean Cloudflare D1 schema for Vacuum Water Monitor community intake (VWM 5.20.0, M5).
-- Designed for Cloudflare Free plan limits (10 ms CPU/req & cron, 100k row writes/day incl. indexes):
--   - 4 tables; the first POST additionally records a hashed cohort key.
--   - Zero aggregation in Worker; GitHub Action pages raw payload_json with ephemeral SHA-256 IDs.
--   - Zero IP addresses, user agents, cookies, or timestamps finer than ISO week.
--   - submissions expire on an ISO week boundary; deletion hashes and cohort keys persist.

CREATE TABLE IF NOT EXISTS submissions (
  contributor_id TEXT PRIMARY KEY,
  secret_hash TEXT NOT NULL,
  received_week TEXT NOT NULL,
  first_received_week TEXT NOT NULL DEFAULT '1970-W01',
  expires_at INTEGER NOT NULL,
  payload_json TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS deleted_ids (
  contributor_id TEXT PRIMARY KEY,
  expires_at INTEGER NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_submissions_expires ON submissions(expires_at);
CREATE INDEX IF NOT EXISTS idx_deleted_ids_expires ON deleted_ids(expires_at);

-- A reservation is permanent even when a later public PR fails: never reuse a cohort.
CREATE TABLE IF NOT EXISTS export_checkpoint (
  id INTEGER PRIMARY KEY CHECK (id = 1),
  through_week TEXT NOT NULL
);
INSERT OR IGNORE INTO export_checkpoint (id, through_week) VALUES (1, '1970-W01');

-- A hashed ID keeps its original cohort even if a submission expires and returns.
CREATE TABLE IF NOT EXISTS contributor_first_seen (
  contributor_id TEXT PRIMARY KEY,
  first_received_week TEXT NOT NULL
);

-- Legacy IDs are private migration anchors and excluded from every new cohort.
CREATE TABLE IF NOT EXISTS legacy_contributors (contributor_id TEXT PRIMARY KEY);

CREATE TABLE IF NOT EXISTS export_revision (id INTEGER PRIMARY KEY CHECK (id = 1), revision INTEGER NOT NULL);
INSERT OR IGNORE INTO export_revision (id, revision) VALUES (1, 0);
