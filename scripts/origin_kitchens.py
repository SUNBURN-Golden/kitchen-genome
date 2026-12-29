"""Compose the approved catalog with the current public projection, never the writable seed.

The catalog is the 2026-12-23 approved snapshot (PR 206). Only copy public
fields. Its links are reading suggestions, not new employment assertions.
"""
import hashlib
import json
from html import escape
from pathlib import Path
from urllib.parse import urlsplit

if __package__:
    from .en_terms import michelin
    from .lineage_evidence import public_seed
else:
    from en_terms import michelin
    from lineage_evidence import public_seed

DATA = Path(__file__).resolve().parents[1] / 'data'
# The two reviewed affiliations may arrive after this build, or be withdrawn.
# Use the actual replay holder, never manufacture a restaurant from the master.
REPLAY = {'bicena': 'rev_6bf539624b39', 'fabri-kitchen': 'rev_c13597fcdcdc'}
# Verified venue IDs missing from the approved snapshot (French Laundry, Thomas Keller).
VENUE_FALLBACKS = {'the-french-laundry': 'kg-175b7166f8bc'}
NYC_GUIDE = 'https://guide.michelin.com/us/en/article/michelin-guide-ceremony/michelin-starred-restaurant-in-northeast-cities-2026'
CITIES = {'서울': 'Seoul', '제주': 'Jeju', '광주': 'Gwangju', '충남 부여': 'Buyeo',
          '경기 파주': 'Paju', '뉴욕': 'New York'}


def _pending_replay(seed):
    """Use the two dry-run output rows only for the exact pre-delivery build.

    The live DB owns branch IDs, so never install an offline replay into the
    writable seed. Any delivery, withdrawal, log change or missing input
    invalidates this snapshot. It can be removed after the first delivery.
    """
    snapshot = DATA / 'top4_replay.json'
    audit = DATA / 'ai_review_log.jsonl'
    if not snapshot.is_file() or not audit.is_file():
        return {}
    approvals = {a.get('review_id'): a for a in seed.get('ai_reviewed_unlinked', [])
                 if a.get('review_id') in REPLAY.values()}
    if set(approvals) != set(REPLAY.values()):
        return {}
    saved = json.loads(snapshot.read_text(encoding='utf-8'))
    source = json.dumps(seed, ensure_ascii=False, sort_keys=True, separators=(',', ':')).encode()
    if (hashlib.sha256(source).hexdigest() != saved['seed_sha256']
            or hashlib.sha256(audit.read_bytes()).hexdigest() != saved['review_log_sha256']):
        return {}
    return {rid: dict(saved['restaurants'][rid], ai_reviewed=[approvals[rid]]) for rid in REPLAY.values()}


def _rating(row):
    """Translate only explicit ratings. A category or past star is not a current award."""
    status = row['michelin_status']
    if status in ('현재 3스타', '현재 3스타 (저장 목록 2026-12-19)', '현재 3스타(저장 목록)'):
        return '3스타 (2026)'
    if status.startswith('1스타 (미쉐린 가이드 서울'):
        return '1스타 (2026)'
    if status.startswith('미쉐린 선정'):
        return '미쉐린 선정'
    if status.startswith('빕 구르망'):
        return '빕 구르망'
    return None


def _category(row, english):
    cats = row['categories']
    seasons = [str(i) for i in (1, 2, 3) if f'ccw_s{i}_white' in cats]
    if seasons:
        return ('Culinary Class Wars · White Spoon · ' if english else '흑백요리사 백수저 · ') + (
            ' / '.join(f'S{s}' if english else f'시즌 {s}' for s in seasons))
    if 'kr_curated_hub' in cats:
        return 'Seoul core kitchens' if english else '서울 핵심 주방'
    if row['id'] == 'jungsik':
        return 'MICHELIN 3 Stars · New York' if english else '미쉐린 3스타 · 뉴욕점'
    if row['id'] == 'gaon':
        return 'Formerly 3 MICHELIN Stars · On hiatus' if english else '미쉐린 3스타 이력 · 휴업'
    if row['id'] in ('mosu', 'layeon', 'noma'):
        return 'Formerly 3 MICHELIN Stars' if english else '미쉐린 3스타 이력'
    return 'MICHELIN 3 Stars' if english else '미쉐린 3스타'


