"""Decide whether a heavy-crawl block was missed and should be started now (catch-up).

The box can be paused for hours (12/7 13:40-19:30 and 20:30-00:30 KST): cron does not run jobs whose
minute passed while the box was frozen, so the 22:00 and 00:00 heavy slots left no trace at all.
A frequent cron tick calls `heavy_crawl.sh catchup`; it starts the current block only when that block
has no run recorded since its scheduled start and the block is not already over.

Prints shell words:  RUN <until HH:MM> <block> [--optional]   |   SKIP <reason>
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


def decide(now_ts: float, queue_db: str) -> str:
    now = dt.datetime.fromtimestamp(now_ts, KST)
    cur = current_block(now)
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
