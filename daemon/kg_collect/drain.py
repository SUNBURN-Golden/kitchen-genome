"""Time-bounded, extraction-only entry point for the Linux collector box."""

from contextlib import ExitStack, closing, contextmanager
import ctypes
import datetime as dt
import fcntl
import json
import math
import os
from pathlib import Path
import re
import select
import signal
import socket
import sqlite3
import subprocess
import threading
import time
from zoneinfo import ZoneInfo

from kg_ai.budget import provider_succeeded
from kg_ai.deepseek import PROVIDER_BLOCKS
from kg_daemon import runner
from kg_daemon.db import connect, db_busy_error, migrate, new_id, utcnow

from . import cycle, lineage, site_publish

KST = ZoneInfo('Asia/Seoul')
# The daily run starts at 07:00 KST. Heavy crawls start at 00:00, 11:00 and 22:00.
GAPS = (('01:05', '06:50'), ('08:05', '10:50'), ('12:05', '21:50'), ('23:05', '23:50'))
DAEMON = 'kg-extract-drain'
# Parallel codex turns for --codex (KG_CODEX_WORKERS overrides; 1 disables the lookahead).
CODEX_WORKERS = 4
CODEX_EXTRACT_MAX = 100000
STAGES = ('extract', 'gaps', 'apply', 'quality')
BACKLOG = "SELECT COUNT(*) FROM fetch_record WHERE outcome='ok' AND text_chars>0 AND extracted_at IS NULL"
EXTRACT_COUNTS = ('visited', 'docs', 'new_extractions', 'first_pass_completed', 'version_reruns_completed',
                  'lineage_only_completed', 'missing_snapshots', 'deferred_docs', 'skipped_no_signal',
                  'skipped_entertainment')
AI_COUNTS = ('considered', 'skipped_filter', 'skipped_entertainment', 'skipped_no_targets',
             'called', 'failed', 'findings', 'skipped_unknown_attempt', 'skipped_exhausted', 'skipped_balance', 'skipped_deadline')
STOP_SIGNALS = (signal.SIGTERM, signal.SIGINT, signal.SIGHUP)
PR_SET_PDEATHSIG = 1
PR_SET_CHILD_SUBREAPER = 36
PR_GET_CHILD_SUBREAPER = 37


class OfflineWeb:
    def __getattr__(self, method):
        raise RuntimeError('web access in extraction drain')


def seoul_now():
    return dt.datetime.now(KST)


def cutoff_clock(wall_start, monotonic_start):
    adjustment = 0.0
    lock = threading.Lock()

    def clock():
        nonlocal adjustment
        with lock:
            elapsed = time.monotonic() - monotonic_start
            civil_elapsed = (seoul_now() - wall_start).total_seconds()
            # A clock correction can take time out of a slot once. A later
            # backwards adjustment cannot give that time back.
            adjustment = max(adjustment, civil_elapsed - elapsed)
            return monotonic_start + elapsed + adjustment

    return clock


def until_time(value):
    if not re.fullmatch(r'(?:[01]\d|2[0-3]):[0-5]\d', value, flags=re.ASCII):
        raise ValueError('expected a same-day KST cutoff in HH:MM')
    return dt.time.fromisoformat(value)


def window(now, until):
    cutoff = until if isinstance(until, dt.datetime) else dt.datetime.combine(now.date(), until, KST)
    if cutoff <= now:
        return None, 'expired'
    for start, end in GAPS:
        opens = dt.datetime.combine(now.date(), until_time(start), KST)
        closes = dt.datetime.combine(now.date(), until_time(end), KST)
        if opens <= now < closes:
            return min(cutoff, closes), None
    return None, 'outside_window'


def daily_repo(home, configured):
    repo = Path(configured or '/tmp/kg')
    dot_git = repo / '.git'
    if dot_git.is_dir() or dot_git.is_file():
        return repo
    if (home / '.git').is_dir() or (home / '.git').is_file():
        return home
    raise FileNotFoundError('daily checkout')


def _try_lock(lock):
    try:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except BlockingIOError:
        return False
    # Closing the last copy releases this lock. The worker retains its copy after fork.
    return True


def _lock(stack, path):
    return _try_lock(stack.enter_context(path.open('a')))