def _profile(row, current, restaurant, checked):
    kid = row['id']
    k = dict(current)
    k.update(id=kid, categories=row['categories'], checked=max(checked, k.get('checked') or ''),
             category=_category(row, False), category_en=_category(row, True))
    # These are the public short names in the Korean trailer guide.
    name = {'yeast': '이스트', 'lespoir': '레스쁘아'}.get(kid, row['name_ko'])
    k['name'] = k.get('name') or name
    k['name_en'] = k.get('name_en') or k.get('en') or row['name_en']
    k['en'] = k['name_en']
    names = [*(k.get('aliases') or []), row['name_ko'], row['name_en']]
    k['country'] = k.get('country') or row['country']
    city = k.get('city') or row['city']
    if city == 'Seoul' or city.startswith('서울'):
        city = '서울'
    elif city.startswith('제주'):
        city = '제주'
    elif city.startswith('광주'):
        city = '광주'
    k.update(city=city, city_en=CITIES.get(city, city))
    # An operating venue has its own /r/ route, even when both slugs are identical.
    if restaurant:
        k['restaurant_id'] = restaurant['id']
    else:
        k.pop('restaurant_id', None)
    urls = [s for s in row['sources'] if s.startswith(('https://', 'http://'))]
    if not k.get('michelin'):
        if restaurant and restaurant.get('michelin_src'):
            k['michelin'] = restaurant.get('michelin')
            k['michelin_src'] = restaurant['michelin_src']
        elif rating := _rating(row):
            k['michelin'] = rating
            if urls and urls[0].startswith('https://guide.michelin.com/'):
                k['michelin_src'] = urls[0]
    k['michelin_en'] = michelin(k.get('michelin'))
    if kid == 'jungsik':
        # Keep the established umbrella route and its unsplit alumni. No inference
        # about a chef's workplace from the city of their later restaurant.
        k['branches'] = [
            dict(id='jungsik-seoul', city='서울', city_en='Seoul', stars=2, year=2026, src=row['sources'][0],
                 restaurant_id=k.get('restaurant_id')),
            dict(id='jungsik-nyc', city='뉴욕', city_en='New York', stars=3, year=2026, src=NYC_GUIDE),
        ]
        names += ['정식당 서울', '서울 정식당', '정식당 뉴욕', '뉴욕 정식당',
                  'Jungsik Seoul', 'Jungsik New York', 'Jungsik NYC']
        urls = [b['src'] for b in k['branches']]
    k['aliases'] = [s for s in dict.fromkeys(names) if s not in (k['name'], k['en'])]
    if urls:
        k['press'] = list(dict.fromkeys([*(k.get('press') or []), *urls]))
    return k


def _redirect_origins(edges, redirects):
    canonical = []
    targets = {redirects[e['kitchen_id']] for e in edges if e['kitchen_id'] in redirects}
    for edge in edges:
        kid = edge['kitchen_id']
        # A repeated projection can also emit an empty legacy scalar for the
        # canonical ID. Keep the sourced edge and any distinct chef or role.
        if kid in targets and not any(v for k, v in edge.items() if k != 'kitchen_id'):
            continue
        mapped = dict(edge, kitchen_id=redirects.get(kid, kid))
        if mapped not in canonical:
            canonical.append(mapped)
    return canonical


def _merge_projection(current, projected):
    # Keep approved display names when the generated row only has a source
    # spelling. A later delivery can add evidence to either public ID.
    merged = {key: value for key, value in projected.items() if key not in ('name', 'name_en', 'en')}
    merged.update(current)
    for key in ('career_affiliations', 'ai_reviewed', 'press', 'aliases'):
        if projected.get(key) and current.get(key):
            merged[key] = current[key] + [item for item in projected[key] if item not in current[key]]
    return merged


