"""Review stdin with Astra medium. KG_DEV_REVIEW_PROVIDER=deepseek restores the legacy helper."""

from contextlib import closing
import http.client
import json
import os
import sys

if __package__:
    from .review_prompt import MAX_RESPONSE, read_prompt, run_review
else:
    from review_prompt import MAX_RESPONSE, read_prompt, run_review


def main():
    return run_review("deepseek", legacy_review)


def legacy_review():
    """Only quota (75) and unavailability (76) permit fallback. Guards exit 78."""
    key = os.environ.get("DEEPSEEK_API_KEY", "").strip()
    try:
        prompt = read_prompt(key)
        if not key:
            sys.exit(76)

        payload = {
            "model": "deepseek-flash",
            "messages": [{"role": "user", "content": prompt}],
            "reasoning_effort": "high",
            "thinking": {"type": "enabled"},
            "max_tokens": 8192,
            "stream": False,
        }
        headers = {"Authorization": "Bearer " + key, "Content-Type": "application/json"}
    except Exception:
        # Never forward a prompt if local validation could not complete.
        sys.exit(1)

    try:
        with closing(http.client.HTTPSConnection("api.deepseek.com", timeout=120)) as conn:
            conn.request("POST", "/chat/completions", body=json.dumps(payload).encode(), headers=headers)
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
        if ("error" in data or choice.get("finish_reason") != "stop" or message.get("tool_calls")
                or not isinstance(content, str) or not content.strip() or key in content):
            sys.exit(1)
        print(content)
    except Exception:
        sys.exit(1)


if __name__ == "__main__":
    main()
