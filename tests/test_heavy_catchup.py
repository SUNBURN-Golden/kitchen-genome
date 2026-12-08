import datetime as dt
import sqlite3
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'daemon'))
from kg_collect import heavy_catchup as h  # noqa: E402

KST = h.KST


def ts(s):
    return dt.datetime.fromisoformat(s).replace(tzinfo=KST).timestamp()


def queue(tmp_path, runs=()):
    p = tmp_path / f'q{len(list(tmp_path.iterdir()))}.db'
    q = sqlite3.connect(p)
    q.execute('CREATE TABLE run(run_id TEXT PRIMARY KEY, started REAL, ended REAL, block TEXT, outcome TEXT, stats TEXT)')
    for i, (block, started) in enumerate(runs):
        q.execute('INSERT INTO run VALUES (?,?,?,?,?,?)', (f'hv_{i}', ts(started), ts(started) + 60, block, 'stopped:deadline', '{}'))
    q.commit()
    q.close()
    return str(p)


def test_missed_night_slot_is_caught_up(tmp_path):
    # 12/8 00:30: the box resumed after being paused across 00:00; no night run recorded.
    assert h.decide(ts('2026-12-08 00:30'), queue(tmp_path)) == 'RUN 02:59 night'


def test_missed_evening_slot_keeps_optional_flag(tmp_path):
    assert h.decide(ts('2026-12-07 22:15'), queue(tmp_path)) == 'RUN 23:59 evening --optional'


def test_block_that_already_ran_is_not_repeated(tmp_path):
    assert h.decide(ts('2026-12-08 01:00'), queue(tmp_path, [('night', '2026-12-08 00:00')])) == 'SKIP already_ran block=night'
    # yesterday's night run does not count for today's block
    assert h.decide(ts('2026-12-08 01:00'), queue(tmp_path, [('night', '2026-12-07 00:00')])) == 'RUN 02:59 night'


def test_grace_and_nearly_over_and_outside(tmp_path):
    q = queue(tmp_path)
    assert h.decide(ts('2026-12-08 00:02'), q).startswith('SKIP grace')
    assert h.decide(ts('2026-12-08 02:50'), q).startswith('SKIP block_nearly_over')
    # Outside block windows a fully missed slot is now caught up (one catch-up per missed slot).
    assert h.decide(ts('2026-12-08 09:40'), q) == 'RUN 10:50 catchup 202612080000'
    assert h.decide(ts('2026-12-08 23:58'), q) == 'RUN 23:59 evening --optional'
    assert h.decide(ts('2026-12-08 23:59'), q) == 'SKIP next_slot_soon block=evening'


def test_missing_queue_db_counts_as_not_run(tmp_path):
    assert h.decide(ts('2026-12-08 11:30'), str(tmp_path / 'nope.db')) == 'RUN 13:59 midday'