def site_seed(seed):
    """Merge by approved kitchen slug and resolved restaurant ID, never by a chef or loose name."""
    site = public_seed(seed)
    master = json.loads((DATA / 'master_origin_kitchens.json').read_text(encoding='utf-8'))
    approved = {r['id']: r for r in master['kitchens'] if r['display_ready']}
    pending = _pending_replay(seed)
    if pending:
        site['restaurants'].extend(pending.values())
        site['ai_reviewed_unlinked'] = [a for a in seed['ai_reviewed_unlinked'] if a.get('review_id') not in pending]
    restaurants = {r['id']: r for r in site['restaurants']}
    kitchens = {k['id']: k for k in site['kitchens']}
    aliases = site['route_aliases']
    supports = seed.get('ai_promotion', {}).get('supports', {})

    def venue(rid):
        path = aliases.get(f'/r/{rid}/')
        return restaurants.get(path.split('/')[2] if path else rid)

    # A later daily projection can create a kg-* kitchen for an existing venue.
    # Fold that projection into the approved /k/ route, retaining its evidence.
    by_venue = {k['restaurant_id']: k for k in kitchens.values()
                if k.get('restaurant_id') and k['id'].startswith('kg-')}
    redirects = {}
    for kid, row in approved.items():
        current = kitchens.get(kid, {})
        review = REPLAY.get(kid)
        holder = supports.get(review, {}).get('holder') or pending.get(review, {}).get('id')
        rid = row['existing_restaurant_id'] or VENUE_FALLBACKS.get(kid)
        restaurant = venue(current.get('restaurant_id')) or venue(holder) or venue(rid)
        if restaurant and review and not restaurant.get('name_en'):
            restaurant['name_en'] = row['name_en']
        if restaurant and (projected := by_venue.pop(restaurant['id'], None)):
            redirects[projected['id']] = kid
            kitchens.pop(projected['id'])
            current = _merge_projection(current, projected)
        k = _profile(row, current, restaurant, master['generated_at'][:10])
        k['parent_ids'] = [p for p in row['parent_3star_ids'] if p in approved]
        kitchens[kid] = k

    if redirects:
        for r in restaurants.values():
            r['kitchen'] = redirects.get(r['kitchen'], r['kitchen'])
            r['origins'] = _redirect_origins(r['origins'], redirects)
        for old, kid in redirects.items():
            old_path, new_path = f'/k/{old}/', f'/k/{kid}/'
            aliases.update({a: new_path for a, target in aliases.items() if target == old_path})
            aliases[old_path] = new_path
    for kid, row in approved.items():
        aliases.pop(f'/k/{kid}/', None)
        # Keep older seed snapshots from restoring a withdrawn career. Overseas
        # cross-references appear separately, without a chef or a verified badge.
        if not row['existing_kitchen_id']:
            kitchens[kid]['related_ids'] = list(dict.fromkeys(
                r['id'] for link in row['linked_restaurants_in_seed']
                if (r := venue(link['id'])) and not any(e['kitchen_id'] == kid for e in r['origins'])))
    site['kitchens'] = list(kitchens.values())
    return site


def kitchen_info(k, kitchens, restaurants, english=False):
    """Additional public context for the existing detail card, including empty kitchens."""
    prefix = '/en' if english else ''
    name = 'name_en' if english else 'name'
    def link(kind, row):
        return f'<a href="{prefix}/{kind}/{escape(row["id"])}/">{escape(row.get(name) or row["name"])}</a>'
    def line(label, values):
        return f'<p>{label} · {" · ".join(values)}</p>' if values else ''

    bits = [k.get('category_en' if english else 'category')]
    if not k.get('branches'):
        bits.append(k.get('city_en' if english else 'city'))
    html = '<p class="muted">' + ' · '.join(escape(x) for x in bits if x) + '</p>'
    if k.get('restaurant_id') in restaurants:
        label = 'Restaurant' if english else '식당 상세'
        for branch in k.get('branches', []):
            if branch.get('restaurant_id') == k['restaurant_id']:
                label += ' · ' + escape(branch['city_en' if english else 'city'])
        html += line(label, [link('r', restaurants[k['restaurant_id']])])
    related = [*k.get('parent_ids', []), *(x['id'] for x in kitchens.values() if k['id'] in x.get('parent_ids', []))]
    html += line('Related kitchens' if english else '관련 주방', [link('k', kitchens[key]) for key in related])
    html += line('Related restaurants' if english else '함께 볼 식당',
                 [link('r', restaurants[key]) for key in k.get('related_ids', [])])
    sources = [f'<a href="{escape(url)}" rel="nofollow noopener" target="_blank">{escape(urlsplit(url).hostname)}</a>'
               for url in k.get('press', []) if url != k.get('michelin_src') and not k.get('branches')]
    return html + line('Sources' if english else '참고 자료', sources)


def branch_ratings(k, english=False):
    rows = []
    for b in k['branches']:
        city = b['city_en' if english else 'city']
        stars = f'{b["stars"]} MICHELIN Stars' if english else f'미쉐린 {b["stars"]}스타'
        label = 'source' if english else '출처'
        rows.append(f'<dt id="{b["id"]}">{city}</dt><dd>{stars} ({b["year"]}) · '
                    f'<a href="{escape(b["src"])}" rel="nofollow noopener" target="_blank">{label}</a></dd>')
    return ''.join(rows)
