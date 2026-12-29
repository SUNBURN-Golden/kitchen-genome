"""python3 -m kg_collect <cmd>  (PYTHONPATH=daemon, from repo root)
   init | cycle [--no-resume] | extract-drain --until HH:MM | status | scoreboard | gold <file>"""
import argparse
import json
import os
import sys
import time

from kg_daemon.db import DEFAULT_DB, connect, migrate, utcnow

from . import cycle, michelin

# Shell `timeout` (scripts/collect_daily.sh) is the hard wall. Leave FINALIZE_RESERVE_SEC
# after the work window so wrap-up can finish before exit 124. EVALUATE_RESERVE_SEC is
# reserved after extract for scoring/gaps/apply/quality (2026-11-26: extract ran to the
# deadline and a 120s leftover was not enough; 240s was then capped by work/6 at 230s
# under the old 1500s wall). The default wall is 1680s so a full 360s reserve still
# leaves 1200s for extract: 120 finalize + 360 evaluate + 1200 extract.
# When the backup provider is sol, extract also caps sol calls (worst-case 240s each)
# so a long in-flight call cannot eat the evaluate/finalize reserve and trip exit 124.
# Override the auto cap with KG_SOL_EXTRACT_MAX; a long off-pipeline collect leaves
# the cap unset so it scales with KG_COLLECT_TIMEOUT.
DEFAULT_COLLECT_TIMEOUT = 1680
FINALIZE_RESERVE_SEC = 120
EVALUATE_RESERVE_SEC = 360


