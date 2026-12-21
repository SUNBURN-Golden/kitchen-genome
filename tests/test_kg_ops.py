from datetime import datetime, timezone, timedelta
import importlib.util
from pathlib import Path
import subprocess

import pytest

SCRIPTS = Path(__file__).resolve().parents[1] / 'scripts'
spec = importlib.util.spec_from_file_location('kg_ops', SCRIPTS / 'kg_ops.py')
ops = importlib.util.module_from_spec(spec)
spec.loader.exec_module(ops)


def run(tmp_path, script, *args, **env):
    return subprocess.run([SCRIPTS / script, *args], capture_output=True, text=True,
                          env=dict(HOME=str(tmp_path), KG_HOME=str(tmp_path),
                                   KG_CRONTAB_FILE=str(tmp_path / 'cron'), PATH='/usr/bin:/bin', **env))


@pytest.mark.parametrize('prefix,index', [('#MERGE-HOLD-20261216 ', 5),
                                          ('  #MERGE-HOLD ', 0), ('# ', 6), (' # ', 7)])
def test_snapshot_rejects_comments(tmp_path, monkeypatch, prefix, index):
    lines = ops.snapshot()
    lines[index] = prefix + lines[index]
    monkeypatch.setattr(ops, '__file__', str(tmp_path / 'kg_ops.py'))
    (tmp_path / 'kg_crontab.txt').write_text(''.join(lines))
    with pytest.raises(ValueError):
        ops.snapshot()


def test_restore_dry_run_and_merge(tmp_path):
    desired = ops.snapshot()
    assert len(desired) == 8 and desired[-1].startswith('17 * * * * ')
    assert ops.tag(desired[-1]) == 'kg-healthcheck'
    other = ['MAILTO=private\n', '0 1 * * * other # pb-job\n', '# kg-note with text\n']
    lines = [other[0], desired[0], other[1], desired[0], other[2],
             '#MERGE-HOLD-20261216 0 7 * * * private # kg-daily-pipeline\n']
    cron = tmp_path / 'cron'
    cron.write_text(''.join(lines))
    result = run(tmp_path, 'kg_cron_restore.sh')
    assert result.returncode == 0 and '+0 7 * * * ' in result.stdout
    assert '+*/15 9-23 ' in result.stdout and '+17 * * * * ' in result.stdout
    assert 'GH_TOKEN=[redacted]' in result.stdout and 'ghp_' not in result.stdout
    assert 'drifted command hidden' in result.stdout
    assert not list(tmp_path.glob('crontab.bak.*'))
    assert 'private' not in result.stdout and cron.read_text() == ''.join(lines)
    merged = ops.merge(lines, desired)
    assert [line for line in merged if not ops.tag(line)] == other
    assert [line for line in merged if ops.tag(line)] == desired
    assert not any(line.lstrip().startswith('#') for line in merged if ops.tag(line))
    assert run(tmp_path, 'kg_cron_restore.sh', '--apply').returncode == 0
    backup, = tmp_path.glob('crontab.bak.kg-restore.*')
    assert backup.read_text() == ''.join(lines)
    assert cron.read_text() == ''.join(merged)
    assert 'unchanged' in run(tmp_path, 'kg_cron_restore.sh').stdout


def test_health(tmp_path):
    cron = tmp_path / 'cron'
    cron.write_text(''.join(ops.snapshot()))
    logs = tmp_path / 'data_store/logs'
    logs.mkdir(parents=True)
    now = datetime.now(timezone.utc)
    old = now - timedelta(days=2)
    extract = logs / 'extract_drain.log'
    extract.write_text(f'[{now.isoformat()}] EXTRACT_DRAIN=succeeded\n')
    review = logs / 'review_drain.log'
    failure = f'REVIEW_DRAIN=failed reason=missing_key finished_at={now.isoformat()}\n'
    review.write_text(failure + f'REVIEW_DRAIN=succeeded reason=empty finished_at={now.isoformat()}\n')
    heavy = logs / 'heavy_crawl.log'
    heavy.write_text(f'[{now.isoformat()}] start block=night\nHEAVY=stopped egress=zecbot\n')
    (logs / 'daily_pipeline_20261216.log').touch()
    result = run(tmp_path, 'kg_healthcheck.sh')
    assert result.returncode == 0 and 'daily last=20261216' in result.stdout
    assert result.stdout.splitlines()[0] == 'cron KG=8 missing=0 extra=0 MERGE-HOLD=0/2'
    original = cron.read_text()
    cron.write_text(original.replace('0 7 * * * ', ' #MERGE-HOLD-20261221 0 7 * * * '))
    result = run(tmp_path, 'kg_healthcheck.sh')
    assert result.returncode == 2 and 'missing=1 extra=1 MERGE-HOLD=1/2' in result.stdout
    cron.write_text(original)
    heavy.write_text(heavy.read_text().replace('zecbot', 'box'))
    assert run(tmp_path, 'kg_healthcheck.sh').returncode == 1
    review.write_text(review.read_text() + failure * 3)
    result = run(tmp_path, 'kg_healthcheck.sh')
    assert result.returncode == 2 and 'consecutive_failures=3 reason=missing_key' in result.stdout
    extract.write_text(f'[{old.isoformat()}] EXTRACT_DRAIN=succeeded\n')
    result = run(tmp_path, 'kg_healthcheck.sh')
    assert 'stale' in result.stdout and 'MERGE-HOLD=0/2' in result.stdout


def test_wrapper_key_presence(tmp_path):
    binary = tmp_path / '.local/bin/python3'
    binary.parent.mkdir(parents=True)
    binary.write_text('#!/bin/bash\n[ -n "${DEEPSEEK_API_KEY:-}" ]\n')
    binary.chmod(0o700)
    config = tmp_path / '.config/pitchboard/env'
    config.parent.mkdir(parents=True)
    config.write_text('export DEEPSEEK_API_KEY=fixture\n')
    assert run(tmp_path, 'extract_drain.sh').returncode == 0
    config.write_text('unset DEEPSEEK_API_KEY\n')
    assert run(tmp_path, 'extract_drain.sh', DEEPSEEK_API_KEY='fixture').returncode == 0
    config.unlink()
    binary.write_text('#!/bin/bash\n[ -z "${DEEPSEEK_API_KEY:-}" ]\n')
    assert run(tmp_path, 'extract_drain.sh').returncode == 0
