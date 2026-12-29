"""Exercise the production drain using only stored snapshots and fake model transports."""

from contextlib import closing
from datetime import datetime, timedelta
import fcntl
import json
import os
from pathlib import Path
import signal
import socket
import subprocess
import sys
import time
from types import SimpleNamespace
import unicodedata

import pytest

from collect_world import rss
from kg_ai.budget import Budget
from kg_ai.deepseek import Client, ProtectedReservation
from kg_collect import EXTRACTOR_VERSION, cli, cycle, drain, lineage, michelin, pipeline, site_publish
from kg_collect.deepseek import Adapters
from kg_collect.targets import Gazetteer, upsert_target
from kg_daemon.db import connect
from test_deepseek_client import response
from test_lineage_g3 import ARTICLES, branch, item
from test_site_publication import FIRST, NOW, PRESS, SECOND, article, publication_world  # noqa: F401
from tests_balance_fake import healthy_balance


@pytest.fixture
def world(publication_world, monkeypatch):
    world = publication_world
    monkeypatch.setenv('KG_HOME', str(world.repo))
    (world.repo / 'data_store').mkdir()
    monkeypatch.setenv('KG_DAILY_REPO', str(world.repo))
    monkeypatch.setenv('KG_HEAVY_BUSY_MS', '30')
    monkeypatch.setattr(drain, 'seoul_now', lambda: datetime(2026, 12, 3, 15, 5, tzinfo=drain.KST))

    def unexpected(*args, **kwargs):
        pytest.fail('web access during drain')

    monkeypatch.setattr(cycle.PoliteNet, 'get', unexpected)
    monkeypatch.setattr(cycle.evaluate, 'score_host', unexpected)
    monkeypatch.setattr(cycle, 'refresh_roster', unexpected)
    return world


def pending(world, body, host='press.test', *, score=None, version=EXTRACTOR_VERSION):
    fid = article(world, host, body, rules_version=version)
    world.conn.execute('UPDATE fetch_record SET extracted_at=NULL WHERE fetch_id=?', (fid,))
    if score is not None:
        world.conn.execute('INSERT INTO fetch_priority VALUES (?,?,?,?)', (fid, score, 'fixture', NOW))
    world.conn.commit()
    return fid


def invoke(world, capsys, *args, code=0):
    rc = cli.main(['--db', str(world.db_path), 'extract-drain', '--until', '15:50', *args])
    output = capsys.readouterr()
    assert rc == code, output.out
    assert output.err == ''
    report = json.loads(output.out)
    line = (world.db_path.parent / 'logs' / 'extract_drain.log').read_text().splitlines()[-1]
    assert f"EXTRACT_DRAIN={report['status']} reason={report['reason']}" in line
    assert f"run={report['run_id']} " in line
    assert line.endswith(f"remaining={report['remaining']}")
    return report


def rows(conn, query, *args):
    return [tuple(row) for row in conn.execute(query, args)]


def fake_models(monkeypatch, transport):
    def factory(cls, meter):
        return cls(Client(Budget(meter), key='fixture', transport=transport,
                          fallback_key='', balance_transport=healthy_balance))

    monkeypatch.setattr(Adapters, 'for_meter', classmethod(factory))


