"""Collection review stage: open ai_inference findings are reviewed and either published or closed.

Owner decision 2026-11-09: AI findings must not pile up as pending. Each open finding is
checked deterministically first (stored source text, verbatim quote, names present), then
reviewed by the configured collection model. Approved findings
are written to data/seed.json under `ai_reviewed` on the matching restaurant/kitchen (or the
top-level `ai_reviewed_unlinked` list) with the source URL and an 'AI 검토' badge. Every
decision is appended to data/ai_review_log.jsonl; scripts/ai_review_rollback.py undoes it.
Rejected findings are closed (review_queue.state='dismissed') with the reason.

Approved career quotes also supply evidence to the G3 career projection.
"""
import argparse
from collections import deque
from concurrent.futures import FIRST_COMPLETED, ThreadPoolExecutor, wait
from contextlib import closing
from copy import deepcopy
import datetime as dt
import json
import os
import re
import sqlite3
import subprocess
import sys
import time
import unicodedata

from kg_ai import promotion, review_retry
from kg_ai.article import article_key, source, digest
from kg_ai.balance import PAUSES
from kg_collect.entertainment import entertainment_reason
from kg_collect.rawstore import raw_exists, read_raw_text
from kg_ai.budget import Budget
from kg_ai.deepseek import PROVIDER_BLOCKS, RETRYABLE, Client, DeepSeekError, MAX_INPUT_BYTES
from kg_collect.global_queue import write
from kg_collect.site_publish import atomic_json, seed_lock
from kg_collect.targets import Gazetteer, eligibility, load_seed_targets
from kg_daemon.db import ROOT, connect, db_busy_error, migrate, new_id, utcnow
from kg_daemon.runner import CostMeter

_CRAWLER = os.path.join(ROOT, 'crawler')
if _CRAWLER not in sys.path:
    sys.path.insert(0, _CRAWLER)
from privacy_filter import sanitize_before_store  # noqa: E402

TASK = review_retry.TASK
DAEMON = 'kg-ai-review'
BADGE = 'AI 검토'
MAX_BATCH = 8
CONTEXT = 160
MAX_OCC = 3
LABEL_KO = {'career': '경력', 'employment_claim': '근무', 'opening': '오픈', 'closure': '폐업', 'relocation': '이전',
            'rename': '이름 변경', 'menu': '메뉴', 'collab': '협업', 'mentorship_claim': '사사'}
# Stop starting calls early so delivery and reconciliation can finish before the shell timeout.
BUDGET_SEC = float(os.environ.get('KG_AI_REVIEW_BUDGET_SEC', '480'))
CALL_RESERVE_SEC = float(os.environ.get('KG_AI_REVIEW_CALL_RESERVE_SEC', '120'))
BUDGET_STOPS = {'time_budget', 'deadline'}
UNIT_COSTS = {'http_request': 1.0, 'llm_tokens_k': 0.5, 'db_write': 0.0}
INSTRUCTION = (
    'You review machine-extracted culinary findings before they are published on a Korean chef-lineage site. '
    'Read the shared article context first. Input: {"url","published_at","findings":[{"id","label","chef_text","restaurant_text","org_text","role_text","date_text","quote","occurrences":[Unicode offsets for every quote occurrence in the shared article text],"site_record"}]}. '
    'For EACH finding return {"id","decision":"approve"|"reject","reason":"short English reason"}. Output exactly {"reviews":[...]} with one entry per input id. '
    'Approve ONLY when ALL hold: (1) the excerpts show the quote states this finding about real people and real restaurants '
    '(reject TV drama, film, novel, game, fictional characters, actors playing roles, or competition-show mock restaurants); '
    '(2) every given field (chef_text, restaurant_text, org_text, role_text, date_text) is supported by the excerpt and attached to the right person and place '
    '(reject when the role, chef, or restaurant belongs to a different sentence, person, or place); '
    '(3) the label fits what the quote says (opening means a restaurant opened, closure means it actually closed, collab is a real collaboration, '
    'menu is a dish/menu/program of that restaurant, employment_claim/career is a real job at that place); planned, rumoured, or "near closure" is not closure; '
    '(4) when the quote occurs more than once, every occurrence supports the same claim; '
    '(5) compare site_record with source dates: an explicit dated later closure, relocation or chef change may supersede an older record. Reject undated, ambiguous, speculative or conflicting changes. Approval annotates rather than overwrites the record. '
    'Shared employment is not mentorship. Judge only from the supplied text; never use outside knowledge to add facts. Reject when unsure.'
)


def kst_now():
    return dt.datetime.now(dt.timezone(dt.timedelta(hours=9))).strftime('%Y-%m-%dT%H:%M:%S+09:00')


def _norm(s):
    return re.sub(r'\s+', '', unicodedata.normalize('NFC', s or '')).casefold()


def source_text(raw_dir, text_ref):
    """The text the extractor validated offsets against: NFC(sanitize(raw[:12000])); also the full raw text."""
    if not text_ref:
        return None, None
    path = os.path.join(raw_dir, text_ref)
    if not raw_exists(path):
        return None, None
    raw = read_raw_text(path)
    clean, _ = sanitize_before_store(raw[:12000])
    full, _ = sanitize_before_store(raw)
    return unicodedata.normalize('NFC', clean or ''), unicodedata.normalize('NFC', full or '')


