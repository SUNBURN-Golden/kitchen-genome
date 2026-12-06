"""Exercise the review coordinator and crawl delivery with offline transports."""
from contextlib import closing
from datetime import datetime, timedelta
import fcntl
import json
import os
from pathlib import Path
import signal
import subprocess
import sys
import threading
import time

import pytest

from kg_ai import deepseek, drain, promotion, review, review_retry, sol
from kg_ai.budget import Budget
from kg_collect import drain as collect_drain
from kg_collect.site_publish import daily_lock_path
from kg_daemon.claims import queue_review
from kg_daemon.db import connect
from kg_daemon.seed_migration import migrate_seed
from test_ai_promotion import FIRST, SECOND, daily, finding, jobs
from test_ai_review import add, env  # noqa: F401
from test_deepseek_client import meter, response
from test_site_publication import publication_world, run_build  # noqa: F401
from tests_balance_fake import healthy_balance


def git(repo, *args):
    return subprocess.check_output(['git', '-C', str(repo), *args], text=True).strip()


def findings(payload):
    return json.JSONDecoder().raw_decode(json.loads(payload)['messages'][-1]['content'])[0]['findings']


def approve(payload, key, **kwargs):
    return response({'reviews': [{'id': f['id'], 'decision': 'approve', 'reason': 'fixture'}
                                 for f in findings(payload)]})


def pending(conn):
    return [json.loads(r['payload_json'])['ai_review']['delivery'] for r in conn.execute(review.PENDING_DELIVERIES)]


@pytest.fixture
def site(publication_world, monkeypatch):
    w = publication_world
    migrate_seed(w.conn, w.seed)
    w.log.touch()
    for field, value in (('user.name', 'Review Test'), ('user.email', 'review@example.test')):
        git(w.repo, 'config', field, value)
    git(w.repo, 'add', '.')
    git(w.repo, 'commit', '-qm', 'base')
    git(w.repo, 'update-ref', 'refs/remotes/origin/main', 'HEAD')
    home = Path(os.environ['KG_HOME'])
    (home / 'data_store').mkdir(parents=True)
    monkeypatch.setenv('KG_HEAVY_BUSY_MS', '60')
    monkeypatch.setenv('KG_DAILY_REPO', str(w.repo))
    monkeypatch.setattr(collect_drain, 'seoul_now', lambda: datetime(2026, 12, 5, 15, 5, tzinfo=collect_drain.KST))
    monkeypatch.setattr(sol, 'available', lambda: 'mock-codex')
    monkeypatch.setattr(sol, 'sol_transport', approve)
    return w


def test_cli_drain_replays_into_daily_crawl_and_acks_only_merged_output(site, monkeypatch, capsys):
    w = site
    _, rid_a, _ = finding(w, FIRST, role='헤드 셰프')
    _, rid_b, _ = finding(w, SECOND, host='newsis.com')
    before = w.seed_path.read_bytes(), w.log.read_bytes()
    # The daily run releases the real flock after hourly admission first checks it.
    with daily_lock_path(w.repo).open('a') as lock, monkeypatch.context() as waiting:
        fcntl.flock(lock, fcntl.LOCK_EX)

        def release_daily(delay):
            assert delay == drain.DAILY_LOCK_RETRY_SEC
            assert not list(w.conn.execute('SELECT run_id FROM daemon_run WHERE daemon=?', (review.DAEMON,)))
            fcntl.flock(lock, fcntl.LOCK_UN)

        waiting.setattr(drain, 'sleep', release_daily)
        assert review.main(['--db', str(w.db_path), 'review-drain', '--until', '15:50', '--codex']) == 0
    output = capsys.readouterr().out
    assert output.startswith('REVIEW_DRAIN=succeeded reason=empty ')
    assert 'approved=2 rejected=0 prechecked=0 failed=0 remaining=0' in output
    assert output == (w.db_path.parent / 'logs/review_drain.log').read_text()
    assert before == (w.seed_path.read_bytes(), w.log.read_bytes())
    assert git(w.repo, 'status', '--porcelain') == ''
    assert all(d['crawl_managed'] and d['audit']['model_meta']['provider'] == 'sol' for d in pending(w.conn))

    git(w.repo, 'checkout', '-qb', 'crawl/fixture')
    args = ['--db', str(w.db_path), '--seed', str(w.seed_path), '--log', str(w.log)]
    ack = args + ['--acknowledge-merged']
    run = args + ['--managed', '--delivery-only']
    with daily_lock_path(w.repo).open('a') as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        monkeypatch.setenv('KG_DAILY_LOCK_FD', str(lock.fileno()))
        # Standalone review must leave the hourly outbox for daily.
        assert review.main(args + ['--delivery-only']) == 0
        assert len(pending(w.conn)) == 2 and w.log.read_bytes() == b''
        # Replay a partial audit append on a clean daily invocation.
        w.log.write_bytes(b'{"at":"interrupted","quote":"\xec\x85')
        assert review.main(run) == 0
        ids = {rid_a, rid_b}
        written = [r for r in promotion.audit_rows(w.log) if r['review_id'] in ids]
        assert len(written) == 2 and all(r['published'] for r in written)
        assert len(pending(w.conn)) == 2
        assert jobs(json.loads(w.seed_path.read_text()))[0]['lineage_status'] == 'verified'
        first_delivery = w.seed_path.read_bytes(), w.log.read_bytes()
        assert review.main(run) == 0
        assert first_delivery == (w.seed_path.read_bytes(), w.log.read_bytes())
        assert daily(w, monkeypatch)['new_alumni_verified'] == 1
        run_build(w)
        for lang, badge in (('', 'AI 검토'), ('en', 'AI-reviewed')):
            page = (w.repo / 'web' / lang / 'k/mitou/index.html').read_text()
            assert badge in page and FIRST in page
        git(w.repo, 'add', 'data', 'crawler', 'web')
        git(w.repo, 'commit', '-qm', 'crawl output ready')
        assert review.main(ack) == 0 and len(pending(w.conn)) == 2
        git(w.repo, 'update-ref', 'refs/remotes/origin/main', 'HEAD')
        assert review.main(ack) == 0 and pending(w.conn) == []
    assert 'AI_REVIEW approved=0 rejected=0 published=2' in capsys.readouterr().out


