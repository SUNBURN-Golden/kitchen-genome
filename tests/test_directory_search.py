import json
from pathlib import Path
import subprocess

from bs4 import BeautifulSoup
import pytest

from scripts.origin_kitchens import site_seed

ROOT = Path(__file__).resolve().parents[1]
WEB = ROOT / 'web'
MOKRAN = 'kg-449bc361bfc8'
BENU = 'kg-87c8ba2adfb7'


def test_directory_counts_only_public_restaurants_and_keeps_status():
    seed = json.loads((ROOT / 'data/seed.json').read_text())
    rows = site_seed(seed)['restaurants']
    total = len(rows)
    linked = sum(bool(r['origins']) for r in rows)
    assert seed['ai_reviewed_unlinked']
    for prefix, intro, badges in (
        ('', f'식당 {total}곳 중 {linked}곳의 출신 주방을 기록했어요', ('출처 확인', '확인 중', '미검증', '관련 이력', '출처 상충')),
        ('en/', f'origin kitchens for {linked} of the {total} restaurants',
         ('Source verified', 'Checking', 'Unverified', 'Related', 'Conflicting sources')),
    ):
        path = WEB / prefix / 'directory/index.html'
        assert path.stat().st_size < 30_000
        directory = BeautifulSoup(path.read_text(), 'html.parser')
        assert intro in directory.select_one('.lead').text
        assert intro in directory.select_one('meta[name=description]')['content']
        assert not directory.select('.ai-reviewed, .tag.ai')
        assert {a['href'] for a in directory.select(f'main a[href^="/{prefix}r/"]')} == {
            f'/{prefix}r/{r["id"]}/' for r in rows}
        assert set(badges) <= {tag.text for tag in directory.select('main .tag')}


def test_compact_map_data_retains_public_evidence():
    bundle = (WEB / 'data.js').read_text()
    assert len(bundle.encode()) < 400_000
    for field in ('ai_reviewed', 'ai_reviewed_unlinked', 'extraction_id', 'review_id', 'request_id', 'publication'):
        assert f'"{field}"' not in bundle
    data = json.loads(bundle.removeprefix('window.SEED=').removesuffix(';'))
    row = next(r for r in data['restaurants'] if r['id'] == MOKRAN)
    assert not row.get('chef') and not row['origins']
    affiliation = next(edge for edge in row['career_affiliations'] if edge['chef_name'] == '이연복')
    assert 'chef' in affiliation['career_checking']
    assert affiliation['evidence'][0]['badge'] == 'AI 검토' and affiliation['evidence'][0]['src']
    public = site_seed(json.loads((ROOT / 'data/seed.json').read_text()))
    for kind in ('kitchens', 'restaurants'):
        by_id = {r['id']: r for r in data[kind]}
        for r in public[kind]:
            for key in ('origins', 'career_affiliations'):
                for edge, shipped in zip(r.get(key, []), by_id[r['id']].get(key, []), strict=True):
                    assert shipped['evidence'] == [
                        {k: ref[k] for k in ('src', 'kind', 'quote', 'badge') if ref.get(k) is not None}
                        for ref in edge.get('evidence', [])], (r['id'], key)


@pytest.mark.parametrize(('prefix', 'district', 'unknown'), [('', '지역', '미확인'), ('en/', 'Location', 'Not confirmed')])
def test_no_invented_city_or_current_chef(prefix, district, unknown):
    page = BeautifulSoup((WEB / prefix / 'r' / MOKRAN / 'index.html').read_text(), 'html.parser')
    assert page.find('dt', string=district).find_next_sibling('dd').text == unknown
    assert page.select_one('.ai-reviewed .tag.ai') and '이연복' in page.main.text
    schema = page.select_one('script[type="application/ld+json"]').string
    assert 'worksFor' not in schema and 'addressLocality' not in schema


def test_home_actions_and_public_policy():
    for path in ('index.html', 'en/index.html'):
        home = BeautifulSoup((WEB / path).read_text(), 'html.parser')
        assert home.html['data-theme'] == 'dark'
        assert home.select_one('header #theme-btn')
        button = home.select_one('header #saved-btn')
        assert button.text and not button.has_attr('hidden')
        assert home.find(id=button['aria-controls'])
    for path in WEB.rglob('*.html'):
        content = path.read_text().lower()
        assert 'noindex' not in content and '/en/ccw3/' not in content, path
        assert '제보해 주세요' not in content and 'kg-news' not in content, path


