"""Decide whether a heavy-crawl block was missed and should be started now (catch-up).

The box can be paused for hours (12/7 13:40-19:30 and 20:30-00:30 KST): cron does not run jobs whose
minute passed while the box was frozen, so the 22:00 and 00:00 heavy slots left no trace at all.
A frequent cron tick calls `heavy_crawl.sh catchup`; it starts the current block only when that block
has no run recorded since its scheduled start and the block is not already over.

Prints shell words:  RUN <until HH:MM> <block> [--optional]  |  RUN <until HH:MM> catchup <missed slot YYYYMMDDHHMM>
                     |  SKIP <reason>
Out of every block window the decision uses the last successful ('stopped:*') heavy run: if the latest scheduled
slot ended without one, one catch-up block runs as soon as possible (at most 3h, ending 10 min before the next
slot). scripts/heavy_crawl.sh records each out-of-window catch-up attempt in a stamp file per missed slot, so a
missed period gets at most one catch-up even when that run crashes before writing its run row.
"""
import datetime as dt
import os
import sqlite3
import sys
import time

KST = dt.timezone(dt.timedelta(hours=9))
# (block, start HH:MM, until HH:MM, optional) — must mirror scripts/heavy_crawl.crontab
BLOCKS = (
    ('night', (0, 0), '02:59', False),
    ('midday', (11, 0), '13:59', False),
    ('evening', (22, 0), '23:59', True),
)
MIN_REMAINING_SEC = 15 * 60     # do not start a catch-up with less than this left in the block
GRACE_SEC = 5 * 60              # give the on-time cron slot a few minutes before calling it missed


def _hm(day: dt.datetime, hm) -> dt.datetime:
    return day.replace(hour=hm[0], minute=hm[1], second=0, microsecond=0)


def current_block(now: dt.datetime):
    for block, start, until, optional in BLOCKS:
        s = _hm(now, start)
        eh, em = map(int, until.split(':'))
        e = _hm(now, (eh, em))
        if s <= now < e:
            return block, s, e, until, optional
    return None


def block_ran(queue_db: str, block: str, since: float) -> bool:
    if not os.path.exists(queue_db):
        return False
    try:
        q = sqlite3.connect(f'file:{queue_db}?mode=ro', uri=True, timeout=5)
        try:
            row = q.execute('SELECT 1 FROM run WHERE block=? AND started>=? LIMIT 1', (block, since)).fetchone()
        finally:
            q.close()
        return row is not None
    except sqlite3.Error:
        return False


MISSED_CATCHUP_MAX_SEC = 3 * 3600   # length of one out-of-window catch-up (night/midday block length)
NEXT_SLOT_MARGIN_SEC = 10 * 60      # stop an out-of-window catch-up before the next scheduled slot


def scheduled_slots(now: dt.datetime):
    """Scheduled slot starts (KST) over yesterday and today, oldest first."""
    out = []
    for d in (-1, 0, 1):
        day = now + dt.timedelta(days=d)
        for block, start, until, optional in BLOCKS:
            out.append((_hm(day, start), block, until, optional))
    return sorted(out)


def last_successful_end(queue_db: str):
    """Finish time of the latest heavy run that completed normally ('stopped:*'), else None."""
    if not os.path.exists(queue_db):
        return None
    try:
        q = sqlite3.connect(f'file:{queue_db}?mode=ro', uri=True, timeout=5)
        try:
            row = q.execute("SELECT MAX(ended) FROM run WHERE outcome LIKE 'stopped:%' AND ended IS NOT NULL").fetchone()
        finally:
            q.close()
        return row[0] if row else None
    except sqlite3.Error:
        return None


def any_run_since(queue_db: str, since: float) -> bool:
    if not os.path.exists(queue_db):
        return False
    try:
        q = sqlite3.connect(f'file:{queue_db}?mode=ro', uri=True, timeout=5)
        try:
            row = q.execute('SELECT 1 FROM run WHERE started>=? LIMIT 1', (since,)).fetchone()
        finally:
            q.close()
        return row is not None
    except sqlite3.Error:
        return False


def missed_period(now: dt.datetime, queue_db: str):
    """Out-of-window catch-up: the latest scheduled slot already ended without a successful heavy run
    since its start, and no run of any kind (including a previous catch-up) happened since then.
    -> 'RUN <until> catchup' | 'SKIP ...'"""
    slots = scheduled_slots(now)
    ended = []
    for s, block, until, optional in slots:
        eh, em = map(int, until.split(':'))
        e = _hm(s, (eh, em))
        if e <= now:
            ended.append((s, e, block))
    if not ended:
        return 'SKIP outside_blocks'
    s, e, block = ended[-1]
    ok_end = last_successful_end(queue_db)
    if ok_end is not None and ok_end >= s.timestamp():
        return f'SKIP last_block_ok block={block}'
    if any_run_since(queue_db, s.timestamp()):
        return f'SKIP already_caught_up block={block}'   # one catch-up per missed period
    nxt = [x for x, *_ in slots if x > now]
    stop = now + dt.timedelta(seconds=MISSED_CATCHUP_MAX_SEC)
    if nxt:
        stop = min(stop, nxt[0] - dt.timedelta(seconds=NEXT_SLOT_MARGIN_SEC))
    if (stop - now).total_seconds() < MIN_REMAINING_SEC:
        return f'SKIP next_slot_soon block={block}'
    return f'RUN {stop.strftime("%H:%M")} catchup {s.strftime("%Y%m%d%H%M")}'


def decide(now_ts: float, queue_db: str) -> str:
    now = dt.datetime.fromtimestamp(now_ts, KST)
    cur = current_block(now)
    if not cur:
        return missed_period(now, queue_db)
    if not cur:
        return 'SKIP outside_blocks'
    block, start, end, until, optional = cur
    if (now - start).total_seconds() < GRACE_SEC:
        return f'SKIP grace block={block}'
    if (end - now).total_seconds() < MIN_REMAINING_SEC:
        return f'SKIP block_nearly_over block={block}'
    if block_ran(queue_db, block, start.timestamp()):
        return f'SKIP already_ran block={block}'
    return f'RUN {until} {block}' + (' --optional' if optional else '')


def main(argv=None) -> int:
    argv = sys.argv[1:] if argv is None else argv
    queue_db = argv[0] if argv else os.path.join(os.environ.get('KG_HOME', '/workspace/kitchen-genome'), 'data_store', 'heavy_queue.db')
    print(decide(time.time(), queue_db))
    return 0


if __name__ == '__main__':
    sys.exit(main())
