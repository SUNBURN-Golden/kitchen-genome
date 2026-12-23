import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def test_master_origin_kitchens_are_all_exposed():
    seed = json.loads((ROOT / 'data/seed.json').read_text(encoding='utf-8'))
    master = json.loads((ROOT / 'data/master_origin_kitchens.json').read_text(encoding='utf-8'))
    ready = [row for row in master['kitchens'] if row.get('display_ready')]
    assert len(ready) == 67
    assert {row['id'] for row in ready} == {row['id'] for row in seed['kitchens']}
    groups = {'star': 0, 'white': 0, 'seoul': 0}
    for kitchen in seed['kitchens']:
        cats = set(kitchen.get('categories') or [])
        if cats & {'michelin_3star_kr', 'michelin_3star_global'}:
            groups['star'] += 1
        if any(cat.startswith('ccw_') for cat in cats):
            groups['white'] += 1
        if 'kr_curated_hub' in cats:
            groups['seoul'] += 1
        page = ROOT / 'web' / 'k' / kitchen['id'] / 'index.html'
        assert page.is_file(), kitchen['id']
    assert groups == {'star': 17, 'white': 42, 'seoul': 8}
    app = (ROOT / 'web/app.js').read_text(encoding='utf-8')
    for label in ('미슐랭 3스타', '흑백요리사 백수저', '서울 핵심 주방'):
        assert label in app
    assert 'const SHOW_SUBMIT=false;' in app
