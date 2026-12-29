"""The Korean trailer guide must work as a static page, including every destination."""
import json
from pathlib import Path
import shutil
import subprocess
import sys
import xml.etree.ElementTree as ET

from bs4 import BeautifulSoup
import pytest

ROOT = Path(__file__).resolve().parents[1]
WEB = ROOT / 'web'
BASE = 'https://kitchengenome.soulbound.co.kr'
URL = BASE + '/ccw3/'
NAMES = {'목란', '홍보각', '비채나', '레스쁘아', '강민철 레스토랑', '가겐', '이스트', '삼원가든', '에빗', '스와니예'}


def parse(path):
    return BeautifulSoup(path.read_text(encoding='utf-8'), 'html.parser')


@pytest.fixture(scope='module')
def built_site(tmp_path_factory):
    # Exercise the same clean web build that deploy.sh runs, without rewriting the checkout.
    site = tmp_path_factory.mktemp('guide')
    for source in ('data/seed.json', 'data/ccw3.ko.json', 'data/enrich_en.py', 'data/rr.py',
                   'scripts/build_deploy.py', 'scripts/build_ccw3.py', 'data/top4_replay.json', 'data/ai_review_log.jsonl',
                   'data/master_origin_kitchens.json', 'scripts/origin_kitchens.py', 'scripts/build_pages.py',
                   'scripts/build_pages_en.py', 'scripts/build_feeds.py', 'scripts/lineage_evidence.py',
                   'scripts/en_terms.py', 'scripts/templates/en_login.html'):
        (site / source).parent.mkdir(exist_ok=True, parents=True)
        shutil.copyfile(ROOT / source, site / source)
    (site / 'web').mkdir()
    subprocess.run([sys.executable, 'scripts/build_deploy.py', '--web-only'], cwd=site, check=True)
    for path in ('data/seed.json', 'web/ccw3/index.html', 'web/sitemap.xml', 'web/data.js',
                 'web/directory/index.html', 'web/en/directory/index.html', 'web/en/login/index.html'):
        assert (site / path).read_bytes() == (ROOT / path).read_bytes(), path
    assert not (site / 'web/en/ccw3').exists()
    return site


@pytest.fixture(scope='module')
def guide(built_site):
    return parse(built_site / 'web/ccw3/index.html')


def test_korean_metadata(guide):
    assert guide.html['lang'] == 'ko' and guide.html['data-theme'] == 'dark'
    assert guide.select_one('header button[data-theme-toggle]')
    assert guide.select_one('link[rel=canonical]')['href'] == URL
    assert guide.select_one('header a[lang=en]')['href'] == '/en/'
    assert not guide.select('[hreflang]') and '/en/ccw3/' not in str(guide)
    assert guide.title.text == '흑백요리사3 백수저 식당 10곳과 셰프 계보 | 키친 게놈'
    assert guide.h1.text == '흑백요리사3 예고편에 나온 백수저 식당 10곳'
    desc = guide.select_one('meta[name=description]')['content']
    assert '예고편' in desc and '백수저 식당 10곳' in desc
    og = {m['property']: m['content'] for m in guide.select('meta[property^="og:"]')}
    assert og['og:title'] == guide.title.text and og['og:description'] == desc
    assert og['og:url'] == URL and og['og:type'] == 'website'
    assert og['og:site_name'] == '키친 게놈' and og['og:locale'] == 'ko_KR'
    assert og['og:image'].startswith(BASE + '/')
    assert (WEB / og['og:image'][len(BASE)+1:]).is_file()


def test_visible_cards_and_structured_data(guide):
    text = guide.main.get_text(' ', strip=True)
    assert '비공식 독립 가이드' in text and '메인 예고편' in text
    assert '조셉 리저우드' in text and '최현아 / 원진희' in text
    assert '최현아 셰프는 도쿄의 칸다' in text and '원진희 셰프는 쿠로기' in text
    assert '최준호' not in text
    cards = guide.select('main article')
    assert len(cards) == 10 and {card.h2.text for card in cards} == NAMES
    assert [(a['href'], a.text) for a in guide.select('#find a')] == [
        ('#' + card['id'], card.h2.text) for card in cards]
    schema = json.loads(guide.select_one('script[type="application/ld+json"]').string)
    assert schema['@type'] == 'CollectionPage' and schema['url'] == URL
    assert schema['name'] == guide.title.text and schema['inLanguage'] == 'ko'
    listing = schema['mainEntity']
    assert listing['@type'] == 'ItemList' and listing['numberOfItems'] == len(cards)
    assert listing['itemListElement'] == [
        {'@type': 'ListItem', 'position': n, 'name': card.h2.text, 'url': URL + '#' + card['id']}
        for n, card in enumerate(cards, 1)]
    for card in cards:
        assert card.select_one('time[datetime]') and card.select_one('a[href^="https://"]')
    for a in guide.select('a[href^="#"]'):
        assert guide.find(id=a['href'][1:])


