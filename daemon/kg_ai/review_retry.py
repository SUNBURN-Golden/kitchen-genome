"""Back off exhausted article guards for AI review requests."""
from datetime import datetime, timedelta
import os

from kg_daemon.claims import queue_review
from kg_daemon.db import utcnow

TASK = 'ai-review-2'
LANE = 'model:' + TASK
BACKOFF = 'review_retry_backoff'
EXHAUSTED = 'review_retries_exhausted'
DELAYS = (timedelta(hours=1), timedelta(hours=4), timedelta(hours=24))
REARM_AFTER = timedelta(days=7)


def _rearm_after():
    try:
        days = int(os.environ.get('KG_REVIEW_REARM_DAYS', REARM_AFTER.days))
        return timedelta(days=days) if days >= 1 else REARM_AFTER
    except (ValueError, OverflowError):
        return REARM_AFTER


def _later(stamp, delay):
    return (datetime.fromisoformat(stamp.replace('Z', '+00:00')) + delay).strftime('%Y-%m-%dT%H:%M:%SZ')


def _record(conn, item, attempts, retry_at, reason, now):
    key = 'guard-ai:' + item
    queue_review(conn, 'guard_attempts_exhausted', 'ai_request', item,
                 {'task': TASK}, dedupe_key=key, now=now)
    conn.execute("""UPDATE review_queue SET payload_json=json_set(payload_json,
        '$.retry_attempts', ?, '$.retry_at', ?, '$.retry_reason', ?, '$.exhausted_at', ?),
        created_at=CASE WHEN state='resolved' THEN ? ELSE created_at END, state='open', resolved_at=NULL
        WHERE dedupe_key=?""", (attempts, retry_at, reason, now if reason == EXHAUSTED else None, now, key))


def _rearm(conn, item, now):
    # Check the current cycle in the reset itself so concurrent drains cannot
    # reset a newer exhaustion. Only legacy alerts need the creation time.
    with conn:
        reset = conn.execute("""UPDATE guard_item SET review_retry_attempts=0,
            review_retry_at=?, reason='attempts_exhausted'
            WHERE lane=? AND item_key=? AND review_retry_attempts>=?
            AND EXISTS (SELECT 1 FROM review_queue WHERE dedupe_key=? AND state='open'
                AND datetime(coalesce(json_extract(payload_json, '$.exhausted_at'), created_at))
                    <= datetime(?, ?))""",
            (now, LANE, item, len(DELAYS), 'guard-ai:' + item, now, f'-{_rearm_after().days} days'))
        if not reset.rowcount:
            return False
        _record(conn, item, 0, now, 'review_retry_rearmed', now)
        return True


def blocked_reason(guard, item):
    row = guard.item(item)
    if row is None or (row['reason'] is None and row['attempts'] < guard.attempts):
        return None
    attempts, retry_at = row['review_retry_attempts'], row['review_retry_at']
    now = utcnow()
    if attempts >= len(DELAYS):
        return None if _rearm(guard.conn, item, now) else EXHAUSTED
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
    """Restore a due retry after non-dispatch or a definite unbilled refusal."""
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
