import io
import json
from unittest.mock import Mock

import pytest

from scripts.devpipe import glm_review as reviewer

FAKE_CODING = "dummy-zai-coding-credential"
FAKE_API = "dummy-zai-api-credential"


@pytest.fixture
def https(monkeypatch):
    monkeypatch.setenv("KG_DEV_REVIEW_PROVIDER", "glm")
    factory = Mock()
    monkeypatch.setattr(reviewer.http.client, "HTTPSConnection", factory)
    monkeypatch.setenv("ZAI_CODING_PLAN_API_KEY", FAKE_CODING)
    monkeypatch.setenv("ZAI_API_KEY", FAKE_API)
    monkeypatch.delenv("GLM_REVIEW_MODEL", raising=False)
    monkeypatch.setattr(reviewer.sys, "stdin", io.TextIOWrapper(io.BytesIO(b"review this")))
    response = factory.return_value.getresponse.return_value
    response.status = 200
    response.read.return_value = json.dumps({
        "choices": [{"finish_reason": "stop", "message": {"content": "PASS"}}]
    }).encode()
    return factory


def rejected(capsys, code=1):
    with pytest.raises(SystemExit) as exc:
        reviewer.main()
    assert exc.value.code == code
    assert FAKE_CODING not in str(exc.value)
    assert FAKE_API not in str(exc.value)
    assert capsys.readouterr() == ("", "")


def test_request_prefers_coding_plan_key(https, capsys):
    reviewer.main()
    https.assert_called_once_with("api.z.ai", timeout=120)
    request = https.return_value.request
    request.assert_called_once()
    assert request.call_args.args == ("POST", "/api/coding/paas/v4/chat/completions")
    assert request.call_args.kwargs["headers"] == {
        "Authorization": "Bearer " + FAKE_CODING, "Content-Type": "application/json",
    }
    assert json.loads(request.call_args.kwargs["body"]) == {
        "model": "glm-5", "messages": [{"role": "user", "content": "review this"}],
        "max_tokens": 8192, "stream": False,
    }
    assert capsys.readouterr() == ("PASS\n", "")


def test_request_falls_back_to_zai_api_key_and_custom_model(https, monkeypatch, capsys):
    monkeypatch.delenv("ZAI_CODING_PLAN_API_KEY", raising=False)
    monkeypatch.setenv("GLM_REVIEW_MODEL", "glm-4.7")
    reviewer.main()
    request = https.return_value.request
    assert request.call_args.kwargs["headers"]["Authorization"] == "Bearer " + FAKE_API
    assert json.loads(request.call_args.kwargs["body"])["model"] == "glm-4.7"
    assert capsys.readouterr() == ("PASS\n", "")


def test_oversized_response(https, capsys):
    read = https.return_value.getresponse.return_value.read
    read.return_value = read.return_value.ljust(2_000_001)
    rejected(capsys)
    read.assert_called_once_with(2_000_001)


@pytest.mark.parametrize("status", [402, 429, 401, 403, 404, 503, 307])
def test_http_failure(https, capsys, status):
    response = https.return_value.getresponse.return_value
    response.status = status
    response.read.return_value = FAKE_CODING.encode()
    rejected(capsys, 75 if status in (402, 429) else 76)
    response.read.assert_not_called()


@pytest.mark.parametrize("prompt", [FAKE_CODING, FAKE_API, "한" * 60001, "Bearer dummy",
                                    "api_key = dummy", "user@example.invalid", "010-0000-0000"])
def test_prompt_blocked(https, monkeypatch, capsys, prompt):
    monkeypatch.setattr(reviewer.sys, "stdin", io.TextIOWrapper(io.BytesIO(prompt.encode())))
    rejected(capsys, 78)
    https.assert_not_called()


def test_missing_keys(https, monkeypatch, capsys):
    monkeypatch.delenv("ZAI_CODING_PLAN_API_KEY", raising=False)
    monkeypatch.delenv("ZAI_API_KEY", raising=False)
    rejected(capsys, 76)
    https.assert_not_called()


@pytest.mark.parametrize("content,tools,reason", [
    (" ", [], "stop"), ("PASS", [{}], "stop"), ("PASS", [], "length"),
    (FAKE_CODING, [], "stop"), (FAKE_API, [], "stop"),
])
def test_invalid_review(https, capsys, content, tools, reason):
    https.return_value.getresponse.return_value.read.return_value = json.dumps({
        "choices": [{"finish_reason": reason, "message": {"content": content, "tool_calls": tools}}]
    }).encode()
    rejected(capsys)


def test_transport_error(https, capsys):
    https.return_value.request.side_effect = OSError(FAKE_CODING)
    rejected(capsys, 76)


def test_guard_precedes_missing_key(https, monkeypatch, capsys):
    monkeypatch.delenv("ZAI_CODING_PLAN_API_KEY", raising=False)
    monkeypatch.delenv("ZAI_API_KEY", raising=False)
    monkeypatch.setattr(reviewer.sys, "stdin", io.TextIOWrapper(io.BytesIO(b"Bearer dummy")))
    rejected(capsys, 78)
    https.assert_not_called()
