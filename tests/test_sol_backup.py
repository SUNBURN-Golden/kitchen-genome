"""Sol 6.2 backup slot (준태님 2026-11-27 t142u). The CLI runner is always faked; no live calls."""
import json
from pathlib import Path
import pytest
from kg_ai import deepseek as ds, sol
from kg_ai.budget import Budget
from kg_ai.sol import cli_path as installed_cli_path
from kg_ai.deepseek import Client, DeepSeekError, ProtectedReservation, http_transport
from kg_daemon import db, runner
from test_deepseek_client import conn, envelope, meter, response  # noqa: F401
from test_deepseek_balance import wallet

ROOT = Path(__file__).resolve().parents[1]

UNRELATED_ENV = {
    'KITCHENGENOME_IG_PASSWORD', 'AGAMAJUNG_IG_PASSWORD', 'ARBITRARY_FUTURE_VARIABLE',
    'ANTHROPIC_API_KEY', 'CURSOR_API_KEY', 'OPENAI_API_KEY', 'CODEX_API_KEY', 'CHATGPT_API_KEY',
    'DEEPSEEK_API_KEY', 'GROK_API_KEY', 'XAI_API_KEY', 'XAI_KEY', 'ZAI_API_KEY', 'ZAI_CODING_PLAN_API_KEY',
    'GH_TOKEN', 'CLOUDFLARE_API_TOKEN', 'R2_ACCESS_KEY_ID', 'R2_SECRET_ACCESS_KEY',
    'SUPABASE_ACCESS_TOKEN_SOULBOUND', 'VERCEL_TOKEN_SOULBOUND', 'TAVILY_API_KEY', 'DEVIN_TOKEN',
    'ASTRA_DEVIN_GITHUB_TOKEN', 'BINANCE_API_KEY', 'BINANCE_API_SECRET', 'OPENAI_OTHER',
    'CODEX_API_OTHER', 'CHATGPT_OTHER', 'OTHER_PRIVATE_TOKEN', 'NODE_OPTIONS', 'PYTHONPATH', 'PWD',
}


def assert_collection_flags(cmd, cwd):
    assert cmd[-2] == '--'
    options = cmd[:-2]
    assert {'--ephemeral', '--json', '--ignore-user-config', '--ignore-rules', '--skip-git-repo-check'} <= set(options)
    pairs = set(zip(options, options[1:]))
    assert ('--sandbox', 'read-only') in pairs
    assert ('-C', str(cwd)) in pairs
    assert ('-c', 'approval_policy="never"') in pairs
    assert ('-c', 'web_search="disabled"') in pairs
    for feature in ('shell_tool', 'unified_exec', 'apps', 'browser_use', 'in_app_browser',
                    'view_image', 'plugins', 'image_generation', 'multi_agent'):
        assert ('--disable', feature) in pairs


def turn_result(text, **usage):
    u = {'input_tokens': 900, 'output_tokens': 30, 'cached_input_tokens': 100, 'cache_write_input_tokens': 0,
         'reasoning_output_tokens': 0}
    u.update(usage)
    return {'text': text, 'usage': u}


def sol_client(conn, transport, **kw):
    return Client(Budget(meter(conn)), key='ds-key', transport=lambda *a: pytest.fail('primary completion'),
                  balance_transport=lambda key: wallet(available=False),
                  fallback_provider='sol', fallback_key=sol.LOGIN_MARKER, fallback_transport=transport,
                  fallback_model=kw.get('model', sol.SOL_MODEL))


def test_config_backup_is_sol():
    cfg = json.loads((ROOT / 'config' / 'ai_providers.json').read_text())
    assert cfg['backup'] == 'sol'
    assert cfg['backup'] in ds.BACKUPS
    assert ds.configured_backup() == 'sol'


def test_config_file_selects_sol(monkeypatch, tmp_path):
    p = tmp_path / 'ai_providers.json'
    p.write_text('{"backup": "sol"}')
    monkeypatch.setattr(ds, 'PROVIDERS_CONFIG', str(p))
    assert ds.configured_backup() == 'sol'


def test_env_overrides_config(monkeypatch):
    monkeypatch.setenv('KG_AI_BACKUP', 'qwen')
    assert ds.configured_backup() == 'qwen'


