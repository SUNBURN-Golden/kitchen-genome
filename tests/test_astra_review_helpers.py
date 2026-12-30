"""Manual development reviews use the isolated medium route, independent of collection."""
import io
import json
from pathlib import Path
import sys

import pytest

from kg_ai import astra
from scripts.devpipe import deepseek_review, glm_review, review_prompt
from test_sol_backup import turn_result


@pytest.fixture(params=[deepseek_review, glm_review], ids=['deepseek', 'glm'])
def helper(request, monkeypatch):
    def forbidden(*args, **kwargs):
        pytest.fail('unexpected legacy provider')

    monkeypatch.delenv('KG_DEV_REVIEW_PROVIDER', raising=False)
    monkeypatch.setenv('KG_ASTRA_MODEL', 'irrelevant')
    monkeypatch.setenv('KG_ASTRA_EFFORT', 'xhigh')
    for name in review_prompt.KEY_NAMES:
        monkeypatch.setenv(name, 'fixture-' + name)
    monkeypatch.setattr(request.param, 'legacy_review', forbidden)
    monkeypatch.setattr(astra, 'cli_path', lambda: '/fixture/codex')
    monkeypatch.setattr(sys, 'stdin', io.TextIOWrapper(io.BytesIO(b'Please review this diff.')))
    return request.param


def test_standalone_max(helper, monkeypatch, capsys):
    calls = []

    def runner(cmd, env, cwd, timeout):
        calls.append((cmd, env, Path(cwd), not list(Path(cwd).iterdir())))
        return turn_result(json.dumps({'review': 'PASS'})), ''

    monkeypatch.setattr(astra, 'run_cli', runner)
    helper.main()
    cmd, env, cwd, empty = calls[0]
    assert len(calls) == 1 and empty and not cwd.exists()
    assert set(env) == {'HOME', 'CODEX_HOME', 'LANG', 'PATH'}
    assert cmd[cmd.index('-m') + 1] == 'gpt-6.3-astra'
    assert 'model_reasoning_effort="medium"' in cmd and '--sandbox' in cmd and 'read-only' in cmd
    assert 'Please review this diff.' in cmd[-1]
    assert capsys.readouterr() == ('PASS\n', '')


@pytest.mark.parametrize('prompt', ['Bearer dummy', 'fixture-DEEPSEEK_API_KEY', 'fixture-ZAI_API_KEY',
                                    'fixture-ZAI_CODING_PLAN_API_KEY', pytest.param('한' * 60001, id='oversize')])
def test_standalone_input_guard(helper, monkeypatch, capsys, prompt):
    monkeypatch.setattr(sys, 'stdin', io.TextIOWrapper(io.BytesIO(prompt.encode())))
    monkeypatch.setattr(astra, 'astra_transport', lambda *_: pytest.fail('unsafe prompt reached transport'))
    with pytest.raises(SystemExit) as exit_info:
        helper.main()
    assert exit_info.value.code == 78
    assert capsys.readouterr() == ('', '')


@pytest.mark.parametrize('answer,code', [
    ((None, 'usage limit'), 75), ((None, 'not logged in'), 76),
    ((turn_result('not json'), ''), 1), ((turn_result('{"review":"  "}'), ''), 1),
    ((turn_result('{"review":"fixture-ZAI_API_KEY"}'), ''), 1),
    ((turn_result('{"review":"PASS","tool_calls":[{}]}'), ''), 1),
])
def test_standalone_refuses_invalid_review(helper, monkeypatch, capsys, answer, code):
    monkeypatch.setattr(astra, 'run_cli', lambda *args: answer)
    with pytest.raises(SystemExit) as exit_info:
        helper.main()
    assert exit_info.value.code == code and capsys.readouterr() == ('', '')
