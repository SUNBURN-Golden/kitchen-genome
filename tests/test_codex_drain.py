"""`extract-drain --codex`: Codex (Sol) as the only extractor, parallel turns, and the until-empty loop.

The codex CLI is always faked; no live calls.
"""
from datetime import datetime
import json
import threading

import pytest

from kg_ai import sol
from kg_collect import EXTRACTOR_VERSION, cli, cycle, drain, lineage
from kg_collect.targets import Gazetteer
from test_extract_drain import invoke, rows, world  # noqa: F401
from test_lineage_g3 import ARTICLES, item
from test_site_publication import article, publication_world  # noqa: F401


def turn(obj):
    return {'text': json.dumps(obj, ensure_ascii=False), 'usage': {'input_tokens': 10, 'output_tokens': 5}}, ''


def body(text):
    return json.dumps({'model': sol.SOL_MODEL, 'messages': [{'role': 'user', 'content': text}]}).encode()


# ---------- kg_ai.sol.Prefetch ----------

def test_prefetched_turn_is_reused_once_and_others_run_live(monkeypatch):
    monkeypatch.setattr(sol, 'cli_path', lambda: '/fake/codex')
    started = []
    gate = threading.Event()

    def runner(cmd, env, cwd, timeout):
        started.append(cmd[-1])
        gate.wait(5)
        return turn({'findings': []})

    prefetch = sol.start_prefetch(2, runner=runner)
    try:
        assert prefetch.submit(body('a')) and not prefetch.submit(body('a'))
        gate.set()
        live = []
        status, raw = sol.sol_transport(body('a'), runner=lambda *a: live.append(a) or turn({'x': 1}))
        assert status == 200 and not live
        assert json.loads(json.loads(raw)['choices'][0]['message']['content']) == {'findings': []}
        # The answer is handed out once; a repeat runs live.
        status, raw = sol.sol_transport(body('a'), runner=lambda *a: live.append(a) or turn({'x': 1}))
        assert status == 200 and len(live) == 1
        assert prefetch.stats == {'submitted': 1, 'used': 1, 'dropped': 0}
    finally:
        sol.stop_prefetch()
    assert sol._PREFETCH is None


def test_prefetch_is_bounded_and_drops_passed_bodies(monkeypatch):
    monkeypatch.setattr(sol, 'cli_path', lambda: '/fake/codex')
    gate = threading.Event()
    prefetch = sol.start_prefetch(1, runner=lambda *a: (gate.wait(5), turn({}))[1], limit=2)
    try:
        assert prefetch.submit(body('a')) and prefetch.submit(body('b'))
        assert not prefetch.room() and not prefetch.submit(body('c'))
        prefetch.drop([body('a'), body('b')])
        assert prefetch.room() and prefetch.stats['dropped'] == 2
    finally:
        gate.set()
        sol.stop_prefetch()


def test_prefetched_timeout_and_errors_match_a_live_turn(monkeypatch):
    from kg_ai.deepseek import DeepSeekError

    monkeypatch.setattr(sol, 'cli_path', lambda: '/fake/codex')
    gate = threading.Event()
    prefetch = sol.start_prefetch(2, runner=lambda *a: (gate.wait(5), (None, 'usage limit reached'))[1])
    try:
        prefetch.submit(body('slow'))
        prefetch.submit(body('limited'))
        import time
        time.sleep(0.05)
        with pytest.raises(DeepSeekError, match='transport_unknown'):
            sol.sol_transport(body('slow'), timeout=0.01)
        gate.set()
        assert sol.sol_transport(body('limited'))[0] == 429
    finally:
        gate.set()
        sol.stop_prefetch()


def test_prefetch_refusal_stops_waiters_and_direct_misses(monkeypatch):
    from kg_ai.deepseek import DispatchDeferred

    monkeypatch.setattr(sol, 'cli_path', lambda: '/fake/codex')
    started, release = threading.Event(), threading.Event()
    calls = []

    def runner(*args):
        calls.append(1)
        started.set()
        assert release.wait(5)
        return None, 'usage_limit_reached'

    prefetch = sol.start_prefetch(1, runner=runner)
    try:
        assert prefetch.submit(body('first')) and started.wait(5)
        assert prefetch.submit(body('queued'))
        release.set()
        assert sol.sol_transport(body('first')) == (429, b'insufficient_quota')
        assert not prefetch.room() and not prefetch.submit(body('next'))
        for name in ('queued', 'miss'):
            with pytest.raises(DispatchDeferred, match='^quota_exhausted$'):
                sol.sol_transport(body(name), runner=runner)
        assert calls == [1]
    finally:
        release.set()
        sol.stop_prefetch()


