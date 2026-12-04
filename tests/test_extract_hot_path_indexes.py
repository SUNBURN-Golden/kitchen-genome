"""The per-document host yield window must use indexes, not scan review_queue/extraction."""
from kg_daemon import db as kgdb
from kg_collect import pipeline


def _plan(conn, sql, args):
    return ' | '.join(row[3] for row in conn.execute('EXPLAIN QUERY PLAN ' + sql, args))


def test_host_yield_window_query_is_indexed(tmp_path):
    conn = kgdb.connect(str(tmp_path / 'kg.db'))
    kgdb.migrate(conn)
    sql = f"""SELECT f.fetch_id, (SELECT COUNT(*) FROM extraction e WHERE e.fetch_id=f.fetch_id) n
              FROM fetch_record f WHERE f.host=? AND f.outcome='ok' AND f.method NOT IN ({','.join('?' * len(pipeline.NON_PROSE_METHODS))})
              AND NOT EXISTS (SELECT 1 FROM review_queue q WHERE q.reason='skipped_entertainment' AND q.subject_type='fetch' AND q.subject_id=f.fetch_id)
              ORDER BY f.fetched_at DESC, f.rowid DESC LIMIT 6"""
    plan = _plan(conn, sql, ('example.test', *pipeline.NON_PROSE_METHODS))
    assert 'idx_review_queue_subject' in plan
    assert 'SCAN q' not in plan and 'SCAN e' not in plan
    assert 'idx_extraction_fetch' in plan


def test_host_yield_window_still_works(tmp_path):
    conn = kgdb.connect(str(tmp_path / 'kg.db'))
    kgdb.migrate(conn)
    assert pipeline.host_yield_window(conn, 'example.test') == {'docs': [], 'silent': False, 'yielding': False}