def test_full_drain_priority_parity_and_promotion(world, capsys):
    w = world
    first = pending(w, FIRST, PRESS[0], score=0.9)
    second = pending(w, SECOND, PRESS[1], score=0.9)
    rerun = article(w, PRESS[2], '미토우에 대한 오래된 안내입니다.', rules_version='old')
    low = pending(w, '비가 내려서 교통이 막혔다.', score=0.35)
    roster = pending(w, '미토우에서 나온 명단이다.', score=1)
    w.conn.execute('UPDATE fetch_record SET fetcher_version=? WHERE fetch_id=?', (michelin.VERSION, roster))
    w.conn.commit()
    assert [row['fetch_id'] for row in cycle.extract_rows(w.conn, False)] == [first, second, rerun, low]
    twinned = w.db_path.with_name('daily.sqlite')
    with closing(connect(str(twinned))) as twin:
        w.conn.backup(twin)
        bot = cycle.Bot(twin, data_dir=w.db_path.parent, net=drain.OfflineWeb())
        ctx = SimpleNamespace(env={'bot': bot})
        expected = cycle.stage_extract(ctx).output
        for handler in (cycle.stage_gaps, cycle.stage_apply, cycle.stage_quality):
            handler(ctx)
        sliced = invoke(w, capsys, '--limit', '2')
        assert sliced['reason'] == 'limit' and sliced['first_pass_completed'] == 2
        assert sliced['backlog_before'] == 4 and sliced['remaining'] == 2
        assert sliced['stages'] == dict.fromkeys(drain.STAGES, 'done')
        assert rows(w.conn, "SELECT name_ko,status FROM target WHERE name_ko='김도훈'") == [('김도훈', 'active')]
        assert rows(w.conn, "SELECT name_ko,status FROM target WHERE name_ko='오닐'") == [('오닐', 'active')]
        second_pass = invoke(w, capsys)
        assert second_pass['version_reruns_completed'] == second_pass['first_pass_completed'] == 1
        assert second_pass['remaining'] == 1 and second_pass['skipped_no_signal'] == 1
        assert rows(w.conn, 'SELECT fetch_id FROM fetch_record WHERE extracted_at IS NULL') == [(roster,)]
        assert sliced['new_extractions'] + second_pass['new_extractions'] == expected['new_extractions']
        query = 'SELECT extraction_id,label,span_start,span_end,quote FROM extraction ORDER BY extraction_id'
        assert rows(w.conn, query) == rows(twin, query)
        for table in ('article_extraction_fetch', 'doc_target'):
            assert sorted(rows(w.conn, f'SELECT * FROM {table}')) == sorted(rows(twin, f'SELECT * FROM {table}'))
        assert rows(w.conn, 'SELECT daemon,status FROM daemon_run') == [(drain.DAEMON, 'succeeded')] * 2
        assert invoke(w, capsys)['docs'] == 0
        assert rows(w.conn, query) == rows(twin, query)


def test_fast_prefilter_ai_off_and_on_matches_normal_funnel(world, capsys, monkeypatch):
    first = pending(world, '별이 하늘에서 빛났다.')
    missing = pending(world, '비어 있는 스냅샷.')
    world.conn.execute("UPDATE fetch_record SET text_ref='missing.txt' WHERE fetch_id=?", (missing,))
    world.conn.commit()

    def fail(*_args, **_kwargs):
        pytest.fail('irrelevant snapshots must not call the sentence or model extractor')

    monkeypatch.setattr(pipeline, 'extract_text', fail)
    fake_models(monkeypatch, fail)
    off = invoke(world, capsys)
    assert off['docs'] == off['skipped_no_signal'] == off['first_pass_completed'] == 1
    assert off['missing_snapshots'] == off['remaining'] == off['lineage']['documents'] == 1
    assert rows(world.conn, 'SELECT version,disposition FROM model_document_sample WHERE fetch_id=?', first) == [
        (lineage.VERSION, 'prefilter_miss')]
    second = pending(world, '형태가 닮은 두 개의 별이 보였다.')
    on = invoke(world, capsys, '--deepseek')
    assert on['docs'] == on['skipped_no_signal'] == 1
    assert on['ai_docs']['considered'] == on['ai_docs']['skipped_no_targets'] == 1
    assert on['ai_docs']['called'] == on['ai_docs']['failed'] == 0
    assert rows(world.conn, 'SELECT version,disposition FROM model_document_sample WHERE fetch_id=? ORDER BY version', second) == [
        (lineage.VERSION, 'prefilter_miss'), ('web-extract-2', 'prefilter_miss')]
    assert invoke(world, capsys, '--deepseek')['docs'] == 0


