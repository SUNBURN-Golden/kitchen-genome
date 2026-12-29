"""Supervised review windows and daily crawl delivery."""
import datetime as dt
import json
import math
import os
from contextlib import ExitStack, closing
from pathlib import Path
import re
import sqlite3
import subprocess
import time
from time import sleep

from kg_ai import review, review_retry
from kg_ai.budget import provider_succeeded
from kg_ai.deepseek import FALLBACK_CODES, NON_FALLBACK_CODES, NONSTOP, PROVIDER_BLOCKS, RETRYABLE
from kg_collect import drain as collect_drain, site_publish
from kg_collect.cycle import COLLECT_CONFIG
from kg_daemon.db import connect, migrate, new_id, utcnow
from kg_daemon.runner import Daemon

WORKERS = 8
DAILY_DELIVERY_SEC = 300
DAILY_LOCK_RETRY_SEC = 5
LOCK_NAME = COLLECT_CONFIG['lock_name']
STOP_REASONS = set(FALLBACK_CODES + NON_FALLBACK_CODES + RETRYABLE) | NONSTOP | {
    'time_budget', 'codex_unavailable', 'schema_reject_limit', 'lease_lost',
}
TERMINAL = PROVIDER_BLOCKS | {'missing_db', 'startup_error', 'seed_unavailable', 'log_error', review_retry.EXHAUSTED}
NO_PROGRESS = {'stalled', review_retry.BACKOFF}


class LeaseLost(Exception):
    pass


def _busy_ms():
    return max(0, int(os.environ.get('KG_HEAVY_BUSY_MS') or '30000'))


def _lease(conn, owner, wall, clock):
    return Daemon(conn, {}, {'lock_name': LOCK_NAME, 'lock_ttl_sec': max(1, math.ceil(wall - clock()) + 30)},
                  owner=owner, stages=())


def _owns_lease(conn, owner):
    return conn.execute('SELECT 1 FROM run_lock WHERE lock_name=? AND owner=? AND expires_at>?',
                        (LOCK_NAME, owner, utcnow())).fetchone() is not None


def _release(db, owner, wall, clock):
    """Recover only this owner's run after its transport workers and children exit."""
    try:
        with closing(connect(str(db))) as conn:
            collect_drain._set_busy_timeout(conn, 250, wall, clock)
            with conn:
                conn.execute("""UPDATE daemon_run SET status='abandoned', finished_at=?
                    WHERE daemon=? AND trigger=? AND status='running'""", (utcnow(), review.DAEMON, owner))
                conn.execute('UPDATE run_lock SET expires_at=? WHERE lock_name=? AND owner=?',
                             ('1970-01-01T00:00:00Z', LOCK_NAME, owner))
            return True
    except sqlite3.Error:
        return False  # The next owner can recover the orphan after the lease expires.


def read_remaining(db, *, timeout=0.5):
    path = Path(db).resolve()
    deadline = time.monotonic() + timeout
    try:
        with closing(sqlite3.connect(path.as_uri() + '?mode=ro', uri=True)) as conn:
            collect_drain._set_busy_timeout(conn, 250, deadline)
            conn.set_progress_handler(lambda: time.monotonic() >= deadline, 1000)
            return review.remaining_reviews(conn)
    except sqlite3.Error:
        return None


def _git_file(repo, revision, path, timeout):
    return subprocess.run(['git', 'show', f'{revision}:{path}'], cwd=repo, capture_output=True,
                          check=True, timeout=timeout).stdout


def _wait_daily_lock(lock, deadline, clock):
    # Keep the same open file through the worker's cleanup once flock succeeds.
    while not collect_drain._try_lock(lock):
        remaining = deadline - clock()
        if remaining <= 0:
            return False
        sleep(min(DAILY_LOCK_RETRY_SEC, remaining))
        if clock() >= deadline:
            return False
    return True


def _review_worker(db, *, owner, wall, work_until, model_until, clock, send, **options):
    busy_ms = _busy_ms()
    with closing(connect(str(db))) as conn:
        collect_drain._set_busy_timeout(conn, busy_ms, work_until, clock)
        migrate(conn)
        if not _lease(conn, owner, wall, clock).acquire_lock():
            return {'result': {'status': 'skipped', 'reason': 'locked_collect'}}

        def write_phase():
            collect_drain._set_busy_timeout(conn, busy_ms, work_until, clock)
            if not _owns_lease(conn, owner):
                raise LeaseLost

        def checkpoint(stats):
            # A refusal must reach the supervisor even if cleanup fails before the final packet.
            send({'stats': stats}, final=stats['stopped'] in PROVIDER_BLOCKS)

        try:
            stats = review.review(conn, deadline=model_until, clock=clock, owner=owner,
                                  write_phase=write_phase, checkpoint=checkpoint,
                                  tail_expired=lambda: clock() >= work_until, **options)
        except LeaseLost:
            return {'result': {'status': 'failed', 'reason': 'lease_lost'}}
        stats['ai_success'] = provider_succeeded(conn, stats['run_id']) if 'run_id' in stats else 0
        return {'stats': stats, 'result': {'status': 'succeeded', 'reason': 'none'}}