def add_article_findings(conn, group, count, *, workload='fresh', slug=None):
    for i in range(count):
        xid = f'{group}:{i}'
        add(conn, xid, 'opening', '서울 한남동의 달빛정원은 2026-10-01 문을 열었다',
            rest='달빛정원', date='2026-10-01')
        conn.execute('UPDATE extraction SET canonical_url=?, workload=? WHERE extraction_id=?',
                     ('https://press.test/' + (slug or group), workload, xid))
    conn.commit()


@pytest.mark.parametrize('reason,state', [('conflict', 'open'), ('ai_inference', 'resolved')])
def test_extraction_without_an_ai_decision_does_not_hide_standalone_candidate(site, reason, state):
    w = site
    xid, _, _ = finding(w, FIRST)
    w.conn.execute('UPDATE review_queue SET reason=?, state=? WHERE subject_id=?', (reason, state, xid))
    now = review.utcnow()
    url = 'https://newsis.com/candidate'
    snapshot = w.raw.root / 'candidate.json'
    snapshot.write_text(json.dumps({'title': FIRST}, ensure_ascii=False), encoding='utf-8')
    w.conn.execute("INSERT INTO source(source_id,name,kind,host,tier,created_at) VALUES "
                   "('fixture','Fixture press','press','newsis.com','press',?)", (now,))
    w.conn.execute("INSERT INTO document(document_id,source_id,url,canonical_url,content_hash,fetched_at,raw_ref) VALUES "
                   "('fixture-doc','fixture',?,?,'fixture',?,?)", (url, url, now, str(snapshot)))
    w.conn.execute("""INSERT INTO candidate_fact(candidate_id,idempotency_key,document_id,source_id,fact_type,
                      payload_json,evidence_json,extractor,asserted_by,created_at)
                      VALUES ('candidate','fixture','fixture-doc','fixture','employment',?,?,'fixture','ai_inference',?)""",
                   (json.dumps({'label': 'employment_claim', 'chef_text': '민하늘', 'restaurant_text': '미토우'}),
                    json.dumps({'quote': FIRST, 'locator': {'extraction_id': xid}}), now))
    rid = queue_review(w.conn, 'ai_inference', 'candidate_fact', 'candidate', {}, dedupe_key='candidate')
    w.conn.commit()

    stats = drain.drain(w.db_path, collect_drain.until_time('15:50'), codex=True)
    assert (stats['approved'], stats['remaining']) == (1, 0)
    [delivery] = pending(w.conn)
    assert delivery['audit']['review_id'] == rid
    assert w.conn.execute('SELECT state FROM review_queue WHERE subject_id=?', (xid,)).fetchone()[0] == state


