-- Extraction hot path (2026-12-04 KST). host_yield_window() runs once per extracted
-- document. Without these indexes its NOT EXISTS review_queue probe scanned the whole
-- queue for every fetch on the host (about 2 s per document on a 35k-fetch host),
-- which made a 10k-document drain take hours of rule-only work.
CREATE INDEX IF NOT EXISTS idx_review_queue_subject ON review_queue(subject_type, subject_id, reason);
CREATE INDEX IF NOT EXISTS idx_fetch_host_time ON fetch_record(host, outcome, fetched_at);
CREATE INDEX IF NOT EXISTS idx_extraction_fetch ON extraction(fetch_id);
