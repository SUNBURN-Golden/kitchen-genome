from pathlib import Path
import subprocess
import sys
import xml.etree.ElementTree as ET

from bs4 import BeautifulSoup
import pytest

ROOT = Path(__file__).resolve().parents[1]
WEB = ROOT / 'web'
URL = 'https://kitchengenome.soulbound.co.kr/ccw3/'


@pytest.fixture(scope='module')
def guide():
    for script in ('build_pages.py', 'build_ccw3.py', 'build_feeds.py'):
        subprocess.run([sys.executable, 'scripts/' + script], cwd=ROOT, check=True)
    output = WEB / 'ccw3/index.html'
    assert output.is_file()
    return BeautifulSoup(output.read_text(encoding='utf-8'), 'html.parser')


def test_korean_metadata(guide):
    assert guide.html['lang'] == 'ko'
    assert guide.h1.text == '흑백요리사 3 · 셰프 계보 가이드'
    title = guide.title.text
    description = guide.select_one('meta[name=description]')['content']
    assert '흑백요리사 3' in title and '셰프 계보' in title
    assert '흑백요리사 3' in description and '백수저 식당' in description
    assert guide.select_one('link[rel=canonical]')['href'] == URL
    assert guide.select_one('nav a[lang=en]')['href'] == '/en/'
    assert not guide.select('link[hreflang]')
    assert '/en/ccw3/' not in str(guide)
    assert 'noindex' not in str(guide).lower()
    for key, value in {'title': title, 'description': description, 'url': URL,
                       'type': 'website', 'site_name': '키친 게놈', 'locale': 'ko_KR'}.items():
        assert guide.select_one(f'meta[property="og:{key}"]')['content'] == value


def test_guide_content_and_links(guide):
    visible = guide.body.get_text(' ', strip=True)
    for placeholder in ('{', '}', 'None', 'TODO'):
        assert placeholder not in visible
    trailer = guide.find('h2', string='메인 예고편에 나온 백수저 식당').parent
    assert len(trailer.select('li')) == 10
    assert '이스트' in trailer.select_one('a[href="/r/yeast/"]').text
    paths = {a['href'] for a in guide.select('a[href]')}
    assert {'/r/orzo/', '/r/legume/', '/r/italianclub/', '/r/origin_numbers/', '/r/belong/',
            '/r/soigne_r/', '/r/evett_r/', '/r/kg-449bc361bfc8/', '/r/kg-f95872352f8d/'} <= paths
    assert {p for p in paths if p.startswith('/k/')} == {
        f'/k/{index.parent.name}/' for index in (WEB / 'k').glob('*/index.html')
    }
    for path in paths:
        if path.startswith(('/r/', '/k/')):
            assert (WEB / path.strip('/') / 'index.html').is_file(), path
    app = (WEB / 'app.js').read_text(encoding='utf-8')
    for flag in ('SHOW_VERDICTS', 'SHOW_NEWSLETTER'):
        assert f'const {flag}=false;' in app


def test_korean_sitemap_entry(guide):
    sitemap = (WEB / 'sitemap.xml').read_text(encoding='utf-8')
    assert '/en/ccw3/' not in sitemap
    entries = [node for node in ET.fromstring(sitemap) if node.findtext('{*}loc') == URL]
    assert len(entries) == 1
    assert entries[0].find('{*}link') is None


def test_missing_records_are_plain_text(monkeypatch):
    monkeypatch.syspath_prepend(str(ROOT / 'scripts'))
    import build_ccw3

    monkeypatch.delitem(build_ccw3.RESTAURANTS, 'yeast', raising=False)
    monkeypatch.delitem(build_ccw3.K, 'evett', raising=False)
    assert build_ccw3.trailer_entry('이스트', restaurant='yeast') == '<li>이스트</li>'
    assert build_ccw3.trailer_entry('에빗', kitchen='evett') == '<li>에빗</li>'