def test_parallel_writes_stay_with_coordinator_and_article_guard_serializes_siblings(env):
    conn, seed, log, raw = env
    db = seed.parent / 'state.db'
    add_article_findings(conn, 'a', 10)
    for group in 'bcdefghi':
        add_article_findings(conn, group, 1)
    add_article_findings(conn, 'recheck', 1, workload='recheck', slug='a')
    barrier, mutex = threading.Barrier(3), threading.Lock()
    seen, active, trace = [], set(), set()
    coordinator = threading.get_ident()
    max_active = 0

    def transport(payload, key):
        nonlocal max_active
        rows = findings(payload)
        group = rows[0]['id'].partition(':')[0]
        article = 'a' if group == 'recheck' else group
        with mutex:
            assert article not in active
            active.add(article)
            seen.append(group)
            wave = len(seen)
            max_active = max(max_active, len(active))
        try:
            assert threading.get_ident() != coordinator
            with closing(connect(str(db))) as probe:
                # Reservation is visible and the coordinator isn't holding a write transaction.
                assert probe.execute("SELECT COUNT(*) FROM ai_request WHERE state='unknown'").fetchone()[0]
                probe.execute('BEGIN IMMEDIATE')
                probe.rollback()
            if wave <= 3:
                barrier.wait(timeout=4)
            return approve(payload, key)
        finally:
            with mutex:
                active.remove(article)

    client = deepseek.Client(Budget(meter(conn)), key='fixture', transport=transport,
                             balance_transport=healthy_balance)
    conn.set_trace_callback(lambda sql: trace.add(threading.get_ident()))
    s = review.review(conn, seed, log, raw, client=client, deferred=True, workers=3)
    assert (s['approved'], s['remaining'], s['calls'], max_active) == (19, 0, 11, 3)
    assert trace == {coordinator}
    requests = dict(conn.execute("SELECT request_key, workload FROM ai_request WHERE task=?", (review.TASK,)))
    for record in pending(conn):
        audit = record['audit']
        assert requests[audit['model_meta']['request_id']] == ('recheck' if audit['extraction_id'].startswith('recheck') else 'fresh')
    assert not log.exists()


def test_one_worker_matches_serial_prompts_keys_and_audit(env, monkeypatch):
    conn, seed, log, raw = env
    add_article_findings(conn, 'a', 3)
    add_article_findings(conn, 'bb', 1)
    add(conn, 'invalid', 'menu', '없다.', rest='달빛정원')
    monkeypatch.setattr(review, 'utcnow', lambda: '2026-12-04T02:00:00Z')
    monkeypatch.setattr(review, 'kst_now', lambda: '2026-12-04T11:00:00+09:00')
    other_seed, other_log = seed.with_name('copy-seed.json'), log.with_name('copy-log.jsonl')
    other_seed.write_bytes(seed.read_bytes())
    with closing(connect(str(seed.with_name('copy.db')))) as other:
        conn.backup(other)
        requests = []
        for db, sp, lp, deferred in ((conn, seed, log, False), (other, other_seed, other_log, True)):
            turns = []
            def transport(payload, key):
                turns.append(payload)
                if len(turns) == 1:
                    return response({})
                return approve(payload, key)
            client = deepseek.Client(Budget(meter(db)), key='mock', transport=transport,
                                     balance_transport=healthy_balance)
            assert review.review(db, sp, lp, raw, client=client, deferred=deferred)['approved'] == 4
            requests.append(turns)
        stats = review.empty_stats()
        review._finish_delivery(other, json.loads(other_seed.read_bytes()), other_seed, other_log, raw, stats,
                                review.utcnow(), managed=True)
        assert requests[0] == requests[1]
        assert list(conn.execute('SELECT request_key,state FROM ai_request ORDER BY request_key')) == list(
            other.execute('SELECT request_key,state FROM ai_request ORDER BY request_key'))
    assert log.read_bytes() == other_log.read_bytes() and seed.read_bytes() == other_seed.read_bytes()


@pytest.mark.parametrize('held', ('daily', 'heavy', 'collect'))
def test_contended_locks_skip_without_review(site, monkeypatch, held):
    w = site
    finding(w, FIRST)
    cutoff = collect_drain.until_time('15:50')
    if held == 'daily':
        monkeypatch.setattr(collect_drain, 'seoul_now', lambda: datetime(2026, 12, 5, 8, 5, tzinfo=collect_drain.KST))
        cutoff = collect_drain.until_time('08:50')
        elapsed = 0
        waits = []

        def sleep(delay):
            nonlocal elapsed
            elapsed += delay
            waits.append(delay)

        monkeypatch.setattr(collect_drain, 'cutoff_clock', lambda wall, start: lambda: start + elapsed)
        monkeypatch.setattr(drain, 'sleep', sleep)
    monkeypatch.setattr(sol, 'sol_transport', lambda *a, **k: pytest.fail('model should never run'))
    if held == 'collect':
        w.conn.execute("INSERT INTO run_lock VALUES ('kg-collect','fixture','2026-12-01','2099-01-01')")
        w.conn.commit()
        result = drain.drain(w.db_path, cutoff, codex=True)
    else:
        path = daily_lock_path(w.repo) if held == 'daily' else Path(os.environ['KG_HOME']) / 'data_store/heavy_crawl.lock'
        with path.open('a') as lock:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
            result = drain.drain(w.db_path, cutoff, codex=True)
    assert (result['status'], result['reason'], result['remaining']) == ('skipped', 'locked_' + held, 1)
    assert not list(w.conn.execute('SELECT run_id FROM daemon_run WHERE daemon=?', (review.DAEMON,)))
    if held == 'daily':
        assert len(waits) > 1 and max(waits) == drain.DAILY_LOCK_RETRY_SEC
        assert elapsed == 45 * 60 - 5 - 30 - review.CALL_RESERVE_SEC


