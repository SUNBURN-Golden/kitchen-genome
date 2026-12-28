"""Read a review prompt from stdin and request a single tool-free GLM completion via Z.ai."""

from contextlib import closing
import http.client
import json
import os
import re
import sys

MAX_PROMPT = 180_000
MAX_RESPONSE = 2_000_000
DEFAULT_MODEL = "glm-5"
SENSITIVE = re.compile(
    r"bearer\s+\S+|(?:api[_-]?key|password|secret|access[_-]?token)\s*[:=]|"
    r"-----BEGIN [A-Z ]*PRIVATE KEY|\b(?:ghp_|github_pat_|sk-)[\w-]{12,}|"
    r"\b\d{6}-?[1-4]\d{6}\b|\b01[016789][- ]?\d{3,4}[- ]?\d{4}\b|"
    r"(?<![\w.+-])[\w.+-]+@[\w.-]+\.[a-z]{2,}",
    re.IGNORECASE,
)


def main():
    """Only quota (75) and unavailability (76) permit fallback. Guards exit 78."""
    coding_key = os.environ.get("ZAI_CODING_PLAN_API_KEY", "").strip()
    api_key = os.environ.get("ZAI_API_KEY", "").strip()
    key = coding_key or api_key
    all_keys = [k for k in (coding_key, api_key) if k]
    model = os.environ.get("GLM_REVIEW_MODEL", "").strip() or DEFAULT_MODEL
    try:
        raw = sys.stdin.buffer.read(MAX_PROMPT + 1)
        if len(raw) > MAX_PROMPT:
            sys.exit(78)
        prompt = raw.decode("utf-8")
        if SENSITIVE.search(prompt) or any(k in prompt for k in all_keys):
            sys.exit(78)
        if not key:
            sys.exit(76)

        payload = {
            "model": model,
            "messages": [{"role": "user", "content": prompt}],
            "max_tokens": 8192,
            "stream": False,
        }
        headers = {"Authorization": "Bearer " + key, "Content-Type": "application/json"}
    except Exception:
        # Never forward a prompt if local validation could not complete.
        sys.exit(1)

    try:
        with closing(http.client.HTTPSConnection("api.z.ai", timeout=120)) as conn:
            conn.request(
                "POST",
                "/api/coding/paas/v4/chat/completions",
                body=json.dumps(payload).encode(),
                headers=headers,
            )
            response = conn.getresponse()
            if response.status in (402, 429):
                sys.exit(75)
            if response.status != 200:
                sys.exit(76)
            body = response.read(MAX_RESPONSE + 1)
            if len(body) > MAX_RESPONSE:
                sys.exit(1)
    except (OSError, http.client.HTTPException):
        sys.exit(76)
    except Exception:
        sys.exit(1)

    try:
        data = json.loads(body)

        choice, = data["choices"]
        message = choice["message"]
        content = message["content"]
        if (
            "error" in data
            or choice.get("finish_reason") != "stop"
            or message.get("tool_calls")
            or not isinstance(content, str)
            or not content.strip()
            or any(k in content for k in all_keys)
        ):
            sys.exit(1)
        print(content)
    except Exception:
        sys.exit(1)


if __name__ == "__main__":
    main()
