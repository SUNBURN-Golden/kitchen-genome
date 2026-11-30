"""Unverified career claims flagged in seed (`career_checking`) render a '확인 중' label on the static pages."""
import json, os, re, shutil, subprocess, sys
from scripts.lineage_evidence import public_seed

ROOT = os.path.join(os.path.dirname(os.path.abspath(__file__)), '..')


def test_career_checking_label_rendered(tmp_path):
    for folder in ('data', 'scripts', 'web'):
        (tmp_path / folder).mkdir()
    for name in ('data/seed.json', 'scripts/build_pages.py', 'scripts/lineage_evidence.py'):
        shutil.copyfile(os.path.join(ROOT, name), tmp_path / name)
    subprocess.run([sys.executable, tmp_path / 'scripts/build_pages.py'], check=True, capture_output=True)
    seed = json.load(open(os.path.join(ROOT, 'data', 'seed.json'), encoding='utf-8'))
    public = {r['id']: r for r in public_seed(seed)['restaurants']}
    flagged = [r for r in seed['restaurants'] if r.get('career_checking')]
    assert {r['id'] for r in flagged} >= {'finz', 'oct19', 'oddhouse', 'goum', 'onjium_r'}
    badge = '<span class="tag">확인 중</span>'
    for r in flagged:
        html = open(tmp_path / 'web' / 'r' / r['id'] / 'index.html', encoding='utf-8').read()
        merged = public[r['id']]
        fields = dict(re.findall(r'<dt>([^<]+)</dt><dd>(.*?)</dd>', re.search(r'<dl>(.*?)</dl>', html, re.S)[1], re.S))
        for field, label in (('kitchen', '출신 주방'), ('role', '직책·기간')):
            assert fields[label].count(badge) == int(field in r['career_checking']), (r['id'], field)
        note = re.findall(r'<p class="note muted">(.*?)</p>', html, re.S)
        assert len(note) == int(bool(merged.get('note'))), r['id']
        assert ''.join(note).count(badge) == int('note' in r['career_checking']), r['id']
        title = re.search(r'<h1>(.*?)</h1>', html, re.S)[1]
        assert title.count(badge) == int(bool(merged.get('lineage_evidence'))
                                         and merged.get('lineage_status') != 'verified'), r['id']
        assert 'noindex' not in html


def test_spa_badge_prefers_checking():
    js = open(os.path.join(ROOT, 'web', 'app.js'), encoding='utf-8').read()
    assert "const badge=r=>(r.career_checking||[]).length?'<span class=\"tag\">확인 중</span>'" in js
    assert 'const SHOW_VERDICTS=false;' in js and 'const SHOW_NEWSLETTER=false;' in js