def test_db_busy_defers_and_retries_without_dispatch(site, monkeypatch):
    w = site
    finding(w, FIRST)
    cutoff = collect_drain.until_time('15:50')
    w.conn.execute('BEGIN IMMEDIATE')
    try:
        with monkeypatch.context() as blocked:
            blocked.setattr(sol, 'sol_transport', lambda *a, **k: pytest.fail('DB is busy'))
            result = drain.drain(w.db_path, cutoff, codex=True)
        assert (result['status'], result['reason'], result['remaining']) == ('deferred', 'db_busy', 1)
    finally:
        w.conn.rollback()
    assert not list(w.conn.execute('SELECT request_key FROM ai_request'))
    assert drain.drain(w.db_path, cutoff, codex=True)['remaining'] == 0


def test_lease_loss_leaves_reservation_and_review_open(site, monkeypatch):
    w = site
    finding(w, FIRST)

    def lose_lease(payload, key, **kwargs):
        with closing(connect(str(w.db_path))) as conn, conn:
            conn.execute("UPDATE run_lock SET owner='successor' WHERE lock_name='kg-collect'")
        return approve(payload, key)

    monkeypatch.setattr(sol, 'sol_transport', lose_lease)
    r = drain.drain(w.db_path, collect_drain.until_time('15:50'), codex=True)
    assert (r['status'], r['reason'], r['remaining']) == ('failed', 'lease_lost', 1)
    assert w.conn.execute('SELECT owner FROM run_lock').fetchone()[0] == 'successor'
    assert w.conn.execute('SELECT state FROM ai_request').fetchone()[0] == 'unknown'
    assert w.conn.execute('SELECT status FROM daemon_run WHERE daemon=?', (review.DAEMON,)).fetchone()[0] == 'abandoned'


def test_low_balance_fallback_replays_ended_sol_reservations_only(env):
    conn, seed, log, raw = env
    add_article_findings(conn, 'a', 1)
    probes, turns = [], []

    def balance(key):
        probes.append(key)
        return 200, b'{"is_available":false}'

    def backup(payload, key):
        turns.append(findings(payload)[0]['id'])
        if len(turns) == 1:
            raise deepseek.DeepSeekError('transport_unknown')
        return approve(payload, key)

    def run():
        client = deepseek.Client(Budget(meter(conn)), key='mock', balance_transport=balance, fallback_provider='sol',
                                 transport=lambda *_: pytest.fail('low balance'), fallback_key='mock-cli',
                                 fallback_transport=backup)
        return review.review(conn, seed, log, raw, client=client, deferred=True, workers=3)

    original = run()
    assert original['failed'] == original['remaining'] == 1
    # A running reservation from a different daemon must keep its exact key protected.
    conn.execute("UPDATE daemon_run SET status='running', daemon='fixture' WHERE run_id=?", (original['run_id'],))
    conn.commit()
    add_article_findings(conn, 'b', 1)
    skipped = run()
    assert (skipped['skipped_unknown_attempt'], skipped['calls'], skipped['approved'], skipped['remaining']) == (1, 1, 1, 1)
    conn.execute("UPDATE daemon_run SET status='abandoned' WHERE run_id=?", (original['run_id'],))
    conn.commit()
    latest = run()
    assert latest['remaining'] == 0 and turns == ['a:0', 'b:0', 'a:0']
    assert len(probes) == 3
    assert conn.execute("SELECT COUNT(*) FROM ai_request WHERE provider='sol' AND state='done'").fetchone()[0] == 2


def test_primary_lane_breaker_leaves_the_backup_runnable(env, monkeypatch):
    conn, seed, log, raw = env
    for group in 'abcd':
        add_article_findings(conn, group, 1)
    monkeypatch.setenv('KG_GUARD_IDENTICAL_FAILURES', '2')
    first_wave = threading.Barrier(2)

    def throttled(payload, key):
        first_wave.wait(timeout=4)
        return 429, b''

    client = deepseek.Client(Budget(meter(conn)), key='mock', balance_transport=healthy_balance,
                             transport=throttled, fallback_provider='sol', fallback_key='mock-cli',
                             fallback_transport=approve)
    stats = review.review(conn, seed, log, raw, client=client, deferred=True, workers=2)
    assert (stats['approved'], stats['remaining'], stats['stopped']) == (4, 0, None)
    assert all(d['audit']['model_meta']['provider'] == 'sol' for d in pending(conn))
    assert conn.execute('SELECT reason FROM guard_lane WHERE scope=? AND lane=?',
                        (stats['run_id'], 'deepseek:' + review.TASK)).fetchone()[0] == 'identical_failures:rate_limited'


