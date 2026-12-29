"""Durable model request registration and token usage accounting."""
import datetime as dt
import json
from zoneinfo import ZoneInfo
from kg_ai import review_retry
from kg_collect.guard import Guard
from kg_daemon.db import utcnow


def kst_day():
    return dt.datetime.now(ZoneInfo('Asia/Seoul')).date().isoformat()


def provider_succeeded(conn, run_id):
    """Only a newly validated response advances a model lane, across all tasks and workers."""
    return conn.execute("""SELECT EXISTS(
        SELECT 1 FROM guard_lane g JOIN ai_request a ON a.request_key=g.last_committed
        WHERE g.scope=? AND a.run_id=g.scope AND a.state='done')""", (run_id,)).fetchone()[0]


class Budget:
    def __init__(self, meter, day=kst_day):
        self.meter, self.conn, self.day = meter, meter.conn, day
        self.workload = 'fresh'

    def lookup(self, key):
        return self.conn.execute('SELECT * FROM ai_request WHERE request_key=?', (key,)).fetchone()

    def cache_hit(self, key):
        self.conn.execute('UPDATE ai_request SET cache_hit_reads=cache_hit_reads+1 WHERE request_key=?', (key,))
        self.conn.execute("""INSERT INTO ai_cache_day(day,request_key,hits) VALUES (?,?,1)
            ON CONFLICT(day,request_key) DO UPDATE SET hits=hits+1""", (self.day(), key))
        self.conn.commit()

    def reserve(self, key, task, model, tokens, *, provider=None, item=None, replace_owner=None):
        if type(tokens) is not int or tokens <= 0:
            raise ValueError('invalid request size')
        with self.conn:
            self.conn.execute('SAVEPOINT model_reservation')
            if replace_owner is not None:
                # Replace the observed reservation atomically, including for correction keys.
                released = self.conn.execute("""DELETE FROM ai_request
                    WHERE request_key=? AND run_id=? AND state='unknown' AND units=0""", (key, replace_owner))
                if not released.rowcount:
                    self.conn.execute('RELEASE model_reservation')
                    return False
            cur = self.conn.execute("""INSERT INTO ai_request(request_key,run_id,day,task,model,state,units,
                  reserved_tokens,created_at,workload,provider) VALUES (?,?,?,?,?,'unknown',0,?,?,?,?)
                  ON CONFLICT(request_key) DO NOTHING""",
                  (key, self.meter.run_id, self.day(), task, model, tokens, utcnow(), self.workload, provider))
            if not cur.rowcount:
                self.conn.execute('RELEASE model_reservation')
                return False
            if item:
                guard = Guard(self.conn, self.meter.run_id, 'model:' + task)
                if not guard.attempt(item) and not (task == review_retry.TASK and review_retry.claim(self.conn, item)):
                    self.conn.execute('ROLLBACK TO model_reservation')
                    self.conn.execute('RELEASE model_reservation')
                    return None
            self.conn.execute('RELEASE model_reservation')
        return True

    def settle(self, key, usage, result=None, error=None, *, item=None):
        c, m = self.conn, self.meter
        units = usage['total_tokens'] / 1000 * m.unit_costs['llm_tokens_k']
        with c:
            # A CLI response can arrive after another run has taken over its request key.
            row = c.execute("""UPDATE ai_request SET state=?,units=?,prompt_tokens=?,completion_tokens=?,
                            cache_tokens=?,result_json=?,error=?
                            WHERE request_key=? AND run_id=? AND state='unknown'
                            RETURNING workload,task,provider""",
                            ('failed' if error else 'done', units, usage['prompt_tokens'], usage['completion_tokens'],
                             usage.get('prompt_cache_hit_tokens', 0), json.dumps(result, ensure_ascii=False)
                             if result is not None else None, error, key, m.run_id)).fetchone()
            if not row:
                return False
            if item and error is None:
                Guard(c, m.run_id, row['provider'] + ':' + row['task']).progress(key)
                Guard(c, m.run_id, 'model:' + row['task']).complete(item)
                if row['task'] == review_retry.TASK:
                    review_retry.recovered(c, item)
            c.execute('INSERT INTO cost_ledger(run_id,stage,kind,units,at) VALUES (?,?,?,?,?)',
                      (m.run_id, m.stage or '?', 'llm_tokens_k', units, utcnow()))
            c.execute('UPDATE daemon_run SET cost_used_units=cost_used_units+? WHERE run_id=?', (units, m.run_id))
            c.execute('INSERT INTO budget_ledger(cycle_id,pool,kind,units,at) VALUES (?,?,?,?,?)',
                      (m.run_id, 'refresh' if row['workload'] == 'recheck' else 'discovery', 'llm_tokens_k', units, utcnow()))
        m.used = c.execute('SELECT cost_used_units FROM daemon_run WHERE run_id=?', (m.run_id,)).fetchone()[0]
        return True

    def _refund(self, task, item):
        # A due review retry also advanced the backoff schedule. Restore both
        # counters in the same transaction as the owner-checked reservation.
        if task != review_retry.TASK or not review_retry.refund(self.conn, item):
            Guard(self.conn, self.meter.run_id, 'model:' + task).defer(item)

    def defer(self, key, task, item):
        """Undo a reservation when the caller proved that transport never started."""
        with self.conn:
            removed = self.conn.execute("""DELETE FROM ai_request
                WHERE request_key=? AND run_id=? AND state='unknown' AND units=0""",
                (key, self.meter.run_id))
            if removed.rowcount and item:
                self._refund(task, item)

    def fail(self, key, code, *, refund_item=None):
        with self.conn:
            row = self.conn.execute("""UPDATE ai_request SET error=?
                WHERE request_key=? AND run_id=? AND state='unknown' AND error IS NULL
                RETURNING task""", (code, key, self.meter.run_id)).fetchone()
            if row and refund_item:
                self._refund(row['task'], refund_item)
            return row is not None
