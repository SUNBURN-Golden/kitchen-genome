"""Publish the Korean trailer guide, linking only to generated public records."""
import json
from datetime import date
from html import escape
from pathlib import Path
from typing import NamedTuple

if __package__:
    from .build_pages import BASE, K, R, link, page, web
    from .lineage_evidence import is_verified
else:
    from build_pages import BASE, K, R, link, page, web
    from lineage_evidence import is_verified

PATH = '/ccw3/'
WEB = Path(web)
GUIDE = json.loads((WEB.parent / 'data/ccw3.ko.json').read_text(encoding='utf-8'))
ENTRIES = GUIDE['entries']
RESTAURANTS = {row['id']: row for row in R}
TITLE = f'흑백요리사3 백수저 식당 {len(ENTRIES)}곳과 셰프 계보 | 키친 게놈'
SOURCE_LABELS = {'netflix': '넷플릭스 발표', 'trailer': '공식 예고편', 'mbc': 'MBC연예',
                 'vogue': '보그 코리아', 'gaggen': '가겐 공식 소개', 'michelin_gaggen': '미쉐린 가이드'}


class AlumniRestaurant(NamedTuple):
    path: str
    name: str
    chefs: tuple[str, ...]


def sources(keys):
    return ' · '.join(link(GUIDE['sources'][key], SOURCE_LABELS[key]) for key in keys)


def local_path(kind, row):
    if row and (WEB / kind / row['id'] / 'index.html').is_file():
        return f'/{kind}/{escape(row["id"])}/'
    return None


def alumni(kid):
    """Count restaurants once and credit only chefs with a verified link to this kitchen."""
    rows = []
    for row in RESTAURANTS.values():
        edges = [edge for edge in row['origins'] if edge['kitchen_id'] == kid and is_verified(edge)]
        if edges and (path := local_path('r', row)):
            names = dict.fromkeys(edge['chef_name'] for edge in edges if edge.get('chef_name'))
            rows.append(AlumniRestaurant(path, row['name'], tuple(names)))
    return rows


def alumni_summary(kitchen, rows):
    names = dict.fromkeys(chef for row in rows for chef in row.chefs)
    chefs = '·'.join(names) + ' ' if all(row.chefs for row in rows) else ''
    destination = rows[0].name if len(rows) == 1 else f'식당 {len(rows)}곳'
    return f'{kitchen} 출신 {chefs}셰프의 {destination}도 살펴보세요.'


def trailer_card(entry, position, kitchen_path, alumni_rows):
    kid = entry['kitchen_id']
    kitchen = K.get(kid) or {}
    rid = kitchen.get('restaurant_id') or entry['restaurant_id']
    restaurant_path = local_path('r', RESTAURANTS.get(rid))
    name = escape(entry['name'])
    heading = f'<a href="{restaurant_path}">{name}</a>' if restaurant_path else name
    chefs = ' / '.join(map(escape, entry['chefs']))
    blurb = entry['blurb']
    lineage = ''
    if alumni_rows:
        blurb += ' ' + alumni_summary(entry['name'], alumni_rows)
        items = ''.join(f'<li><a href="{row.path}">{escape(row.name)}</a>'
                        f'<span>{escape(" · ".join(row.chefs))}</span></li>' for row in alumni_rows)
        lineage = (f'<h3>출신 식당 {len(alumni_rows)}곳 <span class="tag v">출처 확인</span></h3>'
                   f'<ul class="ccw-alumni">{items}</ul>')
    actions = []
    if kitchen_path:
        label = '계보 보기' if alumni_rows else '주방 보기'
        actions.append(f'<a href="{kitchen_path}">{name} {label}</a>')
    if restaurant_path:
        actions.append(f'<a href="{restaurant_path}">식당 상세 보기</a>')
    actions.append('<a href="#find">목록으로 ↑</a>')
    checked = GUIDE['checked_on']
    return f'''<article class="card ccw-card" id="{escape(kid)}">
<p class="ccw-area"><b>{position:02}</b> {escape(entry['district'])}</p>
<h2>{heading}</h2>{f'<p class="ccw-chefs">{chefs}</p>' if chefs else ''}
<p>{escape(blurb)}</p>{lineage}
<footer><p>출처 · {sources(entry['sources'])} · <time datetime="{checked}">{checked}</time> 확인</p>
<div class="ccw-actions">{''.join(actions)}</div></footer></article>'''


def build():
    index, shortcuts, cards, items = [], [], [], []
    verified_kitchens = []
    for position, entry in enumerate(ENTRIES, 1):
        kid = entry['kitchen_id']
        name = escape(entry['name'])
        kitchen_path = local_path('k', K.get(kid))
        rows = alumni(kid) if kitchen_path else []
        if rows:
            verified_kitchens.append(entry['name'])
            shortcuts.append(f'<a href="{kitchen_path}"><i aria-hidden="true"></i>'
                             f'{name} 출신 식당 {len(rows)}곳<span aria-hidden="true">→</span></a>')
        index.append(f'<a href="#{escape(kid)}">{name}</a>')
        cards.append(trailer_card(entry, position, kitchen_path, rows))
        items.append({'@type': 'ListItem', 'position': position, 'name': entry['name'],
                      'url': f'{BASE}{PATH}#{kid}'})

    description = f'흑백요리사3 메인 예고편에 나온 백수저 식당 {len(cards)}곳을 소개해요.'
    if verified_kitchens:
        description += f' {"·".join(verified_kitchens)} 출신 셰프의 식당도 출처와 함께 살펴보세요.'
    premiere = date.fromisoformat(GUIDE['premiere'])
    body = f'''<div class="ccw">
<section class="ccw-hero">
<div><p class="ccw-eyebrow">비공식 독립 가이드 · {premiere.year}년 {premiere.month}월 {premiere.day}일 넷플릭스 공개</p>
<h1>흑백요리사3 예고편에 나온 <span>백수저 식당 {len(cards)}곳</span></h1>
<p>메인 예고편 기준이에요. 셰프 이름은 식당과의 관계를 소개하며 방송 출연을 뜻하지 않아요.</p>
<p class="ccw-sources">{sources(('trailer', 'netflix', 'mbc'))}</p></div>
<div class="ccw-shortcuts">{''.join(shortcuts)}</div></section>
<nav id="find" aria-label="식당명으로 찾기"><strong>식당명으로 찾기</strong>{''.join(index)}</nav>
<div class="ccw-grid">{''.join(cards)}</div>
<p>키친 게놈은 넷플릭스와 무관한 비공식 독립 가이드예요. 출신 식당 목록은 주방에서 일한 이력을 기준으로 정리했으며 방송 출연 여부와는 무관해요.</p>
<p class="cta"><a class="btn p" href="/">계보 지도 보기</a><a class="btn g" href="/directory/">전체 식당 목록</a></p>
</div>'''
    ld = {'@context': 'https://schema.org', '@type': 'CollectionPage', 'name': TITLE,
          'url': BASE + PATH, 'description': description, 'inLanguage': 'ko',
          'mainEntity': {'@type': 'ItemList', 'numberOfItems': len(items), 'itemListElement': items}}
    output = WEB / PATH.strip('/') / 'index.html'
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_text(page(PATH, TITLE, description, body, ld, has_english=False,
                           og_image=PATH + 'share.jpg'), encoding='utf-8')


if __name__ == '__main__':
    build()