def test_expired_cached_review_leaves_independent_articles_runnable(env):
    conn, seed, log, raw = env
    add_article_findings(conn, 'a', 1)
    requests = []

    def transport(payload, key):
        requests.append(findings(payload)[0]['id'])
        return approve(payload, key)

    def run():
        client = deepseek.Client(Budget(meter(conn)), key='mock', transport=transport,
                                 balance_transport=healthy_balance)
        return review.review(conn, seed, log, raw, client=client, deferred=True)

    assert run()['approved'] == 1
    with conn:
        conn.execute("UPDATE review_queue SET state='open', resolved_at=NULL, payload_json='{}' WHERE reason='ai_inference'")
        conn.execute("UPDATE ai_request SET state='expired', result_json=NULL")
    add_article_findings(conn, 'b', 1)

    stats = run()
    assert (stats['approved'], stats['failed'], stats['remaining'], stats['stopped']) == (1, 1, 1, None)
    assert requests == ['a:0', 'b:0']
    assert [r['extraction_id'] for r in review.open_items(conn)] == ['a:0']


@pytest.mark.parametrize('correction_reserved', [False, True])
def test_interrupted_sol_correction_resumes(env, monkeypatch, correction_reserved):
    conn, seed, log, raw = env
    add_article_findings(conn, 'a', 1)
    requests = []

    def backup(payload, key):
        requests.append(payload)
        if len(requests) == 1:
            return response({})
        if len(requests) == 2 and correction_reserved:
            raise deepseek.DeepSeekError('transport_unknown')
        return approve(payload, key)

    def run():
        client = deepseek.Client(Budget(meter(conn)), key='', fallback_provider='sol',
                                 fallback_key='mock-cli', fallback_transport=backup)
        return review.review(conn, seed, log, raw, client=client, deferred=True, workers=3)

    if correction_reserved:
        assert run()['remaining'] == 1
    else:
        settle = Budget.settle

        def stop_after_settle(*args, **kwargs):
            assert settle(*args, **kwargs)
            raise RuntimeError('interrupted before correction reservation')

        with monkeypatch.context() as interrupted:
            interrupted.setattr(Budget, 'settle', stop_after_settle)
            with pytest.raises(RuntimeError, match='interrupted before correction reservation'):
                run()
        assert review.remaining_reviews(conn) == 1
    assert run()['approved'] == 1
    assert len(requests) == 2 + int(correction_reserved)
    assert requests[0] != requests[1] == requests[-1]
    assert dict(conn.execute('SELECT state, count(*) FROM ai_request GROUP BY state')) == {'failed': 1, 'done': 1}


def test_exhausted_replay_preserves_previous_sol_reservation(env, monkeypatch):
    conn, seed, log, raw = env
    add_article_findings(conn, 'a', 1)
    monkeypatch.setenv('KG_GUARD_MAX_ATTEMPTS', '1')
    requests = []

    def transport(payload, _):
        requests.append(payload)
        raise deepseek.DeepSeekError('transport_unknown')

    def run(*, deferred=True):
        client = deepseek.Client(Budget(meter(conn)), key='', fallback_provider='sol',
                                 fallback_key='mock-cli', fallback_transport=transport)
        return review.review(conn, seed, log, raw, client=client, deferred=deferred, managed=not deferred)

    assert run()['remaining'] == 1
    previous = conn.execute('SELECT * FROM ai_request').fetchone()
    deliver = review._finish_delivery
    deliveries = []

    def count_delivery(*args, **kwargs):
        deliveries.append(True)
        deliver(*args, **kwargs)

    monkeypatch.setattr(review, '_finish_delivery', count_delivery)
    result = run(deferred=False)
    assert (result['remaining'], result['quarantined'], len(requests)) == (1, 1, 1)
    assert list(conn.execute('SELECT * FROM ai_request')) == [previous]
    assert len(deliveries) == 1


