"""Astra collection turns using the same isolated Codex runner as Sol."""
import os

from . import sol

ASTRA_MODEL = 'gpt-6.3-astra'
ASTRA_EFFORT = 'medium'
ASTRA_TIMEOUT_SEC = 240
LOGIN_MARKER = sol.LOGIN_MARKER
cli_path = sol.cli_path
run_cli = sol.isolated_cli


def available():
    return LOGIN_MARKER if cli_path() else ''


def effort():
    return os.environ.get('KG_ASTRA_EFFORT') or ASTRA_EFFORT


def astra_transport(payload, key=None, timeout=ASTRA_TIMEOUT_SEC, runner=None):
    return sol.collection_transport(payload, timeout, exe=cli_path(),
                                    default_model=os.environ.get('KG_ASTRA_MODEL') or ASTRA_MODEL,
                                    effort=effort(), runner=runner or run_cli)