def test_final_report_is_complete_when_progress_packets_are_dropped(world, capsys, monkeypatch):
    pending(world, FIRST, PRESS[0])
    socketpair = socket.socketpair

    def congested(*args, **kwargs):
        parent, child = socketpair(*args, **kwargs)

        def send(packet, flags):
            if flags == socket.MSG_DONTWAIT:
                raise BlockingIOError
            return child.send(packet, flags)

        return parent, SimpleNamespace(send=send, close=child.close)

    monkeypatch.setattr(drain.socket, 'socketpair', congested)
    report = invoke(world, capsys, '--limit', '1')
    assert report['counts_complete'] and report['reason'] == 'limit'
    assert report['docs'] == report['backlog_before'] == 1
    assert report['remaining'] == 0
    assert report['new_extractions'] > 0 and report['labels']


def test_empty_normalized_alias_does_not_disable_gate(world):
    upsert_target(world.conn, 'restaurant', '예시식당', aliases=('··',))
    gaz = Gazetteer(world.conn)
    assert gaz.may_mention('예시식당')
    assert not gaz.may_mention('구름이 몰려오고 비가 내렸다.')


@pytest.mark.parametrize('body', [
    '일반 공지입니다. ' * 800 + 'Ｍｉｔｏｕ.',
    '구름 사이 미 (낯선 표현)토우 색.',
    '입장이 제한된 영상만 제공한다 (Zythor).',
    '저녁에는 기존 영업을 종료했다.',
    'Alice a été formée dans un groupe local.',
    'Dana Example trained under Alex Example.',
    '김도훈 셰프가 서울에서 레스토랑 ‘오닐’을 열었다.',
])
def test_gate_keeps_names_and_career_cues(world, monkeypatch, body):
    upsert_target(world.conn, 'chef', '지토르', 'Zythor', origin='discovered', status='candidate')
    fid = pending(world, body)
    bot = cycle.Bot(world.conn, data_dir=world.db_path.parent, net=drain.OfflineWeb())
    real = pipeline.extract_text
    seen = []
    def extract(text, **kwargs):
        seen.append(text)
        return real(text, **kwargs)
    monkeypatch.setattr(pipeline, 'extract_text', extract)
    report = cycle.stage_extract(SimpleNamespace(env={'bot': bot})).output
    assert len(seen) == 1
    assert report['skipped_no_signal'] == 0
    assert rows(world.conn, 'SELECT extractor_version FROM fetch_record WHERE fetch_id=?', fid) == [(EXTRACTOR_VERSION,)]


def test_title_official_targeted_entertainment_and_prior_coverage_keep_existing_paths(world):
    w = world
    title_only = pending(w, '비가 내려서 기온이 낮다.')
    title = unicodedata.normalize('NFD', '미토우')
    raw_ref, _ = w.raw.put('press.test', f'<html><meta charset="utf-8"><title>{title}</title></html>'.encode(), 'html')
    w.conn.execute('UPDATE fetch_record SET raw_ref=? WHERE fetch_id=?', (raw_ref, title_only))
    owned = pending(w, '바람이 불고 시야가 흐리다.', host='owned.test')
    w.conn.execute("INSERT INTO domain_profile(host,tier_guess,first_seen_at) VALUES ('owned.test','official',?)", (NOW,))
    targeted = pending(w, '구름이 몰려오고 비가 내렸다.')
    w.conn.execute("""INSERT INTO crawl_job(job_id,path,pool,target_id,created_at)
                      SELECT 'fixture','official_chain','refresh',target_id,? FROM target WHERE name_ko='미토우'""", (NOW,))
    w.conn.execute("UPDATE fetch_record SET job_id='fixture' WHERE fetch_id=?", (targeted,))
    covered = pending(w, '도로가 미끄럽고 우회해야 한다.')
    w.conn.execute('INSERT INTO career_document VALUES (?,?,?,?,?)', (covered, lineage.VERSION, 'old', 'ko', '[]'))
    feed = pending(w, '비와 안개.')
    ref, _ = w.raw.put('press.test', rss([
        ('드라마 속 가상 레스토랑', 'https://press.test/fiction', '이야기는 첫 방송에서 시작한다.'),
        ('미토우', 'https://press.test/real', FIRST)]), 'xml')
    w.conn.execute("UPDATE fetch_record SET method='feed',raw_ref=? WHERE fetch_id=?", (ref, feed))
    w.conn.commit()
    bot = cycle.Bot(w.conn, data_dir=w.db_path.parent, net=drain.OfflineWeb())
    report = cycle.stage_extract(SimpleNamespace(env={'bot': bot})).output
    assert report['docs'] == 5 and report['skipped_no_signal'] == 0
    assert report['skipped_entertainment'] == 1
    assert rows(w.conn, "SELECT subject_id,state FROM review_queue WHERE reason='skipped_entertainment'") == [(feed, 'dismissed')]


