"""Catalog composition is a build step. It must not change daily-owned facts."""
import hashlib
import json
from pathlib import Path
import shutil
import subprocess
import sys
from xml.etree import ElementTree

from bs4 import BeautifulSoup

from scripts.lineage_evidence import public_seed
from scripts.origin_kitchens import REPLAY, site_seed

ROOT = Path(__file__).resolve().parents[1]
WEB = ROOT / 'web'
APPROVED = {row['id'] for row in json.loads((ROOT / 'data/master_origin_kitchens.json').read_text())['kitchens']
            if row['display_ready']}


def seed():
    return json.loads((ROOT / 'data/seed.json').read_text())


def test_catalog_preserves_daily_input_and_lineage_on_repeat_build():
    raw = seed()
    daily = public_seed(raw)
    site = site_seed(raw)
    assert raw == seed()
    assert site_seed(site) == site
    by_id = {r['id']: r for r in site['restaurants']}
    assert [by_id[r['id']] for r in daily['restaurants']] == daily['restaurants']
    assert len(by_id) == len(site['restaurants'])
    assert len(APPROVED) == 67
    kitchens = {k['id']: k for k in site['kitchens']}
    assert APPROVED <= kitchens.keys()
    assert len(kitchens) == len(site['kitchens'])
    assert kitchens['kwonsooksoo']['restaurant_id'] == 'kwon_r'
    assert kitchens['mitou']['restaurant_id'] == 'mitou_r'
    for kid in ['yeast', 'sosuheon']:
        assert kitchens[kid]['restaurant_id'] == kid
        assert kid not in {k['id'] for k in raw['kitchens']}
        assert sum(r['id'] == kid for r in site['restaurants']) == 1

    def walk(kid, seen):
        assert kid not in seen
        for parent in kitchens[kid].get('parent_ids', []):
            assert parent in APPROVED
            walk(parent, seen | {kid})

    for kid in APPROVED:
        walk(kid, set())
    assert not kitchens['noma'].get('michelin')
    assert all(kitchens[kid]['michelin'].startswith('2스타') for kid in ['mosu', 'layeon'])


def test_daily_enrichment_twice_keeps_catalog_out_of_writable_seed(tmp_path):
    for name in ('data/seed.json', 'data/ccw3.ko.json', 'data/rr.py', 'data/enrich_en.py',
                 'data/master_origin_kitchens.json', 'data/ai_review_log.jsonl', 'data/top4_replay.json',
                 'scripts/origin_kitchens.py', 'scripts/en_terms.py', 'scripts/lineage_evidence.py'):
        (tmp_path / name).parent.mkdir(exist_ok=True)
        shutil.copyfile(ROOT / name, tmp_path / name)
    (tmp_path / 'web').mkdir()
    before = seed()
    for _ in range(2):
        subprocess.run([sys.executable, 'data/enrich_en.py'], cwd=tmp_path, check=True)
        after = json.loads((tmp_path / 'data/seed.json').read_text())
        for key in ('ai_reviewed_unlinked', 'ai_promotion', 'career_projection', 'publication_rollbacks'):
            assert after.get(key) == before.get(key)
        for kind in ('restaurants', 'kitchens'):
            assert [x['id'] for x in after[kind]] == [x['id'] for x in before[kind]]
        assert (tmp_path / 'web/data.js').read_bytes() == (WEB / 'data.js').read_bytes()


def test_daily_venue_reconciliation_and_withdrawal():
    # IDs are allocated by replay. A new branch ID or later kitchen projection
    # must not duplicate a catalog kitchen or manufacture an alumni relation.
    raw = {'kitchens': [], 'restaurants': [], 'ai_promotion': {'supports': {}},
           'career_projection': {'kitchens': [], 'restaurants': []}}
    for kid, rid in REPLAY.items():
        venue = 'actual-' + kid
        raw['ai_promotion']['supports'][rid] = {'holder': venue}
        raw['restaurants'].append(dict(id=venue, name=kid))
    projection = raw['career_projection']
    projection['kitchens'].append(dict(id='kg-new', name='비채나', restaurant_id='actual-bicena'))
    projection['restaurants'].append(dict(id='another', name='Another', origins=[
        dict(kitchen_id='kg-new', chef_name='A', evidence=[{'src': 'https://example.org/'}])]))
    site = site_seed(raw)
    assert site == site_seed(site)
    assert len(site['kitchens']) == len(APPROVED)
    assert site['route_aliases'] == {'/k/kg-new/': '/k/bicena/'}
    for k in site['kitchens']:
        if k['id'] in REPLAY:
            assert k['restaurant_id'] == 'actual-' + k['id']
    rows = {r['id']: r for r in site['restaurants']}
    assert not rows['actual-bicena']['origins'] and not rows['actual-fabri-kitchen']['origins']
    edge, = rows['another']['origins']
    assert edge['kitchen_id'] == rows['another']['kitchen'] == 'bicena'
    assert edge['evidence'] == [{'src': 'https://example.org/'}]
    raw['ai_promotion']['supports'].clear()
    raw['career_projection'].clear()
    raw['restaurants'].clear()
    after = site_seed(raw)
    assert not after['restaurants'] and len(after['kitchens']) == 67
    assert all(not k.get('restaurant_id') for k in after['kitchens'])