def occurrences(text, quote, limit=None):
    out, pos = [], 0
    while limit is None or len(out) < limit:
        i = text.find(quote, pos)
        if i < 0:
            break
        out.append(i)
        pos = i + 1
    return out


def context_windows(text, intervals):
    merged = []
    for start, end in sorted(intervals):
        if merged and start <= merged[-1][1]:
            merged[-1] = (merged[-1][0], max(end, merged[-1][1]))
        else:
            merged.append((start, end))
    return '\n[…]\n'.join(text[a:b] for a, b in merged), merged


def precheck(f, text):
    """Deterministic gate. Returns (reject_reason | None, [occurrence excerpts])."""
    if text is None:
        return 'source_unavailable: stored source text missing', []
    q = f['quote'] or ''
    if f['label'] not in LABEL_KO:
        return 'label_invalid', []
    occ = occurrences(text, q)
    if not q or not occ:
        return 'quote_not_in_source: quote is not verbatim in the stored source', []
    for k in ('chef_text', 'restaurant_text', 'org_text', 'role_text'):
        if f.get(k) and f[k].casefold() not in text.casefold():
            return f'name_absent: {k} not in source', []
    if f.get('date_text') and f['date_text'] not in text:
        return 'date_not_verbatim: date not in source', []
    return None, [text[max(0, i - CONTEXT): i + len(q) + CONTEXT] for i in occ[:MAX_OCC]]


class Site:
    """Matches a finding to a published seed restaurant/kitchen. Exact (whitespace/case-folded) names only."""

    def __init__(self, seed):
        self.seed = seed
        self.by_name = {}
        for k in seed.get('kitchens', []):
            for n in (k.get('name'), k.get('en'), k.get('name_en')):
                if n:
                    self.by_name.setdefault(_norm(n), []).append(('kitchen', k))
        for r in seed.get('restaurants', []):
            for n in [r.get('name'), r.get('name_en')] + list(r.get('prev_names') or []):
                if n:
                    self.by_name.setdefault(_norm(n), []).append(('restaurant', r))
        self.by_chef = {}
        for r in seed.get('restaurants', []):
            if r.get('chef'):
                self.by_chef.setdefault(_norm(r['chef']), []).append(('restaurant', r))

    def match(self, f):
        for key in ('restaurant_text', 'org_text'):
            hits = {id(x[1]): x for x in self.by_name.get(_norm(f.get(key)), [])} if f.get(key) else {}
            if len(hits) == 1:
                return next(iter(hits.values()))
            rest = [x for x in hits.values() if x[0] == 'restaurant']
            if len(rest) == 1:                    # a kitchen and its own restaurant page share the name: the restaurant page carries it
                return rest[0]
        if f.get('chef_text') and not f.get('restaurant_text'):
            hits = self.by_chef.get(_norm(f['chef_text']), [])
            if len(hits) == 1:
                return hits[0]
        return None

    @staticmethod
    def record(m):
        if not m:
            return None
        kind, x = m
        keys = ('id', 'name', 'name_en', 'en', 'chef', 'role', 'kitchen', 'opened', 'closed_at', 'area', 'cuisine', 'michelin')
        rec = {k: x[k] for k in keys if x.get(k) not in (None, '')}
        rec['kind'] = kind
        if x.get('chef_career'):
            rec['chef_career'] = [c.get('text') for c in x['chef_career']][:6]
        return rec


def validate_reviews(ids):
    def check(obj):
        if not isinstance(obj, dict) or set(obj) != {'reviews'} or not isinstance(obj.get('reviews'), list) or len(obj['reviews']) > MAX_BATCH:
            raise ValueError()
        out = {}
        for r in obj['reviews']:
            if not isinstance(r, dict) or set(r) != {'id','decision','reason'} or r.get('id') not in ids or r['id'] in out:
                raise ValueError()
            if r.get('decision') not in ('approve', 'reject') or not isinstance(r.get('reason'), str):
                raise ValueError()
            out[r['id']] = {'decision': r['decision'], 'reason': re.sub(r'[\x00-\x1f]', ' ', r['reason'])[:200]}
        if set(out) != set(ids):
            raise ValueError()
        return out
    return check


def open_items(conn):
    """Open ai_inference extraction reviews (oldest first) joined with their source fetch."""
    items = [dict(r) for r in conn.execute("""SELECT q.review_id, q.created_at q_created, e.*, f.text_ref, f.url fetch_url FROM review_queue q
                           JOIN extraction e ON e.extraction_id=q.subject_id LEFT JOIN fetch_record f ON f.fetch_id=e.fetch_id
                           WHERE q.reason='ai_inference' AND q.subject_type='extraction' AND q.state='open'
                           ORDER BY CASE e.workload WHEN 'fresh' THEN 0 ELSE 1 END,q.created_at,q.rowid""").fetchall()]
    for row in conn.execute("""SELECT q.review_id,q.created_at q_created,c.*,d.raw_ref,d.canonical_url,d.url,d.published_at
                              FROM review_queue q JOIN candidate_fact c ON c.candidate_id=q.subject_id
                              LEFT JOIN document d USING(document_id)
                              WHERE q.reason='ai_inference' AND q.subject_type='candidate_fact' AND q.state='open'
                              AND NOT EXISTS (SELECT 1 FROM review_queue x WHERE x.reason='ai_inference' AND x.subject_type='extraction'
                                AND x.subject_id=json_extract(c.evidence_json,'$.locator.extraction_id')
                                AND (x.state='open' OR json_extract(x.payload_json,'$.ai_review.decision') IS NOT NULL))""").fetchall():
        r = dict(row)
        p, ev = json.loads(r['payload_json']), json.loads(r['evidence_json'])
        f = {k: p.get(k) for k in ('chef_text','restaurant_text','org_text','role_text','date_text')}
        f.update({'review_id':r['review_id'],'q_created':r['q_created'],'candidate_id':r['candidate_id'],
                  'extraction_id':r['candidate_id'],'fetch_id':r['document_id'],'canonical_url':r['canonical_url'] or ev.get('source_url'),
                  'published_at':r['published_at'],'label':p.get('label',r['fact_type']), 'quote':ev.get('quote'),
                  'text_ref':None,'_document_ref':r['raw_ref'],'workload':p.get('workload','fresh')})
        items.append(f)
    return sorted(items, key=lambda f:(f['workload'] != 'fresh',f['q_created'],f['extraction_id']))


