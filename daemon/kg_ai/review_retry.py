"""Back off exhausted article guards for AI review requests."""
from datetime import datetime, timedelta

from kg_daemon.claims import queue_review
from kg_daemon.db import utcnow

TASK = 'ai-review-2'
LANE = 'model:' + TASK
BACKOFF = 'review_retry_backoff'
EXHAUSTED = 'review_retries_exhausted'
DELAYS = (timedelta(hours=1), timedelta(hours=4), timedelta(hours=24))


def _later(stamp, delay):
    return (datetime.fromisoformat(stamp.replace('Z', '+00:00')) + delay).strftime('%Y-%m-%dT%H:%M:%SZ')


def _record(conn, item, attempts, retry_at, reason, now):
    rid = queue_review(conn, 'guard_attempts_exhausted', 'ai_request', item,
                       {'task': TASK}, dedupe_key='guard-ai:' + item, now=now)
    conn.execute("""UPDATE review_queue SET payload_json=json_set(payload_json,
        '$.retry_attempts', ?, '$.retry_at', ?, '$.retry_reason', ?),
        created_at=CASE WHEN state='resolved' THEN ? ELSE created_at END, state='open', resolved_at=NULL
        WHERE review_id=?""", (attempts, retry_at, reason, now, rid))


def blocked_reason(guard, item):
    row = guard.item(item)
    if row is None or (row['reason'] is None and row['attempts'] < guard.attempts):
        return None
    attempts, retry_at = row['review_retry_attempts'], row['review_retry_at']
    if attempts >= len(DELAYS):
        return EXHAUSTED
    now = utcnow()
    if retry_at is None:
        # Existing incidents already waited since the original exhaustion alert.
        conn = guard.conn
        alert = conn.execute("SELECT created_at FROM review_queue WHERE dedupe_key=? AND state='open'",
                             ('guard-ai:' + item,)).fetchone()
        retry_at = _later(alert['created_at'] if alert else now, DELAYS[0])
        with conn:
            conn.execute("UPDATE guard_item SET review_retry_at=?, reason='attempts_exhausted' WHERE lane=? AND item_key=?",
                         (retry_at, LANE, item))
            _record(conn, item, attempts, retry_at, BACKOFF, now)
    return BACKOFF if retry_at > now else None


def claim(conn, item):
    """Charge one due retry in the same savepoint as the request reservation."""
    now = utcnow()
    row = conn.execute("""UPDATE guard_item SET attempts=attempts+1, review_retry_attempts=review_retry_attempts+1,
        review_retry_at=NULL WHERE lane=? AND item_key=? AND review_retry_at<=?
        AND review_retry_attempts<? RETURNING review_retry_attempts""", (LANE, item, now, len(DELAYS))).fetchone()
    if row is None:
        return False
    attempts = row[0]
    retry_at = _later(now, DELAYS[attempts]) if attempts < len(DELAYS) else None
    reason = BACKOFF if retry_at else EXHAUSTED
    conn.execute('UPDATE guard_item SET review_retry_at=?, reason=? WHERE lane=? AND item_key=?',
                 (retry_at, 'attempts_exhausted' if retry_at else EXHAUSTED, LANE, item))
    _record(conn, item, attempts, retry_at, reason, now)
    return True


def refund(conn, item):
    """Restore eligibility when a reserved retry never entered transport."""
    now = utcnow()
    row = conn.execute("""UPDATE guard_item SET attempts=attempts-1, review_retry_attempts=review_retry_attempts-1,
        review_retry_at=?, reason='attempts_exhausted' WHERE lane=? AND item_key=? AND review_retry_attempts>0
        RETURNING review_retry_attempts""", (now, LANE, item)).fetchone()
    if row is not None:
        _record(conn, item, row[0], now, BACKOFF, now)
    return row is not None


def recovered(conn, item):
    conn.execute("""UPDATE review_queue SET state='resolved', resolved_at=?, payload_json=json_set(payload_json,
        '$.retry_at', NULL, '$.retry_reason', 'review_retry_recovered') WHERE dedupe_key=? AND state='open'""",
        (utcnow(), 'guard-ai:' + item))
