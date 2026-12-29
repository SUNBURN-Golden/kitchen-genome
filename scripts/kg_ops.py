"""Shared cron snapshot, recovery and read-only log checks."""
import argparse
from collections import Counter
from datetime import datetime, timedelta, timezone
from difflib import unified_diff
import os
from pathlib import Path
import re
import subprocess
import sys

KST = timezone(timedelta(hours=9))
TAG = re.compile(r'(?:^|[ \t])# (kg-[\w-]+)[ \t]*$')
HOLD = '#MERGE-HOLD'
EXPECTED = Counter({'kg-heavy': 3, 'kg-heavy-catchup': 1, 'kg-extract-drain': 1,
                    'kg-daily-pipeline': 1, 'kg-daily-catchup': 1, 'kg-healthcheck': 1})
# Only surface known AI reasons from the log summaries. A successful job may
# still have left all its model work pending.
AI_BLOCKS = {'balance_low', 'balance_unavailable', 'quota_exhausted', 'rate_limited', 'auth_failed',
             'missing_key', 'codex_unavailable', 'model_unavailable', 'provider_failed', 'transport_unknown',
             'invalid_response_or_usage'}
EXIT_LEVEL = {'HEALTHY': 0, 'DEGRADED': 1, 'BLOCKED': 2, 'CRITICAL': 2, 'STALE': 2}


def blocked_reason(line):
    for token in line.split():
        key, _, value = token.partition('=')
        value = value.removeprefix('identical_failures:')
        if key in ('ai_reason', 'reason', 'stopped') and value in AI_BLOCKS:
            return value
    return None


def drain_block(previous, status, line):
    if reason := blocked_reason(line):
        return reason
    # A local failure or deferral says nothing about provider recovery.
    if status != 'succeeded':
        return previous
    # ai_docs is considered/filtered/called/failed/findings. Older summaries
    # may omit counts. An empty queue also resolves the outstanding work.
    if (re.search(r'\b(?:calls=0|ai_docs=\d+/\d+/0/\d+/\d+)\b', line)
            and not re.search(r'\b(?:remaining=0|reason=empty)\b', line)):
        return previous
    return None


def tag(line):
    match = TAG.search(line)
    return match.group(1) if match else None


def snapshot():
    lines = Path(__file__).with_name('kg_crontab.txt').read_text().splitlines(True)
    if Counter(map(tag, lines)) != EXPECTED:
        raise ValueError('invalid KG snapshot')
    if any(line.lstrip().startswith('#') for line in lines):
        raise ValueError('commented KG job')
    return lines


def read_cron(fixture):
    if fixture is not None:
        return fixture.read_bytes()
    result = subprocess.run(['crontab', '-l'], capture_output=True, env=dict(os.environ, LC_ALL='C'))
    if result.returncode == 0:
        return result.stdout
    if result.returncode == 1 and re.fullmatch(rb'no crontab for \S+\s*', result.stderr):
        return b''
    raise OSError('cannot read crontab')


def merge(lines, desired):
    pending = desired.copy()
    output = []
    for line in lines:
        if not tag(line):
            output.append(line)
        elif line in pending:
            output.append(line)
            pending.remove(line)
        elif line.lstrip().startswith(HOLD) and not tag(line).startswith('kg-daily-'):
            raise ValueError('unexpected hold')
    if pending and output and not output[-1].endswith('\n'):
        output[-1] += '\n'
    return output + pending


def restore(fixture, original, lines, desired, apply):
    updated = merge(lines, desired)
    if updated == lines:
        print('KG crontab unchanged')
        return
    # Never expose unrelated entries or credentials from drifted commands.
    before = [line if line in desired else f'# {tag(line)} (drifted command hidden)\n'
              for line in lines if tag(line)]
    after = [line for line in updated if tag(line)]
    for line in unified_diff(before, after, 'current KG', 'desired KG'):
        sys.stdout.write(re.sub(r'\bGH_TOKEN=\S+', 'GH_TOKEN=[redacted]', line))
    if not apply:
        return
    folder = fixture.parent if fixture is not None else Path('/workspace/kg-db-backup')
    folder.mkdir(parents=True, exist_ok=True)
    backup = folder / datetime.now(KST).strftime('crontab.bak.kg-restore.%Y%m%d_%H%M%S_%f')
    os.umask(0o077)
    with backup.open('xb') as stream:
        stream.write(original)
    print(f'backup={backup}')
    if read_cron(fixture) != original:
        raise OSError('crontab changed during restore')
    data = ''.join(updated).encode(errors='surrogateescape')
    if fixture is not None:
        fixture.write_bytes(data)
    else:
        subprocess.run(['crontab', '-'], input=data, check=True, capture_output=True)