def _close(conn, review_id, decision, reason, meta, now, *, delivery=None):
    row = conn.execute("SELECT payload_json FROM review_queue WHERE review_id=? AND state='open'", (review_id,)).fetchone()
    if row is None:
        return False
    p = json.loads(row['payload_json'] or '{}')
    p['ai_review'] = {'decision': decision, 'reason': reason, 'at': now, **({'model_meta': meta} if meta else {})}
    if delivery:
        p['ai_review']['delivery'] = delivery
    cur = conn.execute('UPDATE review_queue SET state=?, resolved_at=?, payload_json=? WHERE review_id=? AND state=\'open\'',
                       ('resolved' if decision == 'approve' else 'dismissed', now, json.dumps(p, ensure_ascii=False, sort_keys=True), review_id))
    return cur.rowcount == 1


def close_linked_candidates(conn, now):
    """candidate_fact ai_inference reviews follow the decision already taken on their source extraction."""
    n = 0
    for r in conn.execute("""SELECT q.review_id, c.candidate_id, json_extract(c.evidence_json,'$.locator.extraction_id') ext FROM review_queue q
                             JOIN candidate_fact c ON c.candidate_id=q.subject_id
                             WHERE q.reason='ai_inference' AND q.subject_type='candidate_fact' AND q.state='open'""").fetchall():
        if not r['ext']:
            continue
        src = conn.execute("""SELECT state, json_extract(payload_json,'$.ai_review.decision') d, json_extract(payload_json,'$.ai_review.reason') why
                              FROM review_queue WHERE reason='ai_inference' AND subject_type='extraction' AND subject_id=?""", (r['ext'],)).fetchone()
        if not src or not src['d']:
            continue
        if not _close(conn, r['review_id'], src['d'], f"follows extraction {r['ext']}: {src['why']}", None, now):
            continue
        if src['d'] == 'reject':
            conn.execute("UPDATE candidate_fact SET resolution='rejected' WHERE candidate_id=?", (r['candidate_id'],))
        n += 1
    conn.commit()
    return n


def annotation(f, review_id, now):
    return {'label': f['label'], 'label_ko': LABEL_KO.get(f['label'], f['label']), 'quote': f['quote'], 'src': f['canonical_url'],
            'date': f['published_at'], 'chef': f['chef_text'], 'restaurant': f['restaurant_text'] or f['org_text'],
            'provenance': 'ai_reviewed', 'badge': BADGE, 'extraction_id': f['extraction_id'], 'review_id': review_id, 'reviewed_at': now}


def _annotation_targets(seed):
    return {rid: f'{kind[:-1]}:{holder["id"]}' if kind else 'unlinked'
            for kind, holder, entry in promotion.annotations(seed)
            if (rid := promotion._identifier(entry.get('review_id')))}


def _publish_match(site, entry):
    venue = entry['restaurant']
    blocked = venue and (promotion._venue_reason(venue) or promotion._venue_tail_reason(
        entry.get('quote') or '', venue, other=entry.get('chef')))
    return None if blocked else site.match({
        'restaurant_text': venue, 'chef_text': entry['chef']})


def _target(match):
    return f'{match[0]}:{match[1]["id"]}' if match else 'unlinked'


def publish(seed, site, entry, targets=None, *, reviewed_target=None):
    """Append the reviewed quote once per review, preserving independent proofs."""
    if targets is None:
        targets = _annotation_targets(seed)
    rid = entry['review_id']
    if rid in targets:
        return targets[rid], False
    match = _publish_match(site, entry)
    target = _target(match)
    # An hourly decision can outlive a change to the seed's name or alias mapping.
    if reviewed_target is not None and reviewed_target != target:
        entry = {**entry, 'reviewed_target': reviewed_target}
        match, target = None, 'unlinked'
    if match:
        lst = match[1].setdefault('ai_reviewed', [])
    else:
        lst = seed.setdefault('ai_reviewed_unlinked', [])
    lst.append(entry)
    targets[rid] = target
    return target, True


PENDING_DELIVERIES = """SELECT review_id,payload_json FROM review_queue
    WHERE reason='ai_inference' AND json_type(payload_json,'$.ai_review.delivery')='object' ORDER BY rowid"""


