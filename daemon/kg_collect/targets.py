"""Target list = regions x cuisines x restaurants x chefs, each with KR/EN names and aliases. Initial list comes from data/seed.json
(read-only); the bot adds `discovered` targets. Matching is EXACT on normalised aliases only (no fuzzy merge)."""
import json
import re
import unicodedata
from functools import cached_property

from kg_daemon.db import stable_id, utcnow
from kg_daemon.ontology import seed_country, sync_seed_geography

PLACEHOLDER = re.compile(r'이름 미기재|미확인|미기재')
CHEF_SPLIT = re.compile(r'\s*(?:[·&+/]|\s및\s)\s*')
PAREN = re.compile(r'\([^)]*\)')
# 2-3 letter Latin aliases (restaurant "ON", "SAN") otherwise match English "on" / "San Francisco".
SHORT_LATIN_CONTEXT = re.compile(
    r'레스토랑|셰프|쉐프|오마카세|다이닝|미쉐린|미슐랭|bakery|bistro|eatery|restaurant|chef|dining',
    re.I,
)


# Phrases that are never a venue: TV-show titles and rating/descriptor wording the extractor once read as restaurant names
# ('흑백요리사2' from the Netflix show, '스타 레스토랑' from '미쉐린 3스타 레스토랑'). Exact-match only.
BLOCKED_VENUE = re.compile(
    r'(?:흑백\s*요리사\s*\d*'
    r'|(?:(?:미쉐린|미슐랭)\s*)?\d?\s*스타\s*레스토랑'
    r'|(?:많은|유명|여러|다양한|일부|유명한|인기|미쉐린|미슐랭)\s*레스토랑)', re.I)


def blocked_venue(name: str | None) -> bool:
    return BLOCKED_VENUE.fullmatch((name or '').strip()) is not None


def norm(s: str) -> str:
    s = unicodedata.normalize('NFKC', s or '').lower()
    return re.sub(r'[\s\-\'’`.·]+', '', s)


def name_key(text: str) -> str:
    """Fold candidate spellings while keeping legacy target IDs on norm()."""
    text = unicodedata.normalize('NFKD', unicodedata.normalize('NFKC', text or '').casefold())
    return unicodedata.normalize('NFC', ''.join(c for c in text if c.isalnum()))


def romanization_variants(en: str | None) -> set[str]:
    """'Eom Tae-cheol' -> {'Eom Tae-cheol','Eom Taecheol','Taecheol Eom','Tae-cheol Eom'}. Deterministic, order/hyphen only."""
    if not en:
        return set()
    en = PAREN.sub('', en).strip()
    out = {en, en.replace('-', '')}
    parts = en.split()
    if len(parts) == 2 and not re.search(r'[&+]', en):
        out |= {f'{parts[1]} {parts[0]}', f'{parts[1]} {parts[0]}'.replace('-', '')}
    return {o.strip() for o in out if len(o.strip()) >= 4}


def tid(kind: str, key: str) -> str:
    return stable_id('tgt', kind, norm(key))


def upsert_target(conn, kind, name_ko, name_en=None, origin='seed', via=None, status='active', attrs=None, aliases=(), now=None) -> str:
    key = name_ko or name_en
    t = tid(kind, key)
    conn.execute("""INSERT OR IGNORE INTO target(target_id,kind,name_ko,name_en,origin,discovered_via,discovered_at,status,attrs_json) VALUES (?,?,?,?,?,?,?,?,?)""",
                 (t, kind, name_ko, name_en, origin, via, now or utcnow(), status, json.dumps(attrs or {}, ensure_ascii=False, sort_keys=True)))
    for a, lang in [(name_ko, 'ko'), (name_en, 'en'), *[(x, 'en') for x in romanization_variants(name_en)], *[(x, 'x') for x in aliases]]:
        if a and len(a) >= 2:
            conn.execute('INSERT OR IGNORE INTO target_alias(target_id,alias,lang) VALUES (?,?,?)', (t, a, lang))
    return t


def chef_names(raw_ko: str | None, raw_en: str | None) -> list[tuple[str, str | None]]:
    """'김범주 (파티시에)' / '박지현·윤송이 (파티시에)' / '김성일·차도영' -> [(ko, en)]. Unnamed placeholders are skipped, never invented."""
    if not raw_ko or PLACEHOLDER.search(raw_ko):
        return []
    kos = [PAREN.sub('', p).strip() for p in CHEF_SPLIT.split(PAREN.sub('', raw_ko).replace('(+', '·(+')) if p.strip()]
    kos = [k for k in kos if re.fullmatch(r'[가-힣]{2,4}', k)]
    ens = [PAREN.sub('', e).strip() for e in re.split(r'\s*[&+]\s*', raw_en or '') if e.strip()] if raw_en else []
    return [(k, ens[i] if len(ens) == len(kos) else (ens[0] if len(kos) == 1 and ens else None)) for i, k in enumerate(kos)]