@pytest.fixture
def map_page():
    playwright = pytest.importorskip('playwright.sync_api')

    def local_assets(route):
        name = route.request.url.removeprefix('https://map.test/')
        if name in ('index.html', 'en/index.html', 'style.css', 'app.js', 'data.js', 'auth.js'):
            route.fulfill(path=WEB / name)
        else:
            route.abort()

    with playwright.sync_playwright() as pw:
        if not Path(pw.chromium.executable_path).is_file():
            pytest.skip('Playwright Chromium is not installed')
        browser = pw.chromium.launch(executable_path=pw.chromium.executable_path)
        page = browser.new_page(viewport={'width': 844, 'height': 390}, has_touch=True, reduced_motion='reduce')
        page.set_default_timeout(3000)
        page.route('**/*', local_assets)
        yield page
        browser.close()


def test_landscape_saved_and_search_clicks_above_open_inspector(map_page):
    page = map_page
    page.goto('https://map.test/index.html')
    page.evaluate("setSaved(['orzo','legume','belong'])")
    page.locator('#sheet-bar').click()
    assert page.locator('#sheet.open').is_visible()
    page.locator('#saved-btn').click()
    page.locator('#saved-drawer [data-jump="belong"]').click()
    assert page.url.endswith('#/r/belong')
    assert page.locator('#sheet.open').is_visible()
    page.locator('#q').fill('a')
    result = page.locator('#suggest button').last
    target = f"#/{result.get_attribute('data-kind')}/{result.get_attribute('data-id')}"
    result.click()
    assert page.url.endswith(target)


@pytest.mark.parametrize(('prefix', 'panel', 'label', 'badge'), [
    ('', '#sheet-body', '정한세 · 과거 근무 · 확인 중', 'AI 검토'),
    ('en/', '#inspector', '정한세 · Former staff · Checking', 'AI-reviewed'),
])
def test_kitchen_search_prioritizes_the_matched_claim(map_page, prefix, panel, label, badge):
    page = map_page
    if panel == '#inspector':
        page.set_viewport_size({'width': 1280, 'height': 800})
    page.goto(f'https://map.test/{prefix}index.html')
    page.locator('#q').fill('정한세')
    page.locator('#suggest button[data-kind="k"][data-id="mingles"]').click()
    assert page.url.endswith('#/k/mingles')
    inspector = page.locator(panel)
    first = inspector.locator('article').first
    assert label in first.inner_text()
    link = first.locator('a.src-row')
    assert link.is_visible() and link.get_attribute('href') == 'https://nextdaily.co.kr/news/articleView.html?idxno=254582'
    assert '전 밍글스 출신 정한세' in link.inner_text()
    assert link.locator('.tag.ai').inner_text() == badge
    link.click(trial=True)
    more = inspector.locator('article details').first
    extra = more.locator('a.src-row').last
    assert not extra.is_visible()
    more.locator('summary').click()
    assert extra.is_visible()
    extra.click(trial=True)
    assert inspector.locator('.insp-body').evaluate('el => el.scrollWidth <= el.clientWidth')


def run_map(lang, checks):
    # Run the shipped helpers with the real bundle, without booting the map.
    js = r'''
const assert = require('node:assert/strict');
global.window = {};
global.document = {documentElement:{lang:process.argv[2],dataset:{}},readyState:'loading',addEventListener(){}};
require('./web/data.js');
''' + (WEB / 'app.js').read_text() + '\n' + checks
    return subprocess.run(['node', '-', lang], input=js, text=True, cwd=ROOT, check=True,
                          stdout=subprocess.PIPE).stdout


@pytest.mark.parametrize('lang', ['ko', 'en'])
def test_chef_search_affiliations(lang):
    run_map(lang, r'''
const son = searchHits('손종원');
for(const id of ['lamant','eatanic']){
  const hit = son.find(h=>h.id===id);
  assert.equal(hit.meta,EN?'Son Jong-won · Current staff · Source verified':'손종원 · 재직 · 출처 확인',id);
}
const mokran = restaurants.find(r=>r.name==='목란');
const result = searchHits('이연복').find(h=>h.id===mokran.id);
assert.equal(result.label,EN?'Mokran':'목란');
assert.equal(result.meta,EN?'이연복 · Affiliation · Checking':'이연복 · 재직 이력 · 확인 중');
assert.ok(!chefName(mokran));
state.sel={type:'r',id:mokran.id};
const detail = inspectorHtml();
assert.ok(detail.includes(result.meta));
assert.doesNotMatch(detail,/서울|Seoul/);
''')