def collect_windows(wall: float, evaluate_reserve: float = EVALUATE_RESERVE_SEC,
                    finalize_reserve: float = FINALIZE_RESERVE_SEC) -> tuple[float, float]:
    """Return (work_until, extract_until) offsets from cycle start, in seconds.

    On a short wall (tests) the evaluate reserve shrinks so it never takes more than
    a quarter of the work window. On the default 1680s wall it is the full 360s.
    """
    work = max(0.0, float(wall) - min(finalize_reserve, float(wall) / 5))
    reserved = min(evaluate_reserve, work / 4)
    return work, max(0.0, work - reserved)


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(prog='kg-collect')
    ap.add_argument('--db', default=DEFAULT_DB)
    sub = ap.add_subparsers(dest='cmd', required=True)
    sub.add_parser('init')
    c = sub.add_parser('cycle')
    ai = c.add_mutually_exclusive_group()
    ai.add_argument('--ai', '--deepseek', dest='deepseek', action='store_true')
    ai.add_argument('--defer-ai', action='store_true', help='keep model work pending during a provider outage')
    c.add_argument('--no-resume', action='store_true')
    c.add_argument('--no-browser', action='store_true')
    d = sub.add_parser('extract-drain', help='extract stored documents and apply eligible evidence in a KST gap')
    when = d.add_mutually_exclusive_group(required=True)
    when.add_argument('--until', metavar='HH:MM', help='same-day cutoff in Asia/Seoul')
    when.add_argument('--until-empty', action='store_true',
                      help='repeat to the end of each KST gap until the backlog is empty')
    d.add_argument('--limit', type=int, help='maximum candidate rows to visit in extraction order')
    d.add_argument('--ai', '--deepseek', dest='deepseek', action='store_true', help='enable the daily collector model adapters')
    d.add_argument('--codex', action='store_true',
                   help='use only the logged-in codex CLI (gpt-6.2-sol, effort high) as the model, with parallel turns')
    d.add_argument('--review-first', action='store_true', help='review pending AI findings before extraction in the same window')
    d.add_argument('--daily-repo', help='checkout passed to daily_pipeline.sh (defaults to KG_DAILY_REPO or /tmp/kg)')
    sub.add_parser('status')
    sub.add_parser('scoreboard')
    daily = sub.add_parser('daily-summary')
    daily.add_argument('--heldout')
    daily.add_argument('--seed')
    daily.add_argument('--rules', help='primary held-out test set for accuracy.korean_rules (role=test)')
    daily.add_argument('--dev', help='example/dev set reported only as accuracy.korean_rules_dev (role=dev)')
    sub.add_parser('review')
    merge = sub.add_parser('lineage-merge', help='record a reviewed entity redirect')
    merge.add_argument('kind', choices=('chef', 'branch'))
    merge.add_argument('from_id')
    merge.add_argument('to_id')
    merge.add_argument('--evidence-id', required=True)
    merge.add_argument('--reason', required=True)
    undo = sub.add_parser('lineage-unmerge', help='reverse a recorded entity redirect')
    undo.add_argument('redirect_id')
    g = sub.add_parser('gold')
    g.add_argument('file')
    g.add_argument('--registry', action='store_true', help='score with the production registry in --db (not the gold file targets)')
    g.add_argument('--doc-context', action='store_true', help='extract each gold sentence inside its stored document (coreference)')
    a = ap.parse_args(argv)
    if a.cmd == 'extract-drain':
        from . import drain
        if a.limit is not None and a.limit <= 0:
            d.error('--limit must be positive')
        if a.until_empty:
            if a.limit is not None:
                d.error('--limit applies to one --until run')

            def log(report):
                print(json.dumps(report, ensure_ascii=False), flush=True)

            result = drain.drain_until_empty(a.db, codex=a.codex, deepseek=a.deepseek, daily_checkout=a.daily_repo,
                                             log=log, review_first=a.review_first)
            print(json.dumps({'loop': result['status']}, ensure_ascii=False), flush=True)
            return 0 if result['status'] == 'empty' else 1
        try:
            until = drain.until_time(a.until)
        except ValueError as exc:
            d.error(str(exc))
        run = drain.drain_with_review if a.review_first else drain.drain
        report = run(a.db, until, limit=a.limit, deepseek=a.deepseek, daily_checkout=a.daily_repo, codex=a.codex)
        print(json.dumps(report, ensure_ascii=False))
        return 0 if report['status'] in ('succeeded', 'skipped', 'deferred') else 1
    conn = connect(a.db)
    if a.cmd == 'init':
        print(json.dumps(cycle.init_db(conn), ensure_ascii=False))
        return 0
    migrate(conn)
    data_dir = os.path.dirname(os.path.abspath(a.db))
    if a.cmd == 'cycle':
        now = time.monotonic()
        wall = float(os.environ.get('KG_COLLECT_TIMEOUT', str(DEFAULT_COLLECT_TIMEOUT)))
        work_until, extract_until = collect_windows(wall)
        bot = cycle.Bot(conn, data_dir=data_dir, deepseek=a.deepseek, defer_ai=a.defer_ai,
                        deadline=now + work_until, fetch_deadline=now + work_until / 2, extract_deadline=now + extract_until,
                        roster_config=michelin.load_config())
        from . import proxynet
        daily_scope = os.environ.get('KG_WEB_RUN_ID')
        bot.net.deadline = time.time() + max(0, bot.fetch_deadline - time.monotonic())
        bot.net.start_run(run_id=daily_scope, join=bool(daily_scope))
        try:
            proxynet.egress_ok(probe=lambda url, timeout: bot.net.get(url, diagnostic=True, timeout=timeout))
            rep = cycle.run_cycle(bot, resume=not a.no_resume)
            rep.update(egress=proxynet.DEFAULT_ROUTE.name, egress_reason=proxynet.DEFAULT_ROUTE.reason)
        finally:
            bot.net.finish_run()
        print(json.dumps(rep, ensure_ascii=False, indent=1))
        return 0 if rep['status'] in ('succeeded', 'locked') else 1
    if a.cmd == 'status':
        from .scoreboard import scoreboard
        print(json.dumps({'jobs': {f"{r['pool']}/{r['state']}": r['n'] for r in conn.execute('SELECT pool,state,COUNT(*) n FROM crawl_job GROUP BY pool,state')}, 'scoreboard': scoreboard(conn)}, ensure_ascii=False, indent=1))
    elif a.cmd == 'scoreboard':
        from .scoreboard import scoreboard
        print(json.dumps(scoreboard(conn), ensure_ascii=False, indent=1))
    elif a.cmd == 'daily-summary':
        from .scoreboard import daily_summary
        kwargs = dict(heldout_path=a.heldout, seed_path=a.seed)
        if a.rules:
            kwargs['rule_path'] = a.rules
        if a.dev:
            kwargs['dev_path'] = a.dev
        print('COLLECT_METRICS ' + json.dumps(daily_summary(conn, **kwargs),
                                              ensure_ascii=False, sort_keys=True))
    elif a.cmd == 'review':
        from .review import review_candidates
        print(json.dumps(review_candidates(conn), ensure_ascii=False, indent=1))
    elif a.cmd in ('lineage-merge', 'lineage-unmerge'):
        from . import global_queue, lineage_identity

        try:
            with global_queue.write(conn):
                if a.cmd == 'lineage-merge':
                    if not a.reason.strip():
                        raise ValueError('a review reason is required')
                    result = lineage_identity.merge(conn, a.kind, a.from_id, a.to_id, a.evidence_id, a.reason, utcnow())
                    print(json.dumps({'redirect_id': result}))
                else:
                    result = lineage_identity.reverse(conn, a.redirect_id, utcnow())
                    print(json.dumps({'reversed': bool(result)}))
        except ValueError as exc:
            ap.error(str(exc))
    elif a.cmd == 'gold':
        from .gold import run_file
        print(json.dumps(run_file(a.file, gaz_db=a.db if a.registry else None, docs_db=a.db if a.doc_context else None), ensure_ascii=False, indent=1))
    return 0


if __name__ == '__main__':
    sys.exit(main())
