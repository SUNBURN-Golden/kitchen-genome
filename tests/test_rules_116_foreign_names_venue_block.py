"""rules/1.16 (no version bump: stored rows keep rules/1.15 so the site keeps reading them):
- Japanese '-kawa/-sawa' surnames end in 와 ('이시가와 셰프'): the 와 is not the particle 와, so it is not stripped.
- '<foreign given name> <surname> 셰프' ('조셉 리저우드 셰프'): a registry entry for the given name alone no longer cuts the surname.
- '흑백요리사2' (TV show) and '스타 레스토랑' ('미쉐린 3스타 레스토랑') are blocklisted venues.
Sentences are INVENTED."""
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), 'daemon'))
from kg_collect.extract import clean_name, extract_text  # noqa: E402
from kg_collect.gold import build_gold_db  # noqa: E402
from kg_collect.review import reject_reason  # noqa: E402
from kg_collect.targets import Gazetteer, blocked_venue  # noqa: E402

GOLD = {'targets': [{'kind': 'restaurant', 'name_ko': '노을'}, {'kind': 'restaurant', 'name_ko': '스시하루'},
                    {'kind': 'chef', 'name_ko': '조셉', 'restaurants': []}, {'kind': 'chef', 'name_ko': '김하늘', 'restaurants': []},
                    {'kind': 'restaurant', 'name_ko': '흑백요리사2'}, {'kind': 'restaurant', 'name_ko': '스타 레스토랑'}]}


def chefs(text):
    return {r['chef_text'] for r in extract_text(text, gaz=Gazetteer(build_gold_db(GOLD)), host='news.example') if r['chef_text']}


def venues(text):
    out = set()
    for r in extract_text(text, gaz=Gazetteer(build_gold_db(GOLD)), host='news.example'):
        out |= {r['restaurant_text'], r['org_text']} - {None}
    return out


def test_kawa_surnames_keep_final_wa():
    for n in ('이시가와', '하세가와', '모토카와', '오사와', '후지카와'):
        assert clean_name(n) == n
    assert clean_name('이시가와는') == '이시가와'


def test_particles_still_stripped():
    assert clean_name('김민수와') == '김민수'
    assert clean_name('박서준과') == '박서준'
    assert clean_name('최송이는') == '최송이'


def test_kawa_surname_extracted_whole():
    assert '이시가와' in chefs('호텔 일식당 스시하루는 다음 달 ‘이시가와 셰프 초청 갈라 디너’를 연다.')
    assert '하세가와' in chefs('일본 도쿄의 스시하루 출신 하세가와 셰프가 서울에서 갈라 디너를 연다.')


def test_foreign_given_plus_surname():
    got = chefs('호주 출신의 조셉 리저우드 셰프가 문을 연 노을은 올해 새 메뉴를 선보였다.')
    assert '조셉 리저우드' in got and '조셉' not in got


def test_venue_blocklist():
    for n in ('흑백요리사2', '흑백요리사 2', '스타 레스토랑', '3스타 레스토랑'):
        assert blocked_venue(n) and reject_reason('restaurant', n) == 'not_a_venue_blocklist'
    for n in ('노을', '스시하루', '레스토랑'):
        assert not blocked_venue(n)
    gaz = Gazetteer(build_gold_db(GOLD))
    assert not gaz.lookup('흑백요리사2') and not gaz.lookup('스타 레스토랑')
    assert '흑백요리사2' not in venues('흑백요리사2 출신 김하늘 셰프가 노을에서 갈라 디너를 연다.')
