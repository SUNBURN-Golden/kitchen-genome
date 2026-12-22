"""Cool-down recovery for exhausted AI review article guards."""
import json

import pytest

from kg_ai import review_retry
from kg_collect.guard import Guard
from kg_daemon.claims import queue_review
from test_ai_review import env  # noqa: F401


@pytest.fixture
def exhausted(env, monkeypatch):
    conn = env[0]
    monkeypatch.delenv('KG_REVIEW_REARM_DAYS', raising=False)
    with conn:
        conn.execute("""INSERT INTO guard_item(lane,item_key,attempts,reason,review_retry_attempts)
            VALUES (?,'article',6,?,3)""", (review_retry.LANE, review_retry.EXHAUSTED))
        queue_review(conn, 'guard_attempts_exhausted', 'ai_request', 'article',
                     {'task': review_retry.TASK, 'retry_reason': review_retry.EXHAUSTED},
                     dedupe_key='guard-ai:article', now='2026-12-08T06:00:00Z')
    return Guard(conn, 'fixture', review_retry.LANE)


def alert(guard):
    row = guard.conn.execute("""SELECT payload_json FROM review_queue
        WHERE dedupe_key='guard-ai:article' AND state='open'""").fetchone()
    return json.loads(row[0])


def test_legacy_rearm_and_next_exhaustion(exhausted, monkeypatch):
    guard = exhausted
    now = '2026-12-15T05:59:59Z'
    monkeypatch.setattr(review_retry, 'utcnow', lambda: now)
    assert review_retry.blocked_reason(guard, 'article') == review_retry.EXHAUSTED
    assert guard.item('article')['review_retry_attempts'] == 3

    now = '2026-12-15T06:00:00Z'
    assert review_retry.blocked_reason(guard, 'article') is None
    row = guard.item('article')
    assert (row['attempts'], row['reason']) == (6, 'attempts_exhausted')
    assert (row['review_retry_attempts'], row['review_retry_at']) == (0, now)
    payload = alert(guard)
    assert (payload['retry_attempts'], payload['retry_at'], payload['retry_reason']) == (
        0, now, 'review_retry_rearmed')

    with guard.conn:
        assert review_retry.claim(guard.conn, 'article')
    row = guard.item('article')
    assert (row['attempts'], row['review_retry_attempts']) == (7, 1)
    assert review_retry.blocked_reason(guard, 'article') == review_retry.BACKOFF
    for now in ('2026-12-15T10:00:00Z', '2026-12-16T10:00:00Z'):
        with guard.conn:
            assert review_retry.claim(guard.conn, 'article')
    assert alert(guard)['exhausted_at'] == now
    now = '2026-12-23T09:59:59Z'
    assert review_retry.blocked_reason(guard, 'article') == review_retry.EXHAUSTED
    now = '2026-12-23T10:00:00Z'
    assert review_retry.blocked_reason(guard, 'article') is None
    assert guard.item('article')['attempts'] == 9


@pytest.mark.parametrize('days,due', [('1', True), ('2', False), ('0', False),
                                     ('-1', False), ('invalid', False), ('', False)])
def test_rearm_days(exhausted, monkeypatch, days, due):
    monkeypatch.setenv('KG_REVIEW_REARM_DAYS', days)
    now = '2026-12-09T06:00:00Z'
    monkeypatch.setattr(review_retry, 'utcnow', lambda: now)
    assert review_retry.blocked_reason(exhausted, 'article') == (None if due else review_retry.EXHAUSTED)
    now = '2026-12-15T06:00:00Z'
    assert review_retry.blocked_reason(exhausted, 'article') is None


def test_missing_alert_stays_exhausted(exhausted, monkeypatch):
    with exhausted.conn:
        exhausted.conn.execute("DELETE FROM review_queue WHERE dedupe_key='guard-ai:article'")
    monkeypatch.setattr(review_retry, 'utcnow', lambda: '2026-12-22T06:00:00Z')
    assert review_retry.blocked_reason(exhausted, 'article') == review_retry.EXHAUSTED
    assert exhausted.item('article')['review_retry_attempts'] == 3