def test_french_laundry_projection_keeps_one_kitchen_and_its_alumni():
    raw = seed()
    projection = raw['career_projection']
    venue = 'kg-175b7166f8bc'
    projection['kitchens'].append(dict(id='kg-laundry', name='French Laundry', restaurant_id=venue))
    projection['restaurants'].append(dict(id='alum', name='Alum', origins=[
        dict(kitchen_id='kg-laundry', chef_name='A', evidence=[{'src': 'https://example.org/'}])]))
    site = site_seed(raw)
    assert len(site['kitchens']) == 67
    kitchen, = [k for k in site['kitchens'] if k.get('restaurant_id') == venue]
    assert kitchen['id'] == 'the-french-laundry'
    assert site['route_aliases']['/k/kg-laundry/'] == '/k/the-french-laundry/'
    alum = next(r for r in site['restaurants'] if r['id'] == 'alum')
    edge, = alum['origins']
    assert edge['kitchen_id'] == alum['kitchen'] == kitchen['id']
    assert edge['evidence'] == [{'src': 'https://example.org/'}]


def test_bilingual_kitchen_routes_sources_and_jungsik_branches():
    sitemap = {node.text for node in ElementTree.parse(WEB / 'sitemap.xml').iterfind('.//{*}loc')}
    for prefix in ('/', '/en/'):
        directory = BeautifulSoup((WEB / prefix[1:] / 'directory/index.html').read_text(), 'html.parser')
        paths = {a['href'] for a in directory.select('main a[href]')}
        for kid in APPROVED:
            path = f'{prefix}k/{kid}/'
            assert path in paths
            page = BeautifulSoup((WEB / path[1:] / 'index.html').read_text(), 'html.parser')
            assert page.select_one('link[rel=canonical]')['href'] in sitemap
            assert page.select_one('main a[href^="https://"]'), kid
            for anchor in page.select('main a[href^="/"]'):
                target = anchor['href'].split('#')[0].lstrip('/')
                assert (WEB / target / 'index.html').is_file(), (path, target)
            if kid in ('yeast', 'sosuheon'):
                assert page.find('a', href=f'{prefix}r/{kid}/')
                restaurant = WEB / prefix[1:] / 'r' / kid / 'index.html'
                assert f'href="{prefix}k/{kid}/"' in restaurant.read_text()
            if kid == 'jungsik':
                for branch, stars in (('seoul', 2), ('nyc', 3)):
                    detail = page.select_one(f'#jungsik-{branch} + dd')
                    label = f'{stars}스타' if prefix == '/' else f'{stars} MICHELIN Stars'
                    assert label in detail.text and '2026' in detail.text
                    assert detail.a['href'].startswith('https://guide.michelin.com/')


def test_pending_top4_matches_replay_and_expires_on_delivery_or_rollback(tmp_path, monkeypatch):
    from scripts import origin_kitchens

    raw = seed()
    snapshot = json.loads((ROOT / 'data/top4_replay.json').read_text())
    replay = snapshot['restaurants']
    source = json.dumps(raw, ensure_ascii=False, sort_keys=True, separators=(',', ':')).encode()
    audit = (ROOT / 'data/ai_review_log.jsonl').read_bytes()
    if (hashlib.sha256(source).hexdigest() != snapshot['seed_sha256']
            or hashlib.sha256(audit).hexdigest() != snapshot['review_log_sha256']):
        # A later delivery owns all of the live records and their review status.
        assert not origin_kitchens._pending_replay(raw)
        return
    site = site_seed(raw)
    daily = public_seed(raw)
    assert len(site['restaurants']) == len(daily['restaurants']) + 2
    assert len(site['ai_reviewed_unlinked']) == len(raw['ai_reviewed_unlinked']) - 2
    assert sum(len(r['origins']) for r in site['restaurants']) == sum(len(r['origins']) for r in daily['restaurants'])
    for kid, review in REPLAY.items():
        holder = replay[review]['id']
        assert next(k for k in site['kitchens'] if k['id'] == kid)['restaurant_id'] == holder
        restaurant, = [r for r in site['restaurants'] if r['id'] == holder]
        entry, = restaurant['ai_reviewed']
        assert entry['review_id'] == review and entry in raw['ai_reviewed_unlinked']
        claim, = restaurant['career_affiliations']
        assert not restaurant['origins'] and not restaurant.get('chef')
        assert claim['chef_name'] == entry['chef'] and 'chef' in claim['career_checking']
        ref, = claim['evidence']
        assert (ref['src'], ref['quote'], ref['badge']) == (entry['src'], entry['quote'], 'AI 검토')
        for locale, checking in [('', '확인 중'), ('en', 'Checking')]:
            page = (WEB / locale / 'r' / holder / 'index.html').read_text()
            assert checking in page and 'worksFor' not in page and 'alumniOf' not in page
    # A changed audit log (even before the next delivery) fails closed.
    with monkeypatch.context() as m:
        m.setattr(origin_kitchens, 'DATA', tmp_path)
        (tmp_path / 'top4_replay.json').write_bytes((ROOT / 'data/top4_replay.json').read_bytes())
        (tmp_path / 'ai_review_log.jsonl').write_text('{"action":"rollback"}\n')
        assert not origin_kitchens._pending_replay(raw)
    raw['ai_promotion'].setdefault('withdrawn', []).extend(REPLAY.values())
    assert site_seed(raw)['restaurants'] == daily['restaurants']