def _set_busy_timeout(conn, max_ms, deadline, clock=time.monotonic):
    ms = max(0, min(max_ms, int((deadline - clock()) * 1000)))
    conn.execute(f'PRAGMA busy_timeout={ms}')


def _counts(conn):
    row = conn.execute(f'''SELECT ({BACKLOG}),
        (SELECT COUNT(*) FROM career_document WHERE extractor_version=?),
        (SELECT COUNT(*) FROM career_assertion WHERE extractor_version=?),
        (SELECT COUNT(*) FROM career_assertion WHERE extractor_version=? AND state='source_claim')''',
                       (lineage.VERSION,) * 3).fetchone()
    return list(row)


def _read_counts(db, deadline, clock):
    if clock() >= deadline:
        return None
    try:
        with closing(sqlite3.connect(db.as_uri() + '?mode=ro', uri=True)) as conn:
            _set_busy_timeout(conn, 250, deadline, clock)
            conn.set_progress_handler(lambda: clock() >= deadline, 1000)
            return _counts(conn)
    except sqlite3.Error:
        return None


def _extract_report(stats, adapter):
    return {**{key: stats.get(key, 0) for key in EXTRACT_COUNTS}, 'labels': stats.get('labels', {}),
            'deferred_deadline': stats.get('deferred_deadline', False), 'limit_reached': stats.get('limit_reached', False),
            'ai': adapter.client.status if adapter else 'disabled',
            'ai_docs': {key: adapter.stats.get(key, 0) if adapter else 0 for key in AI_COUNTS}}


def _ai_reason(value):
    from kg_ai.deepseek import NON_FALLBACK_CODES, NONSTOP, PREVIOUS_ATTEMPT

    if value and value.removeprefix('identical_failures:') in PROVIDER_BLOCKS:
        return value.removeprefix('identical_failures:')
    if value in set((*NON_FALLBACK_CODES, *NONSTOP, PREVIOUS_ATTEMPT)):
        return value
    if re.fullmatch(r'identical_failures:[a-z0-9_]{1,60}', value or ''):
        return 'identical_failures'
    return 'other' if value else None


class CodexLookahead:
    """Plan the next documents' lineage requests and start their Codex turns early.

    The serial extraction loop still sends, validates and stores every request
    itself; it just finds the matching turn already running (kg_ai.sol.Prefetch).
    Planning is read-only and best effort: any planning error skips the prefetch.
    """

    def __init__(self, conn, bot, prefetch, *, horizon=400):
        self.conn, self.bot, self.prefetch, self.horizon = conn, bot, prefetch, horizon
        self.next = 0
        self.planned = {}
        self.off_hosts = None

    def __call__(self, rows, index, gaz, tier_of):
        from . import recheck
        from .cycle import job_context, load_doc

        for old in [i for i in self.planned if i < index]:
            self.prefetch.drop(self.planned.pop(old))
        client = self.bot.ai.client if self.bot.ai else None
        if client is None or client.status != 'enabled' or client.key or client.fallback_provider != 'sol':
            return
        self.next = max(self.next, index)
        # Fill the bounded queue, not just the idle workers: the loop may then block on one
        # slow turn while the pool keeps working through the next documents.
        while self.next < len(rows) and self.next < index + self.horizon and self.prefetch.room():
            row, self.next = rows[self.next], self.next + 1
            try:
                if recheck.active_for_fetch(self.conn, row):
                    continue
                doc = load_doc(self.conn, self.bot.raw, row)
                if doc.items or not doc.text:
                    continue
                _job, jctx = job_context(self.conn, row)
                tier = tier_of(doc.host)
                payloads = []
                web = self._web_payload(doc, gaz, tier, jctx)
                if web is not None:
                    payloads.append(web)
                payloads += lineage.prefetch_payloads(self.conn, doc, gaz, tier, client, context=bool(jctx))
            except Exception:
                continue
            submitted = [p for p in payloads if self.prefetch.submit(p)]
            if submitted:
                self.planned[self.next - 1] = submitted


    def _web_payload(self, doc, gaz, tier, jctx):
        from .extract import extract_text
        from .pipeline import official_hosts

        if self.off_hosts is None:
            self.off_hosts = official_hosts(self.conn)
        recs = extract_text(doc.text, gaz=gaz, host=doc.host, published_at=doc.published_at, tier=tier, ctx=jctx,
                            ocr_conf=getattr(doc, 'ocr_conf', None), official_hosts=self.off_hosts,
                            content_hash=(doc.content_hash or '') + (doc.published_at or ''))
        return self.bot.ai.planned_extract_payload(doc, recs, gaz)


