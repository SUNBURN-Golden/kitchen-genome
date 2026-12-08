"""Foundation unit tests: polite net layer, raw store, html helpers (offline)."""
import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, 'daemon'))
sys.path.insert(0, os.path.join(ROOT, 'tests'))

from kg_collect import htmlx   # noqa: E402
from kg_collect.net import PoliteNet, Response   # noqa: E402
from kg_collect.rawstore import RawStore   # noqa: E402


# ── net ──
def make_net(routes, delay=5.0):
    sleeps, t = [], [0.0]
    def transport(url, headers, timeout):
        t[0] += 0.01
        return routes(url)
    return PoliteNet(transport=transport, sleep=lambda s: (sleeps.append(s), t.__setitem__(0, t[0] + s)), clock=lambda: t[0], min_delay=delay), sleeps


def test_net_obeys_robots_disallow_and_crawl_delay():
    def routes(url):
        if url.endswith('/robots.txt'):
            return Response(url, 200, {'content-type': 'text/plain'}, b'User-agent: *\nDisallow: /private\nCrawl-delay: 9\n')
        return Response(url, 200, {'content-type': 'text/html'}, b'<html>ok</html>')
    net, sleeps = make_net(routes)
    assert net.get('https://hankyung.com/private/a').error == 'robots'
    net.get('https://hankyung.com/a')
    net.get('https://hankyung.com/b')
    assert max(sleeps) >= 8.9                                  # Crawl-delay 9 beats our 5 s minimum


def test_net_pauses_domain_on_block_and_never_retries_it():
    calls = []
    def routes(url):
        calls.append(url)
        return Response(url, 404 if url.endswith('robots.txt') else 429, {}, b'slow down')
    net, _ = make_net(routes)
    assert net.get('https://y.test/a').status == 429
    r = net.get('https://y.test/b')
    assert r.error == 'domain_paused' and not any(u.endswith('/b') for u in calls)


def test_net_banned_host_is_never_requested():
    called = []
    net, _ = make_net(lambda u: called.append(u) or Response(u, 200, {}, b'x'))
    assert net.get('https://www.instagram.com/p/abc').error == 'banned'
    assert not called


# ── rawstore / htmlx ──
def test_rawstore_is_content_addressed(tmp_path):
    r = RawStore(str(tmp_path))
    a = r.put('h.test', b'abc', 'html')
    assert r.put('h.test', b'abc', 'html') == a and r.read(a[0]) == b'abc'


def test_feed_links_and_pagination():
    h = '<html><head><link rel="alternate" type="application/rss+xml" href="/rss.xml"></head><body><a rel="next" href="/p2">next</a></body></html>'
    assert htmlx.feed_links(h, 'https://a.test/x') == ['https://a.test/rss.xml']
    assert htmlx.parse_html(h + '<p>' + 'x' * 10 + '</p>', 'https://a.test/p1')['next_url'] == 'https://a.test/p2'


def test_rawstore_reads_gzip_when_plain_file_is_absent(tmp_path):
    import gzip

    store = RawStore(str(tmp_path))
    rel, digest = store.put('h.test', b'hello-raw', 'txt')
    path = tmp_path / rel
    gz = path.parent / (path.name + '.gz')
    gz.write_bytes(gzip.compress(path.read_bytes()))
    path.unlink()
    assert store.read(rel) == b'hello-raw' and store.read_text(rel) == 'hello-raw'
    assert store.put('h.test', b'hello-raw', 'txt') == (rel, digest)
    assert not path.exists() and gz.exists()


def test_raw_path_helpers_read_gzip_sibling(tmp_path):
    import gzip
    from kg_collect.rawstore import raw_exists, read_raw_bytes, read_raw_text

    plain = tmp_path / 'doc.json'
    assert not raw_exists(plain)
    (tmp_path / 'doc.json.gz').write_bytes(gzip.compress('{"title":"김치"}'.encode()))
    assert raw_exists(plain)
    assert read_raw_bytes(plain) == '{"title":"김치"}'.encode()
    plain.write_text('{"title":"plain"}', encoding='utf-8')
    assert read_raw_text(plain) == '{"title":"plain"}'


def test_review_source_text_reads_gzip_sibling(tmp_path):
    import gzip
    from kg_ai.review import source_text

    (tmp_path / 'h.test').mkdir()
    (tmp_path / 'h.test' / 'a.txt.gz').write_bytes(gzip.compress('Chef Kim opened Seoul'.encode()))
    text, full = source_text(str(tmp_path), 'h.test/a.txt')
    assert full == 'Chef Kim opened Seoul' and text == 'Chef Kim opened Seoul'


def test_short_latin_aliases_need_nearby_food_context(tmp_path):
    from kg_daemon.db import connect, migrate
    from kg_collect.targets import Gazetteer, eligibility

    conn = connect(str(tmp_path / 'svc.db'))
    migrate(conn)
    now = '2026-12-06T00:00:00Z'
    rows = [
        ('tgt_on', '온', 'ON', 'ON'),
        ('tgt_san', '산', 'SAN', 'SAN'),
        ('tgt_mb', '만레사브레드', 'Manresa Bread', 'Manresa Bread'),
    ]
    for tid, ko, en, alias in rows:
        conn.execute(
            "INSERT INTO target(target_id,kind,name_ko,name_en,origin,discovered_via,discovered_at,status,attrs_json) "
            "VALUES (?,'restaurant',?,?,'seed','seed',?,'active','{}')",
            (tid, ko, en, now),
        )
        conn.execute("INSERT INTO target_alias(target_id,alias,lang) VALUES (?,?, 'en')", (tid, alias))
    conn.commit()
    gaz = Gazetteer(conn)
    on_page = 'Click here to stay on the second floor of The Orchard Garden Hotel in San Francisco.'
    assert eligibility(gaz, on_page)['target_ids'] == []
    assert gaz.find('based on the review') == []
    assert gaz.find('San Francisco hotels') == []
    assert {m['target_id'] for m in gaz.find('Chef review of ON in Seoul')} == {'tgt_on'}
    assert {m['target_id'] for m in gaz.find('restaurant SAN tasting menu')} == {'tgt_san'}
    assert {m['target_id'] for m in gaz.find('A morning at Manresa Bread in Los Gatos')} == {'tgt_mb'}
    assert eligibility(gaz, 'Manresa Bread opened a new bakery cafe.')['target_ids'] == ['tgt_mb']