# ---------- lineage.prefetch_payloads ----------

def test_prefetch_payloads_match_what_process_sends(world):
    _, quote, chef, venue = ARTICLES[1]
    fid = article(world, 'eater.com', quote, rules_version=EXTRACTOR_VERSION)
    from kg_ai.budget import Budget
    from kg_ai.deepseek import Client
    from kg_collect.deepseek import Adapters
    from test_deepseek_client import meter

    sent = []

    def transport(payload, key):
        sent.append(payload)
        from test_deepseek_client import response
        return response({'assertions': [item(quote, chef, venue)]})

    adapter = Adapters(Client(Budget(meter(world.conn)), key='', transport=transport,
                              fallback_key='fixture', fallback_transport=transport, fallback_provider='sol'))
    f = world.conn.execute('SELECT * FROM fetch_record WHERE fetch_id=?', (fid,)).fetchone()
    doc = cycle.load_doc(world.conn, world.raw, f)
    gaz = Gazetteer(world.conn)
    tier = cycle._tier_of(world.conn)(doc.host)
    planned = lineage.prefetch_payloads(world.conn, doc, gaz, tier, adapter.client)
    assert planned
    assert lineage.process(world.conn, doc, gaz, tier, adapter, '2026-12-04T00:00:00Z') is True
    assert sent == planned
    # Answered bodies are not planned again.
    assert lineage.prefetch_payloads(world.conn, doc, gaz, tier, adapter.client) == []


# ---------- end to end ----------

def test_codex_drain_uses_only_sol_and_reuses_parallel_turns(world, capsys, monkeypatch, tmp_path):
    _, quote, chef, venue = ARTICLES[1]
    fid = article(world, 'eater.com', quote, rules_version=EXTRACTOR_VERSION)
    calls = tmp_path / 'codex_calls.log'
    monkeypatch.setenv('DEEPSEEK_API_KEY', 'fixture-must-not-be-used')
    monkeypatch.setenv('KG_CODEX_WORKERS', '3')
    monkeypatch.setattr(sol, 'cli_path', lambda: '/fake/codex')

    def runner(cmd, env, cwd, timeout):
        assert 'DEEPSEEK_API_KEY' not in env
        assert cmd[cmd.index('-m') + 1] == 'gpt-6.2-sol' and 'model_reasoning_effort="high"' in cmd
        with calls.open('a') as out:
            out.write(threading.current_thread().name + '\n')
        return turn({'assertions': [item(quote, chef, venue)]})

    monkeypatch.setattr(sol, 'isolated_cli', runner)
    report = invoke(world, capsys, '--codex')
    assert report['status'] == 'succeeded'
    assert report['docs'] == report['lineage_only_completed'] == 1
    assert report['lineage'] == {'documents': 1, 'assertions': 1, 'source_claims': 1}
    assert report['codex'] == {'submitted': 1, 'used': 1, 'dropped': 0}
    # One turn, started by the prefetch pool rather than the serial loop.
    assert calls.read_text().splitlines() and all(n.startswith('kg-sol-prefetch') for n in calls.read_text().splitlines())
    assert rows(world.conn, 'SELECT fetch_id,quote,state FROM career_assertion') == [(fid, quote, 'source_claim')]
    assert rows(world.conn, "SELECT DISTINCT provider FROM ai_request") == [('sol',)]


def test_codex_drain_without_cli_fails_instead_of_running_rules_only(world, capsys, monkeypatch):
    fid = article(world, 'eater.com', ARTICLES[1][1], rules_version=EXTRACTOR_VERSION)
    world.conn.execute('UPDATE fetch_record SET extracted_at=NULL WHERE fetch_id=?', (fid,))
    world.conn.commit()
    report = invoke(world, capsys, '--codex', code=1)
    assert (report['status'], report['reason']) == ('failed', 'codex_unavailable')
    assert report['remaining'] == 1


# ---------- until-empty loop ----------

KST = drain.KST


def fake_clock(start):
    state = {'now': start}
    slept = []

    def now():
        return state['now']

    def sleep(seconds):
        slept.append(seconds)
        state['now'] = state['now'] + drain.dt.timedelta(seconds=seconds)

    return state, now, sleep, slept