def health(lines, desired):
    current = [line for line in lines if tag(line)]
    missing = Counter(desired) - Counter(current)
    extra = Counter(current) - Counter(desired)
    daily = [line for line in current if tag(line).startswith('kg-daily-')]
    held = sum(line.lstrip().startswith(HOLD) for line in daily)
    print(f'cron KG={len(current)} missing={sum(missing.values())} extra={sum(extra.values())} '
          f'MERGE-HOLD={held}/{len(daily)}')
    level = 2 if missing or extra else 0
    logs = Path(os.environ.get('KG_HOME', '/workspace/kitchen-genome')) / 'data_store/logs'
    now = datetime.now(KST)
    for job, name, hours in [('extract', 'extract_drain', 4), ('review', 'review_drain', 4),
                             ('heavy', 'heavy_crawl', 14)]:
        stamp, reason, egress, failures = None, '-', 'unknown', 0
        blocked = None
        try:
            with (logs / f'{name}.log').open(errors='replace') as stream:
                for line in stream:
                    if job == 'review':
                        match = re.search(r'REVIEW_DRAIN=(\w+) reason=([\w:-]+).*finished_at=(\S+)', line)
                        # A skipped window didn't test the provider or reduce the
                        # backlog. Keep the last real run, including its age.
                        if match and match[1] != 'skipped':
                            status, reason, stamp = match.groups()
                            blocked = drain_block(blocked, status, line)
                            failures = failures + 1 if status == 'failed' else 0
                    elif job == 'extract':
                        match = re.match(r'\[([^]]+)\] EXTRACT_DRAIN=(\w+)', line)
                        if match and match[2] != 'skipped':
                            stamp = match[1]
                            blocked = drain_block(blocked, match[2], line)
                    else:
                        if match := re.match(r'\[([^]]+)\] start ', line):
                            stamp = match[1]
                        match = re.search(r'\bHEAVY=(\w+)', line)
                        if match and match[1] in ('stopped', 'halted'):
                            blocked = blocked_reason(line)
                            route = re.search(r'\begress=(box|zecbot|tunnel|exit_ip_unknown)\b', line)
                            egress = route[1] if route else 'unknown'
        except OSError:
            pass
        try:
            last = datetime.fromisoformat(stamp)
            fresh = timedelta(0) <= now - last <= timedelta(hours=hours)
            date = last.isoformat()
        except (ValueError, TypeError):
            fresh, date = False, 'unknown'
        state = 'HEALTHY'
        detail = ''
        if job == 'heavy':
            detail = f' egress={egress}'
            if egress not in ('zecbot', 'tunnel'):
                state = 'DEGRADED'
        elif job == 'review':
            detail = f' consecutive_failures={failures} reason={reason}'
            if failures:
                state = 'CRITICAL' if failures >= 3 else 'DEGRADED'
            elif reason in ('review_retry_backoff', 'review_retries_exhausted'):
                state = 'BLOCKED'
        if blocked:
            state = 'BLOCKED'
            if job == 'extract' or blocked != reason:
                detail += f' ai_reason={blocked}'
        if not fresh:
            state = 'STALE'
        level = max(level, EXIT_LEVEL[state])
        print(f'{job} last={date} {"fresh" if fresh else "stale"} status={state}{detail}')
    days = sorted((m[1] for path in logs.glob('daily_pipeline_*.log')
                   if (m := re.fullmatch(r'daily_pipeline_(\d{8})\.log', path.name))), reverse=True)
    latest = days[0] if days else 'unknown'
    blocked = None
    for day in days:
        completed = False
        try:
            with (logs / f'daily_pipeline_{day}.log').open(errors='replace') as stream:
                for line in stream:
                    if line.startswith('RESULT=') and not line.startswith('RESULT=SKIPPED'):
                        # A failed checkout can report ai_reason=none before
                        # any AI stage runs. Keep looking for the last outcome.
                        reason = blocked_reason(line)
                        if reason or (not line.startswith('RESULT=FAILED') and 'reason=none' in line.split()):
                            completed = True
                            blocked = reason
        except OSError:
            pass
        if completed:
            latest = day
            break
    if blocked:
        level = 2
    print(f'daily last={latest}' + (f' status=BLOCKED ai_reason={blocked}' if blocked else ''))
    return level


def main():
    parser = argparse.ArgumentParser(allow_abbrev=False)
    commands = parser.add_subparsers(dest='command', required=True)
    commands.add_parser('restore', allow_abbrev=False).add_argument('--apply', action='store_true')
    commands.add_parser('health')
    args = parser.parse_args()
    fixture = Path(os.environ['KG_CRONTAB_FILE']) if 'KG_CRONTAB_FILE' in os.environ else None
    desired = snapshot()
    try:
        original = read_cron(fixture)
    except OSError:
        print('cannot read crontab', file=sys.stderr)
        if args.command == 'restore':
            return 2
        original = b''
    lines = original.decode(errors='surrogateescape').splitlines(True)
    if args.command == 'health':
        return health(lines, desired)
    restore(fixture, original, lines, desired, args.apply)
    return 0


if __name__ == '__main__':
    try:
        sys.exit(main())
    except (OSError, ValueError, subprocess.CalledProcessError):
        print('KG operation failed; check snapshot, holds and permissions', file=sys.stderr)
        sys.exit(2)