def test_auto_client_uses_sol_cli_when_present(monkeypatch, conn):
    monkeypatch.setenv('KG_EXTRACT_AI', 'deepseek')
    monkeypatch.setenv('KG_AI_BACKUP', 'sol')
    monkeypatch.setattr(sol, 'cli_path', lambda: '/usr/bin/codex')
    c = Client(Budget(meter(conn)), key='', transport=http_transport)
    assert c.fallback_provider == 'sol' and c.fallback_model == sol.SOL_MODEL
    assert c.fallback_transport is sol.sol_transport and c.fallback_available and c.configured


def test_kg_sol_model_overrides_default(monkeypatch, conn):
    monkeypatch.setenv('KG_AI_BACKUP', 'sol')
    monkeypatch.setenv('KG_SOL_MODEL', 'gpt-6.2-sol-fast')
    monkeypatch.setattr(sol, 'cli_path', lambda: '/usr/bin/codex')
    c = Client(Budget(meter(conn)), key='', transport=http_transport)
    assert c.fallback_model == 'gpt-6.2-sol-fast'


def test_auto_client_without_cli_has_no_backup(monkeypatch, conn):
    monkeypatch.setenv('KG_AI_BACKUP', 'sol')
    c = Client(Budget(meter(conn)), key='', transport=http_transport)
    assert c.fallback_provider == 'sol' and not c.fallback_available and not c.configured


def test_balance_low_routes_to_sol_and_keeps_validators(conn):
    seen = []
    def transport(payload, key):
        body = json.loads(payload)
        seen.append(body)
        assert 'thinking' not in body and 'enable_thinking' not in body and body['model'] == sol.SOL_MODEL
        return response([{'id': 'a', 'decision': 'approve'}])
    c = sol_client(conn, transport)
    out = c.call('task', 'JSON', {'n': 1}, lambda o: o, list_key='reviews')
    assert out == {'reviews': [{'id': 'a', 'decision': 'approve'}]}
    assert c.last_meta['provider'] == 'sol' and c.last_meta['model'] == sol.SOL_MODEL
    row = conn.execute('SELECT provider,model,state FROM ai_request').fetchone()
    assert tuple(row) == ('sol', sol.SOL_MODEL, 'done')


def test_sol_429_is_unbilled_and_released_next_run(conn):
    calls = []
    c = sol_client(conn, lambda *a: calls.append(1) or (429, b''))
    with pytest.raises(DeepSeekError, match='rate_limited'):
        c.call('task', 'JSON', {'n': 1}, lambda o: o)
    c2 = Client(Budget(meter(conn)), key='ds-key', transport=lambda *a: pytest.fail('primary'),
                balance_transport=lambda key: wallet(available=False), fallback_provider='sol',
                fallback_key=sol.LOGIN_MARKER, fallback_transport=lambda *a: calls.append(2) or response())
    assert c2.call('task', 'JSON', {'n': 1}, lambda o: o) == {'ok': True}
    assert calls == [1, 2]



def test_transport_respects_effort_override(monkeypatch):
    monkeypatch.setattr(sol, 'cli_path', lambda: '/usr/bin/codex')
    monkeypatch.setenv('KG_SOL_EFFORT', 'xhigh')
    got = {}
    def runner(cmd, env, cwd, timeout):
        got['cmd'] = cmd
        return turn_result('{"ok": true}'), ''
    payload = json.dumps({'model': 'gpt-6.2-sol', 'messages': []}).encode()
    assert sol.sol_transport(payload, runner=runner)[0] == 200
    assert 'model_reasoning_effort="xhigh"' in got['cmd']


