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
    monkeypatch.delenv('KG_AI_ORDER', raising=False)
    return ds.Client(Budget(meter(conn)), key='ds-key', transport=fake_ds, balance_transport=healthy_balance)


def call(client, n=0):
    return client.call('t', 'Return {"ok": true}.', {'n': n}, lambda v: v)


def test_default_order_is_qwen_deepseek_codex(conn, monkeypatch):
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