def _repair_audit_tail(path):
    try:
        audit = open(path, 'r+b')
    except FileNotFoundError:
        return
    with audit:
        end = audit.seek(0, os.SEEK_END)
        if not end:
            return
        audit.seek(end - 1)
        if audit.read(1) == b'\n':
            return
        start = end
        while start:
            offset = max(0, start - 4096)
            audit.seek(offset)
            newline = audit.read(start - offset).rfind(b'\n')
            start = offset
            if newline >= 0:
                start += newline + 1
                break
        audit.seek(start)
        try:
            valid = isinstance(json.loads(audit.read()), dict)
        except (UnicodeError, ValueError):
            valid = False
        if valid:
            audit.write(b'\n')
        else:
            audit.truncate(start)
        audit.flush()
        os.fsync(audit.fileno())


def _finish_delivery(conn, seed, seed_path, log_path, raw_dir, stats, now, *, managed=False):
    _repair_audit_tail(log_path)
    prior = deepcopy(seed)
    audit = {(row.get('action'), row.get('review_id')): row for row in promotion.audit_rows(log_path)}
    denied = {rid for action, rid in audit if action == 'rollback'}
    denied.update(seed.get(promotion.KEY, {}).get('withdrawn', ()))
    pending = []
    site = Site(seed)
    targets = _annotation_targets(seed)
    if managed:
        with conn:
            conn.execute("""UPDATE review_queue SET payload_json=json_set(payload_json,'$.ai_review.delivery.crawl_managed',json('true'))
                WHERE reason='ai_inference' AND json_type(payload_json,'$.ai_review.delivery')='object'
                AND json_type(payload_json,'$.ai_review.delivery.crawl_managed') IS NULL""")
    for row in conn.execute(PENDING_DELIVERIES):
        delivery = json.loads(row['payload_json'])['ai_review']['delivery']
        if not managed and delivery.get('crawl_managed'):
            continue
        review_id = row['review_id']
        rec = delivery['audit']
        entry = delivery.get('entry')
        if entry and review_id not in denied:
            rec['target'], added = publish(seed, site, entry, targets, reviewed_target=delivery.get('reviewed_target'))
            rec['published'] = added or (rec['action'], review_id) not in audit
            stats['published'] += int(added)
        pending.append((rec, review_id))
    with write(conn):
        stats['promoted'] += promotion.backfill(conn, seed, raw_dir, log_path, now)
        stats['promotion_skips'] = promotion.skip_histogram(conn)
    stats['unlinked_remaining'] = len(seed.get('ai_reviewed_unlinked', ()))
    if seed != prior:
        atomic_json(seed_path, seed)
    if pending:
        targets = _annotation_targets(seed)
    for rec, review_id in pending:
        if (rec['action'], review_id) not in audit and review_id not in denied:
            if rec['action'] == 'approve' and review_id in targets:
                rec['target'] = targets[review_id]
            append_log(log_path, rec)
    if not managed:
        with conn:
            conn.executemany("UPDATE review_queue SET payload_json=json_remove(payload_json,'$.ai_review.delivery') WHERE review_id=?",
                             ((review_id,) for _, review_id in pending))


def acknowledge_deliveries(conn, seed, audit):
    """Clear only pending decisions represented by the committed crawl artifacts."""
    targets = _annotation_targets(seed)
    committed = {(row.get('review_id'), row.get('action'), row.get('at')) for row in audit}
    denied = {rid for rid, action, _ in committed if action == 'rollback'}
    denied.update(seed.get(promotion.KEY, {}).get('withdrawn', ()))
    cleared = []
    for row in conn.execute(PENDING_DELIVERIES):
        rid, payload = row['review_id'], row['payload_json']
        delivery = json.loads(payload)['ai_review']['delivery']
        if not delivery.get('crawl_managed'):
            continue
        rec = delivery['audit']
        if rid in denied or ((rid, rec['action'], rec['at']) in committed
                             and (rec['action'] != 'approve' or rid in targets)):
            cleared.append((rid, payload))
    with conn:
        conn.executemany("""UPDATE review_queue SET payload_json=json_remove(payload_json,'$.ai_review.delivery')
                            WHERE review_id=? AND payload_json=?""", cleared)


def append_log(path, rec):
    with open(path, 'a', encoding='utf-8') as fh:
        fh.write(json.dumps(rec, ensure_ascii=False, sort_keys=True) + '\n')
        fh.flush()
        os.fsync(fh.fileno())


def close_orphaned_runs(conn):
    """Review runs under the seed lock, so any other 'running' review row is a dead process
    (the daily timeout's SIGKILL leaves no closer). Mark it 'abandoned' so its unsettled
    subscription-backup reservations become retryable."""
    cur = conn.execute("UPDATE daemon_run SET status='abandoned', finished_at=? WHERE daemon=? AND status='running'",
                       (utcnow(), DAEMON))
    conn.commit()
    return cur.rowcount


def _start_run(conn, trigger):
    rid = new_id('run')
    conn.execute('INSERT INTO daemon_run(run_id,daemon,status,trigger,cost_cap_units,started_at) VALUES (?,?,?,?,?,?)',
                 (rid, DAEMON, 'running', trigger, 0, utcnow()))
    conn.commit()
    return rid


