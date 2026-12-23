"""Build the Korean Season 3 guide using the same public records as the directory."""
from html import escape
from pathlib import Path

from build_pages import BASE, K, R, alumni_label, chef, link, page, web
from lineage_evidence import is_alum, kitchen_crews

PATH = '/ccw3/'
TITLE = '흑백요리사 3 백수저 식당·셰프 계보 가이드 | 키친 게놈'
DESCRIPTION = ('흑백요리사 3 메인 예고편에 나온 백수저 식당 10곳을 소개해요. '
               '스와니예와 에빗 출신 셰프들이 열거나 이끄는 식당을 계보로 살펴보세요.')
RESTAURANTS = {r['id']: r for r in R}


def trailer_entry(name, *, restaurant=None, kitchen=None, chef_name=None):
    row = K.get(kitchen) if kitchen else RESTAURANTS.get(restaurant)
    # The trailer uses the official 이스트 spelling for 와이스트 (Y'east).
    label = escape(row['name'] if row and restaurant != 'yeast' else name)
    if chef_name:
        label += f' ({escape(chef_name)})'
    if row:
        kind, action = ('k', '계보 보기') if kitchen else ('r', '식당 보기')
        label = f'<a href="/{kind}/{escape(row["id"])}/">{label} <span class="tag">{action}</span></a>'
    return f'<li>{label}</li>'


def lineage(kid, rid, fallback):
    kitchen = K.get(kid)
    restaurant = RESTAURANTS.get(rid)
    name = escape(kitchen['name'] if kitchen else fallback)
    heading = f'<a href="/k/{kid}/">{name}</a>' if kitchen else name
    intro = ''
    if restaurant:
        label = escape(restaurant['name'])
        person = chef(restaurant)
        if person:
            label += f' · {escape(person)} 셰프'
        intro = f'<p><a href="/r/{rid}/">{label}</a></p>'
    items = []
    for row in R:
        if kitchen and is_alum(row, kid):
            crew = escape(kitchen_crews(row, kid) or '셰프 미확인')
            items.append(f'<li><a href="/r/{escape(row["id"])}/">{escape(row["name"])}</a><span>{crew}</span></li>')
    alumni = ''.join(items) or '<li>아직 수집된 기록이 없어요.</li>'
    parents = ''
    if kitchen:
        parent_rows = [K[pid] for pid in (kitchen.get('parent_ids') or []) if pid in K]
        if parent_rows:
            parents = '<p class="muted">이전 주방 · ' + ' · '.join(
                f'<a href="/k/{escape(p["id"])}/">{escape(p["name"])}</a>' for p in parent_rows) + '</p>'
    return f'''<section class="folder-desk"><article class="binder" style="--fc:#1B4FD8"><div class="binder-sheet"><div class="binder-holes" aria-hidden="true"><i style="top:36px"></i><i style="top:50%"></i><i style="bottom:36px"></i></div><div class="binder-clip" aria-hidden="true"></div><h2>{heading} 계보</h2>
{parents}{intro}<p class="muted">출신 셰프가 열거나 이끄는 식당</p>
<ul class="ccw-list">{alumni}</ul></div></article></section>'''