def test_fast_miss_marker_and_samples_rollback_together(world, capsys):
    fid = pending(world, '공원 위로 비행기가 지나갔다.')
    world.conn.execute("""CREATE TRIGGER fail_marker BEFORE UPDATE OF extracted_at ON fetch_record
                          BEGIN SELECT RAISE(ABORT, 'fixture'); END""")
    report = invoke(world, capsys, code=1)
    assert report['failed_stage'] == 'extract'
    assert rows(world.conn, 'SELECT extracted_at FROM fetch_record WHERE fetch_id=?', fid) == [(None,)]
    assert not rows(world.conn, 'SELECT * FROM model_document_sample')
    assert not rows(world.conn, 'SELECT * FROM career_document')


def test_cached_web_result_with_deferred_lineage_is_not_a_new_response(world, capsys, monkeypatch):
    pending(world, '미토우의 겨울 이야기를 오래 들었다. 손님이 많았다.', PRESS[0])
    with world.conn:
        world.conn.execute("""INSERT INTO gap(gap_id,target_id,field,opened_at)
            SELECT 'fixture',target_id,'chef',? FROM target WHERE name_ko='미토우'""", (NOW,))
    monkeypatch.setattr(lineage, 'process', lambda *a, **k: False)
    fake_models(monkeypatch, lambda *_: response({'findings': []}))
    assert invoke(world, capsys, '--deepseek')['ai_success'] == 1
    fake_models(monkeypatch, lambda *_: pytest.fail('expected cached web result'))
    report = invoke(world, capsys, '--deepseek')
    assert report['ai_docs']['called'] == report['deferred_docs'] == report['remaining'] == 1
    assert report['ai_success'] == 0


def test_lineage_only_dispatch_persists_a_link_and_uses_a_full_slot_lease(world, capsys, monkeypatch):
    _, quote, chef, venue = ARTICLES[1]
    fid = article(world, 'eater.com', quote, rules_version=EXTRACTOR_VERSION)
    assert not cycle.extract_rows(world.conn, False)

    def lineage_model(payload, key):
        article_data = json.loads(json.loads(payload)['messages'][1]['content'])
        assert article_data['text'] == quote
        with closing(connect(str(world.db_path))) as probe:
            acquired, expires = rows(probe, "SELECT acquired_at,expires_at FROM run_lock WHERE lock_name='kg-collect'")[0]
            assert datetime.fromisoformat(expires) - datetime.fromisoformat(acquired) > timedelta(minutes=45)
        return response({'assertions': [item(quote, chef, venue)]})

    fake_models(monkeypatch, lineage_model)
    report = invoke(world, capsys, '--deepseek')
    assert report['docs'] == report['lineage_only_completed'] == 1
    assert report['first_pass_completed'] == report['ai_docs']['called'] == report['remaining'] == 0
    assert report['ai_success'] == 1
    assert 'ai_success=1' in (world.db_path.parent / 'logs/extract_drain.log').read_text()
    assert report['lineage'] == {'documents': 1, 'assertions': 1, 'source_claims': 1}
    assert rows(world.conn, 'SELECT fetch_id,quote,state FROM career_assertion') == [(fid, quote, 'source_claim')]
    assert len(rows(world.conn, 'SELECT * FROM employment')) == 1