@pytest.mark.parametrize('recovers', (True, False))
def test_legacy_exhaustion_retries_with_backoff(site, monkeypatch, recovers):
    w = site
    finding(w, FIRST)
    monkeypatch.setenv('KG_GUARD_MAX_ATTEMPTS', '1')
    now = '2026-12-06T06:00:00Z'
    monkeypatch.setattr(review_retry, 'utcnow', lambda: now)
    calls = w.db_path.parent / 'review-transport-calls'

    def transport(payload, key, **kwargs):
        with calls.open('a') as stream:
            stream.write('call\n')
        if recovers and now == '2026-12-06T06:00:00Z' and len(calls.read_text().splitlines()) == 2:
            return approve(payload, key)
        raise deepseek.DeepSeekError('transport_unknown')

    def run():
        return drain.drain(w.db_path, collect_drain.until_time('15:50'), codex=True)

    def alert():
        return w.conn.execute("SELECT state, payload_json FROM review_queue WHERE reason='guard_attempts_exhausted'").fetchone()

    monkeypatch.setattr(sol, 'sol_transport', transport)
    assert run()['remaining'] == 1
    item = w.conn.execute('SELECT item_key FROM guard_item WHERE lane=?', (review_retry.LANE,)).fetchone()[0]
    with w.conn:
        queue_review(w.conn, 'guard_attempts_exhausted', 'ai_request', item, {'task': review.TASK},
                     dedupe_key='guard-ai:' + item, now='2026-12-06T04:00:00Z')
    r = run()  # The existing guard has already been cooled for two hours.
    assert len(calls.read_text().splitlines()) == 2
    if recovers:
        assert (r['approved'], r['remaining'], len(pending(w.conn))) == (1, 0, 1)
        assert alert()['state'] == 'resolved'
        assert w.conn.execute('SELECT 1 FROM guard_item WHERE lane=?', (review_retry.LANE,)).fetchone() is None
        return

    for early, due, dispatches in [('2026-12-06T09:59:59Z', '2026-12-06T10:00:00Z', 2),
                                   ('2026-12-07T09:59:59Z', '2026-12-07T10:00:00Z', 3)]:
        now = early
        r = run()
        assert (r['reason'], r['retry_backoff'], r['remaining']) == (review_retry.BACKOFF, 1, 1)
        assert len(calls.read_text().splitlines()) == dispatches
        now = due
        assert run()['remaining'] == 1
        assert len(calls.read_text().splitlines()) == dispatches + 1

    r = run()
    assert (r['reason'], r['retry_exhausted'], r['remaining']) == (review_retry.EXHAUSTED, 1, 1)
    assert len(calls.read_text().splitlines()) == 4 and pending(w.conn) == []
    payload = json.loads(alert()['payload_json'])
    assert (payload['retry_attempts'], payload['retry_at'], payload['retry_reason']) == (3, None, review_retry.EXHAUSTED)


def test_due_retry_does_not_replay_unknown_metered_reservation(env, monkeypatch):
    conn, seed, log, raw = env
    add_article_findings(conn, 'a', 1)
    monkeypatch.setenv('KG_GUARD_MAX_ATTEMPTS', '1')
    now = '2026-12-06T05:00:00Z'
    monkeypatch.setattr(review_retry, 'utcnow', lambda: now)

    def transport(*args):
        raise deepseek.DeepSeekError('transport_unknown')

    def run(send):
        client = deepseek.Client(Budget(meter(conn)), key='mock', transport=send, balance_transport=healthy_balance)
        return review.review(conn, seed, log, raw, client=client, deferred=True)

    assert run(transport)['remaining'] == 1
    request = conn.execute('SELECT * FROM ai_request').fetchone()

    def never(*args):
        pytest.fail('ambiguous metered reservation replayed')

    assert run(never)['retry_backoff'] == 1
    now = '2026-12-06T06:00:00Z'
    assert run(never)['skipped_unknown_attempt'] == 1
    assert list(conn.execute('SELECT * FROM ai_request')) == [request]
    assert conn.execute('SELECT review_retry_attempts FROM guard_item WHERE lane=?', (review_retry.LANE,)).fetchone()[0] == 0


def test_retry_refunds_a_reservation_that_never_dispatched(env, monkeypatch):
    conn, *_ = env
    now = '2026-12-06T06:00:00Z'
    monkeypatch.setattr(review_retry, 'utcnow', lambda: now)
    with conn:
        conn.execute("""INSERT INTO guard_item(lane,item_key,attempts,reason,review_retry_attempts,review_retry_at)
            VALUES (?,'article',5,'attempts_exhausted',2,?)""", (review_retry.LANE, now))
    budget = Budget(meter(conn))
    assert budget.reserve('request', review.TASK, 'test', 10, provider='sol', item='article')
    assert conn.execute('SELECT reason FROM guard_item WHERE lane=?', (review_retry.LANE,)).fetchone()[0] == review_retry.EXHAUSTED
    budget.defer('request', review.TASK, 'article')
    row = conn.execute('SELECT attempts,review_retry_attempts,review_retry_at FROM guard_item WHERE lane=?',
                       (review_retry.LANE,)).fetchone()
    assert tuple(row) == (5, 2, now)
    assert budget.lookup('request') is None
    assert budget.reserve('request', review.TASK, 'test', 10, provider='sol', item='article')