def test_transport_maps_result_and_strips_keys(monkeypatch, tmp_path):
    monkeypatch.setattr(sol, 'cli_path', lambda: '/usr/bin/codex')
    monkeypatch.setenv('HOME', str(tmp_path))
    monkeypatch.setenv('CODEX_HOME', str(tmp_path / 'login'))
    for key in UNRELATED_ENV:
        monkeypatch.setenv(key, 'never-pass')
    got = {}
    def runner(cmd, env, cwd, timeout):
        got.update(cmd=cmd, env=env, cwd=Path(cwd), empty=not any(Path(cwd).iterdir()), timeout=timeout)
        return turn_result('{"ok": true}'), ''
    payload = json.dumps({'model': 'gpt-6.2-sol', 'messages': [
        {'role': 'system', 'content': 'Return JSON only. Do X.'}, {'role': 'user', 'content': '{"a":1}'}]}).encode()
    status, raw = sol.sol_transport(payload, sol.LOGIN_MARKER, timeout=12, runner=runner)
    assert status == 200
    body = json.loads(raw)
    assert body['choices'][0]['finish_reason'] == 'stop' and json.loads(body['choices'][0]['message']['content']) == {'ok': True}
    assert body['usage'] == {'prompt_tokens': 900, 'completion_tokens': 30, 'total_tokens': 930, 'prompt_cache_hit_tokens': 100}
    assert got['cmd'][:2] == ['/usr/bin/codex', 'exec']
    assert_collection_flags(got['cmd'], got['cwd'])
    assert got['empty'] and not got['cwd'].exists()
    assert got['cmd'][got['cmd'].index('-m') + 1] == 'gpt-6.2-sol'
    assert 'model_reasoning_effort="high"' in got['cmd']
    assert got['timeout'] == 12
    assert got['env'] == sol.child_env()
    assert got['env']['HOME'] == '/home/collector' and got['env']['CODEX_HOME'] == '/home/collector/.codex'
    assert not UNRELATED_ENV.intersection(got['env'])
    assert 'Do X.' in got['cmd'][-1] and '{"a":1}' in got['cmd'][-1]


@pytest.mark.parametrize('result,err,status', [
    (None, 'Error: not logged in', 401),
    (None, 'rate limit exceeded', 429),
    (turn_result('{}'), 'usage limit reached', 429),
])
def test_transport_classifies_failures(monkeypatch, result, err, status):
    monkeypatch.setattr(sol, 'cli_path', lambda: '/usr/bin/codex')
    payload = json.dumps({'model': 'm', 'messages': []}).encode()
    assert sol.sol_transport(payload, runner=lambda *a: (result, err))[0] == status


def test_transport_timeout_is_unknown(monkeypatch):
    monkeypatch.setattr(sol, 'cli_path', lambda: '/usr/bin/codex')
    payload = json.dumps({'model': 'm', 'messages': []}).encode()
    with pytest.raises(DeepSeekError, match='transport_unknown'):
        sol.sol_transport(payload, runner=lambda *a: (None, ''))


def test_missing_cli_is_auth_failed():
    assert sol.sol_transport(json.dumps({'model': 'm', 'messages': []}).encode())[0] == 401


def test_run_cli_stops_at_turn_completed(tmp_path):
    script = tmp_path / 'fake.sh'
    script.write_text(
        '#!/bin/sh\n'
        'echo \'{"type":"thread.started"}\'\n'
        'echo \'{"type":"item.completed","item":{"id":"item_0","type":"agent_message","text":"{}"}}\'\n'
        'echo \'{"type":"turn.completed","usage":{"input_tokens":10,"cached_input_tokens":2,"output_tokens":3}}\'\n'
        'sleep 60\n')
    script.chmod(0o755)
    ev, _ = sol.run_cli([str(script)], {}, str(tmp_path), 20)
    assert ev['text'] == '{}' and ev['usage']['input_tokens'] == 10


def test_extract_call_budget_auto_caps_to_worst_case_timeout():
    # Default collect extract window is 1200s; worst-case sol call is 240s → 5 calls.
    assert sol.extract_call_budget(1200, 0) == 5
    assert sol.extract_call_budget(420, 0) == 1          # after plan+fetch ate ~780s of the 1200s window
    assert sol.extract_call_budget(239, 0) == 0
    assert sol.extract_call_budget(None, 0) is None      # no deadline: no numeric cap
    assert sol.extract_call_budget(1200, 0, max_calls=2) == 2
    assert sol.extract_call_budget(1200, 0, max_calls=0) == 0
    assert sol.extract_call_budget(36_000, 0) == 150     # a long overnight window is not clipped


