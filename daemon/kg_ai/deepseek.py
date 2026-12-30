"""OpenAI-compatible JSON client. Thinking is sent disabled.

The current DeepSeek API enables thinking when `thinking` is omitted. JSON mode
then replaces an unrecognized completion with spaces while finish_reason stays
`stop` and usage is still billed. That blank body is not task JSON. One bounded
retry is allowed for blank content and for schema rejection. A second failure
skips the task; three rejected tasks pause this run. Redirects, proxies, and raw
bodies are not kept. Extraction retains independently validated findings when
other findings fail evidence checks.
"""
import hashlib
import json
import os
import re
import threading
import time
from dataclasses import dataclass
from functools import partial
from typing import Callable
from .balance import BalanceGate, http_balance
from .article import messages as article_messages
import urllib.error
import urllib.request
from kg_daemon.runner import NonRetryable
from kg_collect.guard import Guard
from . import astra as astra_cli
from . import grok as grok_cli
from . import review_retry
from . import sol as sol_cli

URL = 'https://api.deepseek.com/chat/completions'
QWEN_URL = 'https://token-plan.maas.qwencloudapi.com/compatible-mode/v1/chat/completions'
QWEN_MODEL = 'qwen4-max-preview'
QWEN_KEY_PATH = '/home/box/.qwen/token_plan_key'
MAX_BODY = 256 * 1024
# Non-streaming read timeouts. qwen4-max-preview needs ~41 s for a ~3k-token gap-plan
# answer, so the old shared 30 s timeout turned every gap-plan backup call into
# transport_unknown (2026-11-12, 2026-11-13).
DEEPSEEK_TIMEOUT_SEC = 30
QWEN_TIMEOUT_SEC = 180
VERSION = 'json-2'
FALLBACK_CODES = (
    'provider_failed', 'rate_limited', 'auth_failed', 'model_unavailable',
    'balance_low', 'balance_unavailable', 'transport_unknown', 'quota_exhausted',
)
PROVIDER_BLOCKS = frozenset((*FALLBACK_CODES, 'missing_key', 'codex_unavailable', 'invalid_response_or_usage'))
# Legacy DeepSeek backup slots. Grok is permanently disabled in production.
BACKUPS = ('qwen', 'grok', 'sol', 'astra')
# A backup answering with one of these is dead for the rest of the run (plan exhausted / bad
# credentials): stop routing to it and return to the primary instead of pausing all AI.
BACKUP_DEAD_CODES = ('quota_exhausted', 'auth_failed')
# Primary pauses that are snapshots; the primary is probed again after PRIMARY_REPROBE_SEC.
PRIMARY_TRANSIENT = ('balance_unavailable', 'transport_unknown', 'provider_failed', 'rate_limited')
PRIMARY_REPROBE_SEC = 60
# Definite unbilled refusals and local CLI failures proven to precede launch.
# A reservation left 'unknown' with one of these errors is safe to retry in a later
# run; anything else (timeouts, lost responses) stays replay-forbidden.
UNBILLED_REJECTIONS = ('rate_limited', 'quota_exhausted', 'auth_failed', 'model_unavailable', 'codex_unavailable')
# Subscription CLI backups: a call consumes plan quota, never per-token money. An 'unknown'
# reservation they left behind in a run that has since ended (killed by the daily timeout,
# crashed) is safe to retry; the cross-run guard_item attempt cap still bounds replays.
# Without this, the 2026-11-28 timeout kills left two ai-review batches 'unknown' and every
# later review run stopped at them with previous_attempt_unknown_or_failed.
UNMETERED_PROVIDERS = ('sol', 'grok', 'astra')
COLLECT_EXTRACTION_TASKS = ('web-extract-2', 'career-span-1')
# These callers must keep unresolved work pending even when a legacy backup
# refuses and the primary's exact request is already reserved.
CHECKPOINT_TASKS = (*COLLECT_EXTRACTION_TASKS, 'ig-plan-1', 'ig-extract-1', review_retry.TASK)
PREVIOUS_ATTEMPT = 'previous_attempt_unknown_or_failed'
# Chat-template overhead. Added to the UTF-8 payload length and max_tokens.
# Token count is at most one per payload byte, so this remains an upper bound.
FRAME_TOKENS = 4096
MAX_TASK_ATTEMPTS = 2
MAX_INPUT_BYTES = 64_000
MAX_OUTPUT_TOKENS = 4096
SCHEMA_REJECT_LIMIT = 3
MAX_JSON_WRAPPER = 400
SCHEMA_CODES = (
    'shape_invalid', 'too_many_findings', 'label_invalid', 'quote_missing', 'quote_too_long',
    'quote_not_exact', 'offset_ambiguous', 'offset_invalid', 'name_absent', 'name_invalid',
    'date_not_iso', 'date_not_verbatim', 'mentorship_unsupported', 'field_invalid',
)
RETRYABLE = ('json_blank', 'invalid_task_json') + SCHEMA_CODES
# These leave the client enabled: one document is skipped, other requests may continue.
NONSTOP = {'cached_result_purged', 'task_previously_rejected', 'missing_key', 'input_limit', 'concurrent_attempt',
           'attempts_exhausted', 'deadline', review_retry.BACKOFF, review_retry.EXHAUSTED}