def test_loop_waits_for_gaps_and_stops_when_empty():
    state, now, sleep, slept = fake_clock(datetime(2026, 12, 4, 12, 0, tzinfo=KST))
    seen = []
    remaining = iter([500, 0])

    def run(db, until, **kw):
        seen.append((state['now'].strftime('%H:%M'), until.strftime('%H:%M'), kw['codex']))
        state['now'] = state['now'].replace(hour=until.hour, minute=until.minute)
        return {'status': 'succeeded', 'reason': 'deadline', 'docs': 10, 'remaining': next(remaining)}

    result = drain.drain_until_empty('db', codex=True, sleep=sleep, now=now, run=run)
    assert result['status'] == 'empty'
    assert seen == [('12:05', '21:50', True), ('23:05', '23:50', True)]
    assert all(s > 0 for s in slept)


def test_loop_never_runs_over_the_daily_pipeline_or_heavy_slots():
    for hour, minute in ((6, 50), (7, 0), (7, 59), (10, 50), (11, 0), (21, 50), (23, 0), (0, 30)):
        start, end = drain._next_gap(datetime(2026, 12, 4, hour, minute, tzinfo=KST))
        assert start > datetime(2026, 12, 4, hour, minute, tzinfo=KST)
        assert (start.strftime('%H:%M'), end.strftime('%H:%M')) in [(s, e) for s, e in drain.GAPS]


def test_loop_retries_locks_and_stops_when_stalled():
    state, now, sleep, slept = fake_clock(datetime(2026, 12, 4, 14, 10, tzinfo=KST))
    reports = iter([{'status': 'skipped', 'reason': 'locked_heavy', 'remaining': 9}] +
                   [{'status': 'interrupted', 'reason': 'deadline', 'docs': 0, 'remaining': 9}] * 3)

    def run(db, until, **kw):
        return next(reports)

    result = drain.drain_until_empty('db', sleep=sleep, now=now, run=run, idle_limit=3, idle_sleep=600, busy_sleep=60)
    assert result['status'] == 'stalled'
    assert slept == [60, 600, 600]


def test_loop_stops_without_codex():
    state, now, sleep, slept = fake_clock(datetime(2026, 12, 4, 14, 10, tzinfo=KST))
    result = drain.drain_until_empty('db', codex=True, sleep=sleep, now=now,
                                     run=lambda *a, **k: {'status': 'failed', 'reason': 'codex_unavailable', 'remaining': 3})
    assert result['status'] == 'stopped' and not slept


def test_cli_until_and_until_empty_are_exclusive(capsys):
    with pytest.raises(SystemExit):
        cli.main(['--db', 'x.db', 'extract-drain', '--until', '15:50', '--until-empty'])
    with pytest.raises(SystemExit):
        cli.main(['--db', 'x.db', 'extract-drain'])


def test_codex_drain_prefetches_web_extract_bodies_exactly(world, capsys, monkeypatch, tmp_path):
    from test_extract_drain import pending
    from test_site_publication import PRESS

    pending(world, '미토우의 겨울 이야기를 오래 들었다. 손님이 많았다.', PRESS[0])
    target = world.conn.execute("SELECT target_id FROM target WHERE name_ko='미토우'").fetchone()[0]
    world.conn.execute("INSERT INTO gap(gap_id,target_id,field,opened_at) VALUES ('gap_fixture',?,'chef','2026-12-01T00:00:00Z')", (target,))
    world.conn.commit()
    calls = tmp_path / 'codex_calls.log'
    monkeypatch.setenv('KG_CODEX_WORKERS', '4')
    monkeypatch.setattr(sol, 'cli_path', lambda: '/fake/codex')

    def runner(cmd, env, cwd, timeout):
        prompt = cmd[-1]
        task = 'lineage' if '"assertions"' in prompt else 'web'
        with calls.open('a') as out:
            out.write(f'{task} {threading.current_thread().name}\n')
        return turn({'assertions': []} if task == 'lineage' else {'findings': []})

    monkeypatch.setattr(sol, 'isolated_cli', runner)
    report = invoke(world, capsys, '--codex')
    lines = calls.read_text().splitlines()
    assert report['status'] == 'succeeded' and report['remaining'] == 0
    assert report['ai_docs']['called'] == 1
    assert any(line.startswith('web ') for line in lines)
    # Every turn came from the prefetch pool and was consumed exactly once.
    assert all('kg-sol-prefetch' in line for line in lines)
    assert report['codex']['submitted'] == report['codex']['used'] == len(lines)
    assert rows(world.conn, "SELECT COUNT(*) FROM ai_request WHERE provider='sol' AND state='done'") == [(len(lines),)]