def empty_stats():
    stats = {'approved': 0, 'rejected': 0, 'published': 0, 'prechecked_rejects': 0, 'calls': 0, 'stopped': None, 'candidates_closed': 0, 'skipped_no_targets': 0, 'skipped_entertainment': 0, 'skipped_balance': 0, 'considered': 0, 'eligible': 0}
    stats.update(promoted=0, unlinked_remaining=0, failed=0)
    return stats


def remaining_reviews(conn):
    return conn.execute("SELECT COUNT(*) FROM review_queue WHERE reason='ai_inference' AND state='open'").fetchone()[0]


def _remaining_stats(conn, stats):
    stats['remaining'] = remaining_reviews(conn)
    stats['unreviewed_candidate_findings'] = conn.execute("SELECT COUNT(*) FROM review_queue WHERE reason='ai_inference' AND subject_type='candidate_fact' AND state='open'").fetchone()[0]
    stats['reason'] = stats['stopped'] or 'none'


def review(conn, seed_path, log_path, raw_dir, *, client=None, limit=None, budget_sec=None, clock=time.monotonic,
           workers=1, seed=None, deferred=False, managed=False, delivery_only=False, codex=False, owner='daily',
           deadline=None, call_reserve=CALL_RESERVE_SEC, write_phase=lambda: None, checkpoint=lambda stats: None,
           tail_expired=None):
    from kg_collect.recheck import reconcile

    now = utcnow()
    if deadline is None:
        budget_sec = BUDGET_SEC if budget_sec is None else budget_sec
        deadline = clock() + budget_sec if budget_sec and budget_sec > 0 else None
    stats = empty_stats()
    write_phase()
    stats['orphaned_runs_closed'] = close_orphaned_runs(conn)
    if seed is None:
        with open(seed_path, encoding='utf-8') as stream:
            seed = json.load(stream)
    stats['candidates_closed'] += close_linked_candidates(conn, now)
    if not deferred:
        _finish_delivery(conn, seed, seed_path, log_path, raw_dir, stats, now, managed=managed)
    items = [] if delivery_only else open_items(conn)
    if limit:
        items = items[:limit]
    if not items:
        write_phase()
        reconcile(conn, expired=tail_expired)
        _remaining_stats(conn, stats)
        return stats
    site = Site(seed)
    write_phase()
    load_seed_targets(conn, seed)
    gaz = Gazetteer(conn)
    run_id = stats['run_id'] = _start_run(conn, owner)
    checkpoint(stats)
    meter = CostMeter(conn, run_id, UNIT_COSTS)
    meter.stage = 'ai_review'
    if client is None:
        route = {'key': '', 'fallback_provider': 'sol'} if codex else {}
        client = Client(Budget(meter), deadline=deadline, clock=clock, **route)
    else:
        client.budget.meter, client.budget.conn = meter, conn
    concurrent = deferred or managed or workers > 1
    if concurrent:
        client.deadline = deadline
        client.deadline_clock = clock
        client.before_dispatch = lambda task, provider: write_phase()

    def decide(decisions, meta):
        write_phase()
        ts = utcnow()
        at_kst = kst_now()
        committed = []
        with write(conn):
            write_phase()
            for f, decision, reason in decisions:
                rec = {'at': ts, 'at_kst': at_kst, 'action': decision, 'review_id': f['review_id'], 'extraction_id': f['extraction_id'],
                       'label': f['label'], 'quote': sanitize_before_store(f['quote'] or '')[0], 'src': f['canonical_url'], 'reason': reason, 'model_meta': meta}
                delivery = {'audit': rec}
                if deferred or managed:
                    delivery['crawl_managed'] = True
                if decision == 'approve':
                    entry = delivery['entry'] = annotation(f, f['review_id'], ts)
                    if deferred:
                        delivery['reviewed_target'] = _target(_publish_match(site, entry))
                if not _close(conn, f['review_id'], decision, reason, meta, ts, delivery=delivery):
                    continue
                if f.get('candidate_id'):
                    conn.execute('UPDATE candidate_fact SET resolution=? WHERE candidate_id=?',
                                 ('needs_review' if decision == 'approve' else 'rejected', f['candidate_id']))
                committed.append(decision)
        stats['approved'] += committed.count('approve')
        stats['rejected'] += committed.count('reject')
        return len(committed)

    groups = {}
    sources, article_keys, targets = {}, {}, {}

    def expired():
        if deadline is not None and clock() >= deadline:
            stats['stopped'] = stats['stopped'] or 'time_budget'
            return True
        return False

    for f in items:
        if expired():
            break
        f = dict(f)
        stats['considered'] += 1
        ref = (f.get('_document_ref'), f['text_ref'])
        if ref not in sources:
            if ref[0]:
                try:
                    body = json.loads(read_raw_text(ref[0]))
                    text, _ = sanitize_before_store(body.get('title') or '')
                    text = unicodedata.normalize('NFC', text or '')
                except (OSError, ValueError, TypeError):
                    text = None
            else:
                text, full = source_text(raw_dir, ref[1])
                if full is not None:
                    text = full
            sources[ref] = text
        text = sources[ref]
        why, _ = precheck(f, text)
        if not why:
            why = entertainment_reason(f['canonical_url'], text)   # deterministic reject: no model call, model_meta null, zero cost
            if why:
                stats['skipped_entertainment'] += 1
        if not why:
            if ref not in targets:
                targets[ref] = eligibility(gaz, text)
            if not targets[ref]['target_ids']:
                why = 'skipped_no_targets'
                stats['skipped_no_targets'] += 1
        if why:
            if decide([(f, 'reject', why)], None):
                stats['prechecked_rejects'] += 1
            checkpoint(stats)
            continue
        stats['eligible'] += 1
        f['_ctx'] = [{'start': i, 'end': i + len(f['quote'])} for i in occurrences(text, f['quote'])]
        f['_text'] = text
        f['_target_spans'] = targets[ref]['spans']
        source_ref = f['canonical_url'], ref
        if source_ref not in article_keys:
            article_keys[source_ref] = article_key(f['canonical_url'], text)
        groups.setdefault((article_keys[source_ref], f['workload']), []).append(f)

    def payload_for(batch):
        return {'_article': batch[0]['_source'],
                'findings': [{'id': f['extraction_id'], 'label': f['label'], 'chef_text': f['chef_text'], 'restaurant_text': f['restaurant_text'],
                              'org_text': f['org_text'], 'role_text': f['role_text'], 'date_text': f['date_text'], 'quote': f['quote'],
                              'occurrences': f['_ctx'], 'source_span': [f.get('span_start'),f.get('span_end')], 'site_record': Site.record(site.match(f))} for f in batch]}

    def max_tokens(batch):
        return 200 + 120 * len(batch)

    def fits(batch):
        return client.payload_size(INSTRUCTION, payload_for(batch), max_tokens(batch)) + 256 <= MAX_INPUT_BYTES

    def use_context(f, shared, text, segments):
        f['_source'] = {**shared, 'text': text, 'context_digest': digest(text), 'source_segments': segments}
        f['_text'] = text
        f['_ctx'] = [{'start': i, 'end': i + len(f['quote'])} for i in occurrences(text, f['quote'])]

    queue = deque()
    for fs in groups.values():
        if expired():
            break
        publication = min((f['published_at'] for f in fs if f['published_at']), default=None)
        shared = source(fs[0]['canonical_url'],publication,fs[0]['_text'])
        for f in fs:
            f['_source'] = shared
        if not fits(fs[:MAX_BATCH]):
            text = fs[0]['_text']
            target_spans = fs[0]['_target_spans']
            intervals = [(max(0,m['start']-CONTEXT), min(len(text),m['end']+CONTEXT)) for m in target_spans]
            for f in fs:
                intervals.extend((max(0,i-CONTEXT),min(len(text),i+len(f['quote'])+CONTEXT)) for i in occurrences(text,f['quote'],limit=len(text)))
            bounded, merged = context_windows(text, intervals)
            if eligibility(gaz,bounded)['target_ids'] and all(precheck(f,bounded)[0] is None for f in fs):
                for f in fs:
                    use_context(f, shared, bounded, merged)
            if not fits(fs[:MAX_BATCH]):
                for f in fs:
                    # Keep every verbatim occurrence and the nearby target windows.
                    windows = [(max(0, i - CONTEXT), min(len(text), i + len(f['quote']) + CONTEXT))
                               for i in occurrences(text, f['quote'])]
                    nearby_targets = [(m['start'], m['end']) for m in target_spans
                                      if any(m['start'] < end and start < m['end'] for start, end in windows)]
                    minimal, segments = context_windows(text, windows + nearby_targets)
                    if eligibility(gaz, minimal)['target_ids'] and precheck(f, minimal)[0] is None:
                        use_context(f, shared, minimal, segments)
        fs.sort(key=lambda f: f['extraction_id'])
        contexts = {}
        for f in fs:
            key = (f['_source']['context_digest'], tuple(f['_source'].get('source_segments', ())))
            contexts.setdefault(key, []).append(f)
        for context_fs in contexts.values():
            for i in range(0, len(context_fs), MAX_BATCH):
                queue.append(context_fs[i:i + MAX_BATCH])
    _run_batches(queue, client, stats, decide, checkpoint, write_phase, payload_for, fits, max_tokens,
                 workers=workers, concurrent=concurrent, clock=clock, deadline=deadline,
                 call_reserve=call_reserve, codex=codex)
    write_phase()
    if not deferred and (stats['approved'] or stats['rejected']):
        _finish_delivery(conn, seed, seed_path, log_path, raw_dir, stats, now, managed=managed)
    stats['candidates_closed'] += close_linked_candidates(conn, utcnow())
    reconcile(conn, expired=tail_expired)
    _remaining_stats(conn, stats)
    if stats['stopped'] in BUDGET_STOPS:
        accounted = ('approved', 'rejected', 'failed', 'skipped_unknown_attempt', 'quarantined')
        stats['deadline_deferred'] = len(items) - sum(stats.get(key, 0) for key in accounted)
    stats['cost_used'] = round(conn.execute('SELECT cost_used_units FROM daemon_run WHERE run_id=?', (run_id,)).fetchone()[0], 3)
    conn.execute('UPDATE daemon_run SET status=?, finished_at=? WHERE run_id=?',
                 ('succeeded' if stats['stopped'] in PAUSES | BUDGET_STOPS else 'failed' if stats['stopped'] else 'succeeded', utcnow(), run_id))
    conn.commit()
    return stats