def load_seed_targets(conn, seed: dict, now=None) -> dict:
    n = {'restaurant': 0, 'chef': 0, 'region': 0, 'cuisine': 0}
    generated = {r['id']: r['publication'] for r in seed.get('restaurants', []) if r.get('publication')}
    tombstones = seed.get('publication_rollbacks', [])
    managed_ids = set(generated)
    managed_ids.update(t['id'] for t in tombstones)
    keys = ('chef_target_id', 'restaurant_target_id')
    rolled_back_targets = {t[key] for t in tombstones for key in keys}
    for t in conn.execute("SELECT target_id,attrs_json FROM target WHERE origin='discovered'"):
        a = json.loads(t['attrs_json'])
        if a.get('published_to_site'):
            if a.get('seed_id'):
                managed_ids.add(a['seed_id'])
            managed_ids.update(i for i in a.get('restaurants', []) if i.startswith('alumni-'))
    published_targets = {m[key] for m in generated.values() for key in keys}
    for t in conn.execute("SELECT target_id,attrs_json FROM target WHERE origin='discovered'"):
        a = json.loads(t['attrs_json'])
        if not a.get('published_to_site') and t['target_id'] not in rolled_back_targets:
            continue
        a['published_to_site'] = t['target_id'] in published_targets
        if not a['published_to_site'] and a.get('seed_id') in managed_ids:
            a.pop('seed_id')
        if not a['published_to_site']:
            conn.execute("UPDATE target SET status='candidate' WHERE target_id=? AND status='active'", (t['target_id'],))
        if 'restaurants' in a:
            a['restaurants'] = [i for i in a['restaurants'] if i not in managed_ids or
                                i in generated and generated[i]['chef_target_id'] == t['target_id']]
        _write_attrs(conn, t['target_id'], a)
    for k in seed.get('kitchens', []):
        upsert_target(conn, 'restaurant', k['name'], k.get('en') or k.get('name_en'), aliases=k.get('aliases', ()),
                      attrs={'role': 'origin_kitchen', 'seed_id': k['id'], 'city': k.get('city'), 'country_code': seed_country(k)}, now=now)
        n['restaurant'] += 1
    regions, cuisines = set(), set()
    for r in seed.get('restaurants', []):
        attrs = {'seed_id': r['id'], 'area': r.get('area'), 'cuisine': r.get('cuisine'), 'kitchen': r.get('kitchen'), 'opened': r.get('opened'), 'site': r.get('url'),
                 'role': r.get('role'), 'chef': r.get('chef'), 'city': r.get('city'), 'address': r.get('address'), 'branch': r.get('branch'), 'country_code': seed_country(r)}
        aliases = r.get('prev_names') or ()
        marker = generated.get(r['id'])
        if marker:
            _load_publication_target(conn, marker['restaurant_target_id'], 'restaurant', r['name'],
                                     r.get('name_en'), {**attrs, 'published_to_site': True}, aliases, now)
        else:
            upsert_target(conn, 'restaurant', r['name'], r.get('name_en'), attrs=attrs, aliases=aliases, now=now)
        n['restaurant'] += 1
        for ko, en in chef_names(r.get('chef'), r.get('chef_en')):
            if marker:
                ct = marker['chef_target_id']
                _load_publication_target(conn, ct, 'chef', ko, en, {'published_to_site': True}, (), now)
            else:
                ct = upsert_target(conn, 'chef', ko, en, attrs={'restaurants': [r['id']], 'origin_kitchen': r.get('kitchen')}, now=now)
            row = conn.execute('SELECT attrs_json FROM target WHERE target_id=?', (ct,)).fetchone()
            a = json.loads(row['attrs_json'])
            if r['id'] not in a.get('restaurants', []):
                a.setdefault('restaurants', []).append(r['id'])
                _write_attrs(conn, ct, a)
            n['chef'] += 1
        if r.get('area'):
            regions.add(re.split(r'[ (/]', r['area'])[0])
        if r.get('cuisine'):
            cuisines.add(r['cuisine'])
    for reg in sorted(regions):
        upsert_target(conn, 'region', reg, now=now)
    for c in sorted(cuisines):
        upsert_target(conn, 'cuisine', c, now=now)
    sync_seed_geography(conn, seed)
    conn.commit()
    n['region'], n['cuisine'] = len(regions), len(cuisines)
    return n


def _write_attrs(conn, target, attrs):
    conn.execute('UPDATE target SET attrs_json=? WHERE target_id=?',
                 (json.dumps(attrs, ensure_ascii=False, sort_keys=True), target))


