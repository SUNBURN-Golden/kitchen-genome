ALTER TABLE guard_item ADD COLUMN review_retry_attempts INTEGER NOT NULL DEFAULT 0;
ALTER TABLE guard_item ADD COLUMN review_retry_at TEXT;
