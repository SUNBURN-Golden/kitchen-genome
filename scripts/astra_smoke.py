"""One live, fixed-input Astra transport check. No database, retries or fallback."""
import json
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'daemon'))
from kg_ai import astra


def main():
    payload = {'model': astra.ASTRA_MODEL, 'reasoning_effort': astra.ASTRA_EFFORT,
               'messages': [{'role': 'system', 'content': 'Return exactly {"ok":true}.'}]}
    try:
        status, raw = astra.astra_transport(json.dumps(payload).encode(), timeout=60)
        if status != 200:
            reason = {401: 'auth_failed', 429: 'quota_exhausted' if b'insufficient_quota' in raw
                      else 'rate_limited'}.get(status, 'provider_failed')
            print('ASTRA_SMOKE=failed reason=' + reason)
            return 1
        body = json.loads(raw)
        choice, = body['choices']
        value = json.loads(choice['message']['content'])
        if (body['model'] != astra.ASTRA_MODEL or choice['finish_reason'] != 'stop'
                or choice['message'].get('tool_calls') or not isinstance(value, dict)
                or set(value) != {'ok'} or value['ok'] is not True):
            raise ValueError
    except Exception:
        print('ASTRA_SMOKE=failed reason=transport_or_invalid_output')
        return 1
    print(f'ASTRA_SMOKE=ok model={astra.ASTRA_MODEL} effort={astra.ASTRA_EFFORT}')
    return 0


if __name__ == '__main__':
    sys.exit(main())
