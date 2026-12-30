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
    assert result.stdout.count('status=HEALTHY') == 3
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
    assert result.returncode == 2 and 'stale status=STALE' in result.stdout and 'MERGE-HOLD=0/2' in result.stdout


def test_collection_cron_order():
    tags = {'kg-extract-drain', 'kg-daily-pipeline', 'kg-daily-catchup'}
    jobs = [line for line in ops.snapshot() if ops.tag(line) in tags]
    assert len(jobs) == 3
    assert all(' KG_AI_ORDER=deepseek ' in job for job in jobs)


@pytest.fixture
def fresh_logs(tmp_path):
    (tmp_path / 'cron').write_text(''.join(ops.snapshot()))
    logs = tmp_path / 'data_store/logs'
    logs.mkdir(parents=True)
    stamp = datetime.now(ops.KST).isoformat()
    (logs / 'heavy_crawl.log').write_text(f'[{stamp}] start block=night\nHEAVY=stopped egress=tunnel\n')
    (logs / 'extract_drain.log').write_text(f'[{stamp}] EXTRACT_DRAIN=succeeded reason=queue_exhausted\n')
    (logs / 'review_drain.log').write_text(f'REVIEW_DRAIN=succeeded reason=empty finished_at={stamp}\n')
    return logs, stamp


@pytest.mark.parametrize('reason', ['balance_low', 'balance_unavailable', 'quota_exhausted', 'rate_limited',
                                   'auth_failed', 'missing_key', 'codex_unavailable', 'model_unavailable',
                                   'provider_failed', 'transport_unknown'])
def test_fresh_blocked_review_even_without_failures(tmp_path, fresh_logs, reason):
    logs, stamp = fresh_logs
    path = logs / 'review_drain.log'
    path.write_text(f'REVIEW_DRAIN=succeeded reason={reason} calls=0 remaining=5 finished_at={stamp}\n')
    result = run(tmp_path, 'kg_healthcheck.sh')
    assert result.returncode == 2
    assert f'fresh status=BLOCKED consecutive_failures=0 reason={reason}' in result.stdout
    path.write_text(path.read_text() + f'REVIEW_DRAIN=succeeded reason=empty finished_at={stamp}\n')
    assert run(tmp_path, 'kg_healthcheck.sh').returncode == 0


def test_heavy_health_keeps_block_through_skips_then_recovers(tmp_path, fresh_logs):
    logs, stamp = fresh_logs
    path = logs / 'heavy_crawl.log'
    path.write_text(f'[{stamp}] start block=night\n'
                    'HEAVY=stopped reason=queue_empty ai_reason=quota_exhausted egress=tunnel\n'
                    f'[{stamp}] HEAVY=skipped reason=locked\n'
                    'HEAVY=skipped reason=backlog_small ai_reason=none egress=None\n')
    result = run(tmp_path, 'kg_healthcheck.sh')
    assert result.returncode == 2 and 'status=BLOCKED egress=tunnel ai_reason=quota_exhausted' in result.stdout
    path.write_text(path.read_text() + f'[{stamp}] start block=day\n'
                    'HEAVY=halted reason=db_locked ai_reason=none egress=tunnel\n')
    result = run(tmp_path, 'kg_healthcheck.sh')
    assert result.returncode == 2 and 'status=BLOCKED egress=tunnel ai_reason=quota_exhausted' in result.stdout
    path.write_text(path.read_text() + 'HEAVY=stopped ai_reason=none ai_success=1 egress=tunnel\n')
    assert run(tmp_path, 'kg_healthcheck.sh').returncode == 0


@pytest.mark.parametrize('reason', ['review_retry_backoff', 'review_retries_exhausted', 'stalled'])
def test_review_deferral_preserves_last_refusal(tmp_path, fresh_logs, reason):
    logs, stamp = fresh_logs
    path = logs / 'review_drain.log'
    path.write_text(f'REVIEW_DRAIN=failed reason=quota_exhausted remaining=1 finished_at={stamp}\n'
                    f'REVIEW_DRAIN=deferred reason={reason} calls=0 remaining=1 finished_at={stamp}\n')
    result = run(tmp_path, 'kg_healthcheck.sh')
    assert result.returncode == 2 and 'status=BLOCKED' in result.stdout and 'ai_reason=quota_exhausted' in result.stdout
    path.write_text(path.read_text() + f'REVIEW_DRAIN=succeeded reason=empty remaining=0 finished_at={stamp}\n')
    assert run(tmp_path, 'kg_healthcheck.sh').returncode == 0


@pytest.mark.parametrize('fields', ['reason=rate_limited', 'reason=deadline ai_reason=rate_limited',
                                    'reason=identical_failures:rate_limited'])