def test_batch_close_failure_replays_settled_result(env, monkeypatch):
    conn, seed, log, raw = env
    add_article_findings(conn, 'a', 2)
    requests = []

    def transport(payload, key):
        requests.append(payload)
        return approve(payload, key)

    def run():
        client = deepseek.Client(Budget(meter(conn)), key='mock', transport=transport,
                                 balance_transport=healthy_balance)
        return review.review(conn, seed, log, raw, client=client, deferred=True, workers=3)

    close = review._close

    def fail_second(conn, review_id, *args, **kwargs):
        if kwargs['delivery']['audit']['extraction_id'] == 'a:1':
            raise RuntimeError('interrupted decision write')
        return close(conn, review_id, *args, **kwargs)

    with monkeypatch.context() as failure:
        failure.setattr(review, '_close', fail_second)
        with pytest.raises(RuntimeError, match='interrupted decision write'):
            run()
    assert review.remaining_reviews(conn) == 2 and pending(conn) == []
    assert conn.execute('SELECT state FROM ai_request').fetchone()[0] == 'done'
    assert run()['approved'] == 2 and len(requests) == 1


def test_delivery_avoids_reattaching_quote_after_venue_alias_moves(env):
    conn, seed, log, raw = env
    quote = '달빛정원은 특별 메뉴를 소개한다.'
    (Path(raw) / 'h/t.txt').write_text(quote, encoding='utf-8')
    add(conn, 'a', 'menu', quote, rest='달빛정원')
    client = deepseek.Client(Budget(meter(conn)), key='mock', transport=approve, balance_transport=healthy_balance)
    assert review.review(conn, seed, log, raw, client=client, deferred=True)['approved'] == 1
    [delivery] = pending(conn)
    assert delivery['reviewed_target'] == 'restaurant:r1'
    current = json.loads(seed.read_bytes())
    original, other = current['restaurants']
    original['name'] = '첫번째 장소'
    other['prev_names'] = ['달빛정원']
    current[promotion.KEY] = {'supports': {}}  # Exercise the venue-only sweep.
    conn.execute("UPDATE target SET attrs_json=json_remove(attrs_json,'$.seed_id') WHERE name_ko=?", ('달빛정원',))
    conn.commit()
    seed.write_text(json.dumps(current, ensure_ascii=False))
    review._finish_delivery(conn, current, seed, log, raw, review.empty_stats(), review.utcnow(), managed=True)
    assert 'ai_reviewed' not in other
    assert current['ai_reviewed_unlinked'] == [{**delivery['entry'], 'reviewed_target': 'restaurant:r1'}]
    assert json.loads(log.read_text())['target'] == 'unlinked'
    review.acknowledge_deliveries(conn, current, list(promotion.audit_rows(log)))
    assert pending(conn) == []
    files = seed.read_bytes(), log.read_bytes()
    review._finish_delivery(conn, current, seed, log, raw, review.empty_stats(), review.utcnow(), managed=True)
    assert (seed.read_bytes(), log.read_bytes()) == files


def test_managed_delivery_does_not_resurrect_rolled_back_annotation(env):
    conn, seed, log, raw = env
    add_article_findings(conn, 'a', 1)
    client = deepseek.Client(Budget(meter(conn)), key='mock', transport=approve, balance_transport=healthy_balance)
    assert review.review(conn, seed, log, raw, client=client, deferred=True)['approved'] == 1
    rid = pending(conn)[0]['entry']['review_id']

    def deliver():
        current = json.loads(seed.read_bytes())
        review._finish_delivery(conn, current, seed, log, raw, review.empty_stats(), review.utcnow(), managed=True)

    deliver()
    rollback = Path(review.ROOT) / 'scripts/ai_review_rollback.py'
    subprocess.run([sys.executable, str(rollback), '--seed', str(seed), '--log', str(log), '--review-id', rid],
                   check=True, capture_output=True)
    withdrawn_files = seed.read_bytes(), log.read_bytes()
    deliver()
    assert (seed.read_bytes(), log.read_bytes()) == withdrawn_files and len(pending(conn)) == 1
    assert [r['action'] for r in promotion.audit_rows(log)] == ['approve', 'rollback']
    review.acknowledge_deliveries(conn, json.loads(seed.read_bytes()), list(promotion.audit_rows(log)))
    assert pending(conn) == []