def _run_batches(queue, client, stats, decide, checkpoint, write_phase, payload_for, fits, max_tokens, *,
                 workers, concurrent, clock, deadline, call_reserve, codex):
    # Settle each Astra response before admitting another batch, including on fallback routes.
    if 'astra' in (client.chain or (client.fallback_provider,)):
        workers = 1
    active = set()
    pending = {}

    def split(batch):
        middle = len(batch) // 2
        queue.extendleft((batch[middle:], batch[:middle]))

    def finish(batch, result=None, error=None):
        if error is None:
            decisions = []
            for f in batch:
                verdict = result[f['extraction_id']]
                decisions.append((f, verdict['decision'], 'model: ' + verdict['reason']))
            decide(decisions, dict(client.last_meta))
            checkpoint(stats)
            return
        code = getattr(error, 'code', str(error)).split(' ')[0]
        # Admission may already have closed while this request was in flight.
        # A refusal must reach the drain so it won't start another model stage.
        refusal = code.removeprefix('identical_failures:')
        if refusal in PROVIDER_BLOCKS and stats['stopped'] not in PROVIDER_BLOCKS:
            stats['stopped'] = refusal
        if code in ('attempts_exhausted', review_retry.BACKOFF, review_retry.EXHAUSTED):
            stats['quarantined'] = stats.get('quarantined', 0) + len(batch)
            if code == review_retry.BACKOFF:
                stats['retry_backoff'] = stats.get('retry_backoff', 0) + len(batch)
            elif code == review_retry.EXHAUSTED:
                stats['retry_exhausted'] = stats.get('retry_exhausted', 0) + len(batch)
        elif client.stopped == 'schema_reject_limit' and stats['stopped'] not in PROVIDER_BLOCKS:
            stats['stopped'] = client.stopped
            stats['failed'] += len(batch)
        elif code == 'previous_attempt_unknown_or_failed':
            if not concurrent:
                client.stopped = None
            stats['skipped_unknown_attempt'] = stats.get('skipped_unknown_attempt', 0) + len(batch)
            stats['calls'] -= 1
        elif concurrent and not client.stopped and code in ('cached_result_purged', 'concurrent_attempt'):
            stats['failed'] += len(batch)
        elif not (concurrent and client.stopped) and code in RETRYABLE + ('task_previously_rejected', 'truncated_json', 'incomplete_output'):
            if not concurrent:
                client.stopped = None
            if len(batch) > 1:
                split(batch)
            else:
                decide([(batch[0], 'reject', 'review_unavailable: model returned no valid review (' + code + ')')], None)
        else:
            stats['stopped'] = stats['stopped'] or client.stopped or code
            if concurrent and code not in BUDGET_STOPS:
                client.stopped = client.stopped or stats['stopped']
            if code in PAUSES:
                stats['calls'] -= 1
                stats['skipped_balance'] += len(batch)
            elif code not in BUDGET_STOPS:
                stats['failed'] += len(batch)
        checkpoint(stats)

    def advance(pool, key, batch, steps, completed=None):
        # A probe takes a pool slot too. Waiting here keeps the shared balance
        # snapshot current before another article chooses its provider.
        while True:
            write_phase()
            client.budget.workload = batch[0]['workload']
            try:
                if completed is None:
                    turn = next(steps)
                else:
                    error = completed.exception()
                    turn = steps.throw(error) if error else steps.send(completed.result())
            except StopIteration as answer:
                active.remove(key)
                finish(batch, result=answer.value)
                return
            except DeepSeekError as error:
                active.remove(key)
                finish(batch, error=error)
                return
            completed = pool.submit(turn.run)
            if turn.balance:
                wait((completed,))
            else:
                pending[completed] = (key, batch, steps)
                return

    with ThreadPoolExecutor(max_workers=workers) as pool:
        while pending or (queue and not stats['stopped']):
            while queue and not stats['stopped'] and len(active) < workers:
                index = next((i for i, batch in enumerate(queue)
                              if batch[0]['_source']['article_key'] not in active), None)
                if index is None:
                    break
                batch = queue[index]
                del queue[index]
                if not client.configured:
                    stats['stopped'] = 'codex_unavailable' if codex else client.unavailable_reason
                    break
                if not fits(batch):
                    if len(batch) > 1:
                        split(batch)
                    else:
                        decide([(batch[0], 'reject', 'review_unavailable: context_too_large')], None)
                        checkpoint(stats)
                    continue
                if deadline is not None and clock() + call_reserve > deadline:
                    stats['stopped'] = 'time_budget'
                    break
                key = batch[0]['_source']['article_key']
                ids = {f['extraction_id'] for f in batch}
                args = TASK, INSTRUCTION, payload_for(batch), validate_reviews(ids)
                kwargs = {'max_tokens': max_tokens(batch), 'list_key': 'reviews'}
                stats['calls'] += 1
                checkpoint(stats)
                if concurrent:
                    active.add(key)
                    advance(pool, key, batch, client.turns(*args, **kwargs, parallel=True))
                else:
                    client.budget.workload = batch[0]['workload']
                    try:
                        result = client.call(*args, **kwargs)
                    except DeepSeekError as error:
                        finish(batch, error=error)
                    else:
                        finish(batch, result=result)
            if pending:
                completed, _ = wait(pending, return_when=FIRST_COMPLETED)
                for future in completed:
                    advance(pool, *pending.pop(future), completed=future)