def _supervised_review(db, *, wall, work_until, model_until, clock, **options):
    owner = new_id('review')
    if clock() >= work_until:
        return {'result': {'status': 'skipped', 'reason': 'expired'}}

    def run(send):
        return _review_worker(db, owner=owner, wall=wall, work_until=work_until, model_until=model_until,
                              clock=clock, send=send, **options)

    try:
        progress = collect_drain._supervise(run, work_until, wall, clock)
    except BaseException:
        _release(db, owner, wall, clock)
        raise
    result = progress.setdefault('result', {'status': 'failed', 'reason': 'worker_exit'})
    if result['reason'] != 'locked_collect':
        released = _release(db, owner, wall, clock)
        if not released and result['status'] == 'succeeded':
            result.update(status='deferred', reason='db_busy')
    return progress


def _reason(reason):
    if reason and reason.removeprefix('identical_failures:') in PROVIDER_BLOCKS:
        return reason.removeprefix('identical_failures:')
    if reason in STOP_REASONS:
        return reason
    if re.fullmatch(r'identical_failures:[a-z0-9_]{1,80}', reason or ''):
        return 'identical_failures'
    return 'model_error' if reason and reason != 'none' else 'none'


def summary(report):
    def field(key):
        value = report.get(key)
        return 'unknown' if value is None else str(value)

    fields = ('considered', 'eligible', 'calls', 'approved', 'rejected', 'prechecked', 'failed', 'remaining',
              'skipped_unknown_attempt', 'quarantined', 'retry_backoff', 'retry_exhausted', 'deadline_deferred',
              'candidates_closed', 'run_id', 'counts_complete', 'ai_success', 'ai_reason',
              'elapsed_seconds', 'finished_at')
    return (f"REVIEW_DRAIN={report['status']} reason={report['reason']} "
            + ' '.join(f'{key}={field(key)}' for key in fields))


def drain(db, until, *, codex=False, workers=WORKERS, limit=None, seed_path=None, raw_dir=None, daily_checkout=None):
    db = Path(db).resolve()
    now, started = collect_drain.seoul_now(), time.monotonic()
    cutoff, reason = collect_drain.window(now, until)
    clock = collect_drain.cutoff_clock(now, started)
    report = {'status': 'skipped', 'reason': reason}
    progress = {}
    if cutoff:
        wall = started + (cutoff - now).total_seconds()
        work_until = wall - min(5, (wall - started) / 4)
        model_until = work_until - min(30, (work_until - started) / 5)
        reserve = min(review.CALL_RESERVE_SEC, max(1, (model_until - started) / 5))
        try:
            with ExitStack() as locks:
                home = Path(os.environ.get('KG_HOME') or '/workspace/kitchen-genome')
                repo = collect_drain.daily_repo(home, daily_checkout or os.environ.get('KG_DAILY_REPO'))
                lock_path = site_publish.daily_lock_path(repo, timeout=max(0.01, min(5, work_until - clock())))
                daily_lock = locks.enter_context(lock_path.open('a'))
                if not _wait_daily_lock(daily_lock, model_until - reserve, clock):
                    report['reason'] = 'locked_daily'
                elif not collect_drain._lock(locks, home / 'data_store' / 'heavy_crawl.lock'):
                    report['reason'] = 'locked_heavy'
                elif not db.is_file():
                    report.update(status='failed', reason='missing_db')
                else:
                    try:
                        seed = (json.loads(Path(seed_path).read_bytes()) if seed_path else
                                json.loads(_git_file(repo, 'origin/main', 'data/seed.json', max(0.01, work_until - clock()))))
                    except (OSError, ValueError, subprocess.SubprocessError):
                        report.update(status='failed', reason='seed_unavailable')
                    else:
                        progress = _supervised_review(
                            db, wall=wall, work_until=work_until, model_until=model_until, clock=clock,
                            seed=seed, seed_path=None, log_path=None, raw_dir=str(raw_dir or db.parent / 'raw'),
                            deferred=True, workers=workers, limit=limit, codex=codex, call_reserve=reserve)
                        report.update(progress['result'])
        except (OSError, ValueError, subprocess.SubprocessError):
            report.update(status='failed', reason='startup_error')
    stats = {**review.empty_stats(), **progress.get('stats', {})}
    remaining = read_remaining(db)
    stop = _reason(stats.get('stopped'))
    report['ai_reason'] = stop if stop in PROVIDER_BLOCKS else 'none'
    if report['status'] == 'succeeded':
        if stop != 'none':
            report['reason'] = stop
            if stop not in review.BUDGET_STOPS and stop not in review.PAUSES:
                report['status'] = 'failed'
        elif remaining == 0:
            report['reason'] = 'empty'
        elif limit and stats['considered'] == limit:
            report['reason'] = 'limit'
        elif stats['approved'] + stats['rejected'] + stats['candidates_closed'] == 0:
            reason = (review_retry.BACKOFF if stats.get('retry_backoff') else
                      review_retry.EXHAUSTED if stats.get('retry_exhausted') else 'stalled')
            report.update(status='deferred', reason=reason)
        else:
            report['reason'] = 'queue_exhausted'
    report.update({key: stats.get(key, 0) for key in ('considered', 'eligible', 'calls', 'approved', 'rejected',
                                                     'failed', 'skipped_unknown_attempt', 'quarantined', 'retry_backoff', 'retry_exhausted',
                                                     'deadline_deferred', 'candidates_closed')})
    report.update(remaining=remaining, prechecked=stats['prechecked_rejects'], run_id=stats.get('run_id'),
                  ai_success=stats.get('ai_success', 0),
                  counts_complete=remaining is not None and report['status'] != 'interrupted'
                  and (not progress or 'remaining' in stats or report['status'] == 'skipped'),
                  finished_at=collect_drain.seoul_now().isoformat(timespec='seconds'),
                  elapsed_seconds=round(time.monotonic() - started, 3))
    try:
        log = db.parent / 'logs' / 'review_drain.log'
        log.parent.mkdir(parents=True, exist_ok=True)
        with log.open('a', encoding='utf-8') as stream:
            stream.write(summary(report) + '\n')
    except OSError:
        report.update(status='failed', reason='log_error')
    print(summary(report), flush=True)
    return report