def test_chef_search_prefers_verification_then_current_employment():
    run_map('ko', r'''
const checked = {chef_name:'김사례',lineage_status:'verified',career_checking:['role']};
const pending = {...checked,career_checking:['chef']};
const edges = [
  {...pending,relation:'former'}, {...pending,relation:'current'},
  {...checked,relation:'former'}, {...checked,relation:'current'}
];
restaurants.push({id:'rank',name:'찾기 예시',career_affiliations:edges});
for(const expected of ['재직 · 출처 확인','과거 근무 · 출처 확인','재직 이력 · 확인 중','과거 근무 · 확인 중']){
  assert.equal(searchHits('김사례')[0].meta,'김사례 · '+expected);
  edges.pop();
}
''')


@pytest.mark.parametrize(('lang', 'badge'), [('ko', 'AI 검토'), ('en', 'AI-reviewed')])
def test_mokran_career_source_badge(lang, badge):
    src, html = json.loads(run_map(lang, r'''
const mokran = restaurants.find(r=>r.name==='목란');
const career = mokran.career_affiliations.find(e=>e.chef_name==='이연복');
const source = career.evidence.find(ref=>ref.badge==='AI 검토');
state.sel={type:'r',id:mokran.id};
console.log(JSON.stringify([source.src,inspectorHtml()]));
'''))
    inspector = BeautifulSoup(html, 'html.parser')
    link, = inspector.find_all('a', class_='src-row', href=src)
    assert link.select_one('.tag.ai').text == badge


@pytest.mark.parametrize(('lang', 'former', 'current', 'badge'), [
    ('ko', '코리 리 · 과거 근무 · 확인 중', '코리 리 · 재직 이력 · 확인 중', 'AI 검토'),
    ('en', '코리 리 · Former staff · Checking', '코리 리 · Affiliation · Checking', 'AI-reviewed'),
])
def test_benu_keeps_review_on_the_specific_affiliation(lang, former, current, badge):
    html = run_map(lang, f"state.sel={{type:'r',id:'{BENU}'}}; console.log(inspectorHtml());")
    inspector = BeautifulSoup(html, 'html.parser')
    url = 'https://koreadaily.com/article/20260602153634939'
    quote = '샌프란시스코의 미쉐린 3스타 레스토랑 베누의 코리 리 셰프.'
    links = inspector.find_all('a', class_='src-row', href=url)
    assert len(links) == 2
    for label, reviewed in ((former, False), (current, True)):
        link, = [a for a in links if label in a.find_parent('article').text]
        assert quote in link.text
        assert [tag.text for tag in link.select('.tag.ai')] == ([badge] if reviewed else [])
    assert [a.span.text for a in inspector.select('a.src-row')] == ['01', '02', '03', '02']
    assert inspector.select('.spec dd')[-1].text == '3'


@pytest.mark.parametrize('lang', ['ko', 'en'])
def test_kitchen_inspector_preserves_lineage_and_all_sources(lang):
    panels = json.loads(run_map(lang, r'''
console.log(JSON.stringify(kitchens.map(k=>{
  state.sel={type:'k',id:k.id};
  const rows=[k,...alumniOf(k.id)];
  const urls=rows.flatMap(r=>[r.lineage_src,r.michelin_src,r.official_source_url,r.bluer_official_url,
    r.url,...(r.press||[]),...(r.lineage_evidence||[]).map(ref=>ref.src),
    ...careers(r).flatMap(e=>e.evidence.map(ref=>ref.src))]).filter(sourceUrl);
  return [k.id,inspectorHtml(),urls,alumniOf(k.id).map(r=>r.lineage_src).filter(sourceUrl)];
})));
'''))
    for kid, html, urls, lineage in panels:
        panel = BeautifulSoup(html, 'html.parser')
        links = panel.select('a.src-row')
        numbers = {link['href']: int(link.span.text) for link in links}
        assert set(numbers) == set(urls), kid
        assert set(numbers.values()) == set(range(1, len(numbers) + 1)), kid
        assert all(numbers[a['href']] == int(a.span.text) for a in links), kid
        assert panel.select('.spec dd')[1].text == str(len(set(urls))), kid
        if kid in ('soigne', 'evett'):
            assert len(set(lineage)) == {'soigne': 4, 'evett': 1}[kid]
            visible = [link['href'] for link in links if not link.find_parent('details')]
            assert set(lineage) <= set(visible[:8]), kid