def test_apply_records_status_evidence(world, capsys):
    branch(world.conn, 'existing-branch', '기존식당')
    pending(world, '기존식당은 11월 2일 영업을 종료했다.', PRESS[0])
    result = invoke(world, capsys)
    assert result['labels'] == {'closure': 1}
    query = 'SELECT kind,status FROM restaurant_status_event JOIN claim USING(claim_id)'
    assert rows(world.conn, query) == [('close', 'source_claim')]
    assert invoke(world, capsys)['docs'] == 0
    assert rows(world.conn, query) == [('close', 'source_claim')]


@pytest.mark.parametrize('now,until,cutoff,reason', [
    ('01:04', '01:50', None, 'outside_window'),
    ('01:05', '01:50', '01:50', None),
    ('02:05', '02:50', '02:50', None),
    ('03:05', '12:50', '06:50', None),
    ('06:49', '07:50', '06:50', None),
    ('06:50', '07:50', None, 'outside_window'),
    ('07:00', '07:50', None, 'outside_window'),
    ('08:04', '09:50', None, 'outside_window'),
    ('08:05', '08:50', '08:50', None),
    ('10:49', '11:50', '10:50', None),
    ('11:00', '11:50', None, 'outside_window'),
    ('12:04', '12:50', None, 'outside_window'),
    ('12:05', '12:50', '12:50', None),
    ('13:05', '13:50', '13:50', None),
    ('14:05', '14:05', None, 'expired'),
    ('21:45', '22:50', '21:50', None),
    ('22:00', '22:50', None, 'outside_window'),
    ('23:05', '23:50', '23:50', None),
    ('23:50', '23:59', None, 'outside_window'),
])
def test_window_clamps_to_kst_gaps(now, until, cutoff, reason):
    now = datetime.combine(datetime(2026, 12, 3), drain.until_time(now), drain.KST)
    end, why = drain.window(now, drain.until_time(until))
    assert (end.strftime('%H:%M') if end else None, why) == (cutoff, reason)


def test_cutoff_clock_keeps_time_lost_to_forward_clock_jump(monkeypatch):
    started = datetime(2026, 12, 3, 15, 5, tzinfo=drain.KST)
    civil = iter(started + timedelta(seconds=second) for second in (1, 92, 3, 0))
    monotonic = iter((101, 102, 103, 104))
    monkeypatch.setattr(drain, 'seoul_now', lambda: next(civil))
    monkeypatch.setattr(drain.time, 'monotonic', lambda: next(monotonic))
    clock = drain.cutoff_clock(started, 100)
    assert [clock() for _ in range(4)] == [101, 192, 193, 194]


def test_worker_exit_observed_at_cutoff_is_reported_as_interrupted(monkeypatch):
    monkeypatch.setattr(drain, '_reap_children', lambda: None)
    parent, child = socket.socketpair(type=socket.SOCK_SEQPACKET)
    with closing(parent), closing(child):
        pid = os.fork()
        if pid == 0:
            try:
                child.send(b'{"result":{"status":"succeeded","reason":"limit"}}')
            finally:
                os._exit(0)
        child.close()
        os.waitid(os.P_PID, pid, os.WEXITED | os.WNOWAIT)
        progress = drain._watch_worker(parent, pid, 9, 10, lambda: 10, lambda: False)
    assert progress['result'] == {'status': 'interrupted', 'reason': 'deadline'}