def _use_codex():
    """Make the logged-in codex CLI (Sol) the only model provider in this worker process."""
    from kg_ai import sol

    if not sol.available():
        raise RuntimeError('codex CLI unavailable')
    os.environ['KG_AI_BACKUP'] = 'sol'
    os.environ.pop('DEEPSEEK_API_KEY', None)
    os.environ['KG_EXTRACT_AI'] = 'codex'  # explicit legacy Sol-only mode
    # The per-run Sol web-extract cap assumes serial worst-case turns (one per 240 s of
    # window). Parallel turns mostly return at once; the before-deadline check still applies.
    os.environ.setdefault('KG_SOL_EXTRACT_MAX', str(CODEX_EXTRACT_MAX))


def _run_worker(db, *, deepseek, limit, owner, extract_until, work_until, lock_until, busy_ms, send, codex=False):
    prefetch = None
    if codex:
        from kg_ai import sol

        try:
            _use_codex()
        except RuntimeError:
            return {'result': {'status': 'failed', 'reason': 'codex_unavailable'}}
        deepseek = True
        workers = int(os.environ.get('KG_CODEX_WORKERS') or CODEX_WORKERS)
        prefetch = sol.start_prefetch(workers) if workers > 1 else None
    try:
        message = _run_worker_inner(db, deepseek=deepseek, limit=limit, owner=owner, extract_until=extract_until,
                                    work_until=work_until, lock_until=lock_until, busy_ms=busy_ms, send=send,
                                    prefetch=prefetch)
        if prefetch is not None:
            message['prefetch'] = dict(prefetch.stats)
        return message
    finally:
        if prefetch is not None:
            from kg_ai import sol

            sol.stop_prefetch()


def _run_worker_inner(db, *, deepseek, limit, owner, extract_until, work_until, lock_until, busy_ms, send, prefetch):
    with closing(connect(str(db))) as conn:
        _set_busy_timeout(conn, busy_ms, work_until)
        migrate(conn)
        baseline = _counts(conn)
        send({'baseline': baseline})
        bot = cycle.Bot(conn, data_dir=str(db.parent), net=OfflineWeb(), deepseek=deepseek, ocr=False,
                        deadline=work_until, extract_deadline=extract_until)
        maintenance_until = extract_until + min(8, (work_until - extract_until) / 5)
        env = {
            'bot': bot, 'extract_limit': limit,
            'extract_progress': lambda stats: send({'extract': _extract_report(stats, bot.ai)}),
            'prepare_extract_visit': lambda: _set_busy_timeout(conn, busy_ms, extract_until),
            'extract_maintenance_expired': lambda: bot.expired(maintenance_until),
        }
        if prefetch is not None:
            env['extract_lookahead'] = CodexLookahead(conn, bot, prefetch)

        def handle(ctx):
            send({'run_id': ctx.run_id, 'active_stage': ctx.stage})
            _set_busy_timeout(conn, busy_ms, extract_until if ctx.stage == 'extract' else work_until)
            return cycle.HANDLERS[ctx.stage](ctx)

        config = {**cycle.COLLECT_CONFIG, 'daemon_name': DAEMON, 'yield_on_busy': True,
                  'lock_ttl_sec': max(1, math.ceil(lock_until()) + 30)}
        daemon = _DrainDaemon(conn, dict.fromkeys(STAGES, handle), config, env=env, owner=owner, stages=STAGES,
                              sleep=lambda _: None)
        report = cycle.collect_report(bot, daemon.run(trigger=owner, resume=False))
        stats = report.get('outputs', {}).get('extract')
        status = report['status']
        reason = 'stage_failed'
        if status == 'locked':
            status, reason = 'skipped', 'locked_collect'
        elif status == 'succeeded':
            reason = 'deadline' if stats['deferred_deadline'] else 'limit' if stats['limit_reached'] else 'queue_exhausted'
        result = {'status': status, 'reason': reason, 'run_id': report['run_id'], 'stages': report.get('stages', {}),
                  'ai_success': provider_succeeded(conn, report['run_id']),
                  'failed_stage': report.get('failed_stage'), 'ai_reason': _ai_reason(report.get('ai_reason'))}
        message = {'result': result, 'baseline': baseline}
        if stats is not None:
            message['extract'] = _extract_report(stats, bot.ai)
        return message