def test_blocked_extraction(tmp_path, fresh_logs, fields):
    logs, stamp = fresh_logs
    path = logs / 'extract_drain.log'
    path.write_text(f'[{stamp}] EXTRACT_DRAIN=partial {fields} remaining=2\n')
    result = run(tmp_path, 'kg_healthcheck.sh')
    assert result.returncode == 2
    assert 'fresh status=BLOCKED ai_reason=rate_limited' in result.stdout
    path.write_text(path.read_text() + f'[{stamp}] EXTRACT_DRAIN=succeeded reason=queue_exhausted work_complete=1 remaining=0\n')
    assert run(tmp_path, 'kg_healthcheck.sh').returncode == 0


@pytest.mark.parametrize('outcome', ['deferred reason=db_busy', 'failed reason=worker_exit',
                                     'succeeded reason=deadline'])
def test_zero_call_extraction_preserves_block_with_backlog(tmp_path, fresh_logs, outcome):
    logs, stamp = fresh_logs
    path = logs / 'extract_drain.log'
    path.write_text(f'[{stamp}] EXTRACT_DRAIN=partial reason=quota_exhausted remaining=3\n'
                    f'[{stamp}] EXTRACT_DRAIN={outcome} ai_docs=0/0/0/0/0 remaining=3\n')
    check = run(tmp_path, 'kg_healthcheck.sh')
    assert check.returncode == 2 and 'fresh status=BLOCKED ai_reason=quota_exhausted' in check.stdout
    path.write_text(path.read_text() + f'[{stamp}] EXTRACT_DRAIN=succeeded reason=limit ai_docs=1/0/1/0/0 ai_success=1 remaining=2\n')
    assert run(tmp_path, 'kg_healthcheck.sh').returncode == 0


def test_cached_web_work_preserves_block_until_lineage_response(tmp_path, fresh_logs):
    logs, stamp = fresh_logs
    path = logs / 'extract_drain.log'
    path.write_text(f'[{stamp}] EXTRACT_DRAIN=partial reason=quota_exhausted remaining=2\n'
                    f'[{stamp}] EXTRACT_DRAIN=succeeded reason=deadline ai_docs=1/0/1/0/0 ai_success=0 work_complete=0 remaining=2\n')
    result = run(tmp_path, 'kg_healthcheck.sh')
    assert result.returncode == 2 and 'status=BLOCKED ai_reason=quota_exhausted' in result.stdout
    path.write_text(path.read_text() + f'[{stamp}] EXTRACT_DRAIN=succeeded reason=limit ai_docs=0/0/0/0/0 ai_success=1 remaining=1\n')
    assert run(tmp_path, 'kg_healthcheck.sh').returncode == 0


def test_review_cleanup_failure_and_cache_hit_keep_provider_block(tmp_path, fresh_logs):
    logs, stamp = fresh_logs
    (logs / 'review_drain.log').write_text(
        f'REVIEW_DRAIN=deferred reason=db_busy ai_reason=quota_exhausted finished_at={stamp}\n'
        f'REVIEW_DRAIN=succeeded reason=limit calls=1 ai_success=0 remaining=1 finished_at={stamp}\n')
    result = run(tmp_path, 'kg_healthcheck.sh')
    assert result.returncode == 2 and 'status=BLOCKED' in result.stdout and 'ai_reason=quota_exhausted' in result.stdout


@pytest.mark.parametrize('failures,state,code', [(1, 'DEGRADED', 1), (2, 'DEGRADED', 1), (3, 'CRITICAL', 2)])
def test_review_failure_levels(tmp_path, fresh_logs, failures, state, code):
    logs, stamp = fresh_logs
    (logs / 'review_drain.log').write_text(f'REVIEW_DRAIN=failed reason=worker_exit finished_at={stamp}\n' * failures)
    result = run(tmp_path, 'kg_healthcheck.sh')
    assert result.returncode == code
    assert f'status={state} consecutive_failures={failures} reason=worker_exit' in result.stdout


@pytest.mark.parametrize('result', ['NO_CHANGE reason=quota_exhausted',
                                    'FAILED reason=command_failed exit=3 ai_reason=quota_exhausted'])
def test_daily_block_and_recovery(tmp_path, fresh_logs, result):
    logs, _ = fresh_logs
    path = logs / 'daily_pipeline_20261229.log'
    path.write_text(f'RESULT={result}\nRESULT=SKIPPED reason=locked\n')
    check = run(tmp_path, 'kg_healthcheck.sh')
    assert check.returncode == 2 and 'daily last=20261229 status=BLOCKED ai_reason=quota_exhausted' in check.stdout
    path = logs / 'daily_pipeline_20261230.log'
    path.write_text('RESULT=SKIPPED reason=locked\n')
    assert run(tmp_path, 'kg_healthcheck.sh').returncode == 2
    path.write_text(path.read_text() + 'RESULT=NO_CHANGE reason=none\n')
    assert run(tmp_path, 'kg_healthcheck.sh').returncode == 0