def test_allow_extract_call_stops_before_a_call_can_overrun():
    assert sol.allow_extract_call(1200, 0, 0) is True
    assert sol.allow_extract_call(1200, 5, 0) is False   # cap reached
    assert sol.allow_extract_call(200, 0, 0) is False    # remaining < 240s worst case
    assert sol.allow_extract_call(None, 0, 0) is True
    assert sol.allow_extract_call(1200, 1, 0, max_calls=2) is True
    assert sol.allow_extract_call(1200, 2, 0, max_calls=2) is False
    # Even with a high count cap, do not start if the remaining window is too short.
    assert sol.allow_extract_call(100, 0, 0, max_calls=10) is False


def test_sol_extract_blocked_when_backup_is_sol_and_budget_spent(monkeypatch, conn):
    from kg_collect.deepseek import Adapters
    monkeypatch.setattr(ds.time, 'monotonic', lambda: 100)
    c = sol_client(conn, lambda *a: pytest.fail('should not call'))
    c.deadline = 339
    Adapters(c)
    with pytest.raises(DeepSeekError, match='^deadline$'):
        c.call(WEB, 'JSON', {}, lambda x: x)
    assert not c.dispatched_providers
    assert conn.execute('SELECT COUNT(*) FROM ai_request').fetchone()[0] == 0


def test_sol_extract_not_blocked_when_primary_is_usable(monkeypatch, conn):
    from kg_collect.deepseek import Adapters
    monkeypatch.setattr(ds.time, 'monotonic', lambda: 100)
    c = Client(Budget(meter(conn)), key='ds-key', transport=lambda *a: response(),
               balance_transport=lambda key: wallet('5.00', available=True),
               fallback_provider='sol', fallback_key=sol.LOGIN_MARKER,
               fallback_transport=lambda *a: pytest.fail('unused'), fallback_model=sol.SOL_MODEL)
    c.deadline = 339
    Adapters(c)
    assert c.call(WEB, 'JSON', {}, lambda x: x) == {'ok': True}
    assert c.dispatched_providers == {'deepseek'}



def _killed_sol_reservation(conn, status):
    """A sol call reserved in an earlier run whose process then died (no error recorded)."""
    prior = sol_client(conn, lambda *a: pytest.fail('not called'))
    payload = prior._payload('JSON', {'n': 1}, 2048, None, provider='sol')[1]
    key = prior._request_key('task', payload)
    assert prior.budget.reserve(key, 'task', sol.SOL_MODEL, 100, provider='sol')
    conn.execute('UPDATE daemon_run SET status=? WHERE run_id=?', (status, prior.budget.meter.run_id))
    conn.commit()
    return key


@pytest.mark.parametrize('status', ['abandoned', 'failed', 'succeeded'])
def test_sol_unknown_from_ended_run_is_retried(conn, status):
    key = _killed_sol_reservation(conn, status)
    calls = []
    c = sol_client(conn, lambda *a: calls.append(1) or response())
    assert c.call('task', 'JSON', {'n': 1}, lambda o: o) == {'ok': True}
    assert calls == [1] and c.stopped is None
    row = conn.execute('SELECT state,run_id FROM ai_request WHERE request_key=?', (key,)).fetchone()
    assert row['state'] == 'done' and row['run_id'] == c.budget.meter.run_id


def test_sol_unknown_from_live_run_is_not_replayed(conn):
    _killed_sol_reservation(conn, 'running')
    c = sol_client(conn, lambda *a: pytest.fail('replayed a live run attempt'))
    with pytest.raises(DeepSeekError, match='previous_attempt_unknown_or_failed'):
        c.call('task', 'JSON', {'n': 1}, lambda o: o)


def test_metered_unknown_from_ended_run_is_still_not_replayed(conn):
    def lost(*a):
        raise DeepSeekError('transport_unknown')
    prior = Client(Budget(meter(conn)), key='ds-key', transport=lost, balance_transport=lambda key: wallet())
    with pytest.raises(DeepSeekError, match='transport_unknown'):
        prior.call('task', 'JSON', {'n': 1}, lambda o: o)
    conn.execute("UPDATE daemon_run SET status='abandoned' WHERE run_id=?", (prior.budget.meter.run_id,))
    conn.commit()
    later = Client(Budget(meter(conn)), key='ds-key', transport=lambda *a: pytest.fail('metered replay'),
                   balance_transport=lambda key: wallet())
    with pytest.raises(DeepSeekError, match='previous_attempt_unknown_or_failed'):
        later.call('task', 'JSON', {'n': 1}, lambda o: o)