def _prctl(option, arg):
    libc = ctypes.CDLL(None, use_errno=True)
    if libc.prctl(option, ctypes.c_ulong(arg), 0, 0, 0) != 0:
        raise OSError(ctypes.get_errno(), 'prctl')


def _reap_children():
    # The caller is a subreaper and owns all its children. This also finds a provider
    # killed mid-launch, before Popen can return its pid, and grandchildren in new sessions.
    path = Path(f'/proc/self/task/{os.getpid()}/children')
    while True:
        for pid in map(int, path.read_text().split()):
            try:
                os.kill(pid, signal.SIGKILL)
            except ProcessLookupError:
                pass
        try:
            pid, _ = os.waitpid(-1, os.WNOHANG)
        except ChildProcessError:
            return
        if not pid:
            time.sleep(0.01)


class _DrainDaemon(runner.Daemon):
    def release_lock(self):
        # A direct collect cycle relies on the SQLite lease alone. Keep it held
        # until a stopped worker's provider subprocesses can no longer dispatch.
        _reap_children()
        super().release_lock()


def _worker_entry(sock, supervisor, run):
    def stop(signum, frame):
        raise KeyboardInterrupt

    def send(message, *, final=False):
        try:
            sock.send(json.dumps(message).encode(), 0 if final else socket.MSG_DONTWAIT)
        except (BlockingIOError, BrokenPipeError, ConnectionResetError):
            pass

    try:
        for signum in STOP_SIGNALS:
            signal.signal(signum, stop)
        signal.pthread_sigmask(signal.SIG_UNBLOCK, STOP_SIGNALS)
        _prctl(PR_SET_CHILD_SUBREAPER, 1)
        _prctl(PR_SET_PDEATHSIG, signal.SIGTERM)
        if os.getppid() != supervisor:
            return
        with open(os.devnull, 'wb') as quiet:
            os.dup2(quiet.fileno(), 1)
            os.dup2(quiet.fileno(), 2)
        try:
            message = run(send)
        except sqlite3.Error as exc:
            result = ({'status': 'deferred', 'reason': 'db_busy'} if db_busy_error(exc)
                      else {'status': 'failed', 'reason': 'sqlite_error'})
            message = {'result': result}
        except KeyboardInterrupt:
            message = {'result': {'status': 'interrupted', 'reason': 'signal'}}
        except Exception:
            message = {'result': {'status': 'failed', 'reason': 'worker_error'}}
        # Progress packets are best effort. Send the checkpoint counters and
        # result together, even if the progress socket previously filled up.
        send(message, final=True)
    finally:
        for signum in STOP_SIGNALS:
            signal.signal(signum, signal.SIG_IGN)
        _reap_children()


def _supervise(run, work_until, wall, clock=time.monotonic):
    supervisor = os.getpid()
    subreaper = ctypes.c_int()
    _prctl(PR_GET_CHILD_SUBREAPER, ctypes.addressof(subreaper))
    _prctl(PR_SET_CHILD_SUBREAPER, 1)
    stopped = False

    def stop(signum, frame):
        nonlocal stopped
        stopped = True

    handlers = {signum: signal.signal(signum, stop) for signum in STOP_SIGNALS}
    try:
        parent, child = socket.socketpair(type=socket.SOCK_SEQPACKET)
        with closing(parent), closing(child):
            pid = os.fork()
            if pid == 0:
                parent.close()
                try:
                    _worker_entry(child, supervisor, run)
                finally:
                    os._exit(0)
            child.close()
            return _watch_worker(parent, pid, work_until, wall, clock, lambda: stopped)
    finally:
        for signum, handler in handlers.items():
            signal.signal(signum, handler)
        _prctl(PR_SET_CHILD_SUBREAPER, subreaper.value)