def test_lineage_and_generated_destinations(guide):
    evett = guide.select_one('#evett > p:not([class])').text
    assert '에빗 출신 신용우 셰프의 빌롱' in evett and '다음 주방' not in evett
    soigne = guide.select_one('#soigne > p:not([class])').text
    assert soigne.count('김호윤') == 1 and '식당 4곳' in soigne
    expected = {'soigne': {'orzo': '오스테리아 오르조', 'italianclub': '더 이탈리안 클럽',
                           'legume': '레귬', 'origin_numbers': '칸티크'},
                'evett': {'belong': '빌롱'}}
    for kid, alumni in expected.items():
        card = guide.find(id=kid)
        assert {a['href']: a.text for a in card.select('li a')} == {
            f'/r/{rid}/': name for rid, name in alumni.items()}
        assert f'{card.h2.text} 출신 식당 {len(alumni)}곳' in guide.select_one(f'a[href="/k/{kid}/"]').text
    paths = {a['href'] for a in guide.select('main a[href]') if a['href'].startswith(('/k/', '/r/'))}
    assert {'/k/soigne/', '/k/evett/', '/r/soigne_r/', '/r/evett_r/', '/r/kg-449bc361bfc8/',
            '/r/kg-f95872352f8d/', '/r/yeast/'} <= paths
    assert guide.select_one('a[href="/r/yeast/"]').text == '이스트'
    for path in paths | {'/', '/directory/'}:
        page = parse(WEB / path.strip('/') / 'index.html')
        assert page.select_one('link[rel=canonical]')['href'] == BASE + path
        assert page.select_one('header a[href="/ccw3/"]').text == '흑백요리사3'
        assert page.select_one('link[hreflang=en]')['href'] == BASE + '/en' + path


def test_lineage_copy_follows_withdrawn_verification(built_site, tmp_path):
    # Keep all destination pages in place so only the evidence changes.
    site = shutil.copytree(built_site, tmp_path / 'site')
    seed_path = site / 'data/seed.json'
    seed = json.loads(seed_path.read_text())
    rows = {row['id']: row for row in seed['restaurants']}

    def rebuild():
        seed_path.write_text(json.dumps(seed, ensure_ascii=False))
        subprocess.run([sys.executable, 'scripts/build_ccw3.py'], cwd=site, check=True)
        page = parse(site / 'web/ccw3/index.html')
        description = page.select_one('meta[name=description]')['content']
        assert page.select_one('meta[property="og:description"]')['content'] == description
        assert json.loads(page.select_one('script[type="application/ld+json"]').string)['description'] == description
        return page, description

    for rid in ('belong', 'orzo', 'italianclub'):
        rows[rid]['lineage_status'] = 'unverified'
    page, description = rebuild()
    assert '에빗' not in description and '스와니예' in description
    assert not page.select('.ccw-shortcuts a[href="/k/evett/"], #evett .ccw-alumni, #evett .tag.v')
    assert '빌롱' not in page.main.text and '신용우' not in page.main.text
    assert '김호윤' not in page.main.text
    assert '식당 2곳' in page.select_one('#soigne > p:not([class])').text
    assert {a['href'] for a in page.select('#soigne li a')} == {'/r/legume/', '/r/origin_numbers/'}

    for rid in ('legume', 'origin_numbers'):
        rows[rid]['career_checking'] = ['kitchen']
    page, description = rebuild()
    assert '출신' not in description
    assert not page.select('.ccw-shortcuts a, .ccw-alumni, .ccw-card .tag.v')
    for kid in ('soigne', 'evett'):
        blurb = page.select_one(f'#{kid} > p:not([class])').text
        assert blurb.strip() and '출신' not in blurb and '계보' not in blurb


def test_korean_sitemap_entry(guide):
    sitemap = (WEB / 'sitemap.xml').read_text()
    assert '/en/ccw3/' not in sitemap and sitemap.count(URL) == 1
    entry, = [row for row in ET.fromstring(sitemap) if row.findtext('{*}loc') == URL]
    assert entry.find('{*}link') is None
    assert entry.findtext('{*}lastmod') == guide.time['datetime']


def test_import_and_missing_or_unverified_records(tmp_path):
    for name in ('data/seed.json', 'data/ccw3.ko.json', 'scripts/build_ccw3.py',
                 'data/master_origin_kitchens.json', 'scripts/origin_kitchens.py',
                 'scripts/build_pages.py', 'scripts/en_terms.py', 'scripts/lineage_evidence.py'):
        (tmp_path / name).parent.mkdir(exist_ok=True)
        shutil.copyfile(ROOT / name, tmp_path / name)
    # Simulate incomplete output in a clean build. Importing must not rebuild the missing pages.
    for path in ('k/soigne', 'r/orzo', 'r/legume', 'r/yeast'):
        dest = tmp_path / 'web' / path
        dest.mkdir(parents=True)
        (dest / 'index.html').write_text('sentinel')
    subprocess.run([sys.executable, '-c', '''
import build_ccw3 as guide
del guide.RESTAURANTS['yeast']
guide.RESTAURANTS['orzo']['origins'][0]['career_checking'] = ['chef']
guide.build()
'''], cwd=tmp_path / 'scripts', check=True)
    assert (tmp_path / 'web/r/yeast/index.html').read_text() == 'sentinel'
    built = parse(tmp_path / 'web/ccw3/index.html')
    assert built.select_one('#yeast h2').text == '이스트'
    assert not built.select('a[href="/r/yeast/"], a[href="/k/evett/"], a[href="/r/orzo/"]')
    assert [a['href'] for a in built.select('#soigne li a')] == ['/r/legume/']
    assert '스와니예 출신 성시우 셰프의 레귬' in built.select_one('#soigne').text
    assert '김호윤' not in built.main.text and '빌롱' not in built.main.text