WEB, LINEAGE = ds.COLLECT_EXTRACTION_TASKS


def reserve(client, owner, provider, data, *, correction=None, error=None, task=WEB):
    payload = client._payload('JSON', data, 2048, correction, provider=provider)[1]
    key = client._request_key(task, payload)
    model = client.model if provider == 'deepseek' else client.fallback_model
    assert owner.reserve(key, task, model, 100, provider=provider)
    if error:
        owner.fail(key, error)
    return key


@pytest.mark.parametrize('provider,resume,error', [('sol', True, None), ('grok', False, 'transport_unknown')])
def test_collect_closes_orphan_under_lock_before_cli_replay(conn, provider, resume, error):
    old = Budget(meter(conn))
    old_run = old.meter.run_id
    conn.execute("UPDATE daemon_run SET daemon='kg-collect' WHERE run_id=?", (old_run,))
    conn.execute("""INSERT INTO stage_checkpoint(run_id,stage,seq,status,output_json)
                    VALUES (?,'plan',0,'done','{"carried":true}')""", (old_run,))
    conn.commit()
    payload = {'document': 1}
    calls = []

    def make_client(budget, transport):
        return Client(budget, key='', fallback_provider=provider, fallback_key='fixture-cli',
                      fallback_transport=transport)

    setup = make_client(old, lambda *_: pytest.fail('fixture transport'))
    key = reserve(setup, old, provider, payload, error=error)

    def send(*_):
        assert tuple(conn.execute('SELECT status,finished_at IS NOT NULL FROM daemon_run WHERE run_id=?',
                                  (old_run,)).fetchone()) == ('abandoned', 1)
        calls.append(1)
        return response()

    def plan(_):
        assert not resume
        return runner.StageResult()

    def extract(ctx):
        assert ctx.prev['plan'].get('carried', False) is resume
        client = make_client(Budget(ctx.cost), send)
        for _ in range(2):
            assert client.call(WEB, 'JSON', payload, lambda x: x) == {'ok': True}
        assert not client.dispatched_providers
        return runner.StageResult()

    cfg = {'daemon_name': 'kg-collect', 'lock_name': 'kg-collect'}
    handlers = {'plan': plan, 'extract': extract}
    daemon = runner.Daemon(conn, handlers, cfg, stages=('plan', 'extract'))
    holder = runner.Daemon(conn, handlers, cfg, stages=('plan', 'extract'))
    assert holder.acquire_lock()
    assert daemon.run(resume=resume)['status'] == 'locked'
    assert old.lookup(key)['run_id'] == old_run
    assert conn.execute('SELECT status FROM daemon_run WHERE run_id=?', (old_run,)).fetchone()[0] == 'running'
    assert calls == []
    holder.release_lock()
    report = daemon.run(resume=resume)
    assert report['status'] == 'succeeded' and calls == [1]
    assert tuple(conn.execute('SELECT run_id,state,cache_hit_reads FROM ai_request WHERE request_key=?',
                              (key,)).fetchone()) == (report['run_id'], 'done', 1)
    assert [tuple(r) for r in conn.execute('SELECT run_id,units FROM cost_ledger')] == [(report['run_id'], .06)]