@pytest.mark.parametrize('day', ['20261229', '20261230'])
def test_daily_git_failure_does_not_clear_provider_block(tmp_path, fresh_logs, day):
    logs, _ = fresh_logs
    (logs / 'daily_pipeline_20261229.log').write_text('RESULT=NO_CHANGE reason=rate_limited\n')
    path = logs / f'daily_pipeline_{day}.log'
    with path.open('a') as stream:
        stream.write('RESULT=FAILED stage=git reason=command_failed exit=1 ai_reason=none\n')
    check = run(tmp_path, 'kg_healthcheck.sh')
    assert check.returncode == 2 and 'status=BLOCKED ai_reason=rate_limited' in check.stdout
    path.write_text(path.read_text() + 'RESULT=NO_CHANGE reason=none\n')
    assert run(tmp_path, 'kg_healthcheck.sh').returncode == 0


@pytest.mark.parametrize('reason', ['quota_exhausted', 'rate_limited', 'auth_failed', 'balance_low'])
@pytest.mark.parametrize('job', ['extract', 'review'])
def test_skip_cannot_clear_provider_block(tmp_path, fresh_logs, reason, job):
    logs, stamp = fresh_logs
    path = logs / f'{job}_drain.log'

    def append(status, fields):
        with path.open('a') as stream:
            if job == 'extract':
                stream.write(f'[{stamp}] EXTRACT_DRAIN={status} {fields}\n')
            else:
                stream.write(f'REVIEW_DRAIN={status} {fields} finished_at={stamp}\n')

    if job == 'extract':
        append('partial', f'reason=deadline ai_reason={reason} remaining=3')
    else:
        append('failed', f'reason={reason} remaining=3')
    for lock in ('locked_collect', 'locked_daily', 'locked_heavy'):
        append('skipped', f'reason={lock} remaining=3')
    check = run(tmp_path, 'kg_healthcheck.sh')
    assert check.returncode == 2
    line = next(line for line in check.stdout.splitlines() if line.startswith(job + ' '))
    assert 'fresh status=BLOCKED' in line and f'reason={reason}' in line
    append('succeeded', 'reason=empty remaining=0')
    assert run(tmp_path, 'kg_healthcheck.sh').returncode == 0


def test_wrapper_key_presence(tmp_path):
    binary = tmp_path / '.local/bin/python3'
    binary.parent.mkdir(parents=True)
    binary.write_text('#!/bin/bash\n[ -n "${DEEPSEEK_API_KEY:-}" ]\n')
    binary.chmod(0o700)
    config = tmp_path / '.config/pitchboard/env'
    config.parent.mkdir(parents=True)
    config.write_text('export DEEPSEEK_API_KEY=fixture\n')
    assert run(tmp_path, 'extract_drain.sh', KG_EXTRACT_AI='deepseek').returncode == 0
    assert run(tmp_path, 'extract_drain.sh', KG_CRON_AI_ORDER='deepseek').returncode == 0
    config.write_text('unset DEEPSEEK_API_KEY\n')
    assert run(tmp_path, 'extract_drain.sh', KG_EXTRACT_AI='deepseek', DEEPSEEK_API_KEY='fixture').returncode == 0
    config.unlink()
    binary.write_text('#!/bin/bash\n[ -z "${DEEPSEEK_API_KEY:-}" ]\n')
    assert run(tmp_path, 'extract_drain.sh').returncode == 0


@pytest.mark.parametrize('settings,expected', [
    ({}, 'deepseek'), ({'KG_AI_ORDER': 'deepseek'}, 'deepseek'),
    ({'KG_AI_ORDER': 'astra'}, 'astra'),
    ({'KG_AI_ORDER': 'deepseek', 'KG_CRON_AI_ORDER': 'deepseek'}, 'deepseek'),
    ({'KG_AI_ORDER': 'astra,deepseek'}, 'astra,deepseek')])
def test_cron_migration_and_explicit_rollback(tmp_path, settings, expected):
    config = tmp_path / '.config/pitchboard/env'
    config.parent.mkdir(parents=True)
    config.write_text('touch "$HOME/sourced"\n')
    binary = tmp_path / '.local/bin/python3'
    binary.parent.mkdir(parents=True)
    binary.write_text('#!/bin/bash\nprintf "%s\\n" "$KG_AI_ORDER"\n')
    binary.chmod(0o700)
    result = run(tmp_path, 'extract_drain.sh', **settings)
    assert result.returncode == 0 and result.stdout.strip() == expected
    assert (tmp_path / 'sourced').exists() == ('deepseek' in expected)
    for script in ('daily_pipeline_cron.sh', 'heavy_crawl.sh'):
        assert 'configure_collection_cron' in (SCRIPTS / script).read_text()
