-- Run exactly once on ae0c6ba D1, while writes and exports are stopped.
-- Preserve old IDs privately so expired and returning legacy records cannot enter a new cohort.
ALTER TABLE submissions ADD COLUMN first_received_week TEXT NOT NULL DEFAULT '1970-W01';
CREATE TABLE legacy_contributors (contributor_id TEXT PRIMARY KEY);
INSERT INTO legacy_contributors SELECT contributor_id FROM submissions;
CREATE TABLE contributor_first_seen (contributor_id TEXT PRIMARY KEY, first_received_week TEXT NOT NULL);
CREATE TABLE export_checkpoint (id INTEGER PRIMARY KEY CHECK (id = 1), through_week TEXT NOT NULL);
INSERT INTO export_checkpoint (id, through_week) VALUES (1, '1970-W01');

CREATE TABLE IF NOT EXISTS export_revision (id INTEGER PRIMARY KEY CHECK (id = 1), revision INTEGER NOT NULL);
INSERT OR IGNORE INTO export_revision (id, revision) VALUES (1, 0);
