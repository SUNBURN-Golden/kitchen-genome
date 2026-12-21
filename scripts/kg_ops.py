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
HOLD = '#MERGE-HOLD-20261216 '
EXPECTED = Counter({'kg-heavy': 3, 'kg-heavy-catchup': 1, 'kg-extract-drain': 1,
                    'kg-daily-pipeline': 1, 'kg-daily-catchup': 1})


def tag(line):
    match = TAG.search(line)
    return match.group(1) if match else None


def snapshot():
    lines = Path(__file__).with_name('kg_crontab.txt').read_text().splitlines(True)
    if Counter(map(tag, lines)) != EXPECTED:
        raise ValueError('invalid KG snapshot')
    for line in lines:
        if tag(line).startswith('kg-daily-'):
            if not line.startswith(HOLD):
                raise ValueError('missing daily hold')
        elif line.lstrip().startswith('#'):
            raise ValueError('unexpected hold')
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
        elif line.lstrip().startswith('#MERGE-HOLD') and not tag(line).startswith('kg-daily-'):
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
    sys.stdout.writelines(unified_diff(before, after, 'current KG', 'desired KG'))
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
    held = sum(line.startswith(HOLD) for line in daily)
    print(f'cron KG={len(current)} missing={sum(missing.values())} extra={sum(extra.values())} '
          f'MERGE-HOLD={held}/{len(daily)}')
    level = 2 if missing or extra else 0
    logs = Path(os.environ.get('KG_HOME', '/workspace/kitchen-genome')) / 'data_store/logs'
    now = datetime.now(KST)
    for job, name, hours in [('extract', 'extract_drain', 4), ('review', 'review_drain', 4),
                             ('heavy', 'heavy_crawl', 14)]:
        stamp, reason, egress, failures = None, '-', 'unknown', 0
        missing_key = False
        try:
            with (logs / f'{name}.log').open(errors='replace') as stream:
                for line in stream:
                    if job == 'review':
                        match = re.search(r'REVIEW_DRAIN=(\w+) reason=([\w:-]+).*finished_at=(\S+)', line)
                        if match:
                            status, reason, stamp = match.groups()
                            failures = failures + 1 if status == 'failed' else 0
                    else:
                        match = re.match(r'\[([^]]+)\] ' + ('start ' if job == 'heavy' else 'EXTRACT_DRAIN='), line)
                        if match:
                            stamp = match[1]
                            if job == 'extract':
                                missing_key = 'missing_key' in line
                        if job == 'heavy' and (match := re.search(r'\begress=(box|zecbot|tunnel|exit_ip_unknown)\b', line)):
                            egress = match[1]
        except OSError:
            pass
        try:
            last = datetime.fromisoformat(stamp)
            fresh = timedelta(0) <= now - last <= timedelta(hours=hours)
            date = last.isoformat()
        except (ValueError, TypeError):
            fresh, date = False, 'unknown'
        if not fresh:
            level = 2
        detail = ''
        if job == 'heavy':
            detail = f' egress={egress}'
            if egress not in ('zecbot', 'tunnel'):
                level = max(level, 1)
        elif job == 'review':
            detail = f' consecutive_failures={failures} reason={reason}'
            if failures:
                level = max(level, 2 if failures >= 3 or reason == 'missing_key' else 1)
        elif missing_key:
            detail = ' ai_reason=missing_key'
            level = 2
        print(f'{job} last={date} {"fresh" if fresh else "stale"}{detail}')
    latest = max((m[1] for path in logs.glob('daily_pipeline_*.log')
                  if (m := re.fullmatch(r'daily_pipeline_(\d{8})\.log', path.name))), default='unknown')
    print(f'daily last={latest}')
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