def _watch_worker(sock, pid, work_until, wall, clock, stopped):
    progress = {}
    stop_reason = None
    cleanup = min(2, (wall - work_until) / 4)
    kill_at = wall - cleanup
    reaped = False

    def receive():
        packet = sock.recv(65536)
        if packet:
            progress.update(json.loads(packet))
        return bool(packet)

    try:
        while True:
            reaped = bool(os.waitpid(pid, os.WNOHANG)[0])
            now = clock()
            if reaped:
                if stop_reason is None and now >= wall:
                    stop_reason = 'deadline'
                while select.select([sock], [], [], 0)[0] and receive():
                    pass
                break
            if stop_reason is None and (stopped() or now >= work_until):
                stop_reason = 'signal' if stopped() else 'deadline'
                if stop_reason == 'signal':
                    kill_at = min(kill_at, now + 2)
                os.kill(pid, signal.SIGTERM)
            if now >= kill_at:
                stop_reason = stop_reason or 'deadline'
                break
            next_check = kill_at if stop_reason else work_until
            if select.select([sock], [], [], max(0, min(0.25, next_check - now)))[0] and not receive():
                # The socket can close shortly before exit.
                time.sleep(0.01)
    finally:
        if not reaped:
            try:
                os.kill(pid, signal.SIGKILL)
            except ProcessLookupError:
                pass
            os.waitpid(pid, 0)
        _reap_children()
    if stop_reason:
        progress.setdefault('result', {}).update(status='interrupted', reason=stop_reason)
    return progress


def _recover(db, owner, deadline, clock):
    """Close only our run and lease, after its worker and providers have been reaped."""
    if clock() >= deadline:
        return {}
    try:
        with closing(connect(str(db))) as conn:
            _set_busy_timeout(conn, 250, deadline, clock)
            conn.set_progress_handler(lambda: clock() >= deadline, 1000)
            with conn:
                conn.execute('BEGIN IMMEDIATE')
                run = conn.execute('SELECT run_id,status,failed_stage FROM daemon_run WHERE daemon=? AND trigger=?',
                                   (DAEMON, owner)).fetchone()
                if run:
                    conn.execute("""UPDATE stage_checkpoint SET status='failed',finished_at=?
                                    WHERE run_id=? AND status='running'""", (utcnow(), run['run_id']))
                if run and run['status'] == 'running':
                    conn.execute("""UPDATE daemon_run SET status='abandoned',finished_at=?,failed_stage=(
                                    SELECT stage FROM stage_checkpoint WHERE run_id=? AND status='failed'
                                    ORDER BY seq LIMIT 1) WHERE run_id=? AND status='running'""",
                                 (utcnow(), run['run_id'], run['run_id']))
                    run = conn.execute('SELECT run_id,status,failed_stage FROM daemon_run WHERE run_id=?',
                                       (run['run_id'],)).fetchone()
                conn.execute('UPDATE run_lock SET expires_at=? WHERE lock_name=? AND owner=?',
                             ('1970-01-01T00:00:00Z', cycle.COLLECT_CONFIG['lock_name'], owner))
                if run:
                    stages = dict(conn.execute('SELECT stage,status FROM stage_checkpoint WHERE run_id=?', (run['run_id'],)))
                    return {'run_id': run['run_id'], 'failed_stage': run['failed_stage'], 'stages': stages}
    except sqlite3.Error:
        pass  # The bounded lease expires and the next drain closes any orphan.
    return {}