# Definite primary rejections: the provider refused the request or answered invalidly.
# A stored one of these never routes to the backup on a later attempt.
NON_FALLBACK_CODES = ('missing_key',
                      'model_or_request_rejected', 'response_limit', 'invalid_response_or_usage',
                      'truncated_json', 'incomplete_output', 'schema_reject_limit') + RETRYABLE


class DeepSeekError(NonRetryable):
    pass


class DispatchDeferred(DeepSeekError):
    """Admission closed before the transport was called."""


class CliTimeout(DeepSeekError):
    """The CLI timer expired after launch. The request outcome is unknown."""


class ProviderStops:
    """Run-scoped stops for workers with separate SQLite connections and clients."""

    def __init__(self):
        self._lock = threading.Lock()
        self._paused = {}
        self._stop = None

    def record(self, reason, provider=None):
        reason = reason.removeprefix('identical_failures:')
        if reason in PROVIDER_BLOCKS:
            with self._lock:
                if provider is None:  # No configured route could finish the call.
                    self._stop = self._stop or reason
                else:
                    self._paused.setdefault(provider, reason)

    def reason(self, provider=None):
        with self._lock:
            return self._stop or self._paused.get(provider)


@dataclass(frozen=True)
class Turn:
    run: Callable[[], tuple[int, bytes]]
    balance: bool = False


class ProtectedReservation(DeepSeekError):
    """The provider's exact request key is reserved and this item must wait."""

    def __init__(self, error, *, allow_fallback=True):
        self.fallback_worthy = allow_fallback and failure_code(error) not in NON_FALLBACK_CODES
        super().__init__(PREVIOUS_ATTEMPT)


class TaskReject(DeepSeekError):
    """Schema or evidence rejection. `code` is safe to log; `detail` is sanitized."""

    def __init__(self, code, detail=''):
        self.code = code
        self.detail = _safe_detail(detail)
        super().__init__(code)


def _safe_detail(text):
    return ''.join(ch for ch in (text or '') if ch in 'abcdefghijklmnopqrstuvwxyz0123456789_=,:- ')[:400]


def failure_code(value):
    return (value or '').split(' ', 1)[0]


def stored_error(exc):
    code = getattr(exc, 'code', str(exc))
    detail = getattr(exc, 'detail', '')
    return code if not detail else code + ' ' + detail


class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


def load_qwen_key():
    try:
        return open(QWEN_KEY_PATH).read().strip()
    except OSError:
        return ''


def http_transport(payload, key, url=URL, timeout=DEEPSEEK_TIMEOUT_SEC):
    req = urllib.request.Request(url, data=payload, headers={'Authorization': 'Bearer ' + key, 'Content-Type': 'application/json'})
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}), NoRedirect())
    try:
        with opener.open(req, timeout=timeout) as response:
            return response.status, response.read(MAX_BODY + 1)
    except urllib.error.HTTPError as exc:
        # Only a short error body is kept, for classification (never stored or logged).
        try:
            body = exc.read(4096)
        except Exception:
            body = b''
        return exc.code, body
    except Exception:
        raise DeepSeekError('transport_unknown') from None


def qwen_http_transport(payload, key):
    return http_transport(payload, key, url=QWEN_URL, timeout=QWEN_TIMEOUT_SEC)


def response_error(status, raw):
    if status == 429 and b'insufficient_quota' in (raw or b''):
        return 'quota_exhausted'
    return {400: 'model_or_request_rejected', 401: 'auth_failed', 404: 'model_unavailable',
            429: 'rate_limited'}.get(status, 'provider_failed')


def _dispatch(transport, payload, api_key, deadline, clock, stops, provider):
    # A sibling can receive a refusal while this worker waits for SQLite.
    if stops and (reason := stops.reason(provider)):
        raise DispatchDeferred(reason)
    remaining = deadline - clock() if deadline is not None else None
    if remaining is not None:
        if remaining <= 0:
            raise DispatchDeferred('deadline')
        if transport is http_transport:
            return transport(payload, api_key, timeout=min(DEEPSEEK_TIMEOUT_SEC, remaining))
        if transport is qwen_http_transport:
            return http_transport(payload, api_key, url=QWEN_URL, timeout=min(QWEN_TIMEOUT_SEC, remaining))
        if transport is astra_cli.astra_transport or transport is sol_cli.sol_transport:
            limit = astra_cli.ASTRA_TIMEOUT_SEC if transport is astra_cli.astra_transport else sol_cli.SOL_TIMEOUT_SEC
            try:
                return transport(payload, api_key, timeout=min(limit, remaining))
            except CliTimeout:
                if remaining <= limit and clock() >= deadline:
                    raise DeepSeekError('deadline') from None
                raise
    return transport(payload, api_key)


def reservation_tokens(payload, max_tokens):
    """Upper bound on billed tokens: payload bytes + framing + maximum output."""
    return len(payload) + FRAME_TOKENS + max_tokens


def _correction_suffix(code):
    return ' Previous output was rejected (' + code + '). Return one JSON object and nothing else.'