@pytest.mark.parametrize('which', ['daily', 'heavy', 'collect'])
def test_admission_respects_existing_locks(world, capsys, monkeypatch, which):
    w = world
    pending(w, '날씨에 대한 설명입니다.')
    if which == 'collect':
        w.conn.execute("INSERT INTO run_lock VALUES ('kg-collect','live','2026-12-03','2099-01-01')")
        w.conn.commit()
        report = invoke(w, capsys)
        assert rows(w.conn, 'SELECT owner,expires_at FROM run_lock') == [('live', '2099-01-01')]
    else:
        daily_clone = w.repo.parent / 'independent'
        subprocess.run(['git', 'init', '-q', str(daily_clone)], check=True)
        monkeypatch.setenv('KG_DAILY_REPO', str(daily_clone))
        path = (site_publish.daily_lock_path(daily_clone) if which == 'daily'
                else w.repo / 'data_store' / 'heavy_crawl.lock')
        def fail(*_args, **_kwargs):
            pytest.fail('writable database opened before admission')
        monkeypatch.setattr(drain, 'connect', fail)
        with path.open('a') as lock:
            fcntl.flock(lock, fcntl.LOCK_EX)
            report = invoke(w, capsys)
    assert report['status'] == 'skipped' and report['reason'] == f'locked_{which}'
    assert report['remaining'] == 1 and not rows(w.conn, 'SELECT * FROM daemon_run')


def test_settlement_busy_leaves_protected_request_and_committed_rules(world, monkeypatch, capsys):
    w = world
    fid = pending(w, FIRST, PRESS[0])
    real_extract = pipeline.extract_text
    owned_writers = []

    def extract(*args, **kwargs):
        rules = real_extract(*args, **kwargs)
        assert rules
        return [*rules, {**rules[0], 'extraction_id': 'extra-ambiguous', 'ambiguity': 'fixture'}]

    def settle_under_writer(payload, key):
        # This connection proves both the candidate and its deterministic evidence are already committed.
        writer = connect(str(w.db_path))
        assert rows(writer, "SELECT name_ko FROM target WHERE name_ko='김도훈'") == [('김도훈',)]
        assert rows(writer, 'SELECT fetch_id FROM extraction LIMIT 1') == [(fid,)]
        writer.execute('BEGIN IMMEDIATE')
        writer.execute("INSERT INTO run_lock VALUES ('concurrent','fixture','old','new')")
        writer.commit()
        writer.execute('BEGIN IMMEDIATE')
        owned_writers.append(writer)
        return response({'findings': []})

    monkeypatch.setattr(pipeline, 'extract_text', extract)
    fake_models(monkeypatch, settle_under_writer)
    report = invoke(w, capsys, '--deepseek')
    assert report['reason'] == 'db_busy' and report['status'] == 'deferred'
    assert report['failed_stage'] == 'extract' and not report['counts_complete']
    assert rows(w.conn, "SELECT state,units FROM ai_request") == [('unknown', 0)]
    assert rows(w.conn, 'SELECT owner FROM run_lock WHERE lock_name=?', 'concurrent') == [('fixture',)]
    assert rows(w.conn, 'SELECT status FROM daemon_run') == [('abandoned',)]
    assert not rows(w.conn, 'SELECT * FROM failure_queue')
    assert rows(w.conn, 'SELECT extracted_at FROM fetch_record WHERE fetch_id=?', fid) == [(None,)]

    def replay(*args):
        pytest.fail('replayed an ambiguous metered attempt')

    fake_models(monkeypatch, replay)
    report = invoke(w, capsys, '--deepseek')
    assert report['reason'] == 'queue_exhausted'
    assert report['ai_docs']['skipped_unknown_attempt'] == report['deferred_docs'] == 1
    assert report['ai_docs']['called'] == 0 and report['remaining'] == 1


def test_startup_busy_yields_and_next_invocation_resumes(world, capsys):
    w = world
    pending(w, '문서에 대한 일반 안내입니다.')
    w.conn.execute('BEGIN IMMEDIATE')
    try:
        result = invoke(w, capsys)
        assert result['reason'] == 'db_busy' and result['remaining'] == 1
    finally:
        w.conn.rollback()
    assert invoke(w, capsys)['remaining'] == 0


