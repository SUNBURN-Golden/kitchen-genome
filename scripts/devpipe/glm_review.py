"""Review stdin with Astra medium. KG_DEV_REVIEW_PROVIDER=glm restores the legacy helper."""

from contextlib import closing
import http.client
import json
import os
import sys

if __package__:
    from .review_prompt import MAX_RESPONSE, read_prompt, run_review
else:
    from review_prompt import MAX_RESPONSE, read_prompt, run_review

DEFAULT_MODEL = "glm-5"


def main():
    return run_review("glm", legacy_review)


def legacy_review():
    """Only quota (75) and unavailability (76) permit fallback. Guards exit 78."""
    coding_key = os.environ.get("ZAI_CODING_PLAN_API_KEY", "").strip()
    api_key = os.environ.get("ZAI_API_KEY", "").strip()
    key = coding_key or api_key
    all_keys = [k for k in (coding_key, api_key) if k]
    model = os.environ.get("GLM_REVIEW_MODEL", "").strip() or DEFAULT_MODEL
    try:
        prompt = read_prompt(*all_keys)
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
