import io
import json
import os
from pathlib import Path
import shutil
import subprocess
from unittest.mock import Mock

import pytest

from scripts.devpipe import deepseek_review as reviewer

ROOT = Path(__file__).resolve().parents[1]
STAGES = ("design_review", "build_review", "re_review")
FAKE = "dummy-test-credential"


def test_review_lanes():
    lanes = json.loads((ROOT / "config/dev_lanes.json").read_text())
    fallback = "deepseek:deepseek-flash:high"
    assert lanes["review_on_neon_exhausted"] == fallback
    for stage in STAGES:
        assert lanes[stage] == ["agy:gemini-4-neon-medium:medium", fallback]


@pytest.mark.parametrize("stage", STAGES)
@pytest.mark.parametrize("error,rc,secondary_rc,expected", [
    ("", 0, 0, None),
    ("quota exhausted", 1, 0, 75),
    ("429 rate limited", 1, 1, 75),
    ("429", 1, 0, 75),
    ("request 14290", 1, 0, None),
    ("request a429f", 1, 0, None),
    ("expected 512 bytes", 1, 0, None),
    (FAKE, 1, 0, None),
    ("HTTP 503", 1, 0, 76),
    ("status: 599", 1, 0, 76),
    ("connection reset", 1, 0, 76),
    ("timeout", 1, 0, 76),
    ("unknown option --print-timeout", 2, 0, None),
    ("invalid model", 1, 0, None),
    ("invalid credentials", 75, 0, None),
])
def test_stage(tmp_path, stage, error, rc, secondary_rc, expected):
    # Isolate the real dispatcher from all live providers and user configuration.
    scripts = tmp_path / "scripts/devpipe"
    scripts.mkdir(parents=True)
    (tmp_path / "config").mkdir()
    for path in ("config/dev_lanes.json", "scripts/devpipe/run_stage.sh"):
        shutil.copy(ROOT / path, tmp_path / path)
    for name, body in {
        "agy": 'echo "$ERROR" >&2; exit "$RC"',
        "codex": "touch unexpected; exit 1",
        "claude": "touch unexpected; exit 1",
    }.items():
        stub = tmp_path / name
        stub.write_text("#!/bin/sh\n" + body + "\n")
        stub.chmod(0o755)
    (scripts / "deepseek_review.py").write_text(
        "import os, sys, pathlib\n"
        "pathlib.Path('called').write_text(sys.stdin.read())\n"
        "sys.exit(int(os.environ['SECONDARY_RC']))\n"
    )
    env = dict(HOME=str(tmp_path), PATH=f"{tmp_path}:{os.environ['PATH']}",
               DEEPSEEK_API_KEY=FAKE, ERROR=error, RC=str(rc), SECONDARY_RC=str(secondary_rc))
    result = subprocess.run(["bash", scripts / "run_stage.sh", stage, "log", "review this"],
                            cwd=tmp_path, env=env, text=True, capture_output=True)
    log = (tmp_path / "log").read_text()
    assert FAKE not in log + result.stdout + result.stderr
    assert not (tmp_path / "unexpected").exists()
    assert result.returncode == (secondary_rc if expected else int(rc != 0))
    if expected:
        assert f"(rc={expected})" in log
        assert "deepseek:deepseek-flash:high" in log
        assert (tmp_path / "called").read_text() == "review this"
    else:
        assert not (tmp_path / "called").exists()


@pytest.fixture
def https(monkeypatch):
    factory = Mock()
    monkeypatch.setattr(reviewer.http.client, "HTTPSConnection", factory)
    monkeypatch.setenv("DEEPSEEK_API_KEY", FAKE)
    monkeypatch.setattr(reviewer.sys, "stdin", io.TextIOWrapper(io.BytesIO(b"review this")))
    response = factory.return_value.getresponse.return_value
    response.status = 200
    response.read.return_value = json.dumps({
        "choices": [{"finish_reason": "stop", "message": {"content": "PASS"}}]
    }).encode()
    return factory


def test_request(https, capsys):
    reviewer.main()
    https.assert_called_once_with("api.deepseek.com", timeout=120)
    request = https.return_value.request
    request.assert_called_once()
    assert request.call_args.args == ("POST", "/chat/completions")
    assert request.call_args.kwargs["headers"] == {
        "Authorization": "Bearer " + FAKE, "Content-Type": "application/json",
    }
    assert json.loads(request.call_args.kwargs["body"]) == {
        "model": "deepseek-flash", "messages": [{"role": "user", "content": "review this"}],
        "reasoning_effort": "high", "thinking": {"type": "enabled"},
        "max_tokens": 8192, "stream": False,
    }
    assert capsys.readouterr() == ("PASS\n", "")


def rejected(capsys):
    with pytest.raises(SystemExit) as exc:
        reviewer.main()
    assert exc.value.code
    assert FAKE not in str(exc.value)
    assert capsys.readouterr() == ("", "")
    return str(exc.value)


def test_oversized_response(https, capsys):
    read = https.return_value.getresponse.return_value.read
    read.return_value = read.return_value.ljust(2_000_001)
    assert "too large" in rejected(capsys)
    read.assert_called_once_with(2_000_001)


@pytest.mark.parametrize("status", [402, 503, 307])
def test_http_failure(https, capsys, status):
    response = https.return_value.getresponse.return_value
    response.status = status
    response.read.return_value = FAKE.encode()
    response.headers = {"Location": "https://example.invalid/"}
    assert str(status) in rejected(capsys)
    https.assert_called_once()
    https.return_value.request.assert_called_once()
    response.read.assert_not_called()


@pytest.mark.parametrize("prompt", ["한" * 60001, "Bearer dummy", "api_key = dummy",
                                    "user@example.invalid", "010-0000-0000"])
def test_prompt_blocked(https, monkeypatch, capsys, prompt):
    monkeypatch.setattr(reviewer.sys, "stdin", io.TextIOWrapper(io.BytesIO(prompt.encode())))
    assert prompt not in rejected(capsys)
    https.assert_not_called()


def test_missing_key(https, monkeypatch, capsys):
    monkeypatch.delenv("DEEPSEEK_API_KEY", raising=False)
    assert rejected(capsys) == "DEEPSEEK_API_KEY not set"
    https.assert_not_called()


@pytest.mark.parametrize("content,tools,reason", [
    (" ", [], "stop"), ("PASS", [{}], "stop"), ("PASS", [], "length"), (FAKE, [], "stop"),
])
def test_invalid_review(https, capsys, content, tools, reason):
    https.return_value.getresponse.return_value.read.return_value = json.dumps({
        "choices": [{"finish_reason": reason, "message": {"content": content, "tool_calls": tools}}]
    }).encode()
    rejected(capsys)


def test_transport_error(https, capsys):
    https.return_value.request.side_effect = OSError(FAKE)
    rejected(capsys)
    https.return_value.request.assert_called_once()