def test_reports_committed_rules_when_model_defers(world, capsys, monkeypatch):
    fid = pending(world, FIRST, PRESS[0])

    def defer(adapter, *args, **kwargs):
        adapter.defer_unknown_attempt(ProtectedReservation('transport_timeout'))
        return []

    monkeypatch.setattr(Adapters, 'extract', defer)
    fake_models(monkeypatch, lambda *_: pytest.fail('replayed a protected request'))
    report = invoke(world, capsys, '--deepseek')
    stored = dict(rows(world.conn, 'SELECT label, COUNT(*) FROM extraction WHERE fetch_id=? GROUP BY label', fid))
    assert report['status'] == 'succeeded'
    assert report['docs'] == 0 and report['deferred_docs'] == report['remaining'] == 1
    assert report['ai_docs']['skipped_unknown_attempt'] == 1
    assert report['ai_docs']['called'] == 0
    assert stored and report['labels'] == stored
    assert report['new_extractions'] == sum(stored.values())
    assert invoke(world, capsys, '--deepseek')['new_extractions'] == 0


def test_collect_lease_covers_provider_teardown(world, monkeypatch, capsys):
    provider_pid = world.repo / 'provider-pid'
    lease = world.repo / 'provider-teardown-lease'
    reap = drain._reap_children

    def stage(ctx):
        provider = subprocess.Popen([sys.executable, '-c', 'import time; time.sleep(90)'], start_new_session=True)
        provider_pid.write_text(str(provider.pid))
        return {}

    def inspect_then_reap():
        if provider_pid.exists() and Path(f'/proc/{provider_pid.read_text()}').exists():
            with closing(connect(str(world.db_path))) as conn:
                acquired, expires = rows(conn, "SELECT acquired_at,expires_at FROM run_lock WHERE lock_name='kg-collect'")[0]
            lease.write_text(str(expires > acquired))
        reap()

    monkeypatch.setitem(cycle.HANDLERS, 'gaps', stage)
    monkeypatch.setattr(drain, '_reap_children', inspect_then_reap)
    assert invoke(world, capsys)['status'] == 'succeeded'
    assert lease.read_text() == 'True'
    assert not Path(f'/proc/{provider_pid.read_text()}').exists()
    assert rows(world.conn, "SELECT expires_at FROM run_lock WHERE lock_name='kg-collect'") == [('1970-01-01T00:00:00Z',)]


@pytest.mark.parametrize('civil_time_jump', [False, True])
def test_hard_wall_reaps_separate_provider_session_and_recovers_stages(
        world, monkeypatch, capsys, civil_time_jump):
    w = world
    pending(w, '공원 안내가 도착했다.')
    cutoff = datetime(2026, 12, 3, 15, 50, tzinfo=drain.KST)
    started = time.monotonic()
    pid_file = w.repo / 'provider-pid'
    term_pids = []
    kill_pids = []
    kill = os.kill

    def elapsed():
        # On a 120-second slot the work cutoff is at 96 and forced teardown
        # starts at 118. Advance only when the worker and each signal are ready.
        if term_pids:
            return 119
        if pid_file.exists() and pid_file.stat().st_size:
            return 97
        assert time.monotonic() - started < 45, 'worker did not launch the provider'
        return 0

    def record_signal(pid, signum):
        kill(pid, signum)
        if signum == signal.SIGTERM:
            term_pids.append(pid)
        elif signum == signal.SIGKILL:
            kill_pids.append(pid)

    def stalled(ctx):
        # Simulate a native scan ignoring TERM with an already-started CLI in a separate session.
        signal.signal(signal.SIGTERM, signal.SIG_IGN)
        provider = subprocess.Popen([sys.executable, '-c', 'import time; time.sleep(90)'], start_new_session=True)
        pid_file.write_text(str(provider.pid))
        while True:
            time.sleep(90)

    with monkeypatch.context() as stuck:
        stuck.setattr(drain, 'seoul_now', lambda: cutoff - timedelta(seconds=120 - (elapsed() if civil_time_jump else 0)))
        stuck.setattr(drain, 'time', SimpleNamespace(monotonic=lambda: started + (0 if civil_time_jump else elapsed()),
                                                    sleep=time.sleep))
        stuck.setattr(drain.os, 'kill', record_signal)
        stuck.setitem(cycle.HANDLERS, 'gaps', stalled)
        report = invoke(w, capsys, code=1)
    assert len(term_pids) == 1 and term_pids[0] in kill_pids
    assert report['reason'] == 'deadline' and report['failed_stage'] == 'gaps'
    assert report['stages']['extract'] == 'done' and report['stages']['gaps'] == 'failed'
    assert report['docs'] == 1 and report['remaining'] == 0
    assert not report['counts_complete']
    assert not Path(f'/proc/{pid_file.read_text()}').exists()
    assert rows(w.conn, "SELECT expires_at FROM run_lock WHERE lock_name='kg-collect'") == [('1970-01-01T00:00:00Z',)]
    assert invoke(w, capsys)['stages'] == dict.fromkeys(drain.STAGES, 'done')