def _load_publication_target(conn, target, kind, ko, en, attrs, aliases, now):
    row = conn.execute('SELECT kind,attrs_json FROM target WHERE target_id=?', (target,)).fetchone()
    if row:
        if row['kind'] != kind:
            raise ValueError('Publication target kind mismatch')
        _write_attrs(conn, target, {**json.loads(row['attrs_json']), **attrs})
        conn.execute("""UPDATE target SET name_ko=?, name_en=COALESCE(?,name_en),
                        status=CASE WHEN status='rejected' THEN status ELSE 'active' END WHERE target_id=?""", (ko, en, target))
    else:
        conn.execute("""INSERT INTO target(target_id,kind,name_ko,name_en,origin,discovered_at,status,attrs_json)
                        VALUES (?,?,?,?,'discovered',?,'active',?)""",
                     (target, kind, ko, en, now or utcnow(), json.dumps(attrs, ensure_ascii=False)))
    for name in (ko, en, *romanization_variants(en), *aliases):
        if name and len(name) >= 2:
            conn.execute('INSERT OR IGNORE INTO target_alias(target_id,alias,lang) VALUES (?,?,?)', (target, name, 'x'))


class Gazetteer:
    """alias -> [target rows]; longest-match scan over text. Built from DB so discovered targets join immediately."""

    def __init__(self, conn, kinds=('chef', 'restaurant')):
        self.conn = conn
        self.by_alias: dict[str, list[dict]] = {}
        rows = conn.execute(f"""SELECT a.alias, a.lang, t.target_id, t.kind, t.name_ko, t.name_en, t.origin, t.status, t.attrs_json FROM target_alias a JOIN target t USING(target_id)
                                WHERE t.kind IN ({','.join('?' * len(kinds))}) AND t.status<>'rejected'""", kinds).fetchall()
        self.folded_aliases: dict[str, list[dict]] = {}
        for r in rows:
            if r['kind'] == 'restaurant' and (blocked_venue(r['alias']) or blocked_venue(r['name_ko'])):
                continue                      # never a venue, even if an old run registered it as active
            self.folded_aliases.setdefault(name_key(r['alias']), []).append(dict(r))
            self.by_alias.setdefault(norm(r['alias']), []).append(dict(r))
        self.keys = sorted(self.by_alias, key=len, reverse=True)

    def lookup(self, text: str) -> list[dict]:
        return self.by_alias.get(norm(text)) or self.folded_aliases.get(name_key(text), [])

    @cached_property
    def _alias_search(self):
        aliases = '|'.join(re.escape(alias) for alias in self.keys if alias)
        return re.compile(aliases, re.I) if aliases else None

    @cached_property
    def _mention_patterns(self):
        patterns = []
        for alias in self.keys:
            if len(alias) < 2:
                continue
            korean = bool(re.search(r'[가-힣]', alias))
            chars = list(map(re.escape, alias))
            pattern = (r'\s?'.join(chars) if korean else
                       r'(?<![A-Za-z0-9])' + r'[\s\-\'’.]*'.join(chars) + r'(?![A-Za-z0-9])')
            patterns.append((alias, korean, re.compile(pattern, re.I)))
        return patterns

    def may_mention(self, text: str) -> bool:
        """A whole-text superset of find(), including matches at a sentence or window boundary."""
        if self._alias_search is None:
            return False
        return self._alias_search.search(re.sub(r"[\s\-'’.]+", '', _match_text(text))) is not None

    def find(self, sentence: str) -> list[dict]:
        """Mentions with offsets. Korean: substring with non-Hangul-or-particle boundary check on the left. Latin: word-boundary."""
        out, taken = [], []
        # per-character NFKC that keeps offsets aligned with the caller's sentence ('…' -> '...' would shift every later span)
        low = _match_text(sentence)
        for alias, korean, pattern in self._mention_patterns:
            for m in pattern.finditer(low):
                s, e = m.span()
                if korean and s > 0 and re.match(r'[가-힣]', low[s - 1]) and not re.match(r'(셰프|쉐프)', low[s - 1:s + 1]):
                    # '…레스토랑 모수' fine; '새모수' not: require a non-Hangul or space on the left, except short chef names glued to a title/particle
                    if len(alias) < 3:
                        continue
                if any(not (e <= a or s >= b) for a, b in taken):
                    continue
                if not korean and len(alias) < 4:
                    window = low[max(0, s - 48):min(len(low), e + 48)]
                    if not SHORT_LATIN_CONTEXT.search(window):
                        continue
                taken.append((s, e))
                for ent in self.by_alias[alias]:
                    out.append({**ent, 'start': s, 'end': e, 'surface': low[s:e]})
        return sorted(out, key=lambda x: x['start'])


def _match_text(text):
    if unicodedata.is_normalized('NFKC', text):
        return text
    return ''.join(n if len(n := unicodedata.normalize('NFKC', ch)) == 1 else ch for ch in text)


def eligibility(gaz, text):
    """Only textual mentions of registered active chefs/restaurants admit paid work."""
    spans = [m for m in gaz.find(text) if m['kind'] in ('chef', 'restaurant')
             and m['status'] == 'active' and m['origin'] in ('seed', 'discovered')]
    return {'target_ids': sorted({m['target_id'] for m in spans}), 'spans': spans,
            'reason': None if spans else 'skipped_no_targets'}
