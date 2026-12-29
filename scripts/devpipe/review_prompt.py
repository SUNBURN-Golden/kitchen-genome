"""Validate stdin for review providers. Running this file only checks the prompt."""

import os
import re
import sys

MAX_PROMPT = 180_000
SENSITIVE = re.compile(
    r"bearer\s+\S+|(?:api[_-]?key|password|secret|access[_-]?token)\s*[:=]|"
    r"-----BEGIN [A-Z ]*PRIVATE KEY|\b(?:ghp_|github_pat_|sk-)[\w-]{12,}|"
    r"\b\d{6}-?[1-4]\d{6}\b|\b01[016789][- ]?\d{3,4}[- ]?\d{4}\b|"
    r"(?<![\w.+-])[\w.+-]+@[\w.-]+\.[a-z]{2,}",
    re.IGNORECASE,
)


def read_prompt(*keys):
    """Return the validated prompt or exit 78 without disclosing its contents."""
    raw = sys.stdin.buffer.read(MAX_PROMPT + 1)
    if len(raw) > MAX_PROMPT:
        sys.exit(78)
    prompt = raw.decode("utf-8")
    if SENSITIVE.search(prompt) or any(key and key in prompt for key in keys):
        sys.exit(78)
    return prompt


if __name__ == "__main__":
    key_names = ("DEEPSEEK_API_KEY", "ZAI_CODING_PLAN_API_KEY", "ZAI_API_KEY")
    try:
        read_prompt(*(os.environ.get(name, "").strip() for name in key_names))
    except (OSError, UnicodeDecodeError):
        sys.exit(1)