def drain_until_empty(db, *, sleep=time.sleep, now=None, run=None, **options):
    run = run or drain
    now = now or collect_drain.seoul_now
    idle = 0
    while True:
        current = now()
        start, cutoff = collect_drain._next_gap(current)
        if start > current:
            if not Path(db).is_file():
                return 1
            if read_remaining(db) == 0:
                return 0
            sleep((start - current).total_seconds() + 1)
            continue
        report = run(db, cutoff, **options)
        if report.get('ai_reason') in PROVIDER_BLOCKS:
            return 1
        if report['status'] == 'interrupted' and report['reason'] == 'signal':
            return 1
        if report['remaining'] == 0:
            return 0
        reason = report['reason']
        if reason in TERMINAL or reason in NO_PROGRESS:
            return 1
        if reason.startswith('locked_'):
            sleep(60)
            continue
        idle = 0 if report['approved'] + report['rejected'] + report['candidates_closed'] else idle + 1
        if idle >= 6:
            return 1
        if idle:
            sleep(60)


def daily_review(db, seed_path, log_path, raw_dir, *, budget, workers, delivery_only, limit=None):
    """Caller holds the daily seed lock, including while the supervisor reaps providers."""
    started = time.monotonic()
    # Match the delivery reserve in daily_pipeline.sh. Both stages can replay a
    # full outbox. The shell timeout is slightly longer than this hard wall.
    wall = started + budget + DAILY_DELIVERY_SEC - 5
    return _supervised_review(
        Path(db).resolve(), wall=wall, work_until=wall - 5, model_until=started + budget,
        clock=time.monotonic, seed_path=seed_path, log_path=log_path, raw_dir=raw_dir,
        managed=True, workers=workers, delivery_only=delivery_only, limit=limit)


def acknowledge_merged(db, seed_path):
    # The pipeline invokes this on refreshed main under its inherited daily lock.
    repo = Path(seed_path).resolve().parent.parent
    revision = subprocess.run(['git', 'rev-parse', '--verify', 'origin/main^{commit}'], cwd=repo, capture_output=True,
                              text=True, check=True, timeout=5).stdout.strip()
    seed = json.loads(_git_file(repo, revision, 'data/seed.json', 10))
    audit = []
    for line in _git_file(repo, revision, 'data/ai_review_log.jsonl', 10).splitlines():
        try:
            row = json.loads(line)
        except ValueError:
            continue
        if isinstance(row, dict):
            audit.append(row)
    with closing(connect(db)) as conn:
        conn.execute(f'PRAGMA busy_timeout={min(_busy_ms(), 1000)}')
        migrate(conn)
        review.acknowledge_deliveries(conn, seed, audit)