def parse_json_content(content, list_key=None):
    """Task JSON lives in message.content. reasoning_content is never the result.

    Some models answer a {"<list_key>": [...]} task with the bare list. When the caller
    names its envelope key, a top-level JSON array is wrapped as {list_key: array} and
    still goes through the task validator. Without list_key, non-objects are rejected."""
    if not isinstance(content, str) or not content.strip():
        raise DeepSeekError('json_blank')
    text = content.strip()

    def reject(pos, msg):
        # Code points describe the boundaries without retaining response text.
        stripped = content.strip()
        return TaskReject('invalid_task_json',
                          f'len={len(content)} pos={pos} msg={msg.lower()} '
                          f'starts=u{ord(stripped[0]):04x} ends=u{ord(stripped[-1]):04x}')

    try:
        try:
            value = json.loads(text)
        except json.JSONDecodeError:
            fenced = (re.search(r'```json\b\s*(.*?)\s*```', text, re.DOTALL | re.IGNORECASE)
                      or re.search(r'```\s*(.*?)\s*```', text, re.DOTALL))
            if fenced:
                text = fenced.group(1).strip()
                if not text:
                    raise DeepSeekError('json_blank')
                value = json.loads(text)
            else:
                start = text.find('{')
                prefix = text[:start] if start >= 0 else text
                # Never extract a nested object from an array, malformed object,
                # or JSON string. Only short prose may surround the first object.
                if start < 0 or len(prefix) > MAX_JSON_WRAPPER or any(ch in prefix for ch in '{}[]"'):
                    raise
                value, end = json.JSONDecoder().raw_decode(text, start)
                suffix = text[end:]
                if len(suffix) > MAX_JSON_WRAPPER or any(ch in suffix for ch in '{}[]'):
                    raise json.JSONDecodeError('Extra data', text, end)
        if isinstance(value, str):
            value = json.loads(value)
    except json.JSONDecodeError as exc:
        raise reject(exc.pos, exc.msg) from None
    if list_key and isinstance(value, list):
        value = {list_key: value}
    if not isinstance(value, dict):
        raise reject(0, 'expected_object')
    return value


PROVIDERS_CONFIG = os.path.join(os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))),
                                'config', 'ai_providers.json')


def configured_backup():
    """KG_AI_BACKUP env, else config/ai_providers.json "backup", else qwen."""
    env = os.environ.get('KG_AI_BACKUP')
    if env:
        return env
    try:
        with open(PROVIDERS_CONFIG) as f:
            return json.load(f).get('backup') or 'qwen'
    except (OSError, ValueError, AttributeError):
        return 'qwen'


# Collection defaults to DeepSeek alone. Other providers require an explicit order
# or legacy mode. The existing 'codex' alias still pins Sol.
DEFAULT_AI_ORDER = 'deepseek'
ORDER_ALIASES = {'astra': 'astra', 'qwen': 'qwen', 'deepseek': 'deepseek', 'codex': 'sol', 'sol': 'sol'}


def configured_chain():
    mode = (os.environ.get('KG_EXTRACT_AI') or 'auto').strip().lower()
    if mode == 'deepseek':
        return ()
    if mode == 'astra':
        return ('astra',)
    if mode == 'codex':
        return ('sol',)
    if mode == 'none':
        return ('none',)
    raw = os.environ.get('KG_AI_ORDER') or DEFAULT_AI_ORDER
    order = []
    for name in raw.split(','):
        provider = ORDER_ALIASES.get(name.strip().lower())
        if provider and provider not in order:
            order.append(provider)
    return tuple(order) or (DEFAULT_AI_ORDER,)


