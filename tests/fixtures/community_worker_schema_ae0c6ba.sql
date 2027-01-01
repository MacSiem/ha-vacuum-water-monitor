-- Lean Cloudflare D1 schema for Vacuum Water Monitor community intake (VWM 5.20.0, M5).
-- Designed for Cloudflare Free plan limits (10 ms CPU/req & cron, 100k row writes/day incl. indexes):
--   - 2 tables, 2 indexes total (1 POST = 1 INSERT OR REPLACE = ~2 row writes incl. index).
--   - Zero aggregation in Worker; GitHub Action pages raw payload_json with ephemeral SHA-256 IDs.
--   - Zero IP addresses, user agents, cookies, or timestamps finer than ISO week.
--   - expires_at is rounded to ISO week start (Monday 00:00 UTC), purged after 52 weeks.

CREATE TABLE IF NOT EXISTS submissions (
  contributor_id TEXT PRIMARY KEY,
  secret_hash TEXT NOT NULL,
  received_week TEXT NOT NULL,
  expires_at INTEGER NOT NULL,
  payload_json TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS deleted_ids (
  contributor_id TEXT PRIMARY KEY,
  expires_at INTEGER NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_submissions_expires ON submissions(expires_at);
CREATE INDEX IF NOT EXISTS idx_deleted_ids_expires ON deleted_ids(expires_at);
