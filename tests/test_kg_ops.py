from datetime import datetime, timezone, timedelta
import importlib.util
from pathlib import Path
import subprocess

SCRIPTS = Path(__file__).resolve().parents[1] / 'scripts'
spec = importlib.util.spec_from_file_location('kg_ops', SCRIPTS / 'kg_ops.py')
ops = importlib.util.module_from_spec(spec)
spec.loader.exec_module(ops)


def run(tmp_path, script, **env):
    return subprocess.run([SCRIPTS / script], capture_output=True, text=True,
                          env=dict(HOME=str(tmp_path), KG_HOME=str(tmp_path),
                                   KG_CRONTAB_FILE=str(tmp_path / 'cron'), PATH='/usr/bin:/bin', **env))


def test_restore_dry_run_and_merge(tmp_path):
    desired = ops.snapshot()
    other = ['MAILTO=private\n', '0 1 * * * other # pb-job\n', '# kg-note with text\n']
    lines = [other[0], desired[0], other[1], desired[0], other[2],
             '0 7 * * * private # kg-daily-pipeline\n']
    cron = tmp_path / 'cron'
    cron.write_text(''.join(lines))
    result = run(tmp_path, 'kg_cron_restore.sh')
    assert result.returncode == 0 and '+#MERGE-HOLD' in result.stdout
    assert 'private' not in result.stdout and cron.read_text() == ''.join(lines)
    merged = ops.merge(lines, desired)
    assert [line for line in merged if not ops.tag(line)] == other
    assert [line for line in merged if ops.tag(line)] == desired
    assert sum(line.startswith(ops.HOLD) for line in merged) == 2
    cron.write_text(''.join(merged))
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
    heavy.write_text(heavy.read_text().replace('zecbot', 'box'))
    assert run(tmp_path, 'kg_healthcheck.sh').returncode == 1
    review.write_text(review.read_text() + failure * 3)
    result = run(tmp_path, 'kg_healthcheck.sh')
    assert result.returncode == 2 and 'consecutive_failures=3 reason=missing_key' in result.stdout
    extract.write_text(f'[{old.isoformat()}] EXTRACT_DRAIN=succeeded\n')
    cron.write_text(cron.read_text().replace(ops.HOLD, ''))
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
