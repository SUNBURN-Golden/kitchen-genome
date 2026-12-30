import io
import json
import os
from pathlib import Path
import subprocess
from unittest.mock import Mock

import pytest

from scripts.devpipe import deepseek_review as reviewer

ROOT = Path(__file__).resolve().parents[1]
STAGES = ("design_review", "build_review", "re_review")
FAKE = "dummy-test-credential"
PROVIDER_KEYS = {
    "DEEPSEEK_API_KEY": FAKE,
    "ZAI_CODING_PLAN_API_KEY": "dummy-zai-coding-key",
    "ZAI_API_KEY": "dummy-zai-api-key",
}


def test_review_lanes():
    lanes = json.loads((ROOT / "config/dev_lanes.json").read_text())
    assert "review_fallback_on_deepseek_unavailable" not in lanes
    assert "review_glm_fallback" not in lanes
    for stage in STAGES:
        assert lanes[stage] == ["deepseek:deepseek-flash:high"]


def run_codex_stage(tmp_path, stage, prompt):
    # Exercise the explicit Codex runner independently of the default lanes.
    repo = tmp_path / "repo"
    (repo / "scripts/devpipe").mkdir(parents=True)
    (repo / "config").mkdir()
    lanes = json.loads((ROOT / "config/dev_lanes.json").read_text())
    lanes[stage] = ["codex:gpt-6.3-astra:medium"]
    (repo / "config/dev_lanes.json").write_text(json.dumps(lanes))
    (repo / "scripts/devpipe/run_stage.sh").write_text((ROOT / "scripts/devpipe/run_stage.sh").read_text())
    (repo / "scripts/devpipe/review_prompt.py").symlink_to(ROOT / "scripts/devpipe/review_prompt.py")
    codex = tmp_path / "codex"
    codex.write_text("""#!/usr/bin/env python3
import json, os, sys
with open("codex-call", "a") as call:
    json.dump([sys.argv[1:], list(os.environ), sys.stdin.read()], call)
""")
    codex.chmod(0o755)
    env = dict(HOME=str(tmp_path), PATH=f"{tmp_path}:{os.environ['PATH']}", **PROVIDER_KEYS)
    # Read the prompt inside bash to avoid the OS per-argument limit.
    command = 'IFS= read -r -d "" prompt; source "$0" "$1" log "$prompt"'
    return subprocess.run(
        ["bash", "-c", command, repo / "scripts/devpipe/run_stage.sh", stage],
        cwd=tmp_path, env=env, input=prompt, text=True, capture_output=True,
    )


@pytest.mark.parametrize("stage", STAGES)
@pytest.mark.parametrize("prompt", ["review this", pytest.param("한" * 60_000, id="180000-bytes")])
def test_codex_review(tmp_path, stage, prompt):
    result = run_codex_stage(tmp_path, stage, prompt)
    assert result.returncode == 0
    args, env_names, received = json.loads((tmp_path / "codex-call").read_text())
    assert args == ["exec", "--sandbox", "read-only", "-m", "gpt-6.3-astra",
                    "-c", 'model_reasoning_effort="medium"', "-"]
    assert PROVIDER_KEYS.keys().isdisjoint(env_names)
    assert received == prompt


@pytest.mark.parametrize("prompt", [
    "Bearer dummy", *PROVIDER_KEYS.values(), pytest.param("한" * 60_000 + "x", id="180001-bytes"),
])
def test_codex_review_blocked(tmp_path, prompt):
    result = run_codex_stage(tmp_path, "build_review", prompt)
    assert result.returncode == 78
    assert not (tmp_path / "codex-call").exists()
    log = (tmp_path / "log").read_text()
    assert "(rc=78)" in log
    assert prompt not in log + result.stdout + result.stderr


@pytest.mark.parametrize("stage", ["design", "build", "review_fix"])
def test_codex_non_review(tmp_path, stage):
    result = run_codex_stage(tmp_path, stage, "Bearer dummy")
    assert result.returncode == 0
    args, _, prompt = json.loads((tmp_path / "codex-call").read_text())
    assert "--dangerously-bypass-approvals-and-sandbox" in args
    assert "--sandbox" not in args
    assert prompt == "Bearer dummy\n"


