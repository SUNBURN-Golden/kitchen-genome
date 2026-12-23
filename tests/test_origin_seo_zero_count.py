"""Check the published origin copy against each page's JSON-LD alumni list."""
from html import escape
import json
from pathlib import Path
import re

WEB = Path(__file__).resolve().parents[1] / 'web'


def test_origin_pages_and_listings_ko():
    _check(lang='ko')


def test_origin_pages_and_listings_en():
    _check(lang='en')


def _check(lang):
    en = lang == 'en'
    root = WEB / 'en' if en else WEB
    directory = (root / 'directory/index.html').read_text(encoding='utf-8')
    home = (WEB / 'en/index.html').read_text(encoding='utf-8')
    assert 'noindex' not in directory.lower()
    assert 'noindex' not in home.lower()
    assert not re.search(r'(?<!\d)0곳|<small class="muted">0</small>', directory)
    assert '· 0 alumni restaurants' not in home

    counts = {}
    for path in sorted(root.glob('k/*/index.html')):
        page = path.read_text(encoding='utf-8')
        assert 'noindex' not in page.lower(), path
        assert not re.search(r'식당 0곳|(?<!\d)0곳을|— 0 Places|(?<!\d)0 restaurants opened', page), path
        data = json.loads(re.search(r'<script type="application/ld\+json">(.*?)</script>', page, re.S)[1])
        count = data['subjectOf']['numberOfItems']
        assert count == len(data['subjectOf']['itemListElement']), path
        slug = path.parent.name
        counts[slug] = count
        name = escape(data['name'])
        href = f'/en/k/{slug}/' if en else f'/k/{slug}/'
        link = f'<a href="{href}">{name}</a>'
        if en:
            label = str(count) if count else 'No records yet'
            home_label = f'{count} alumni restaurants' if count else 'no alumni restaurants recorded yet'
            assert f'{link} · {home_label}</li>' in home
        else:
            label = f'{count}곳' if count else '기록 없음'
        assert f'{link} <small class="muted">{label}</small>' in directory

        if count:
            title = (f'{name} Alumni Restaurants — {count} Places by {name}-Trained Chefs | Kitchen Genome'
                     if en else f'{name} 출신 셰프와 식당 {count}곳 | 키친 게놈')
            assert f'<title>{title}</title>' in page
            continue

        fields = re.findall(
            r'<title>.*?</title>|<meta (?:name="description"|property="og:(?:title|description)")[^>]*>'
            r'|<p class="lead">.*?</p>', page, re.S)
        for field in fields:
            assert not re.search(r'근무 이력|Careers|career records', field, re.I), path

        if en:
            title = f'{name}: Alumni Chef Lineage | Kitchen Genome'
            desc = (f'{name} origin kitchen page. '
                    f'No restaurants opened or led by {name} alumni are recorded yet.')
        else:
            title = f'{name} 출신 셰프 계보 | 키친 게놈'
            desc = (f"{name}({escape(data['alternateName'])}) 출신 주방을 소개해요. "
                    '출신 셰프가 열거나 이끄는 식당은 아직 수집된 기록이 없어요.')
        rating = re.search(r'<dt>(?:MICHELIN|미쉐린)</dt><dd>([^<]+)', page)[1].removesuffix(' · ')
        if rating not in ('Not confirmed', '미확인'):
            desc += f' {name}: {rating}.' if en else f' {rating}.'
        assert f'<title>{title}</title>' in page
        assert f'<meta name="description" content="{desc}">' in page
        assert f'<meta property="og:title" content="{title}">' in page
        assert f'<meta property="og:description" content="{desc}">' in page
        assert f'<p class="lead">{desc}</p>' in page

    assert counts['mingles'] > 0
    assert 0 in counts.values()