@pytest.mark.parametrize('lang', ['ko', 'en'])
def test_map_search_and_inspector(lang):
    run_map(lang, r'''
restaurants.push({
  id:'example', name:'찾기 예시', name_en:'Sample Venue',
  origins:[{kitchen_id:'soigne',chef_name:'김사례',chef_name_en:'Sample Chef',lineage_status:'verified'}],
  career_affiliations:[{relation:'former',period:'2018–2019',chef_name:'이예전',chef_name_en:'Old Name',
    career_checking:['chef'],evidence:[{src:'https://sample.test'},{src:'https://sample.test'},{src:'bad URL'}]}]
});
assert.equal(SHOW_VERDICTS,false);
assert.equal(SHOW_NEWSLETTER,false);
assert.equal(districtOf({city:' ',area:''}),T.unconfirmed);
assert.equal(districtOf({city:'서울'}),EN?'Seoul':'서울');
const onHits=searchHits('ON');
assert.equal(onHits.length,12);
assert.equal(onHits[0].id,'on');
assert.equal(onHits[0].label,EN?'ON':'레스토랑 온');
for(const q of ['이스트','와이스트',"Y'east",'Y’east'])assert.ok(searchHits(q).some(hit=>hit.id==='yeast'),q);
for(const q of ['흑백요리사3','흑백요리사 3','백수저'])assert.equal(searchHits(q)[0].href,'/ccw3/');
assert.ok(searchHits('GAGGEN').some(h=>h.id==='kg-f95872352f8d'));
assert.ok(searchHits('JOSEPH LIDGERWOOD').some(h=>h.id==='evett_r'));
assert.ok(searchHits('Soigne').some(h=>h.id==='soigne'));
for(const q of ['김사례','Sample Chef','Sample Venue','이예전','Old Name']){
  assert.ok(searchHits(q).some(hit=>hit.id==='example'),q);
}
assert.match(searchHits('Sample Chef')[0].meta,EN?/Soigné.*Source verified/:/스와니예.*출처 확인/);
assert.match(searchHits('이예전')[0].meta,EN?/Former staff.*2018.*Checking/:/과거 근무.*2018.*확인 중/);
const sample = restaurants.at(-1);
assert.equal(srcList(sample).count,1);
assert.deepEqual(srcList(sample).claims[1].refs,[{src:'https://sample.test',number:1}]);
assert.doesNotMatch(sourceRows(srcList(sample)),/tag ai/);
''')


@pytest.mark.parametrize(('lang', 'badge'), [('ko', 'AI 검토'), ('en', 'AI-reviewed')])
def test_shared_source_preserves_origin_and_distinct_quotes_within_a_claim(lang, badge):
    html = run_map(lang, r'''
const src='https://sample.test/?a=1&b=2';
const origin={src,kind:'lineage',quote:'Origin <chef> & "kitchen"',badge:'AI 검토'};
const plain={src,quote:'First quote'};
const reviewed={src,quote:'Second quote',badge:'AI 검토'};
const unsafe={src:'javascript:alert(1)',quote:'Never show',badge:'AI 검토'};
restaurants.push({
  id:'example', name:'Sample', press:[src], lineage_src:src, kitchen:'soigne',
  origins:[{kitchen_id:'soigne',chef_name:'Chef A',relation:'training',
    lineage_status:'verified',evidence:[origin]}],
  career_affiliations:[{chef_name:'Chef B',relation:'former',career_checking:['chef'],
    evidence:[plain,plain,reviewed,unsafe]}]
});
state.sel={type:'r',id:'example'};
console.log(inspectorHtml());
''')
    inspector = BeautifulSoup(html, 'html.parser')
    assert 'Never show' not in html and 'javascript:' not in html and not inspector.find('chef')
    assert inspector.select('.spec dd')[-1].text == '1'
    origin, job = inspector.select('article')
    assert 'Chef A' in origin.text and ('Training' if lang == 'en' else '수련') in origin.text
    assert 'Chef B' in job.text and ('Checking' if lang == 'en' else '확인 중') in job.text
    links = inspector.select('a.src-row')
    assert {a['href'] for a in links} == {'https://sample.test/?a=1&b=2'}
    assert [(a.q.text, [t.text for t in a.select('.tag.ai')]) for a in links] == [
        ('Origin <chef> & "kitchen"', [badge]), ('First quote', []), ('Second quote', [badge])]