@pytest.mark.parametrize("stage", STAGES)
@pytest.mark.parametrize("scenario,code,glm_rc,agy_rc", [
    ("success", 0, None, None),
    ("402", 75, 0, None),
    ("429", 75, 75, 0),
    ("missing", 76, 76, 0),
    ("timeout", 76, 76, 0),
    ("503", 76, 76, 0),
    ("sensitive", 78, None, None),
    ("oversize", 78, None, None),
    ("malformed", 1, None, None),
    ("429", 75, 75, 1),
    ("429", 75, 78, None),
])
def test_stage(tmp_path, stage, scenario, code, glm_rc, agy_rc):
    scripts = tmp_path / "scripts/devpipe"
    scripts.mkdir(parents=True)
    (tmp_path / "config").mkdir()
    # Exercise the fallback chain independently of the active Codex-only lanes.
    (tmp_path / "config/dev_lanes.json").write_text(json.dumps({
        stage: ["deepseek:deepseek-flash:high", "glm:glm-5:high", "agy:gemini-4-neon-medium:medium"],
    }))
    dispatcher = (ROOT / "scripts/devpipe/run_stage.sh").read_text()
    (scripts / "run_stage.sh").write_text(dispatcher.replace("/home/box/.qwen/token_plan_key", "token"))
    qwen = "dummy-qwen-fixture"
    (tmp_path / "token").write_text(qwen)
    agy = tmp_path / "agy"
    agy.write_text("""#!/bin/sh
echo agy >> calls
test -z "$DEEPSEEK_API_KEY" || exit 2
test -z "$ZAI_CODING_PLAN_API_KEY" || exit 2
test -z "$ZAI_API_KEY" || exit 2
echo "$FIXTURE" >&2
cat token
exit "$AGY_RC"
""")
    agy.chmod(0o755)
    # Exercise the real helper with an injected HTTP connection.
    (scripts / "review_prompt.py").symlink_to(ROOT / "scripts/devpipe/review_prompt.py")
    (scripts / "helper.py").symlink_to(ROOT / "scripts/devpipe/deepseek_review.py")
    (scripts / "deepseek_review.py").write_text("""
import os, sys, helper
from unittest.mock import Mock
with open("calls", "a") as calls:
    print("deepseek", file=calls)
print(os.environ["FIXTURE"], file=sys.stderr)
print(open("token").read())
scenario = os.environ["SCENARIO"]
conn = Mock()
helper.http.client.HTTPSConnection = Mock(return_value=conn)
if scenario == "timeout":
    conn.request.side_effect = TimeoutError()
response = conn.getresponse.return_value
response.status = int(scenario) if scenario.isdigit() else 200
response.read.return_value = (b"{" if scenario == "malformed" else
    b'{"choices":[{"finish_reason":"stop","message":{"content":"PASS"}}]}')
helper.main()
""")
    (scripts / "glm_review.py").write_text("""
import os, sys
with open("calls", "a") as calls:
    print("glm", file=calls)
print(os.environ.get("ZAI_CODING_PLAN_API_KEY", ""), file=sys.stderr)
rc = int(os.environ["GLM_RC"])
if rc == 0:
    print("GLM_PASS")
sys.exit(rc)
""")
    env = dict(HOME=str(tmp_path), PATH=f"{tmp_path}:{os.environ['PATH']}",
               FIXTURE=FAKE, SCENARIO=scenario,
               GLM_RC=str(glm_rc if glm_rc is not None else 0),
               AGY_RC=str(agy_rc if agy_rc is not None else 0),
               ZAI_CODING_PLAN_API_KEY="dummy-zai-coding-key",
               ZAI_API_KEY="dummy-zai-api-key")
    if scenario != "missing":
        env["DEEPSEEK_API_KEY"] = FAKE
    else:
        env["FIXTURE"] = ""
    prompt = "Bearer dummy" if scenario == "sensitive" else "review this"
    # Construct oversized input inside bash to avoid the OS per-argument limit.
    command = 'printf -v prompt "%180001s" x; source "$0" "$1" log "$prompt"'
    args = ["bash", scripts / "run_stage.sh", stage, "log", prompt]
    if scenario == "oversize":
        args = ["bash", "-c", command, scripts / "run_stage.sh", stage]
    result = subprocess.run(args, cwd=tmp_path, env=env, text=True, capture_output=True)
    log = (tmp_path / "log").read_text()
    output = log + result.stdout + result.stderr
    assert FAKE not in output and qwen not in output
    assert "dummy-zai-coding-key" not in output and "dummy-zai-api-key" not in output
    expected_calls = ["deepseek"]
    if glm_rc is not None:
        expected_calls.append("glm")
    if agy_rc is not None:
        expected_calls.append("agy")
    assert (tmp_path / "calls").read_text().splitlines() == expected_calls
    expected_ok = (code == 0) or (glm_rc == 0) or (agy_rc == 0)
    assert result.returncode == (0 if expected_ok else 1)
    if code:
        assert f"(rc={code})" in log
    else:
        assert "PASS" in log


@pytest.fixture
def https(monkeypatch):
    monkeypatch.delenv("KG_DEV_REVIEW_PROVIDER", raising=False)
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


def rejected(capsys, code=1):
    with pytest.raises(SystemExit) as exc:
        reviewer.main()
    assert exc.value.code == code
    assert FAKE not in str(exc.value)
    assert capsys.readouterr() == ("", "")


def test_oversized_response(https, capsys):
    read = https.return_value.getresponse.return_value.read
    read.return_value = read.return_value.ljust(2_000_001)
    rejected(capsys)
    read.assert_called_once_with(2_000_001)


@pytest.mark.parametrize("status", [402, 429, 401, 403, 404, 503, 307])
def test_http_failure(https, capsys, status):
    response = https.return_value.getresponse.return_value
    response.status = status
    response.read.return_value = FAKE.encode()
    response.headers = {"Location": "https://example.invalid/"}
    rejected(capsys, 75 if status in (402, 429) else 76)
    https.assert_called_once()
    https.return_value.request.assert_called_once()
    response.read.assert_not_called()


@pytest.mark.parametrize("prompt", [FAKE, "한" * 60001, "Bearer dummy", "api_key = dummy",
                                    "user@example.invalid", "010-0000-0000"])
def test_prompt_blocked(https, monkeypatch, capsys, prompt):
    monkeypatch.setattr(reviewer.sys, "stdin", io.TextIOWrapper(io.BytesIO(prompt.encode())))
    rejected(capsys, 78)
    https.assert_not_called()


def test_missing_key(https, monkeypatch, capsys):
    monkeypatch.delenv("DEEPSEEK_API_KEY", raising=False)
    rejected(capsys, 76)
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
    rejected(capsys, 76)
    https.return_value.request.assert_called_once()

def test_guard_precedes_missing_key(https, monkeypatch, capsys):
    monkeypatch.delenv("DEEPSEEK_API_KEY")
    monkeypatch.setattr(reviewer.sys, "stdin", io.TextIOWrapper(io.BytesIO(b"Bearer dummy")))
    rejected(capsys, 78)
    https.assert_not_called()