@pytest.mark.parametrize('provider', ['deepseek', 'qwen'])
def test_collect_metered_timeouts_defer_items_without_tripping_the_lane(conn, provider):
    calls = []
    old = Budget(meter(conn))
    conn.execute("UPDATE daemon_run SET status='abandoned' WHERE run_id=?", (old.meter.run_id,))
    conn.commit()

    def send(*_):
        calls.append(1)
        return response()

    client = Client(Budget(meter(conn)), key='fixture-primary' if provider == 'deepseek' else '',
                    transport=send, fallback_key='fixture-qwen' if provider == 'qwen' else '',
                    fallback_transport=send, balance_transport=lambda _: wallet())
    keys = [reserve(client, old, provider, {'document': i}, error='transport_unknown') for i in range(6)]
    for i in range(len(keys)):
        with pytest.raises(ProtectedReservation, match='previous_attempt_unknown_or_failed'):
            client.call(WEB, 'JSON', {'document': i}, lambda x: x)
        assert client.stopped is None and not client.dispatched_providers
    assert calls == []
    assert all(old.lookup(key)['run_id'] == old.meter.run_id for key in keys)
    assert conn.execute('SELECT count(*) FROM guard_lane').fetchone()[0] == 0
    assert client.call(WEB, 'JSON', {'document': 6}, lambda x: x) == {'ok': True}
    assert client.dispatched_providers == {provider} and calls == [1]
    assert client.budget.meter.used == pytest.approx(.06)


def test_collect_stale_correction_keeps_canonical_charge_and_retries_only_correction(conn):
    data = {'document': 1}
    old = Budget(meter(conn))
    current = Budget(meter(conn))
    calls = []
    client = Client(current, key='', fallback_provider='sol', fallback_key='fixture-sol',
                    fallback_transport=lambda payload, _: calls.append(json.loads(payload)) or response())
    canonical = reserve(client, current, 'sol', data)
    current.settle(canonical, {'prompt_tokens': 100, 'completion_tokens': 20, 'total_tokens': 120},
                   error='shape_invalid bad_field')
    correction = reserve(client, old, 'sol', data, correction='shape_invalid', error='transport_unknown')
    with pytest.raises(ProtectedReservation):
        client.call(WEB, 'JSON', data, lambda x: x)
    assert current.meter.used == pytest.approx(.06) and calls == []
    conn.execute("UPDATE daemon_run SET status='abandoned' WHERE run_id=?", (old.meter.run_id,))
    conn.commit()
    client.deadline = 0
    with pytest.raises(DeepSeekError, match='^deadline$'):
        client.call(WEB, 'JSON', data, lambda x: x)
    assert current.lookup(correction)['run_id'] == old.meter.run_id
    client.deadline = None
    assert client.call(WEB, 'JSON', data, lambda x: x) == {'ok': True}
    assert client.call(WEB, 'JSON', data, lambda x: x) == {'ok': True}
    assert len(calls) == 1 and 'Previous output was rejected (shape_invalid)' in calls[0]['messages'][0]['content']
    assert current.lookup(canonical)['state'] == 'failed' and current.lookup(correction)['state'] == 'done'
    assert current.meter.used == pytest.approx(.12)
    assert conn.execute('SELECT COUNT(*) FROM budget_ledger').fetchone()[0] == 2


@pytest.mark.parametrize('outcome', ['success', 'backup_dead', 'definite_rejection'])
def test_collect_stale_correction_fallback_uses_the_exact_reservation_error(conn, outcome):
    data = {'document': 1}
    old = Budget(meter(conn))
    current = Budget(meter(conn))
    calls = []

    def primary(*_):
        calls.append('deepseek')
        return response()

    def backup(*_):
        calls.append('sol')
        return (401, b'') if outcome == 'backup_dead' else response()

    client = Client(current, key='fixture-primary', transport=primary, balance_transport=lambda _: wallet(),
                    fallback_provider='sol', fallback_key='fixture-sol', fallback_transport=backup)
    canonical = reserve(client, old, 'deepseek', data)
    old.settle(canonical, {'prompt_tokens': 100, 'completion_tokens': 20, 'total_tokens': 120},
               error='shape_invalid')
    reserve(client, old, 'deepseek', data, correction='shape_invalid',
            error='model_or_request_rejected' if outcome == 'definite_rejection' else 'transport_unknown')
    if outcome == 'success':
        assert client.call(WEB, 'JSON', data, lambda x: x) == {'ok': True}
        assert client.dispatched_providers == {'sol'}
    else:
        with pytest.raises(ProtectedReservation):
            client.call(WEB, 'JSON', data, lambda x: x)
        assert client.backup_dead == ('auth_failed' if outcome == 'backup_dead' else None)
    assert calls == ([] if outcome == 'definite_rejection' else ['sol'])
    assert client.primary_paused is None and client.stopped is None
    assert client.call(WEB, 'JSON', {'document': 2}, lambda x: x) == {'ok': True}
    assert calls[-1] == 'deepseek'


