"""Ordered AI chain (준태님 2026-12-09 t181u): Qwen -> DeepSeek -> Codex, falling back only on provider failures."""
import json
from kg_ai import deepseek as ds
from kg_ai import sol as sol_cli
from kg_ai.budget import Budget
from test_deepseek_client import conn, meter, response  # noqa: F401
from tests_balance_fake import healthy_balance


def _ok():
    return response({'ok': True})


def chain_client(conn, monkeypatch, calls, qwen, deepseek, codex):
    def mk(name, outcome):
        def transport(payload, key, *a, **kw):
            calls.append(name)
            return outcome() if callable(outcome) else outcome
        return transport
    fake_ds = mk('deepseek', deepseek)
    monkeypatch.setattr(ds, 'http_transport', fake_ds)
    monkeypatch.setattr(ds, 'qwen_http_transport', mk('qwen', qwen))
    monkeypatch.setattr(sol_cli, 'sol_transport', mk('sol', codex))
    monkeypatch.setattr(ds, 'load_qwen_key', lambda: 'qwen-test-key')
    monkeypatch.setattr(sol_cli, 'available', lambda: sol_cli.LOGIN_MARKER)
    monkeypatch.delenv('KG_EXTRACT_AI', raising=False)
    monkeypatch.setenv('KG_AI_ORDER', 'qwen,deepseek,codex')
    return ds.Client(Budget(meter(conn)), key='ds-key', transport=fake_ds, balance_transport=healthy_balance)


def call(client, n=0):
    return client.call('t', 'Return {"ok": true}.', {'n': n}, lambda v: v)


def test_explicit_order_qwen_deepseek_codex(conn, monkeypatch):
    calls = []
    c = chain_client(conn, monkeypatch, calls, _ok, _ok, _ok)
    assert c.chain == ('qwen', 'deepseek', 'sol')
    assert call(c) == {'ok': True}
    assert calls and set(calls) == {'qwen'}  # same-provider schema retry only, no fallback


def test_falls_back_qwen_then_deepseek_then_codex(conn, monkeypatch):
    calls = []
    c = chain_client(conn, monkeypatch, calls, (429, b'{"error":{"code":"insufficient_quota"}}'),
                     (401, b''), _ok)
    assert call(c) == {'ok': True}
    assert calls == ['qwen', 'deepseek', 'sol']
    calls.clear()
    assert call(c, 1) == {'ok': True}
    assert calls == ['sol']  # quota/auth failures pause those providers for the run


def test_schema_rejection_does_not_fall_back(conn, monkeypatch):
    calls = []
    c = chain_client(conn, monkeypatch, calls, _ok, _ok, _ok)
    try:
        c.call('t', 'Return an object.', {'n': 0}, lambda v: (_ for _ in ()).throw(ds.DeepSeekError('field_invalid')))
    except ds.DeepSeekError:
        pass
    assert calls and set(calls) == {'qwen'}  # same-provider schema retry only, no fallback


def test_legacy_mode_keeps_deepseek_primary(conn, monkeypatch):
    calls = []
    c = chain_client(conn, monkeypatch, calls, _ok, _ok, _ok)
    monkeypatch.setenv('KG_EXTRACT_AI', 'deepseek')
    c2 = ds.Client(Budget(meter(conn)), key='ds-key', transport=ds.http_transport, balance_transport=healthy_balance)
    assert c2.chain == ()
    assert call(c2) == {'ok': True}
    assert calls == ['deepseek']


def test_extraction_uses_sol_cache_before_exhausted_qwen_reservation(conn, monkeypatch):
    calls = []
    client = chain_client(conn, monkeypatch, calls, _ok, _ok, _ok)
    task = 'web-extract-2'
    data = {'_article': {'article_key': 'snapshot'}, 'source_start': 12}
    item = client._request_key(task, b'snapshot:12')
    prior = Budget(meter(conn))
    for provider, correction in [('sol', 'field_invalid'), ('qwen', None)]:
        payload = client._payload('JSON', data, 2048, correction, provider=provider)[1]
        key = client._request_key(task, payload)
        assert prior.reserve(key, task, client._route(provider)[2], 100, provider=provider)
        if provider == 'sol':
            prior.settle(key, {'total_tokens': 2, 'prompt_tokens': 1, 'completion_tokens': 1},
                         result={'findings': []})
        else:
            prior.fail(key, 'quota_exhausted')
    conn.execute("""INSERT INTO guard_item(lane,item_key,attempts,reason)
                    VALUES ('model:web-extract-2',?,3,'attempts_exhausted')""", (item,))
    conn.commit()
    client.chain_paused['sol'] = 'rate_limited'
    assert client.call(task, 'JSON', data, lambda v: v) == {'findings': []}
    assert client.last_meta['provider'] == 'sol' and not calls
    assert conn.execute("SELECT cache_hit_reads FROM ai_request WHERE provider='sol'").fetchone()[0] == 1
    assert conn.execute('SELECT attempts FROM guard_item').fetchone()[0] == 3
    assert not conn.execute('SELECT 1 FROM review_queue').fetchone()


def test_unbilled_quota_leaves_last_extraction_attempt_for_sol(conn, monkeypatch):
    from test_deepseek_balance import wallet

    monkeypatch.setenv('KG_GUARD_MAX_ATTEMPTS', '1')
    calls = []
    client = chain_client(conn, monkeypatch, calls, (429, b'insufficient_quota'), _ok, _ok)
    client.balance.transport = lambda _: wallet(available=False)
    assert client.call('web-extract-2', 'JSON', {}, lambda v: v) == {'ok': True}
    assert calls == ['qwen', 'sol']
    assert conn.execute("SELECT error FROM ai_request WHERE provider='qwen'").fetchone()[0] == 'quota_exhausted'
    assert not conn.execute('SELECT 1 FROM guard_item').fetchone()