class Client:
    def __init__(self, budget, *, key=None, model=None, transport=http_transport, balance_transport=None, clock=time.monotonic,
                 fallback_key=None, fallback_model=None, fallback_transport=None, deadline=None, fallback_provider=None):
        self.deadline = deadline
        # Custom transports (tests) stay primary-only unless a fallback is injected.
        auto = fallback_transport is None and transport is http_transport
        self.chain = configured_chain() if auto and fallback_provider is None else ()
        if key is None:
            key = os.environ.get('DEEPSEEK_API_KEY', '') if not self.chain or 'deepseek' in self.chain else ''
        self.key = key
        self.model = model or os.environ.get('DEEPSEEK_MODEL', 'deepseek-flash')
        self.budget, self.transport, self.stopped = budget, transport, None
        self._schema_rejections = 0
        self.primary_paused = None
        self.backup_dead = None
        self._reprobe_at = 0
        self._previous_fallback_worthy = False
        self.last_meta = {}
        self.dispatched_providers = set()
        self.provider_stops = None
        self.before_dispatch = None
        self.deadline_clock = None
        self.balance = BalanceGate(balance_transport if balance_transport is not None else (http_balance if transport is http_transport else None), clock)
        self._task = None
        self._fatal_stops = {}
        self._extract_schema_rejections = {}
        # Injected backups (tests) keep Qwen semantics unless the provider is named.
        backup = fallback_provider or ('qwen' if fallback_transport is not None else configured_backup())
        self.fallback_provider = backup if backup in BACKUPS else 'qwen'
        if self.fallback_provider == 'grok':
            # Historical reservations can still be tested with injected fakes.
            self.fallback_model = fallback_model or grok_cli.GROK_MODEL
            self.fallback_key = fallback_key or ''
            self.fallback_transport = None if fallback_transport is grok_cli.grok_transport else fallback_transport
        elif self.fallback_provider == 'astra':
            self.fallback_model = fallback_model or os.environ.get('KG_ASTRA_MODEL') or astra_cli.ASTRA_MODEL
            use_astra = auto and (not self.chain or 'astra' in self.chain)
            self.fallback_key = astra_cli.available() if fallback_key is None and use_astra else (fallback_key or '')
            self.fallback_transport = (astra_cli.astra_transport if auto and self.fallback_key
                                       else fallback_transport if self.fallback_key else None)
        elif self.fallback_provider == 'sol':
            self.fallback_model = fallback_model or os.environ.get('KG_SOL_MODEL') or sol_cli.SOL_MODEL
            use_sol = auto and (not self.chain or 'sol' in self.chain)
            self.fallback_key = sol_cli.available() if fallback_key is None and use_sol else (fallback_key or '')
            self.fallback_transport = (sol_cli.sol_transport if auto and self.fallback_key
                                       else fallback_transport if self.fallback_key else None)
        else:
            self.fallback_model = fallback_model or os.environ.get('KG_QWEN_MODEL') or QWEN_MODEL
            use_qwen = auto and (not self.chain or 'qwen' in self.chain)
            self.fallback_key = load_qwen_key() if fallback_key is None and use_qwen else (fallback_key or '')
            self.fallback_transport = (qwen_http_transport if auto and self.fallback_key else fallback_transport if self.fallback_key else None)

        self.routes = {'deepseek': (self.key, self.transport, self.model),
                       self.fallback_provider: (self.fallback_key, self.fallback_transport, self.fallback_model)}
        if auto:
            if 'astra' in self.chain and 'astra' not in self.routes:
                ak = astra_cli.available()
                self.routes['astra'] = (ak, astra_cli.astra_transport if ak else None,
                                        os.environ.get('KG_ASTRA_MODEL') or astra_cli.ASTRA_MODEL)
            if 'qwen' in self.chain and 'qwen' not in self.routes:
                qk = load_qwen_key()
                self.routes['qwen'] = (qk, qwen_http_transport if qk else None,
                                       os.environ.get('KG_QWEN_MODEL') or QWEN_MODEL)
            if 'sol' in self.chain and 'sol' not in self.routes:
                sk = sol_cli.available()
                self.routes['sol'] = (sk, sol_cli.sol_transport if sk else None,
                                      os.environ.get('KG_SOL_MODEL') or sol_cli.SOL_MODEL)
        self.chain_paused = {}   # provider -> fallback-worthy code that paused it for this run
        self.chain_reprobe = {}  # provider -> monotonic time to probe a transiently paused provider again
        self.chain_stop = None

    def _route(self, provider):
        """(key, transport, model) for a provider name."""
        # Read the live attributes: callers and tests may swap key/transport after construction.
        if provider == 'deepseek':
            return self.key, self.transport, self.model
        if provider == self.fallback_provider:
            return self.fallback_key, self.fallback_transport, self.fallback_model
        route = self.routes.get(provider)
        if route is not None:
            return route
        return '', None, None

    def _route_ready(self, provider):
        key, transport, _model = self._route(provider)
        return bool(key and transport)

    def payload_size(self, instruction, data, max_tokens):
        """Allow enough input space for any route the order can select."""
        providers = self.chain or ('deepseek', self.fallback_provider)
        return max(len(self._payload(instruction, data, max_tokens, None, provider=p)[1])
                   for p in providers)

    def _chain_turns(self, task, instruction, data, validate, *, max_tokens, list_key, parallel):
        """Try each provider in self.chain; move on only on auth/quota/balance/rate-limit/transport failures."""
        if type(max_tokens) is not int or not 0 < max_tokens <= MAX_OUTPUT_TOKENS:
            raise DeepSeekError('input_limit')
        self.use_task(task)
        if parallel and self.stopped:
            raise DeepSeekError(self.stopped)
        providers = [p for p in self.chain if self._route_ready(p)]
        if not providers:
            self.chain_stop = self.stopped = self.unavailable_reason
            raise DeepSeekError(self.unavailable_reason)
        # Extraction attempts are shared across providers. A spent item must still
        # be able to use an already validated result, even from a paused route.
        check_chain_cache = task in COLLECT_EXTRACTION_TASKS
        if check_chain_cache:
            for provider in providers:
                cached = self._cached_task(task, instruction, data, max_tokens, provider)
                if cached is not None:
                    return cached
        if self.chain_stop:
            raise DeepSeekError(self.chain_stop)
        last = None
        attempted = False
        for index, provider in enumerate(providers):
            paused = self.chain_paused.get(provider)
            if paused:
                if provider in self.chain_reprobe and self.balance.clock() >= self.chain_reprobe[provider]:
                    self.chain_paused.pop(provider, None)
                    self.chain_reprobe.pop(provider)
                else:
                    continue
            attempted = True
            try:
                return (yield from self._call(task, instruction, data, validate, max_tokens=max_tokens,
                                              provider=provider, list_key=list_key, parallel=parallel,
                                              cache_checked=check_chain_cache))
            except ProtectedReservation as exc:
                # Another run holds this provider's reservation for the item; let a later provider answer.
                if not exc.fallback_worthy or index + 1 >= len(providers):
                    raise
                last = PREVIOUS_ATTEMPT
                continue
            except DeepSeekError as exc:
                code = failure_code(stored_error(exc)).removeprefix('identical_failures:')
                if code not in FALLBACK_CODES and code != PREVIOUS_ATTEMPT:
                    if code in PROVIDER_BLOCKS:
                        self.chain_stop = self.stopped = code
                    raise
            last = code
            if code != PREVIOUS_ATTEMPT:  # item-specific: skip this item's provider only, do not pause it
                self.chain_paused[provider] = code
            if code in PRIMARY_TRANSIENT and not (provider == 'astra' and code == 'rate_limited'):
                self.chain_reprobe[provider] = self.balance.clock() + PRIMARY_REPROBE_SEC
            # A provider failure must not latch the whole client before the next provider is tried.
            if self.stopped and failure_code(self.stopped).removeprefix('identical_failures:') in FALLBACK_CODES + (PREVIOUS_ATTEMPT,):
                self.stopped = None
        if not attempted and providers:
            # Every provider is paused; report the last provider's pause reason.
            last = self.chain_paused.get(providers[-1])
        if last in FALLBACK_CODES:
            # There is no next provider. Keep the reason visible across the
            # planning, web and lineage tasks, even when a legacy backup exists.
            self.chain_stop = self.stopped = last
        raise DeepSeekError(last or 'provider_failed')

    @property
    def status(self):
        paused = self.stopped and (bool(self.chain) or not (self.fallback_available and self._fallback_stop))
        return 'disabled' if not self.configured else ('paused' if paused else 'enabled')

    @property
    def configured(self):
        if self.chain:
            return any(self._route_ready(p) for p in self.chain)
        return bool(self.key or self.fallback_available)

    @property
    def unavailable_reason(self):
        return 'codex_unavailable' if self.chain in (('astra',), ('sol',)) else 'missing_key'

    @property
    def fallback_available(self):
        return bool(self.fallback_key and self.fallback_transport) and not self.backup_dead

    @property
    def _fallback_stop(self):
        return self.stopped in FALLBACK_CODES or (
            self.stopped == PREVIOUS_ATTEMPT and self._previous_fallback_worthy)

    def collect_stop_reason(self, run_id):
        if self.chain_stop:
            return self.chain_stop
        # The lane guard can latch on the last dispatch, before another call reads it.
        tasks = dict.fromkeys((self._task, *COLLECT_EXTRACTION_TASKS))
        for task in tasks:
            if task is None:
                continue
            if run_id:
                row = self.budget.conn.execute("""SELECT reason FROM guard_lane
                    WHERE scope=? AND substr(lane, instr(lane, ':')+1)=?
                    AND reason IS NOT NULL ORDER BY lane LIMIT 1""", (run_id, task)).fetchone()
                if row:
                    return row['reason']
            reason = self.stopped if task == self._task else self._fatal_stops.get(task)
            if reason and reason != PREVIOUS_ATTEMPT:
                return reason
        return None

    def check_balance(self):
        """Return a run-blocking balance reason, allowing a configured backup."""
        if self.chain:
            # Ordered routes probe only at an actual DeepSeek dispatch, after
            # cache lookup and any earlier provider in the order.
            return None
        if (self.primary_paused or not self.key) and self.fallback_available:
            return None
        reason = self.balance.check(self.key)
        if reason in FALLBACK_CODES and self.fallback_available:
            self.primary_paused = self.primary_paused or reason
            return None
        if reason:
            self.stopped = self.stopped or reason
        return reason

    def _messages(self, instruction, data, correction):
        return article_messages(instruction, data, _correction_suffix(correction) if correction else '')

    def _payload(self, instruction, data, max_tokens, correction, *, provider='deepseek'):
        messages = self._messages(instruction, data, correction)
        model = self._route(provider)[2]
        # thinking disabled: omission enables thinking, which bills non-JSON completions.
        body = {'model': model, 'messages': messages, 'response_format': {'type': 'json_object'},
                'temperature': 0, 'stream': False, 'max_tokens': max_tokens}
        if provider == 'deepseek':
            body['thinking'] = {'type': 'disabled'}
        elif provider == 'astra':
            body['reasoning_effort'] = astra_cli.effort()
        elif provider in ('grok', 'sol'):
            pass  # the CLI route takes no sampling flags; the JSON-only contract is in the prompt.
        else:
            # qwen4-max-preview is a hybrid model; thinking is on by default and
            # consumes max_tokens, which showed up as truncated_json on even a 1-finding review.
            body['enable_thinking'] = False
        return messages, json.dumps(body, ensure_ascii=False).encode()

    def _request_key(self, task, payload):
        return hashlib.sha256(task.encode() + VERSION.encode() + payload).hexdigest()

    def _meta(self, task, payload, user_content, *, provider='deepseek'):
        model = self._route(provider)[2]
        self.last_meta = {'request_id': self._request_key(task, payload), 'model': model, 'prompt_version': task,
                          'schema_version': VERSION, 'source_hash': hashlib.sha256(user_content.encode()).hexdigest(),
                          'provider': provider}

    def _cached_result(self, task, instruction, data, max_tokens, correction, *, provider='deepseek'):
        messages, payload = self._payload(instruction, data, max_tokens, correction, provider=provider)
        row = self.budget.lookup(self._request_key(task, payload))
        if row and row['state'] == 'done' and row['result_json'] is not None:
            self._meta(task, payload, json.dumps(messages, ensure_ascii=False, sort_keys=True), provider=provider)
            self.budget.cache_hit(row['request_key'])
            return json.loads(row['result_json'])
        return None

    def _should_fallback(self, code, task, instruction, data, max_tokens):
        if not (self.fallback_key and self.fallback_transport):
            return False
        if code in FALLBACK_CODES:
            return True
        # A prior primary attempt may have reserved and failed. Replay is forbidden, but
        # a configured backup may still answer — unless the stored error is a definite
        # non-fallback rejection. A missing or unclassifiable error still tries the backup.
        if code == PREVIOUS_ATTEMPT:
            row = self.budget.lookup(self._request_key(task, self._payload(instruction, data, max_tokens, None)[1]))
            return failure_code(row['error'] if row else '') not in NON_FALLBACK_CODES
        return False

    def use_task(self, task):
        if self._task != task:
            if self._task is not None:
                self._fatal_stops[self._task] = self.stopped
                if self._task in COLLECT_EXTRACTION_TASKS:
                    self._extract_schema_rejections[self._task] = self._schema_rejections
                self.stopped = self.chain_stop or self._fatal_stops.get(task)
                self._schema_rejections = self._extract_schema_rejections.get(task, 0)
            self._task = task

    def call(self, task, instruction, data, validate, *, max_tokens=2048, list_key=None):
        self.dispatched_providers.clear()
        steps = self.turns(task, instruction, data, validate, max_tokens=max_tokens, list_key=list_key)
        try:
            turn = next(steps)
            while True:
                try:
                    reply = turn.run()
                except Exception as exc:
                    turn = steps.throw(exc)
                else:
                    turn = steps.send(reply)
        except StopIteration as done:
            return done.value
        except DeepSeekError as exc:
            if self.provider_stops:
                self.provider_stops.record(str(exc))
            raise

    def turns(self, task, instruction, data, validate, *, max_tokens=2048, list_key=None, parallel=False):
        """Advance on the connection owner; only the yielded transports may run off-thread."""
        if self.chain:
            return (yield from self._chain_turns(task, instruction, data, validate, max_tokens=max_tokens,
                                                 list_key=list_key, parallel=parallel))
        if type(max_tokens) is not int or not 0 < max_tokens <= MAX_OUTPUT_TOKENS:
            raise DeepSeekError('input_limit')
        self.use_task(task)
        backup = self.fallback_provider
        if parallel and self.stopped:
            raise DeepSeekError(self.stopped)
        if (self.primary_paused in PRIMARY_TRANSIENT and self.key and self.fallback_available
                and self.balance.clock() >= self._reprobe_at):
            # Give the primary another chance instead of staying on the backup all run.
            self._reprobe_at = self.balance.clock() + PRIMARY_REPROBE_SEC
            self.primary_paused = None
            self.stopped = None
        provider = backup if (self.primary_paused or not self.key) and self.fallback_available else 'deepseek'
        if self.stopped:
            if not (self.fallback_available and self._fallback_stop):
                return (yield from self._call(task, instruction, data, validate, max_tokens=max_tokens, provider=provider, list_key=list_key, parallel=parallel))
            self.primary_paused = self.primary_paused or self.stopped
            self.stopped = None
            provider = backup
        if provider == backup:
            return (yield from self._backup_call(task, instruction, data, validate, max_tokens, list_key, parallel))
        try:
            return (yield from self._call(task, instruction, data, validate, max_tokens=max_tokens, provider='deepseek', list_key=list_key, parallel=parallel))
        except ProtectedReservation as exc:
            if exc.fallback_worthy and self.fallback_available and not (parallel and self.stopped):
                return (yield from self._backup_call(task, instruction, data, validate, max_tokens, list_key, parallel))
            raise
        except DeepSeekError as exc:
            code = failure_code(stored_error(exc))
            if parallel:
                code = code.removeprefix('identical_failures:')
            if not (parallel and (self.stopped or not self.fallback_available)) and self._should_fallback(code, task, instruction, data, max_tokens):
                self.primary_paused = self.primary_paused or code
                self.stopped = None
                return (yield from self._backup_call(task, instruction, data, validate, max_tokens, list_key, parallel))
            raise

    def _backup_call(self, task, instruction, data, validate, max_tokens, list_key, parallel):
        if not self._reprobe_at:
            self._reprobe_at = self.balance.clock() + PRIMARY_REPROBE_SEC
        try:
            return (yield from self._call(task, instruction, data, validate, max_tokens=max_tokens, provider=self.fallback_provider, list_key=list_key, parallel=parallel))
        except DeepSeekError as exc:
            code = failure_code(stored_error(exc))
            if code not in BACKUP_DEAD_CODES or not self.key or (parallel and self.stopped):
                raise
            # Backup is exhausted: disable it for this run and go back to the primary.
            # If the primary is genuinely unavailable (e.g. balance_low) that call raises
            # and pauses AI with the primary's own reason.
            self.backup_dead = code
            self.primary_paused = None
            self.stopped = None
            self.balance.reason = None
            try:
                return (yield from self._call(task, instruction, data, validate, max_tokens=max_tokens, provider='deepseek', list_key=list_key, parallel=parallel))
            except ProtectedReservation:
                raise
            except DeepSeekError as again:
                if str(again) == PREVIOUS_ATTEMPT:
                    # This item's primary attempt already failed and cannot be replayed; skip
                    # the item only, the primary stays usable for the rest of the queue.
                    self.stopped = None
                    raise DeepSeekError('task_previously_rejected') from None
                raise

    def _cached_task(self, task, instruction, data, max_tokens, provider):
        for correction in (None, *RETRYABLE):
            cached = self._cached_result(task, instruction, data, max_tokens, correction, provider=provider)
            if cached is not None:
                return cached
        return None

    def _call(self, task, instruction, data, validate, *, max_tokens, provider, list_key=None, parallel=False,
              cache_checked=False):
        if not all(self._route(provider)[:2]):
            raise DeepSeekError('missing_key')
        if not cache_checked:
            cached = self._cached_task(task, instruction, data, max_tokens, provider)
            if cached is not None:
                return cached
        if self.stopped:
            raise DeepSeekError(self.stopped)
        if self.provider_stops and (reason := self.provider_stops.reason(provider)):
            raise DeepSeekError(reason)
        guard = Guard(self.budget.conn, self.budget.meter.run_id, provider + ':' + task)

        def stop_lane(reason):
            # Several primary responses can fail after another batch switched to a healthy backup.
            can_fallback = (parallel and provider == 'deepseek' and self.fallback_available
                            and reason.removeprefix('identical_failures:') in FALLBACK_CODES)
            if not can_fallback:
                self.stopped = self.stopped or reason
            return reason

        if reason := guard.reason:
            raise DeepSeekError(stop_lane(reason))
        canonical = self.budget.lookup(self._request_key(task, self._payload(instruction, data, max_tokens, None, provider=provider)[1]))
        correction = None
        if canonical and canonical['state'] == 'failed':
            # A billed rejection stays charged. Every task may resume its one
            # correction, including after a stop before reserving that key.
            # _once still checks ownership, replay safety and the item guard.
            code = failure_code(canonical['error'])
            if code in RETRYABLE:
                key = self._request_key(task, self._payload(instruction, data, max_tokens, code, provider=provider)[1])
                old = self.budget.lookup(key)
                if old is None or old['state'] == 'unknown':
                    correction = code
            if correction is None:
                raise DeepSeekError('task_previously_rejected')
        attempts = 1 if correction else MAX_TASK_ATTEMPTS
        for attempt in range(attempts):
            if parallel and (reason := self.stopped or guard.reason):
                raise DeepSeekError(stop_lane(reason))
            if parallel and provider == self.fallback_provider and self.backup_dead:
                raise DeepSeekError(self.backup_dead)
            try:
                return (yield from self._once(task, instruction, data, validate, max_tokens=max_tokens, correction=correction, provider=provider, list_key=list_key, parallel=parallel))
            except ProtectedReservation:
                raise
            except DeepSeekError as exc:
                code = failure_code(stored_error(exc))
                if code in RETRYABLE and attempt + 1 < attempts:
                    if not parallel:
                        self.stopped = None
                    correction = code
                    continue
                if code not in NONSTOP:
                    lane_stop = guard.failure(code)
                    self.budget.conn.commit()
                    if parallel and lane_stop:
                        stop_lane(lane_stop)
                if code in RETRYABLE:
                    # _once already settled the billed failure. Skip this task,
                    # but stop a broken prompt from rejecting the whole queue.
                    self._reject_task()
                elif code not in NONSTOP and not parallel:
                    self.stopped = self.stopped or code
                raise

    def _run_ended(self, run_id):
        row = self.budget.conn.execute('SELECT status FROM daemon_run WHERE run_id=?', (run_id,)).fetchone()
        return bool(row) and row[0] != 'running'

    def _reject_task(self):
        self._schema_rejections += 1
        if self.stopped is None or self.stopped in RETRYABLE:
            self.stopped = 'schema_reject_limit' if self._schema_rejections >= SCHEMA_REJECT_LIMIT else None

    def _reservation_conflict(self, task, key, *, before_dispatch=False):
        if task in COLLECT_EXTRACTION_TASKS:
            winner = self.budget.lookup(key) if before_dispatch else None
            return ProtectedReservation(winner['error'] if winner else None, allow_fallback=before_dispatch)
        return DeepSeekError('concurrent_attempt')

    def _once(self, task, instruction, data, validate, *, max_tokens, correction, provider='deepseek', list_key=None, parallel=False):
        messages, payload = self._payload(instruction, data, max_tokens, correction, provider=provider)
        if len(payload) > MAX_INPUT_BYTES:
            raise DeepSeekError('input_limit')
        key = self._request_key(task, payload)
        self._meta(task, payload, json.dumps(messages, ensure_ascii=False, sort_keys=True), provider=provider)
        article = data.get('_article') if isinstance(data, dict) else None
        if article and article.get('article_key'):
            item = self._request_key(task, f"{article['article_key']}:{data.get('source_start', 0)}".encode())
        else:
            item = self._request_key(task, self._payload(instruction, data, max_tokens, None)[1])
        old = self.budget.lookup(key)
        replace_owner = None
        if old:
            if old['state'] == 'done' and old['result_json'] is not None:
                self.budget.cache_hit(key)
                return json.loads(old['result_json'])
            if old['state'] == 'expired' or (old['state'] == 'done' and old['result_json'] is None):
                # Retention may purge cached IG results after 30 days. That must not disable the
                # model for every other request in this run; this one request simply has no cache.
                raise DeepSeekError('cached_result_purged')
            if old['state'] == 'failed':
                raise DeepSeekError('task_previously_rejected')
        if task == review_retry.TASK:
            guard = Guard(self.budget.conn, self.budget.meter.run_id, review_retry.LANE)
            if reason := review_retry.blocked_reason(guard, item):
                raise DeepSeekError(reason)
        if old:
            if (old['state'] == 'unknown' and old['units'] == 0
                    and old['run_id'] != self.budget.meter.run_id
                    and (failure_code(old['error']) in UNBILLED_REJECTIONS
                         or old['provider'] in UNMETERED_PROVIDERS and self._run_ended(old['run_id']))):
                replace_owner = old['run_id']
            elif parallel or task in CHECKPOINT_TASKS:
                raise ProtectedReservation(old['error'])
            else:
                self._previous_fallback_worthy = failure_code(old['error']) not in NON_FALLBACK_CODES
                self.stopped = PREVIOUS_ATTEMPT
                raise DeepSeekError(self.stopped)
        clock = self.deadline_clock or time.monotonic
        if self.deadline is not None and clock() >= self.deadline:
            raise DeepSeekError('deadline')
        if provider == 'deepseek':
            if parallel:
                probe = self.balance.probe(self.key, self.deadline)
                try:
                    transport = next(probe)
                    try:
                        reply = yield Turn(transport, balance=True)
                    except Exception:
                        reply = (0, b'')
                    probe.send(reply)
                except StopIteration as done:
                    reason = done.value
            else:
                reason = self.balance.check(self.key)
            if reason:
                if self.provider_stops:
                    self.provider_stops.record(reason, provider)
                if not parallel:
                    self.stopped = reason
                raise DeepSeekError(reason)
        if self.deadline is not None and clock() >= self.deadline:
            raise DeepSeekError('deadline')
        if self.before_dispatch is not None:
            self.before_dispatch(task, provider)
        api_key, transport, model = self._route(provider)
        bound = reservation_tokens(payload, max_tokens)
        registered = self.budget.reserve(key, task, model, bound, provider=provider, item=item, replace_owner=replace_owner)
        if registered is None:
            from kg_daemon.claims import queue_review
            queue_review(self.budget.conn, 'guard_attempts_exhausted', 'ai_request', item,
                         {'task': task}, dedupe_key='guard-ai:' + item)
            self.budget.conn.commit()
            raise DeepSeekError('attempts_exhausted')
        if not registered:
            raise self._reservation_conflict(task, key, before_dispatch=True)
        already_dispatched = provider in self.dispatched_providers
        try:
            if not parallel:
                self.dispatched_providers.add(provider)
            status, raw = yield Turn(partial(_dispatch, transport, payload, api_key, self.deadline, clock,
                                             self.provider_stops, provider))
            if status != 200:
                raise DeepSeekError(response_error(status, raw))
            if len(raw) > MAX_BODY:
                raise DeepSeekError('response_limit')
            response = json.loads(raw)
            usage = response['usage']
            for field in ('prompt_tokens', 'completion_tokens', 'total_tokens'):
                if type(usage[field]) is not int or usage[field] < 0:
                    raise ValueError()
            if usage['total_tokens'] != usage['prompt_tokens'] + usage['completion_tokens']:
                raise ValueError()
            cache = usage.get('prompt_cache_hit_tokens', (usage.get('prompt_tokens_details') or {}).get('cached_tokens', 0))
            if type(cache) is not int or not 0 <= cache <= usage['prompt_tokens']:
                raise ValueError()
            usage['prompt_cache_hit_tokens'] = cache
        except DispatchDeferred:
            self.budget.defer(key, task, item)
            if not parallel and not already_dispatched:
                self.dispatched_providers.discard(provider)
            raise
        except Exception as exc:
            code = str(exc) if isinstance(exc, DeepSeekError) else 'invalid_response_or_usage'
            if self.provider_stops:
                self.provider_stops.record(code, provider)
            # No work was done on a definite refusal. Preserve the diagnostic
            # row but restore the item allowance for every task and provider.
            refund = item if code in UNBILLED_REJECTIONS else None
            if not self.budget.fail(key, code, refund_item=refund):
                raise self._reservation_conflict(task, key) from None
            if not parallel:
                if code == 'codex_unavailable' and not already_dispatched:
                    self.dispatched_providers.discard(provider)
                # A stage deadline after launch still consumes the attempt,
                # but a later stage can use its own time window.
                if code != 'deadline':
                    self.stopped = code
            raise DeepSeekError(code) from None
        try:
            choice = response['choices'][0]
            reason = choice.get('finish_reason')
            if reason == 'length':
                raise DeepSeekError('truncated_json')
            if reason != 'stop':
                raise DeepSeekError('incomplete_output')
            # reasoning_content is chain-of-thought, not evidence and not the task object.
            result = validate(parse_json_content((choice.get('message') or {}).get('content'), list_key=list_key))
        except DeepSeekError as exc:
            rejected = exc
        except Exception:
            rejected = DeepSeekError('invalid_task_json')
        else:
            if not self.budget.settle(key, usage, result=result, item=item):
                raise self._reservation_conflict(task, key)
            if parallel:
                self._meta(task, payload, json.dumps(messages, ensure_ascii=False, sort_keys=True), provider=provider)
            return result
        error = stored_error(rejected)
        if not self.budget.settle(key, usage, error=error):
            raise self._reservation_conflict(task, key)
        if not parallel:
            self.stopped = failure_code(error)
        raise rejected from None