def test_expired_after_reservation_undoes_only_undispatched_turn(env, monkeypatch):
    conn, seed, log, raw = env
    add_article_findings(conn, 'a', 1)
    now = [0]
    reserve = Budget.reserve

    def cross_deadline(*args, **kwargs):
        result = reserve(*args, **kwargs)
        now[0] = 1000
        return result

    monkeypatch.setattr(Budget, 'reserve', cross_deadline)
    client = deepseek.Client(Budget(meter(conn)), key='fixture', balance_transport=healthy_balance,
                             transport=lambda *_: pytest.fail('model dispatched past deadline'))
    r = review.review(conn, seed, log, raw, client=client, deferred=True, deadline=1000, clock=lambda: now[0])
    assert (r['reason'], r['remaining'], r['deadline_deferred']) == ('deadline', 1, 1)
    assert conn.execute('SELECT COUNT(*) FROM ai_request').fetchone()[0] == 0
    assert conn.execute("SELECT attempts FROM guard_item WHERE lane='model:ai-review-2'").fetchone()[0] == 0


def test_schema_stop_allows_inflight_settlement_and_blocks_corrections(env, monkeypatch):
    conn, seed, log, raw = env
    for group in 'abc':
        add_article_findings(conn, group, 1)
    release = threading.Event()
    barrier = threading.Barrier(3)
    counts = {'a:0': 0, 'b:0': 0, 'c:0': 0}
    monkeypatch.setattr(deepseek, 'SCHEMA_REJECT_LIMIT', 1)

    def transport(payload, key):
        xid = findings(payload)[0]['id']
        counts[xid] += 1
        if counts[xid] == 1:
            barrier.wait(timeout=4)
        if xid != 'a:0':
            assert release.wait(timeout=4)
        return approve(payload, key) if xid == 'c:0' else response({})

    def checkpoint(stats):
        if stats['stopped'] == 'schema_reject_limit':
            release.set()

    client = deepseek.Client(Budget(meter(conn)), key='fixture', transport=transport,
                             balance_transport=healthy_balance)
    r = review.review(conn, seed, log, raw, client=client, deferred=True, workers=3, checkpoint=checkpoint)
    assert (r['reason'], r['failed'], r['approved'], r['remaining']) == ('schema_reject_limit', 2, 1, 2)
    assert counts == {'a:0': 2, 'b:0': 1, 'c:0': 1}


def test_signal_reaps_provider_and_next_window_replays_sol(site, monkeypatch):
    w = site
    finding(w, FIRST)
    child_file = w.db_path.parent / 'provider-pid'
    report_file = w.db_path.parent / 'signal-report'
    cutoff = collect_drain.until_time('15:50')

    def transport(payload, key, **kwargs):
        child = subprocess.Popen([sys.executable, '-c', 'import time; time.sleep(90)'], start_new_session=True)
        child_file.write_text(str(child.pid))
        child.wait()
        return approve(payload, key)

    monkeypatch.setattr(sol, 'sol_transport', transport)
    supervisor = os.fork()
    if supervisor == 0:
        try:
            report_file.write_text(json.dumps(drain.drain(w.db_path, cutoff, codex=True)))
        finally:
            os._exit(0)
    try:
        end = time.monotonic() + 6
        while not child_file.exists() or not child_file.stat().st_size:
            assert time.monotonic() < end
            time.sleep(0.01)
    finally:
        os.kill(supervisor, signal.SIGTERM)
        os.waitpid(supervisor, 0)
    r = json.loads(report_file.read_text())
    assert (r['status'], r['reason'], r['remaining']) == ('interrupted', 'signal', 1)
    assert not Path('/proc', child_file.read_text()).exists()
    assert w.conn.execute('SELECT expires_at FROM run_lock').fetchone()[0] == '1970-01-01T00:00:00Z'
    assert w.conn.execute('SELECT status FROM daemon_run WHERE daemon=?', (review.DAEMON,)).fetchone()[0] == 'abandoned'
    monkeypatch.setattr(sol, 'sol_transport', approve)
    assert drain.drain(w.db_path, cutoff, codex=True)['remaining'] == 0


def test_recheck_the_two_queues_after_combined_extraction(site, monkeypatch):
    w = site
    calls = []
    now = collect_drain.seoul_now()
    cutoff = now + timedelta(minutes=45)
    monkeypatch.setattr(drain, 'drain', lambda *args, **_:
                        calls.append(('review', args[1])) or dict(status='succeeded', reason='empty'))

    def extract(db, until, **kwargs):
        calls.append(('extract', until))
        finding(w, FIRST)
        return {'status': 'succeeded', 'docs': 1, 'remaining': 0}

    monkeypatch.setattr(collect_drain, 'drain', extract)
    r = collect_drain.drain_with_review(w.db_path, cutoff.time(), codex=True)
    assert calls == [('review', cutoff), ('extract', cutoff)]
    assert (r['remaining'], r['review_remaining']) == (0, 1)