def drain(db, until, *, limit=None, deepseek=False, daily_checkout=None, codex=False):
    from .cli import collect_windows

    db = Path(db).resolve()
    now = seoul_now()
    started = time.monotonic()
    cutoff, reason = window(now, until)
    report = _extract_report({}, None)
    report.update(started_at=now.isoformat(timespec='seconds'), status='skipped', reason=reason,
                  run_id=None, failed_stage=None, stages={}, ai_reason=None, counts_complete=True)
    progress = {}
    wall = started + (cutoff - now).total_seconds() if cutoff else started + 0.5
    clock = cutoff_clock(now, started)

    try:
        with ExitStack() as locks:
            if cutoff:
                home = Path(os.environ.get('KG_HOME') or '/workspace/kitchen-genome')
                repo = daily_repo(home, daily_checkout or os.environ.get('KG_DAILY_REPO'))
                path = site_publish.daily_lock_path(repo, timeout=max(0.01, min(5, wall - clock())))
                if not _lock(locks, path):
                    report['reason'] = 'locked_daily'
                elif not _lock(locks, home / 'data_store' / 'heavy_crawl.lock'):
                    report['reason'] = 'locked_heavy'
                elif not db.is_file():
                    report.update(status='failed', reason='missing_db')
                elif clock() >= wall:
                    report['reason'] = 'expired'
                else:
                    busy_ms = max(0, int(os.environ.get('KG_HEAVY_BUSY_MS') or '30000'))
                    work, extract = collect_windows(wall - started, evaluate_reserve=60, finalize_reserve=60)
                    owner = new_id('drain')
                    def run(send):
                        return _run_worker(db, deepseek=deepseek, limit=limit, owner=owner,
                                           extract_until=started + extract, work_until=started + work,
                                           lock_until=lambda: wall - clock(), busy_ms=busy_ms, send=send, codex=codex)

                    progress = _supervise(run, started + work, wall, clock)
                    report.update(progress.get('extract', {}))
                    if codex:
                        report['codex'] = progress.get('prefetch', {})
                    report.update(progress.get('result', {'status': 'failed', 'reason': 'worker_exit'}))
                    if report['status'] not in ('succeeded', 'skipped'):
                        report['counts_complete'] = False
                        report['run_id'] = report['run_id'] or progress.get('run_id')
                        report.update(_recover(db, owner, wall, clock))
                        report['failed_stage'] = report['failed_stage'] or progress.get('active_stage')
            remaining = _read_counts(db, wall, clock)
    except (OSError, subprocess.SubprocessError, ValueError):
        report.update(status='failed', reason='startup_error', counts_complete=False)
        remaining = _read_counts(db, wall, clock)
    baseline = progress.get('baseline')
    if remaining is None:
        report['counts_complete'] = False
    report.update(backlog_before=baseline[0] if baseline else None, remaining=remaining[0] if remaining else None,
                  finished_at=seoul_now().isoformat(timespec='seconds'), elapsed_seconds=round(time.monotonic() - started, 3))
    report['lineage'] = {key: remaining[index] - baseline[index] if baseline and remaining else None
                         for index, key in enumerate(('documents', 'assertions', 'source_claims'), 1)}
    report['until'] = cutoff.isoformat(timespec='seconds') if cutoff else None
    try:
        _append_summary(db.parent / 'logs' / 'extract_drain.log', report)
    except OSError:
        report.update(status='failed', reason='log_error')
    return report


def _append_summary(path, report):
    path.parent.mkdir(parents=True, exist_ok=True)
    ai = '/'.join(str(report['ai_docs'][key]) for key in ('considered', 'skipped_filter', 'called', 'failed', 'findings'))
    status, reason = report['status'], report['reason']
    ai_error = ''
    ai_reason = report.get('ai_reason')
    if ai_reason in PROVIDER_BLOCKS:
        if status == 'succeeded':
            status, reason = 'partial', ai_reason
        ai_error = f' ai_status=failed ai_reason={ai_reason}'
    # The first-pass backlog excludes deferred or missing lineage-only documents.
    complete = reason == 'queue_exhausted' and report['remaining'] == 0 and report['visited'] == report['docs']
    with path.open('a', encoding='utf-8') as stream:
        stream.write(f"[{report['finished_at']}] EXTRACT_DRAIN={status} reason={reason}{ai_error} "
                     f"run={report['run_id']} docs={report['docs']} first_pass={report['first_pass_completed']} "
                     f"new_extractions={report['new_extractions']} ai_docs={ai} ai_success={report.get('ai_success', 0)} "
                     f"work_complete={int(complete)} remaining={report['remaining']}\n")


def _next_gap(now):
    """(start, end) of the gap containing now, else the next one (possibly tomorrow)."""
    for day in (0, 1):
        date = (now + dt.timedelta(days=day)).date()
        for start, end in GAPS:
            opens = dt.datetime.combine(date, until_time(start), KST)
            closes = dt.datetime.combine(date, until_time(end), KST)
            if now < closes:
                return max(opens, now), closes
    raise AssertionError('unreachable')