@pytest.mark.parametrize('has_prior_reservation', [False, True])
def test_collect_losing_reservation_race_defers_the_document(tmp_path, monkeypatch, has_prior_reservation):
    path = str(tmp_path / 'state.db')
    with db.connect(path) as first, db.connect(path) as second:
        db.migrate(first)
        contender = Budget(meter(first))
        replacement = Budget(meter(second))
        client = Client(contender, key='', fallback_provider='sol', fallback_key='fixture-sol',
                        fallback_transport=lambda *_: pytest.fail('replayed the replacement'))
        data = {'document': 1}
        if has_prior_reservation:
            old = Budget(meter(first))
            reserve(client, old, 'sol', data, error='transport_unknown')
            first.execute("UPDATE daemon_run SET status='abandoned' WHERE run_id=?", (old.meter.run_id,))
            first.commit()
        payload = client._payload('JSON', data, 2048, None, provider='sol')[1]
        key = client._request_key(WEB, payload)
        replace = contender.reserve

        def interleave(observed_key, task, model, tokens, **kwargs):
            assert replacement.reserve(observed_key, task, model, tokens, **kwargs)
            return replace(observed_key, task, model, tokens, **kwargs)

        monkeypatch.setattr(contender, 'reserve', interleave)
        with pytest.raises(ProtectedReservation):
            client.call(WEB, 'JSON', data, lambda x: x)
        assert contender.lookup(key)['run_id'] == replacement.meter.run_id
        assert contender.lookup(key)['state'] == 'unknown'
        assert client.stopped is None and not client.dispatched_providers


@pytest.mark.parametrize('late_reply', ['success', 'invalid_json', 'rate_limited'])
def test_collect_late_reply_cannot_change_replacement_reservation(tmp_path, late_reply):
    path = str(tmp_path / 'state.db')
    with db.connect(path) as first, db.connect(path) as second:
        db.migrate(first)
        old = Budget(meter(first))
        replacement = Budget(meter(second))
        data = {'document': 1}
        usage = {'prompt_tokens': 100, 'completion_tokens': 20, 'total_tokens': 120}

        def send(payload, _):
            key = client._request_key(WEB, payload)
            assert key == request_key
            second.execute("UPDATE daemon_run SET status='abandoned',finished_at=? WHERE run_id=?",
                           (db.utcnow(), old.meter.run_id))
            second.commit()
            assert replacement.reserve(key, WEB, sol.SOL_MODEL, 100, provider='sol', item=item,
                                       replace_owner=old.meter.run_id)
            return {
                'success': response({'old': True}),
                'invalid_json': envelope(' '),
                'rate_limited': (429, b''),
            }[late_reply]

        client = Client(old, key='', fallback_provider='sol', fallback_key='fixture-sol', fallback_transport=send)
        request_key = client._request_key(WEB, client._payload('JSON', data, 2048, None, provider='sol')[1])
        item = client._request_key(WEB, client._payload('JSON', data, 2048, None)[1])
        with pytest.raises(ProtectedReservation):
            client.call(WEB, 'JSON', data, lambda x: x)
        winning_row = replacement.lookup(request_key)
        assert (winning_row['run_id'], winning_row['state'], winning_row['error'], winning_row['units']) == (
            replacement.meter.run_id, 'unknown', None, 0,
        )
        assert second.execute("SELECT attempts FROM guard_item WHERE item_key=?", (item,)).fetchone()[0] == 2
        assert not second.execute('SELECT 1 FROM guard_lane').fetchone()
        assert replacement.settle(request_key, usage, result={'new': True}, item=item)
        assert second.execute("SELECT 1 FROM guard_item WHERE item_key=?", (item,)).fetchone() is None
        assert json.loads(replacement.lookup(request_key)['result_json']) == {'new': True}
        assert [tuple(r) for r in second.execute('SELECT run_id,units FROM cost_ledger')] == [
            (replacement.meter.run_id, .06),
        ]
        assert [tuple(r) for r in second.execute('SELECT cycle_id,units FROM budget_ledger')] == [
            (replacement.meter.run_id, .06),
        ]
        assert old.meter.used == 0 and replacement.meter.used == pytest.approx(.06)