def main(argv=None):
    from kg_ai import drain
    from kg_collect.drain import until_time

    ap = argparse.ArgumentParser(prog='kg-ai-review')
    ap.add_argument('--db')
    ap.add_argument('--seed')
    ap.add_argument('--log')
    ap.add_argument('--raw-dir')
    ap.add_argument('--limit', type=int)
    ap.add_argument('--workers', type=int)
    ap.add_argument('--managed', action='store_true', help='retain delivery until it is merged by daily crawl')
    ap.add_argument('--delivery-only', action='store_true', help='apply pending deliveries without reviewing new findings')
    ap.add_argument('--acknowledge-merged', action='store_true', help='acknowledge delivery from committed crawl artifacts')
    sub = ap.add_subparsers(dest='command')
    window = sub.add_parser('review-drain', help='review in a KST gap and keep delivery in SQLite')
    stop = window.add_mutually_exclusive_group(required=True)
    stop.add_argument('--until', metavar='HH:MM')
    stop.add_argument('--until-empty', action='store_true')
    window.add_argument('--codex', action='store_true')
    window.add_argument('--daily-repo')
    for name in ('db', 'seed', 'raw-dir', 'limit', 'workers'):
        window.add_argument('--' + name, default=argparse.SUPPRESS,
                            type=int if name in ('limit', 'workers') else str)
    a = ap.parse_args(argv)
    if not a.db:
        ap.error('--db is required')
    if a.workers is not None and a.workers <= 0:
        ap.error('--workers must be positive')
    if a.limit is not None and a.limit <= 0:
        ap.error('--limit must be positive')
    raw_dir = a.raw_dir or os.path.join(os.path.dirname(os.path.abspath(a.db)), 'raw')
    if a.command == 'review-drain':
        options = dict(codex=a.codex, workers=a.workers or drain.WORKERS, seed_path=a.seed,
                       raw_dir=raw_dir, daily_checkout=a.daily_repo)
        if a.until_empty:
            if a.limit is not None:
                window.error('--limit applies to one --until window')
            return drain.drain_until_empty(a.db, **options)
        try:
            until = until_time(a.until)
        except ValueError as exc:
            window.error(str(exc))
        report = drain.drain(a.db, until, limit=a.limit, **options)
        return int(report['status'] in ('failed', 'interrupted'))

    seed_path = a.seed or os.path.join(ROOT, 'data', 'seed.json')
    log_path = a.log or os.path.join(ROOT, 'data', 'ai_review_log.jsonl')
    with seed_lock(seed_path):
        if a.acknowledge_merged:
            try:
                drain.acknowledge_merged(a.db, seed_path)
            except (OSError, ValueError, subprocess.SubprocessError, sqlite3.Error):
                return 2
            return 0
        if a.managed:
            result = drain.daily_review(a.db, seed_path, log_path, raw_dir, budget=BUDGET_SEC,
                                       workers=a.workers or 1, delivery_only=a.delivery_only, limit=a.limit)
            outcome = result['result']
            s = {**empty_stats(), **result.get('stats', {})}
            if outcome['status'] != 'succeeded':
                s.update(reason=outcome['reason'], stopped=s['stopped'] or outcome['reason'], remaining=drain.read_remaining(a.db))
            print_summary(s)
            # A held collector lease is a clean skip. A damaged delivery or hard timeout stops Git staging.
            return 0 if outcome['status'] in ('succeeded', 'skipped') else 2
        with closing(connect(a.db)) as conn:
            conn.execute(f'PRAGMA busy_timeout={drain._busy_ms()}')
            migrate(conn)
            owner = new_id('review')
            lease = drain._lease(conn, owner, time.monotonic() + max(0, BUDGET_SEC) + 120, time.monotonic)
            try:
                if not lease.acquire_lock():
                    s = {**empty_stats(), 'reason': 'locked_collect', 'remaining': remaining_reviews(conn)}
                else:
                    try:
                        s = review(conn, seed_path, log_path, raw_dir, limit=a.limit, owner=owner,
                                   workers=a.workers or 1, delivery_only=a.delivery_only)
                    finally:
                        conn.rollback()
                        lease.release_lock()
            except sqlite3.OperationalError as exc:
                if not db_busy_error(exc):
                    raise
                s = {**empty_stats(), 'reason': 'db_busy', 'remaining': drain.read_remaining(a.db)}
    print_summary(s)
    return 0


def print_summary(s):
    print('AI_REVIEW approved=%s rejected=%s published=%s prechecked=%s calls=%s remaining=%s stopped=%s cost=%s reason=%s skipped_no_targets=%s skipped_entertainment=%s skipped_balance=%s unreviewed_candidate_findings=%s bundle_approved=%s bundle_rejected=%s bundle_remaining=%s promoted=%s unlinked_remaining=%s promotion_skips=%s skipped_unknown_attempt=%s' % (
        s['approved'], s['rejected'], s['published'], s['prechecked_rejects'], s['calls'], s.get('remaining'), s['stopped'] or 'none', s.get('cost_used', 0), s.get('reason','none'), s['skipped_no_targets'], s.get('skipped_entertainment', 0), s['skipped_balance'], s.get('unreviewed_candidate_findings',0),
        s.get('bundle_approved', 0), s.get('bundle_rejected', 0), s.get('bundle_remaining', 0), s.get('promoted', 0), s.get('unlinked_remaining', 0),
        json.dumps(s.get('promotion_skips', {}), sort_keys=True, separators=(',', ':')), s.get('skipped_unknown_attempt', 0)))


if __name__ == '__main__':
    raise SystemExit(main())