def drain_with_review(db, until, *, codex=False, deepseek=False, daily_checkout=None, limit=None):
    from kg_ai import drain as review_drain

    now = seoul_now()
    cutoff, _ = window(now, until)
    deadline = cutoff or (until if isinstance(until, dt.datetime) else dt.datetime.combine(now.date(), until, KST))
    review = review_drain.drain(db, deadline, codex=codex, daily_checkout=daily_checkout)
    block = review.get('ai_reason', review['reason'])
    if block in PROVIDER_BLOCKS:
        report = {'status': 'failed', 'reason': block, 'ai_reason': block}
    elif review['reason'] in ('locked_daily', 'locked_heavy', 'locked_collect', 'signal'):
        report = {'status': review['status'], 'reason': review['reason']}
    else:
        report = drain(db, deadline, codex=codex, deepseek=deepseek, daily_checkout=daily_checkout, limit=limit)
    # Extraction can add reviews after the review window reports its count.
    remaining, reviewed_remaining = _queue_counts(db)
    report.update(remaining=remaining, review_remaining=reviewed_remaining, review=review)
    return report


def _queue_counts(db):
    path = Path(db).resolve()
    try:
        with closing(sqlite3.connect(path.as_uri() + '?mode=ro', uri=True, timeout=0.25)) as conn:
            end = time.monotonic() + 0.5
            conn.set_progress_handler(lambda: time.monotonic() >= end, 1000)
            return conn.execute(f"""SELECT ({BACKLOG}),
                (SELECT COUNT(*) FROM review_queue WHERE reason='ai_inference' AND state='open')""").fetchone()
    except sqlite3.Error:
        return None, None


def drain_until_empty(db, *, codex=False, deepseek=False, daily_checkout=None, log=None,
                      review_first=False, sleep=time.sleep, now=seoul_now, run=None,
                      idle_limit=6, idle_sleep=600, busy_sleep=60):
    """Run drain() back to back, each to the end of its KST gap, until the backlog is empty.

    Outside the gaps it sleeps until the next one opens, so the 07:00 daily pipeline
    and the heavy-crawl slots keep their time. A drain skipped for a held lock retries
    after busy_sleep. Provider blocks stop immediately. Other runs that complete
    no document count as idle and stop the loop after idle_limit attempts.
    """
    run = run or (drain_with_review if review_first else drain)
    if review_first:
        from kg_ai.drain import NO_PROGRESS, TERMINAL

    idle = 0
    while True:
        current = now()
        start, end = _next_gap(current)
        if start > current:
            if review_first and _queue_counts(db) == (0, 0):
                return {'status': 'empty', 'last': None}
            sleep((start - current).total_seconds() + 1)
            continue
        report = run(db, end if review_first else end.time(), codex=codex, deepseek=deepseek, daily_checkout=daily_checkout)
        if log:
            log(report)
        if report.get('ai_reason') in PROVIDER_BLOCKS or report.get('reason') in PROVIDER_BLOCKS:
            return {'status': 'stopped', 'last': report}
        if report.get('remaining') == 0 and (not review_first or report.get('review_remaining') == 0):
            return {'status': 'empty', 'last': report}
        if report.get('reason') == 'signal':
            return {'status': 'stopped', 'last': report}
        if report.get('status') == 'skipped' and str(report.get('reason', '')).startswith('locked'):
            sleep(busy_sleep)
            continue
        if report.get('status') == 'skipped':
            sleep(busy_sleep)
            continue
        if report.get('reason') in ('codex_unavailable', 'missing_db', 'startup_error'):
            return {'status': 'stopped', 'last': report}
        review = report.get('review', {})
        if review_first and report.get('remaining') == 0:
            if review.get('reason') in TERMINAL:
                return {'status': 'stopped', 'last': report}
            if review.get('reason') in NO_PROGRESS:
                return {'status': 'stalled', 'last': report}
        progress = report.get('docs') or any(review.get(key) for key in ('approved', 'rejected', 'candidates_closed'))
        idle = 0 if progress else idle + 1
        if idle >= idle_limit:
            return {'status': 'stalled', 'last': report}
        if idle:
            sleep(idle_sleep)