def test_collect_reports_real_rate_limit_guard_across_web_deferral(conn):
    calls = []
    client = sol_client(conn, lambda *_: calls.append(1) or (429, b''))
    for i in range(5):
        with pytest.raises(DeepSeekError, match='^rate_limited$'):
            client.call(LINEAGE, 'JSON', {'document': i}, lambda x: x)
    assert client.stopped == 'rate_limited'
    cost = client.budget.meter
    assert client.collect_stop_reason(cost.run_id) == 'identical_failures:rate_limited'
    reserve(client, client.budget, 'sol', {'document': 'web'})
    with pytest.raises(ProtectedReservation):
        client.call(WEB, 'JSON', {'document': 'web'}, lambda x: x)
    assert calls == [1] * 5 and cost.used == 0
    assert client.stopped is None and client.collect_stop_reason(cost.run_id) == 'identical_failures:rate_limited'


def test_collect_respects_schema_and_balance_stops(conn):
    calls = []
    client = sol_client(conn, lambda *_: calls.append(1) or envelope(' '))
    for i in range(ds.SCHEMA_REJECT_LIMIT):
        client.use_task(LINEAGE)
        with pytest.raises(DeepSeekError, match='^json_blank$'):
            client.call(WEB, 'JSON', {'document': i}, lambda x: x)
    cost = client.budget.meter
    with pytest.raises(DeepSeekError, match='^schema_reject_limit$'):
        client.call(WEB, 'JSON', {'document': 'later'}, lambda x: x)
    assert len(calls) == 2 * ds.SCHEMA_REJECT_LIMIT
    assert cost.used == pytest.approx(.036) and client.collect_stop_reason(cost.run_id) == 'schema_reject_limit'

    no_backup = Client(Budget(meter(conn)), key='fixture-primary', balance_transport=lambda _: wallet(available=False),
                       transport=lambda *_: pytest.fail('dispatched with zero balance'))
    with pytest.raises(DeepSeekError, match='^balance_low$'):
        no_backup.call(WEB, 'JSON', {}, lambda x: x)
    assert no_backup.collect_stop_reason(no_backup.budget.meter.run_id) == 'balance_low'


def test_collect_cli_replay_still_requires_an_item_attempt(conn, monkeypatch):
    monkeypatch.setenv('KG_GUARD_MAX_ATTEMPTS', '1')
    data = {'document': 1}

    def lost(*_):
        raise DeepSeekError('transport_unknown')

    old = sol_client(conn, lost)
    with pytest.raises(DeepSeekError, match='^transport_unknown$'):
        old.call(WEB, 'JSON', data, lambda x: x)
    conn.execute("UPDATE daemon_run SET status='abandoned' WHERE run_id=?", (old.budget.meter.run_id,))
    conn.commit()
    later = sol_client(conn, lambda *_: pytest.fail('dispatched after the item exhausted its attempts'))
    with pytest.raises(DeepSeekError, match='^attempts_exhausted$'):
        later.call(WEB, 'JSON', data, lambda x: x)
    assert conn.execute("SELECT reason FROM review_queue").fetchone()[0] == 'guard_attempts_exhausted'
    assert later.stopped is None and later.budget.meter.used == 0


def test_cli_found_under_cron_path(monkeypatch, tmp_path):
    # cron runs with PATH=/usr/bin:/bin; the npm CLI lives in ~/.local/bin (2026-12-05 drains).
    bindir = tmp_path / '.local' / 'bin'
    bindir.mkdir(parents=True)
    exe = bindir / 'codex'
    exe.write_text('#!/bin/sh\n')
    exe.chmod(0o755)
    monkeypatch.setenv('HOME', str(tmp_path))
    monkeypatch.setenv('PATH', '/usr/bin:/bin')
    monkeypatch.setenv('KG_SOL_CLI', '/bin/false')
    assert installed_cli_path() == str(exe)
    assert sol.child_env()['PATH'] == '/usr/local/bin:/usr/bin:/bin'