def test_supervisor_death_stops_worker_and_reaps_provider(world):
    lock_path = world.repo / 'death.lock'
    provider_pid = world.repo / 'death-provider'

    def run(send):
        provider = subprocess.Popen([sys.executable, '-c', 'import time; time.sleep(90)'], start_new_session=True)
        provider_pid.write_text(str(provider.pid))
        time.sleep(90)

    supervisor = os.fork()
    if supervisor == 0:
        try:
            with lock_path.open('a') as lock:
                fcntl.flock(lock, fcntl.LOCK_EX)
                now = time.monotonic()
                drain._supervise(run, now + 20, now + 22)
        finally:
            os._exit(0)

    try:
        until = time.monotonic() + 5
        while not provider_pid.exists() or not provider_pid.stat().st_size:
            assert time.monotonic() < until
            time.sleep(0.01)
    finally:
        os.kill(supervisor, signal.SIGKILL)
        os.waitpid(supervisor, 0)

    with lock_path.open('a') as lock:
        until = time.monotonic() + 5
        while True:
            try:
                fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
                break
            except BlockingIOError:
                assert time.monotonic() < until
                time.sleep(0.01)
        assert not Path(f'/proc/{provider_pid.read_text()}').exists()


def test_daily_repo_falls_back_to_linked_worktree(tmp_path):
    (tmp_path / '.git').write_text('gitdir: /example/worktrees/linked\n')
    assert drain.daily_repo(tmp_path, tmp_path / 'missing') == tmp_path


def test_missing_key_in_ordered_chain_is_visible(world, monkeypatch, capsys):
    monkeypatch.setattr("kg_collect.extract.needs_model", lambda record: True)
    monkeypatch.setattr(drain, "_supervise", lambda run, *args: run(lambda message: None))
    monkeypatch.setattr(drain, "_reap_children", lambda: None)
    pending(world, FIRST, PRESS[0])
    monkeypatch.setenv('KG_AI_ORDER', 'deepseek')
    monkeypatch.setenv('KG_EXTRACT_AI', 'auto')

    def factory(cls, meter):
        return cls(Client(Budget(meter), key='', fallback_key='fixture'))

    monkeypatch.setattr(Adapters, 'for_meter', classmethod(factory))
    assert cli.main(['--db', str(world.db_path), 'extract-drain', '--until', '15:50', '--deepseek']) == 0
    report = json.loads(capsys.readouterr().out)
    assert report['status'] == 'succeeded' and report['ai_docs']['failed']
    line = (world.db_path.parent / 'logs/extract_drain.log').read_text().splitlines()[-1]
    assert 'EXTRACT_DRAIN=partial reason=missing_key' in line