@pytest.mark.parametrize('lang', ['ko', 'en'])
def test_kitchen_search_matches_both_approved_names_and_branch_aliases(lang):
    run_map(lang, r"""
const master = require('./data/master_origin_kitchens.json');
for(const row of master.kitchens.filter(k=>k.display_ready)){
  for(const name of [row.name_ko,row.name_en]){
    assert.ok(searchHits(name).some(h=>h.kind==='k'&&h.id===row.id),name);
  }
}
for(const id of ['yeast','sosuheon']){
  const hits=searchHits(K[id].name).filter(h=>h.id===id);
  assert.equal(hits.length,2);
  assert.ok(hits.some(h=>h.kind==='k')&&hits.some(h=>h.kind!=='k'));
}
for(const q of ['정식당 서울','정식당 뉴욕','Jungsik NYC','Jungsik Seoul']){
  const hit=searchHits(q).find(h=>h.kind==='k'&&h.id==='jungsik');
  assert.match(hit.meta,EN?/Seoul 2.*New York 3/:/서울 2스타.*뉴욕 3스타/);
}
assert.equal(starLabel('3스타 이력'),'');
assert.equal(starLabel('과거 3스타'),'');
""")


@pytest.mark.parametrize(('prefix', 'width', 'height'), [('', 1440, 900), ('en/', 390, 844)])
def test_marker_placement_filters_and_empty_kitchen(map_page, prefix, width, height):
    page = map_page
    page.set_viewport_size({'width': width, 'height': height})
    page.goto(f'https://map.test/{prefix}index.html')
    page.evaluate('document.fonts.ready')
    assert page.locator('html').get_attribute('data-theme') == 'dark'
    for group, count in [('', 67), ('ccw3', 10), ('white', 42), ('stars', 17), ('seoul', 8)]:
        page.locator(f'[data-filter="{group}"]').click()
        hubs = page.locator('#nodes .hub')
        assert hubs.count() == count
        assert hubs.evaluate_all("""nodes=>nodes.every(node=>{
            const {x,y,width,height}=node.getBoundingClientRect();
            return document.elementFromPoint(x+width/2,y+height/2)?.closest('.node')===node;
        })"""), group
    page.locator('#q').fill('이스트')
    page.locator('#suggest [data-kind=k][data-id=yeast]').click()
    assert page.url.endswith('#/k/yeast')
    inspector = page.locator('#sheet-body' if prefix else '#inspector')
    assert inspector.locator(f'a[href="/{prefix}r/yeast/"]').count() == 1
    assert ('No restaurants recorded yet.' if prefix else '아직 수집된 식당 기록이 없어요.') in inspector.inner_text()
    assert not inspector.locator('[data-focus]').count()
    if prefix:
        page.locator('.sheet-close').click()
    page.locator('#theme-btn').click()
    assert page.locator('html').get_attribute('data-theme') == 'light'
    page.locator('#zreset').click()
    assert page.locator('.node.hub').count() == 67


def test_shared_restaurant_uses_local_coordinates_and_one_saved_id(map_page):
    page = map_page
    page.set_viewport_size({'width': 1440, 'height': 900})
    page.goto('https://map.test/index.html')
    page.evaluate("""() => {
        const r=restaurantById.get('vinho');
        r.origins.push({...r.origins[0],kitchen_id:'evett'});
        redraw();
    }""")
    buttons = page.locator('.node.rest[data-id=vinho]')
    assert set(buttons.evaluate_all("items=>items.map(b=>b.dataset.kid)")) == {'mingles', 'evett'}
    assert len(set(buttons.evaluate_all("items=>items.map(b=>b.style.left+','+b.style.top)"))) == 2
    page.locator('.node.rest[data-id=vinho][data-kid=evett]').click()
    assert page.url.endswith('#/r/vinho')
    page.locator('#inspector [data-save]').click()
    assert page.evaluate('savedIds()') == ['vinho']
    page.locator('#inspector [data-focus=evett]').click()
    assert page.locator('.node.hub').count() == 1
    assert buttons.count() == 1
    page.locator('#zreset').click()
    assert buttons.count() == 2
