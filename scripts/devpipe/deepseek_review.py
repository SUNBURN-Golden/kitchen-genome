"""Read a review prompt from stdin and request a single tool-free completion."""

from contextlib import closing
import http.client
import json
import os
import re
import sys

MAX_PROMPT = 180_000
MAX_RESPONSE = 2_000_000
SENSITIVE = re.compile(
    r"bearer\s+\S+|(?:api[_-]?key|password|secret|access[_-]?token)\s*[:=]|"
    r"-----BEGIN [A-Z ]*PRIVATE KEY|\b(?:ghp_|github_pat_|sk-)[\w-]{12,}|"
    r"\b\d{6}-?[1-4]\d{6}\b|\b01[016789][- ]?\d{3,4}[- ]?\d{4}\b|"
    r"(?<![\w.+-])[\w.+-]+@[\w.-]+\.[a-z]{2,}",
    re.IGNORECASE,
)


def main():
    key = os.environ.get("DEEPSEEK_API_KEY", "").strip()
    if not key:
        sys.exit("DEEPSEEK_API_KEY not set")
    try:
        raw = sys.stdin.buffer.read(MAX_PROMPT + 1)
        if len(raw) > MAX_PROMPT:
            sys.exit("Review prompt too large")
        prompt = raw.decode("utf-8")
        if SENSITIVE.search(prompt) or key in prompt:
            sys.exit("Sensitive review prompt blocked")

        payload = {
            "model": "deepseek-flash",
            "messages": [{"role": "user", "content": prompt}],
            "reasoning_effort": "high",
            "thinking": {"type": "enabled"},
            "max_tokens": 8192,
            "stream": False,
        }
        headers = {"Authorization": "Bearer " + key, "Content-Type": "application/json"}
        with closing(http.client.HTTPSConnection("api.deepseek.com", timeout=120)) as conn:
            conn.request("POST", "/chat/completions", body=json.dumps(payload).encode(), headers=headers)
            response = conn.getresponse()
            if response.status == 402:
                sys.exit("DeepSeek HTTP 402 payment required")
            if response.status != 200:
                sys.exit(f"DeepSeek HTTP {response.status}")
            body = response.read(MAX_RESPONSE + 1)
            if len(body) > MAX_RESPONSE:
                sys.exit("DeepSeek review response too large")
            data = json.loads(body)

        choice, = data["choices"]
        message = choice["message"]
        content = message["content"]
        if ("error" in data or choice.get("finish_reason") != "stop" or message.get("tool_calls")
                or not isinstance(content, str) or not content.strip() or key in content):
            sys.exit("Invalid DeepSeek review")
        print(content)
    except Exception:
        # Transport exceptions and malformed responses can contain credentials.
        sys.exit("DeepSeek review request or response failed")


if __name__ == "__main__":
    main()