def build():
    trailer = ''.join([
        trailer_entry('목란', restaurant='kg-449bc361bfc8', chef_name='이연복'),
        trailer_entry('홍보각', chef_name='여경래'),
        trailer_entry('비채나'),
        trailer_entry('레스쁘아'),
        trailer_entry('강민철 레스토랑', chef_name='강민철'),
        trailer_entry('가겐', restaurant='kg-f95872352f8d'),
        trailer_entry('이스트', restaurant='yeast'),
        trailer_entry('삼원가든'),
        trailer_entry('에빗', kitchen='evett'),
        trailer_entry('스와니예', kitchen='soigne'),
    ])
    def folder_color(k):
        cats = k.get('categories') or []
        if 'michelin_3star_kr' in cats or 'michelin_3star_global' in cats:
            return '#1B4FD8'
        if any(str(c).startswith('ccw_') for c in cats):
            return '#0E7C5B'
        if 'kr_curated_hub' in cats:
            return '#D98A16'
        return '#DF5327'

    kitchens = list(K.values())
    rows = []
    for i in range(0, len(kitchens), 3):
        chunk = kitchens[i:i + 3]
        tabs = ''.join(
            f'<a class="folder-tab" href="/k/{escape(k["id"])}/" style="--fc:{folder_color(k)}">{escape(k["name"])}<small>{alumni_label(k)}</small></a>'
            for k in chunk
        )
        color = folder_color(chunk[0])
        label = {'#1B4FD8': '미슐랭 3스타', '#0E7C5B': '흑백요리사 백수저', '#D98A16': '서울 핵심 주방'}.get(color, '모태 주방')
        rows.append(
            f'<div class="folder-row" style="--fc:{color}"><div class="folder-body"><span class="folder-meta">{label}</span></div><div class="folder-tabs">{tabs}</div></div>'
        )
    directory = ''.join(rows)
    body = f'''<section class="archive-hero ccw-hero"><p class="kicker">흑백요리사 3</p>
<p class="page-display">Chef Lineage</p>
<h1>흑백요리사 3 · 셰프 계보 가이드</h1>
<p class="lead">2027년 1월 5일 넷플릭스에서 공개되는 흑백요리사 3는 식당 대항전이에요.
40개 식당에서 셰프 4명씩, 총 160명이 겨뤄요. 5주에 걸쳐 총 12화가 공개돼요.</p>
<p>키친 게놈에서 스와니예와 에빗을 출발점으로, 두 주방을 거친 셰프들이 어디에 식당을 열었는지 따라가 보세요.</p>
<p class="cta"><a class="btn p" href="/k/soigne/">스와니예 계보</a> <a class="btn g" href="/k/evett/">에빗 계보</a></p></section>
<section class="paper-band"><h2>메인 예고편에 나온 백수저 식당</h2>
<article class="binder" style="--fc:#DF5327"><div class="binder-sheet"><div class="binder-holes" aria-hidden="true"><i style="top:36px"></i><i style="top:50%"></i><i style="bottom:36px"></i></div><div class="binder-clip" aria-hidden="true"></div><ul class="ccw-list">{trailer}</ul></div></article></section>
{lineage('soigne', 'soigne_r', '스와니예')}
{lineage('evett', 'evett_r', '에빗')}
<section class="folder-desk"><h2>다른 출신 주방 계보</h2>
<p class="muted">주방별로 출신 셰프가 열거나 이끄는 식당 수를 표시했어요.</p>
<div class="folder-stack">{directory}</div>
<p class="cta"><a class="btn p" href="/">셰프 DNA 계보도</a> <a class="btn g" href="/directory/">전체 식당 목록</a></p></section>
<section class="paper-band muted"><h2>출처</h2>
<ul><li>{link('https://www.breaknews.com/1262846', '브레이크뉴스 · 2026년 12월 22일')}</li>
<li>{link('https://www.alphabiz.co.kr/news/articleView.html?idxno=204996', '알파경제 · 2026년 12월 22일')}</li></ul>
<p>방송 정보는 공개된 보도 기준이며, 출연 식당은 메인 예고편에 나온 곳만 정리했어요.</p>
<p>키친 게놈은 넷플릭스와 관련이 없는 독립 사이트예요.</p></section>'''
    ld = {'@context': 'https://schema.org', '@type': 'CollectionPage', 'name': TITLE,
          'url': BASE + PATH, 'description': DESCRIPTION, 'inLanguage': 'ko'}
    output = Path(web) / PATH.strip('/') / 'index.html'
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_text(page(PATH, TITLE, DESCRIPTION, body, ld, has_english=False), encoding='utf-8')


if __name__ == '__main__':
    build()
